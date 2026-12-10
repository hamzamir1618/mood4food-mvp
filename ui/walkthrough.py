"""
From your words to this dish: the request's path, step by step, in plain language.

Every step is read off what the pipeline actually did — the intent it extracted, the counts Tier 1
recorded as it filtered (`trace`), the counts at the person's rules and limit (`counts`, from the
open pool in tier_2/trade_offs.py), the conversation's answers, and the weights the winner was
ranked under. Nothing is reconstructed or estimated, so a number on this panel is a number the
pipeline saw, and a step that didn't happen isn't told.
"""

import re

from tier_1 import asks as asking
from tier_1 import query_words

ADJUSTMENT_WORDS = {
    "price_below": "something cheaper",
    "price_above": "something fancier",
    "calories_below": "something lighter",
    "calories_above": "something more filling",
    "protein_at_least": "something more filling",
    "spice_above": "something spicier",
    "spice_below": "something milder",
    "health_above": "something healthier",
    "exclude_categories": "something different",
    "exclude_restaurants": "something from somewhere else",
    "exclude_dishes": "another dish",
}


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count:,} {one if count == 1 else (many or one + 's')}"


def _pretty(asked: str) -> str:
    return asking.CUISINE_WORDS.get(asked, asked.replace("_", " "))


def _join(words: list[str]) -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def rules_words(intent: dict) -> list[str]:
    """The rules a request carries, as the person would say them."""
    from tier_1.symbolic_anchoring import EXCLUSION_ALLERGENS

    rules = asking.rules_of(intent)
    words = [w for w in ("vegan", "vegetarian", "halal") if rules[w]]
    if rules["vegan"] and "vegetarian" in words:
        words.remove("vegetarian")
    words += [f"no {a}" for a in rules["allergens"]]
    for term in intent.get("allergens_pruned") or []:
        term = str(term).strip().lower()
        if term in ("vegan", "vegetarian") or term in rules["allergens"]:
            continue
        if term in EXCLUSION_ALLERGENS:
            continue  # "no bread" is already said as "no gluten"
        words.append(f"no {term}")
    return list(dict.fromkeys(words))


def _read(intent: dict, asks: list[asking.Ask]) -> str:
    answered = intent.get("cuisine_answered")  # said as "You told me", not as the words
    parts = [a.words for a in asks if a.kind != "budget" and a.key != answered]
    budget = next((a for a in asks if a.kind == "budget"), None)
    if budget:
        parts.append(budget.words)
    raw = " ".join(str(intent.get(k) or "") for k in ("raw_input", "craving"))
    for dim, limit in query_words.avoided_tastes(raw).items():
        word = asking.TASTE_WORDS.get(dim, dim)
        parts.append(f"not {'very ' if limit >= query_words.AVOID_VERY else ''}{word}")
    avoided = query_words.avoided_cooking(raw)
    if avoided:  # "not fried or grilled"
        parts.append("not " + " or ".join(m for m in ("fried", "grilled") if m in avoided))
    # Rules from the saved profile or said earlier have their own lines; these are the words'
    elsewhere = {*(intent.get("from_profile") or []), *(intent.get("remembered") or [])}
    parts += [w for w in rules_words(intent) if w not in elsewhere]
    if intent.get("sweets_of") == "desi":  # the café category is only how it's searched
        parts = ["desi sweet" if p == asking.CUISINE_WORDS["cafe_bakery"] else p for p in parts]
    parts = list(dict.fromkeys(parts))  # "pizza" the cuisine and the dish is said once
    said_as = intent.get("food_said_as")
    if said_as:  # "tomato (you said “tamatar”)"
        food = str(intent.get("preferred_category") or "")
        parts = [f"{p} (you said “{said_as}”)" if p == food else p for p in parts]
    weighed = _weighed_flavours(intent, asks)
    if weighed:
        words = _join([asking.TASTE_WORDS.get(dim, dim) for dim in weighed])
        one = len(weighed) == 1
        verb, rule = ("counts", "doesn't") if one else ("count", "don't")
        if not parts:
            return (
                f"I read that as: {words}, which {verb} towards the score "
                f"but {rule} rule dishes out."
            )
        return (
            f"I read that as: {_join(parts)}. {words[0].upper()}{words[1:]} {verb} towards the "
            f"score too, but {rule} rule dishes out."
        )
    if not parts:
        return "I found no particular dish, price or flavour in that, so everything stayed open."
    return f"I read that as: {_join(parts)}."


