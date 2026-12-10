"""
The turn logic behind /chat. Each turn is one of: new text, an answer to the open
question, a refinement, or "just pick for me". The reply is either a question with
answer chips or a recommendation with refinement chips. See docs/CONVERSATION.md.

Only new text runs the pipeline, and so the intent extractor. Answers and refinements
re-rank the candidates that query already found.
"""

import logging
import re

from fastapi import HTTPException, Request

from dialogue import critiques, distill, followup, memory, pool, questions, state
from dialogue.state import Adjustments, Conversation, Question

log = logging.getLogger(__name__)

SKIP_LABEL = "Just pick for me"
KEEP_LABEL = "Keep my pick"
# How "Everything here is ..." reads for categories whose short name isn't a food on its own.
KIND_PHRASES = {"cafe_bakery": "café food", "sandwich": "sandwiches", "other": "one kind of food"}
RELAX = "relax"  # the slot of the "what can I loosen?" question
TRADE = "tradeoff"  # the slot of "nothing fits it all: which would you change?"

# What a refinement that found nothing may offer to loosen, one at a time, and only when doing
# so would actually find a dish. Allergies, diet and halal are Tier 1 rules, not adjustments:
# they are never on this list and never offered.
RELAXABLE = (
    (("category",), "Any cuisine, not just {category}"),
    (("ceiling",), "Spend more than {ceiling}"),
    (("price_below",), "Forget “cheaper”"),
    (("price_above",), "Forget “fancier”"),
    (("calories_below",), "Forget “lighter”"),
    (("calories_above", "protein_at_least"), "Forget “more filling”"),
    (("spice_above",), "Forget “spicier”"),
    (("spice_below",), "Forget “milder”"),
    (("health_above",), "Forget “healthier”"),
    (("exclude_categories",), "Bring back the cuisines I set aside"),
    (("exclude_restaurants", "exclude_dishes"), "Bring back the dishes I skipped"),
)


def handle(request: Request, turn) -> dict:
    session_id = request.state.session_id
    conversation = state.load(session_id)
    if getattr(turn, "location", None) is not None:
        from api.location import save_location

        save_location(session_id, turn.location.model_dump())

    if turn.text is not None:
        text = turn.text.strip()
        if not text:
            raise HTTPException(400, "Tell me what you'd like to eat.")
        if getattr(turn, "new", False):
            pass  # from the request box: never an answer to an old question, nor a refinement
        elif conversation and conversation.pending:
            parsed = questions.parse_answer(text, conversation.pending)
            if parsed:
                return _answer(request, conversation, *parsed)
        else:
            critique = critiques.parse(text)
            if critique and _current(session_id):
                return _refine(request, conversation or Conversation(closed=True), critique)
        # "Same but in G-9", "what if I go to 4000": typed after a pick, it changes that request
        # rather than starting over, and is never refused as not about food.
        if _current(session_id) and followup.is_followup(text):
            short = followup.the_change(text)
            critique = critiques.parse(short) if short else None
            if critique and len(short.split()) <= followup.BARE_MAX:
                return _refine(request, conversation or Conversation(closed=True), critique)
            return _follow_up(request, conversation, text)
        # Not about food at all ("(", "capital of France"): said so, before the extractor runs.
        from tier_1 import domain

        verdict = domain.check(text)
        if not verdict.food:
            return {
                "type": "not_food",
                "kind": verdict.kind,
                "reply": verdict.reply,
                "examples": list(domain.EXAMPLES),
            }
        return _new_query(request, text)

    if getattr(turn, "trade_off", None) is not None:
        return _trade_off(request, conversation, turn.trade_off)

    if turn.answer is not None:
        pending = conversation.pending if conversation else None
        if pending is None or pending.slot != turn.answer.question:
            raise HTTPException(409, "That question isn't open any more.")
        chip = pending.chips.get(turn.answer.value)
        if chip is None:
            raise HTTPException(422, "That isn't one of the answers offered.")
        return _answer(request, conversation, turn.answer.value, chip)

    if _current(session_id) is None:
        raise HTTPException(400, "Start by telling me what you'd like to eat.")
    conversation = conversation or Conversation(closed=True)
    if turn.skip:
        conversation.closed = True
        return _recommendation(
            request, conversation, _current_enriched(session_id), "Here's my pick."
        )
    if conversation.pending:
        raise HTTPException(409, "Answer the question, or skip it, first.")
    return _refine(request, conversation, turn.critique)