def _weighed_flavours(intent: dict, asks: list[asking.Ask]) -> list[str]:
    """Flavours the request names that don't lead it ("hot" in "hot and sweet"), strongest first."""
    from tier_1.symbolic_anchoring import MOOD_WEIGHED

    led = {a.key for a in asks if a.kind == "taste"}
    aside = set(intent.get("set_aside") or [])
    mood = {k: float(v or 0) for k, v in (intent.get("mood_vector") or {}).items()}
    return [
        dim
        for dim, v in sorted(mood.items(), key=lambda kv: -kv[1])
        if v >= MOOD_WEIGHED and dim not in led and f"taste:{dim}" not in aside
    ]


def _from_trace(trace: list[dict], counts: dict, answered: str = "") -> list[str]:
    out: list[str] = []
    said: set[str] = set()
    matched = 0
    for step in trace:
        kind, count, asked = step.get("step"), step.get("count") or 0, step.get("asked") or ""
        relaxed = step.get("relaxed")
        if kind == "query" and asked:
            drinks = step.get("drinks") or 0
            if count and drinks:
                out.append(
                    f"You named a drink, so I looked at the drinks too: "
                    f"{_n(count, 'dish or drink', 'dishes and drinks')} match “{_pretty(asked)}”."
                )
            elif count and asked == answered:  # chosen by answering a question
                out.append(
                    f"You chose {_pretty(asked)}, so I searched its {_n(count, 'dish', 'dishes')}."
                )
            elif count:
                out.append(f"{_n(count, 'dish', 'dishes')} of those match “{_pretty(asked)}”.")
            else:
                out.append(f"None of those is “{_pretty(asked)}”.")
            said.add(asked)
            matched = count
        elif kind == "drink_kind":
            out.append(f"So I looked at every {asked} instead: {_n(count, 'drink')}.")
            matched = count
        elif kind == "category" and step.get("ruled_out"):
            out.append(
                f"Every {_pretty(asked)} on the menus breaks one of your rules, so I looked at "
                f"all {count:,} of them instead."
            )
        elif kind == "category":
            lead = "That's too few to choose between, so" if matched else "So"
            out.append(f"{lead} I looked at all {count:,} of them instead.")
        elif kind == "named_dish" and relaxed:
            if asked in said:
                continue  # already said that nothing is called that
            out.append(f"None of those is called {asked}, so the name stopped being a rule.")
        elif kind == "named_dish":
            out.append(
                f"{_n(count, 'dish', 'dishes')} of them {'is' if count == 1 else 'are'} "
                f"called {asked}."
            )
        elif kind == "named_ingredient":
            out.append(f"{count:,} of them name what you asked for outright, so I kept those.")
        elif kind == "taste":
            # "sweet+spice": two flavours asked for together
            word = " and ".join(asking.TASTE_WORDS.get(a, a) for a in asked.split("+"))
            if relaxed and "+" in asked:
                first = asking.TASTE_WORDS.get(asked.split("+")[0], asked)
                out.append(
                    f"Only {count} {'is' if count == 1 else 'are'} both {word}: too few, "
                    f"so I went by {first}, the stronger of the two."
                )
            elif relaxed:
                out.append(
                    f"Only {count} {'is' if count == 1 else 'are'} properly {word}: too few, "
                    f"so {word} counts towards the score instead of ruling dishes out."
                )
            else:
                out.append(f"{count:,} of them are properly {word}.")
        elif kind == "avoid_taste":
            word = asking.TASTE_WORDS.get(asked, asked)
            if step.get("limit", 0) >= query_words.AVOID_VERY:
                word = f"very {word}"
            if relaxed:
                out.append(
                    f"Only {count} of them {'is' if count == 1 else 'are'}n't {word}: too few to "
                    f"choose between, so {word} dishes stayed in."
                )
            else:
                out.append(f"{count:,} of them aren't {word}, so I kept those.")
        elif kind == "desi_sweets" and step.get("relaxed"):
            out.append(
                f"Only {count} of them {'is a desi sweet' if count == 1 else 'are desi sweets'}: "
                "too few to choose between, so I kept them all."
            )
        elif kind == "desi_sweets":
            out.append(
                f"The menus list every dessert as café food, so I looked for desi sweets by "
                f"name: {count:,} of them."
            )
        elif kind == "served_cold" and step.get("relaxed") and not count:
            out.append(
                "None of them is served cold, going by their names, so I kept them all and "
                "ranked them on the rest of your request."
            )
        elif kind == "served_cold" and step.get("relaxed"):
            out.append(
                f"Only {count} of them {'is' if count == 1 else 'are'} served cold, going by "
                "their names: too few to choose between, so I kept them all and put the cold "
                "ones first."
            )
        elif kind == "served_cold":
            out.append(
                f"The menus don't say how a dish is served, so I looked for cold dishes by name "
                f"(salads, raita, chaat, kulfi, sushi…): {count:,} of them."
            )
        elif kind == "cooking":
            out.append(f"{count:,} of them are {asked}.")
        elif kind == "avoid_cooking" and step.get("relaxed"):
            out.append(
                f"Only {count:,} of them aren't {asked}, going by their names: too few, so I "
                "kept them all."
            )
        elif kind == "avoid_cooking":
            out.append(f"{count:,} of them aren't {asked}, going by their names, so I kept those.")
        elif kind == "meaning":
            from tier_1.context_search import ROMAN_URDU

            # "baarish" is compared as "rainy weather": say so, or the line reads as a shrug
            heard = [w for w in ROMAN_URDU if re.search(rf"\b{re.escape(w)}\b", asked or "")]
            heard = [w for w in heard if not any(w != o and w in o for o in heard)]  # the phrase
            urdu = [f"“{w}” as {ROMAN_URDU[w].split(',')[0]}" for w in heard]
            read = f" I read {_join(urdu)}." if urdu else ""
            out.append(
                f"No rule reads “{asked}”, so I compared your words with each dish's description "
                f"and kept the {count:,} closest in meaning.{read}"
            )
        elif kind == "closest":
            if count:
                out.append(
                    f"I put the dishes closest to what you asked first: {count:,} of them "
                    "meet at least part of it."
                )
            else:
                out.append(
                    "None of them is anything like it, so these are simply the best of what's left."
                )
    return out


def _conversation(conversation) -> list[str]:
    if conversation is None:
        return []
    out = [f"You told me: {chip['label']}." for chip in (conversation.stated or {}).values()]
    adj = conversation.adjustments
    asked = []
    for field, words in ADJUSTMENT_WORDS.items():
        value = getattr(adj, field, None)
        if value not in (None, [], {}) and words not in asked:
            asked.append(words)
    if asked:
        out.append(f"Then you asked for {_join(asked)}.")
    return out


def _scoring(blueprint: dict) -> str:
    count = blueprint.get("candidate_count") or len(blueprint.get("top_candidates") or [])
    weights = blueprint.get("agent_weights") or {}
    u = blueprint.get("utility_breakdown") or {}
    parts = [
        f"health {round((weights.get('w_h') or 0) * 100)}%",
        f"price {round((weights.get('w_b') or 0) * 100)}%",
    ]
    if u.get("u_taste") is not None:
        parts.append(f"taste {round((weights.get('w_t') or 0) * 100)}%")
    line = f"I scored the {_n(count, 'dish', 'dishes')} left on {_join(parts)}"
    if u.get("u_distance") is not None:
        line += ", with distance counting a little"
    if u.get("u_semantic") is not None:
        line += ", and on how close each is in meaning to what you said"
    line += "."
    if u.get("u_taste") is None:
        line += " Taste sat out: I don't know your taste yet, and you didn't name a flavour."
    return line