# ── Turns ────────────────────────────────────────────────────────────────────
def _new_query(request: Request, text: str) -> dict:
    from api.pipeline import recommend

    blueprint = recommend(request, text=text)
    conversation = Conversation()
    # A request that says who's eating has answered the party question already.
    party = questions.stated_party_size(text)
    reply = None
    if party and party > 1 and blueprint.get("winning_dish"):
        conversation.adjustments = Adjustments(party_size=party)
        blueprint, reply = _for_party(request.state.session_id, conversation.adjustments, blueprint)
    question = _trade_question(request.state.session_id, blueprint)
    if question:
        return _ask(request, conversation, question, reply, "Ask for something else", blueprint)
    return _next(request, conversation, blueprint, reply=reply)


def _for_party(session_id: str, adj: Adjustments, blueprint: dict) -> tuple[dict, str | None]:
    """
    The pick re-ranked for a party. When nothing feeds them all within the limit, the pick for
    one is kept, and the line returned says so. What to order is said with the pick
    (`party_line`, added in `_recommendation`).
    """
    from tier_2.scoring import _rs

    party = adj.party_size or 1
    found = pool.rerank(session_id, adj)
    if found is None:
        evaluation, _ = pool.held(session_id)
        limit = (evaluation.get("source_intent") or {}).get("budget_max_pkr")
        if limit:
            return blueprint, (
                f"Nothing here feeds {party} for {_rs(limit)} in all, so this is the best for one."
            )
        return blueprint, None
    return found, None


def party_line(dish: dict, party: int) -> str | None:
    """What a party orders of the pick: "For 4: order 4 of these, Rs 3,200 in all"."""
    from tier_2.scoring import _rs, group_total, orders

    if not dish or party <= 1:
        return None
    many = orders(dish, party)
    if many == 1:
        return f"For {party}: one of these is enough, {_rs(group_total(dish, party))} in all."
    return f"For {party}: order {many} of these, {_rs(group_total(dish, party))} in all."


def _follow_up(request: Request, conversation: Conversation | None, text: str) -> dict:
    """
    Text that changes the request on screen ("same but in G-9"): read on its own, laid over the
    request it follows (dialogue/followup.py), and run again. The party carries over unless the
    follow-up names a new one.
    """
    from api.pipeline import read_request, recommend_intent

    session_id = request.state.session_id
    evaluation, _ = pool.held(session_id)
    # What the conversation's answers had added (a budget, a cuisine, a flavour) is part of
    # the request being followed, as much as its words were
    held = pool.adjusted(
        evaluation.get("source_intent") or {},
        {},
        conversation.adjustments if conversation else Adjustments(),
    )[0]
    change = followup.the_change(text)
    # "Forget the onion thing" asks for nothing new: only the rule changes
    reading, location = read_request(change) if re.search(r"[^\W\d_]", change) else ({}, None)
    intent = followup.merged(session_id, held, reading, text)
    blueprint = recommend_intent(request, intent, location)
    party = questions.stated_party_size(text) or (
        conversation.adjustments.party_size if conversation else None
    )
    fresh = Conversation(closed=True, adjustments=Adjustments(party_size=party))
    reply = "I kept the rest of your request."
    if party and party > 1 and blueprint.get("winning_dish"):
        blueprint, said = _for_party(session_id, fresh.adjustments, blueprint)
        reply = " ".join(s for s in (reply, said) if s)
    return _recommendation(request, fresh, blueprint, reply)


def _trade_question(session_id: str, blueprint: dict) -> Question | None:
    """
    When nothing fits the whole request ("biryani under 50"), or nothing that fits is anything
    like it, the question is which part to give up — each answer naming the dish it would give.
    A near match ("spicy chicken under 200": a spicy chicken soup) is recommended instead, with
    the same options beside it on the card.
    """
    evaluation, _ = pool.held(session_id)
    offers = evaluation.get("trade_offs") or []
    if not offers:
        return None
    unlike = any(
        t.get("step") == "closest" and not t.get("count") for t in evaluation.get("trace") or []
    )
    if blueprint.get("winning_dish") and not unlike:
        return None
    from tier_2.scoring import _rs

    chips = {
        o["id"]: {
            "label": f"{o['label']}: {o['dish']['name']}, {_rs(o['dish']['price_pkr'])}",
            "adjust": {},
        }
        for o in offers
    }
    return Question(
        slot=TRADE,
        text="Which would you change?",
        why=evaluation.get("message") or "Nothing fits everything you asked.",
        chips=chips,
    )


def _trade_off(request: Request, conversation: Conversation | None, option_id: str) -> dict:
    """
    Re-runs the request with one thing given up, as the option said: a higher limit, or an ask
    set aside. Only an option this request was offered can be taken, and an option can only ever
    change a limit or an ask, never an allergy, a diet or halal (tier_2/trade_offs.py).
    """
    from api.pipeline import recommend_intent
    from tier_2.trade_offs import applied

    session_id = request.state.session_id
    evaluation, _ = pool.held(session_id)
    option = next((o for o in evaluation.get("trade_offs") or [] if o["id"] == option_id), None)
    if option is None:
        raise HTTPException(409, "That option isn't on offer any more.")
    intent = applied(evaluation.get("source_intent") or {}, option["change"])
    intent["chose"] = {"id": option["id"], "text": option["label"]}
    blueprint = recommend_intent(request, intent)
    party = conversation.adjustments.party_size if conversation else None
    fresh = Conversation(closed=True, adjustments=Adjustments(party_size=party))
    if party and party > 1 and blueprint.get("winning_dish"):
        blueprint = pool.rerank(session_id, fresh.adjustments) or blueprint
    return _recommendation(request, fresh, blueprint, option["then"])


def _search_cuisine(request: Request, category: str) -> None:
    """
    A cuisine chosen after the request was searched by meaning ("baarish horahi"): search again
    within that cuisine. The search kept the 100 dishes closest in meaning of all of them, and
    filtering those to one cuisine left as few as one, which then won unweighed. Searched
    again, it's the continental dishes closest to rain. Without a search by meaning the pool
    already holds every dish of the cuisine, and filtering it is the same answer, faster.
    """
    from api.pipeline import recommend_intent

    evaluation, _ = pool.held(request.state.session_id)
    if not any(t.get("step") == "meaning" for t in evaluation.get("trace") or []):
        return
    intent = evaluation.get("source_intent") or {}
    recommend_intent(
        request,
        {
            **intent,
            "preferred_category": category,
            "preferred_category_raw_phrase": category,
            "cuisine_answered": category,  # the walkthrough says it as the answer, not the words
        },
    )


def _answer(request: Request, conversation: Conversation, value: str, chip: dict) -> dict:
    session_id = request.state.session_id
    slot = conversation.pending.slot
    if slot == TRADE:
        conversation.pending = None
        return _trade_off(request, conversation, value)
    if slot == RELAX:
        conversation.pending = None
        loosened = Adjustments(**chip["replace"])
        blueprint = pool.rerank(session_id, loosened)
        if blueprint is None:  # the options were checked when offered; the pool can't shrink
            reply = "That no longer finds anything, so I've kept my pick."
            return _recommendation(request, conversation, _current_enriched(session_id), reply)
        conversation.adjustments = loosened
        return _recommendation(request, conversation, blueprint, f"{chip['label']}: {chip['then']}")
    conversation.asked.append(slot)
    conversation.pending = None
    adjustments = conversation.adjustments.merged(chip["adjust"])
    if chip["adjust"].get("category"):
        _search_cuisine(request, chip["adjust"]["category"])
    blueprint = pool.rerank(session_id, adjustments)
    if blueprint is None:  # offered answers are checked first; a typed one may not fit
        reply = f"Nothing fits “{chip['label']}”, so here's my pick without it."
        return _recommendation(request, conversation, _current_enriched(session_id), reply)
    conversation.adjustments = adjustments
    conversation.stated[slot] = chip
    return _next(request, conversation, blueprint, reply=f"{chip['label']}, got it.")