def steps(evaluation: dict, conversation, blueprint: dict) -> list[dict]:
    """The walkthrough for the recommendation on screen, as [{kind, text}]."""
    intent = evaluation.get("source_intent") or {}
    counts = evaluation.get("counts") or {}
    asks = asking.asks_of(intent)
    out: list[dict] = []

    def say(kind: str, text: str) -> None:
        if text:
            out.append({"kind": kind, "text": text})

    raw = str(intent.get("raw_input") or "").strip()
    if raw:
        say("said", f"You said “{raw}”.")
    for then in intent.get("then_said") or []:
        say("said", f"Then you said “{then}”, so I changed that and kept the rest.")
    chose = intent.get("chose") or {}
    if chose.get("text"):
        say("chose", f"Then you chose: {chose['text']}.")
    say("read", _read(intent, asks))
    saved = intent.get("from_profile") or []
    if saved:
        say("remembered", f"From your saved profile: {_join(saved)}. I keep those every time.")
    earlier = intent.get("remembered") or []
    if earlier:
        say(
            "remembered",
            f"You told me earlier: {_join(earlier)}. I keep that until you tap Start over.",
        )
    for tension in intent.get("tensions") or []:
        say("tension", tension.get("said") or "")
    from tier_1.symbolic_anchoring import (
        also_asked_sentence,
        cannot_sentence,
        cuisines_unused_sentence,
        said_in,
    )

    say("cannot", cannot_sentence(said_in(intent)))  # "I can't know a restaurant's hours…"
    say("tension", cuisines_unused_sentence(intent))
    say("tension", also_asked_sentence(intent))  # "You also asked for cake rusk, ..."
    say("place", _place(intent.get("place") or {}))
    for r in evaluation.get("relaxations") or []:
        if r.get("constraint") == "conflict":
            reason = r["reason"][0].upper() + r["reason"][1:]
            say(
                "conflict",
                f"{reason}. Your rules always come first, so I left {r['old_value']} out.",
            )

    total, ruled = counts.get("recommendable"), counts.get("rules")
    if ruled is not None:
        if rules_words(intent) and total:
            say(
                "rules",
                f"Your rules leave {ruled:,} of the {total:,} dishes I can recommend. "
                "I never bend those.",
            )
        else:
            say("rules", f"I started from all {ruled:,} dishes I can recommend.")
    budget = next((a for a in asks if a.kind == "budget"), None)
    if budget and counts.get("in_budget") is not None:
        left = counts["in_budget"]
        say(
            "limit",
            f"{budget.words[0].upper()}{budget.words[1:]} leaves {left:,} of them."
            if left
            else f"None of them costs {budget.words}.",
        )
    answered = str(intent.get("cuisine_answered") or "")
    for line in _from_trace(evaluation.get("trace") or [], counts, answered):
        say("narrow", line)
    for line in _conversation(conversation):
        say("answer", line)

    winner = blueprint.get("winning_dish") or {}
    if not winner:
        return out
    say("score", _scoring(blueprint))
    from tier_2.consensus_manager import SURPRISE_FROM, surprises

    if surprises(intent):
        say("score", f"You left it open, so I picked one of my top {SURPRISE_FROM} at random.")
    meets = [m.get("clause") or m["words"] for m in winner.get("meets") or []]
    line = f"{winner.get('name')} came out on top"
    if meets:
        line += f": it {_join(meets)}"
    say("pick", line + ".")
    if winner.get("summary"):
        say("pick", winner["summary"])
    party = getattr(getattr(conversation, "adjustments", None), "party_size", None) or 1
    if party > 1:
        from dialogue.manager import party_line

        say("pick", party_line(winner, party) or "")
    return out


def _place(place: dict) -> str:
    kind, name = place.get("kind"), place.get("name")
    if kind == "landmark":
        return f"You named {name}, so distances are measured from there."
    if kind == "city":
        return f"I only know Islamabad menus, so this is from Islamabad, not {name}."
    if kind == "unknown":
        return f"I don't know where {name} is, so distance didn't count."
    return ""