def _refine(request: Request, conversation: Conversation, critique: str) -> dict:
    session_id = request.state.session_id
    current = _current(session_id)
    winner = current["winning_dish"]
    word = critiques.WORDS[critique]
    if critique == "different":
        trial, done = _different(session_id, conversation.adjustments, winner)
    else:
        change = critiques.adjustment(critique, winner, current.get("utility_breakdown") or {})
        if change is None:
            reply = critiques.missing(critique, winner)
            return _recommendation(request, conversation, _current_enriched(session_id), reply)
        trial, done = conversation.adjustments.merged(change), f"Here's something {word}."
    blueprint = pool.rerank(session_id, trial)
    if blueprint is None:
        return _loosen(request, conversation, trial, word, winner)
    conversation.adjustments = trial
    _record_refinement(request, critique, blueprint)
    return _recommendation(request, conversation, blueprint, done)


def _different(session_id: str, adj: Adjustments, winner: dict) -> tuple[Adjustments, str]:
    """
    "Something different", read against what is actually on the table. Excluding the current
    dish's cuisine is the natural reading, but it can't work when every dish shares one (a
    search for pizza) or when the user answered a cuisine a moment ago — "different" then
    contradicts their own answer. So:
      - a cuisine was answered: a different cuisine, and the answer steps aside;
      - the dishes span several cuisines: another one;
      - they're all one cuisine: the same kind of dish from somewhere else.
    """
    from tier_2.consensus_manager import CATEGORY_NAMES, _same_dish

    evaluation, context = pool.held(session_id)
    current, _, _ = pool.candidates_under(
        evaluation.get("safe_candidates", []), evaluation.get("source_intent") or {}, context, adj
    )
    category = winner.get("category") or ""
    kind = KIND_PHRASES.get(category) or CATEGORY_NAMES.get(category) or "one kind of food"
    if adj.category:
        answered = CATEGORY_NAMES.get(adj.category, adj.category.replace("_", " "))
        trial = adj.model_copy(update={"category": None}).merged(
            {"exclude_categories": [adj.category]}
        )
        return trial, f"Here's something other than {answered}."
    if len({c.get("category") for c in current}) > 1:
        return adj.merged({"exclude_categories": [category]}), "Here's something different."
    restaurants = {c.get("restaurant_name") for c in current if c.get("restaurant_name")}
    here = winner.get("restaurant_name")
    if here and len(restaurants) > 1:
        return (
            adj.merged({"exclude_restaurants": [here]}),
            f"Everything here is {kind}, so here's one from somewhere else.",
        )
    # One restaurant: set aside the dish in every size it's sold, or "different" is just the
    # half portion of the same nihari.
    family = _same_dish(winner)
    same = [c.get("dish_id") for c in current if _same_dish(c) == family] or [winner.get("dish_id")]
    return (
        adj.merged({"exclude_dishes": same}),
        f"Everything here is {kind}, so here's another one.",
    )


def _loosen(
    request: Request, conversation: Conversation, trial: Adjustments, word: str, winner: dict
) -> dict:
    """
    A refinement found nothing. Rather than a dead end, offer to loosen one of the user's own
    earlier choices — only those that would then find a dish — and let them pick. The
    refinement they just asked for is kept; allergies, diet and halal are never offered.
    """
    from tier_2.consensus_manager import CATEGORY_NAMES
    from tier_2.scoring import _rs

    session_id = request.state.session_id
    evaluation, context = pool.held(session_id)
    found = evaluation.get("safe_candidates", [])
    intent = evaluation.get("source_intent") or {}
    before = conversation.adjustments
    defaults = Adjustments()
    # What this refinement itself changed is what the user just asked for: never offer to undo it.
    touched = {f for f in Adjustments.model_fields if getattr(trial, f) != getattr(before, f)}
    chips = {}
    for fields, label in RELAXABLE:
        if all(getattr(before, f) == getattr(defaults, f) for f in fields):
            continue  # the user never set it, so there's nothing of theirs to loosen
        if touched & set(fields):
            continue
        loosened = trial.model_copy(update={f: getattr(defaults, f) for f in fields})
        kept, _, _ = pool.candidates_under(found, intent, context, loosened)
        if not kept:
            continue
        chips[fields[0]] = {
            "label": label.format(
                category=CATEGORY_NAMES.get(before.category or "", before.category or ""),
                ceiling=_rs(before.ceiling or 0),
            ),
            "replace": loosened.model_dump(),
            "then": f"here's something {word}.",
            "adjust": {},
        }
    if not chips:
        reply = (
            f"Nothing {word} is left in what you asked for, so I've kept {winner['name']}. "
            "A new search is the way to widen it."
        )
        return _recommendation(request, conversation, _current_enriched(session_id), reply)
    question = Question(
        slot=RELAX,
        text="Can I loosen one thing?",
        why=(
            f"Nothing {word} fits everything you asked. "
            "Your allergies and diet stay exactly as they are."
        ),
        chips=chips,
    )
    return _ask(request, conversation, question, reply=None, skip_label=KEEP_LABEL)


# ── Replies ──────────────────────────────────────────────────────────────────
def _next(request: Request, conversation: Conversation, blueprint: dict, reply: str | None) -> dict:
    """Asks the most useful question, or recommends when none is worth asking."""
    session_id = request.state.session_id
    evaluation, context = pool.held(session_id)
    question = questions.best_question(
        evaluation.get("safe_candidates", []),
        evaluation.get("source_intent") or {},
        context,
        conversation,
    )
    if question is None:
        conversation.closed = True
        return _recommendation(request, conversation, blueprint, reply)
    return _ask(request, conversation, question, reply, SKIP_LABEL, blueprint)


def _ask(
    request: Request,
    conversation: Conversation,
    question: Question,
    reply: str | None,
    skip_label: str,
    blueprint: dict | None = None,
) -> dict:
    session_id = request.state.session_id
    conversation.pending = question
    conversation.turn += 1
    state.save(session_id, conversation)
    return {
        "type": "question",
        "conversation_id": conversation.id,
        "turn": conversation.turn,
        "reply": reply,
        "question": {
            "id": question.slot,
            "text": question.text,
            "why": question.why,
            "chips": [{"value": v, "label": c["label"]} for v, c in question.chips.items()],
            "skip_label": skip_label,
        },
        "leading": ((blueprint or {}).get("winning_dish") or {}).get("name"),
        "remembered": memory.summary(session_id),
    }


def _recommendation(
    request: Request, conversation: Conversation, blueprint: dict, reply: str | None
) -> dict:
    session_id = request.state.session_id
    from ui.compose import pick_for_session

    conversation.pending = None
    conversation.turn += 1
    state.save(session_id, conversation)
    party = conversation.adjustments.party_size or 1
    said = party_line(blueprint.get("winning_dish") or {}, party)
    if said and "in all" not in (reply or ""):
        reply = " ".join(s for s in (reply, said) if s)
    blueprint["layout"] = pick_for_session(session_id, blueprint)
    return {
        "type": "recommendation",
        "conversation_id": conversation.id,
        "turn": conversation.turn,
        "reply": reply,
        "recommendation": blueprint,
        "refinements": [{"value": k, "label": v} for k, v in critiques.CRITIQUES.items()],
        "suggestions": distill.suggestions(request, session_id, conversation),
        "remembered": memory.summary(session_id),
    }


# ── Helpers ──────────────────────────────────────────────────────────────────
def _current(session_id: str) -> dict | None:
    """The session's current blueprint, if it has a winner."""
    from tier_1.contracts.session_store import load_contract

    blueprint = load_contract(session_id, "decision_blueprint")
    if blueprint is None:
        return None
    blueprint = blueprint.model_dump() if hasattr(blueprint, "model_dump") else blueprint
    return blueprint if blueprint.get("winning_dish") else None


def _current_enriched(session_id: str) -> dict:
    from tier_3.fulfillment_engine import enrich_blueprint

    blueprint = enrich_blueprint(_current(session_id) or {})
    blueprint.pop("all_candidate_scores", None)
    return blueprint


def _record_refinement(request: Request, critique: str, blueprint: dict) -> None:
    from accounts import events
    from accounts.deps import current_user_id

    try:
        user_id = current_user_id(request)
    except Exception:  # kept as a guest event, claimed at the next sign-in
        user_id = None
    session_id = request.state.session_id
    dish = blueprint.get("winning_dish") or {}
    events.record(session_id, user_id, events.refined_event(session_id, critique, dish))
