"""
The recommendation pipeline for one query, shared by /submit (one shot) and /chat (a
conversation): Tier 1a intent, the signed-in user's saved constraints, the scoring
context, Tier 1b hard constraints, Tier 2 ranking and Tier 3 fulfillment.
"""

import logging
import re

from fastapi import HTTPException, Request

log = logging.getLogger(__name__)


def _known_areas() -> list[dict]:
    """The areas the picker offers, for matching an area named in the request. Never fatal."""
    from api.areas import areas

    try:
        return areas().get("areas") or []
    except Exception as exc:
        log.warning("areas unavailable, so an area named in the request is ignored: %s", exc)
        return []


def recommend(
    request: Request,
    text: str | None = None,
    audio_path: str | None = None,
    image_path: str | None = None,
    location: dict | None = None,
) -> dict:
    """
    Runs the whole pipeline for one query and returns the enriched blueprint. A location
    ({lat, lng, label}) is kept with the session; without one, the session's last is used.
    """
    from dialogue import memory

    intent, location = read_request(text, audio_path, image_path, location)
    # Rules said earlier in the session ("I'm allergic to peanuts") hold for this request too
    intent = memory.carry(request.state.session_id, intent)
    return recommend_intent(request, intent, location)


def read_request(
    text: str | None = None,
    audio_path: str | None = None,
    image_path: str | None = None,
    location: dict | None = None,
) -> tuple[dict, dict | None]:
    """
    Stage 1: the request, read. The intent extractor (the only LLM call) and then the rules
    that read what its fields can't carry. Returns the intent and the location to measure from.
    """
    from tier_1 import query_words
    from tier_1.multi_modal_ingestion import run_ingestion_pipeline

    # Stage 1: Multimodal Intent Parsing
    try:
        intent = run_ingestion_pipeline(
            raw_input=text or None,
            audio_path=audio_path,
            image_path=image_path,
        )
    except Exception as exc:
        log.error("Tier 1a failed: %s", exc)
        raise HTTPException(500, f"Intent parsing failed: {exc}")

    # Stage 1a-ii: what the words say that the extractor's fields can't carry — foods the
    # request leaves out ("no onion", pescatarian) and the area it names ("in F-7").
    said = str(intent.get("raw_input") or text or "")
    excluded = query_words.excluded_foods(said)
    if excluded:
        intent["allergens_pruned"] = sorted(
            set(intent.get("allergens_pruned") or []) | set(excluded)
        )
        log.info("the words exclude %s", excluded)
    from tier_1.symbolic_anchoring import DRINK_NAMES, named_drink

    # A drink the words name. The extractor reads "doodh patti" as tea, milk tea, or nothing,
    # run to run; a reading the person didn't say, and that isn't one of the drink's names,
    # gives way to the drink ("karahi and chai" keeps karahi, which they did say).
    drink = named_drink(said)
    if drink and set(DRINK_NAMES[drink]) & set(intent.get("allergens_pruned") or []):
        drink = None  # "no chai" is kept as no tea
    read_as = str(intent.get("preferred_category") or "").strip().lower()
    # "mango lassi" read as "mango lassi" names the lassi too, so it stays
    if drink and read_as and named_drink(read_as) not in DRINK_NAMES[drink]:
        rest = re.sub(rf"(?<![a-z0-9]){re.escape(drink)}(?![a-z0-9])", " ", said.lower())
        whole = f"{read_as} {drink}"
        if re.search(rf"(?<![a-z0-9]){re.escape(whole)}(?![a-z0-9])", said.lower()):
            # "mango lassi" read as just "mango": the drink is the whole phrase
            log.info("the words name '%s', read as '%s'", whole, read_as)
            intent["preferred_category"] = intent["preferred_category_raw_phrase"] = whole
        elif not re.search(rf"(?<![a-z0-9]){re.escape(read_as)}(?![a-z0-9])", rest):
            log.info("the words name '%s', read as '%s'", drink, read_as)
            intent["preferred_category"] = ""
    if not intent.get("preferred_category"):
        from pipeline.ingredients import ALLERGEN_TAGS
        from tier_1.symbolic_anchoring import FOOD_GROUPS

        wanted = drink or query_words.wanted_food(said, ALLERGEN_TAGS, tuple(FOOD_GROUPS))
        if wanted:
            intent["preferred_category"] = wanted
            intent["preferred_category_raw_phrase"] = wanted
            log.info("the words ask for '%s', which the extractor didn't name", wanted)
    # A meal is a time to eat, not a kind of dish: "cheap desi lunch" was read as the category
    # "lunch", which no dish is, and the desi was lost. The meal still counts in the score
    # (tier_2/scoring.py reads it from the words); the category is the cuisine the words name.
    from tier_1.symbolic_anchoring import MEAL_WORDS

    if str(intent.get("preferred_category") or "").strip().lower() in MEAL_WORDS:
        log.info("'%s' is a meal, not a dish", intent["preferred_category"])
        intent["preferred_category"] = intent["preferred_category_raw_phrase"] = ""
    if not intent.get("preferred_category"):
        cuisine = query_words.cuisine_named(said)
        if cuisine:
            intent["preferred_category"] = intent["preferred_category_raw_phrase"] = cuisine
            log.info("the words name the cuisine '%s'", cuisine)
    _food_word(intent)
    _also_asked(said, intent)
    _cuisines(said, intent)
    location = _place(said, intent, location)
    # Two things asked for that pull apart ("not spicy but hot"): each is said, with the side kept
    tensions = query_words.opposites(said)
    if tensions:
        intent["tensions"] = tensions
        if any(t["id"] == "spice" for t in tensions):
            # "hot" here is how it's served; "not spicy" is the flavour asked for
            intent["mood_vector"] = {**(intent.get("mood_vector") or {}), "spice": 0.0}
        log.info("the request pulls two ways: %s", [t["id"] for t in tensions])
    intent["surprise"] = query_words.wants_surprise(said)
    # No data says how a dish is served, but a salad, a raita or a kulfi says it by its name
    intent["served"] = "cold" if query_words.wants_cold(said) else None
    return intent, location


# Urdu words for a food the ingredient list doesn't spell
URDU_FOODS = {"murghi": "chicken", "gosht": "meat"}


def _food_word(intent: dict) -> None:
    """
    A food asked for by another name ("tamatar", "aloo", "palak") becomes the ingredient the
    menus list: searched as said, "tamatar" matched nothing and a chocolate slice won.
    """
    from pipeline.ingredients import SPELLING_TO_NAMES, VOCABULARY
    from tier_1.symbolic_anchoring import CATEGORIES, DISH_NAMES, FOOD_GROUPS, named_drink

    term = str(intent.get("preferred_category") or "").strip().lower()
    if not term or term in VOCABULARY or term in FOOD_GROUPS or term in DISH_NAMES:
        return
    if named_drink(term):  # "chai" is a drink to find by name, not the ingredient tea
        return
    if any(term.replace(" ", "_") in c for c in CATEGORIES):
        return
    names = SPELLING_TO_NAMES.get(term) or ()
    food = URDU_FOODS.get(term) or (names[0] if len(names) == 1 else None)
    # "Salmon" and "falafel" are also what dishes are called: searched as said, they find those
    # dishes by name, which is closer than "fish" or "chickpeas" would be.
    if food and not _names_a_dish(term):
        log.info("'%s' is %s", term, food)
        intent["preferred_category"] = intent["preferred_category_raw_phrase"] = food
        intent["food_said_as"] = term


# "chai and cake rusk", "chai with samosa": the parts of a request that names two things
_PARTS = re.compile(r"\s*(?:,|\+|&|\band\b|\bwith\b|\bplus\b|\balong with\b)\s*", re.I)
_FILLER = re.compile(
    r"\b(i|i'd|i'm|need|want|wanna|would|like|some|a|an|me|give|get|have|please|pls|also|"
    r"something|smth|one|cup|of|the|my|kuch|chahiye|do|de|dena)\b",
    re.I,
)


def _also_asked(said: str, intent: dict) -> None:
    """
    A drink asked for with something else ("i need chai and cake rusk"): the drink is searched,
    and the other thing is said, with whether any menu has it, rather than silently dropped.
    """
    from tier_1.symbolic_anchoring import DRINK_NAMES, named_drink

    asked = str(intent.get("preferred_category") or "").strip().lower()
    kind = named_drink(asked)  # "chai" is searched as the tea family; it's said as "chai"
    if not kind:
        return
    names = {*DRINK_NAMES.get(kind, (kind,)), asked}
    drink = next(  # the drink as it was said: "chai", not the family's "tea"
        (
            n
            for n in sorted(names, key=len, reverse=True)
            if re.search(rf"\b{re.escape(n)}\b", said or "", re.I)
        ),
        asked or kind,
    )
    for part in _PARTS.split(said or ""):
        if any(re.search(rf"\b{re.escape(n)}\b", part, re.I) for n in names):
            continue
        words = " ".join(_FILLER.sub(" ", part).split()).strip(" .!?").lower()
        if not re.search(r"[a-z]{3}", words) or len(words.split()) > 4:
            continue
        near = next((w for w in words.split() if len(w) > 2 and _names_a_dish(w)), None)
        intent["also_asked"] = {
            "words": words,
            "drink": drink,
            "found": _names_a_dish(words),
            "near": near,
        }
        log.info("asked for %s with something else: %s", drink, intent["also_asked"])
        return


def _names_a_dish(term: str) -> bool:
    """Some dish on the menus is called by this word. True when that can't be checked."""
    from accounts.store import get_driver
    from tier_1.symbolic_anchoring import name_pattern

    try:
        records, _, _ = get_driver().execute_query(
            "MATCH (d:Dish) WHERE toLower(d.name) =~ $p RETURN count(d) > 0 AS any",
            p=name_pattern(term),
        )
        return bool(records and records[0]["any"])
    except Exception as exc:
        log.warning("dish names couldn't be checked, so '%s' is searched as said: %s", term, exc)
        return True


def _cuisines(said: str, intent: dict) -> None:
    """
    "Desi and sweet": the menus file every dessert as café food, so the search looks among the
    desserts for desi sweets by name (tier_1/symbolic_anchoring.DESI_SWEETS). A cuisine the
    words name that the search can't also use ("fast food" beside it) is recorded, to be said.
    """
    from tier_1 import query_words
    from tier_1.symbolic_anchoring import CATEGORIES

    named = query_words.cuisines_named(said)
    if not named:
        return
    mood = intent.get("mood_vector") or {}
    sweet = query_words.wants_sweet(said) or float(mood.get("sweet") or 0) >= 0.7
    used = set()
    if "desi_traditional" in named and sweet:
        intent["preferred_category"] = intent["preferred_category_raw_phrase"] = "cafe_bakery"
        intent["sweets_of"] = "desi"
        used |= {"desi_traditional", "cafe_bakery"}
        log.info("desi and sweet: looking for desi sweets among the desserts")
    category = str(intent.get("preferred_category") or "").strip().lower().replace(" ", "_")
    if category == "dessert":
        category = "cafe_bakery"
    if category not in CATEGORIES:
        return  # "desi biryani": the dish is the ask, and the cuisine goes with it
    used.add(category)
    unused = [c for c in named if c not in used]
    if unused:
        intent["cuisines_unused"] = unused
        log.info("cuisines named but not searched: %s", unused)


def _place(said: str, intent: dict, location: dict | None) -> dict | None:
    """
    Where to measure from: a restaurant area the words name, else an Islamabad place they name
    (tier_1/places.py). A city the menus don't cover, or a place the app can't find, is
    recorded so the reply can say so rather than ignore it.
    """
    from tier_1 import places, query_words

    if location is not None:
        return location
    if query_words.mentions_a_place(said):
        here = query_words.area_asked(said, _known_areas())
        if here:
            log.info("measuring from %s, named in the request", here["label"])
            return here
    here = places.landmark(said)
    if here:
        intent["place"] = {"kind": "landmark", "name": here["label"]}
        log.info("measuring from %s, a place named in the request", here["label"])
        return here
    city = places.city(said)
    if city:
        intent["place"] = {"kind": "city", "name": city}
        log.info("the request names %s, which the menus don't cover", city)
        return None
    sector = places.sector_named(said)
    if sector:
        intent["place"] = {"kind": "unknown", "name": sector}
    return None


def recommend_intent(request: Request, intent: dict, location: dict | None = None) -> dict:
    """
    Everything after reading: the saved profile, the scoring context, Tier 1, Tier 2 and
    fulfilment. Choosing a trade-off (tier_2/trade_offs.py) starts here with one thing changed,
    so it never pays for the extractor twice.
    """
    from accounts import events, learning
    from accounts.constraints import apply_dietary_profile
    from accounts.deps import current_user_id
    from accounts.store import get_profile, list_events
    from api.location import load_location, nearby, save_location, with_distances
    from tier_1 import query_words
    from tier_1.contracts.session_store import load_contract, save_contract
    from tier_1.persona_manager import DEFAULT_PERSONA
    from tier_1.symbolic_anchoring import run_anchoring_pipeline
    from tier_2 import trade_offs
    from tier_2.consensus_manager import run_debate_pipeline
    from tier_2.context import scoring_context
    from tier_3.fulfillment_engine import enrich_blueprint
    from ui.signals import gather as ui_signals

    said = str(intent.get("raw_input") or "")

    # Stage 1b: a signed-in user's saved dietary constraints join the query. If they
    # can't be loaded, stop: recommending without a saved allergy is not a fallback.
    profile = None
    try:
        user_id = current_user_id(request)
        if user_id:
            profile = get_profile(user_id)
            if profile is None:
                raise RuntimeError("account not found")
            intent = apply_dietary_profile(intent, profile.dietary)
    except Exception as exc:
        log.error("saved profile could not be loaded: %s", exc)
        raise HTTPException(
            503,
            "Your saved dietary profile couldn't be loaded, so no recommendation was made. "
            "Please try again.",
        )

    # Stage 1c: the scoring context. A signed-in user's goal, usual spend and learned
    # model; recent history, for variety; dishes similar users approved; the hour and
    # the weather. Saved with the session so later re-ranking uses the same inputs.
    session_id = request.state.session_id
    try:
        history = list_events(user_id, 50) if user_id else events.guest_events(session_id)
    except Exception as exc:
        log.warning("recent history unavailable, so variety is left out: %s", exc)
        history = []
    peers = {}
    if profile is not None and profile.taste.has_evidence():
        try:
            peers = learning.peer_approvals(user_id, profile.taste)
        except Exception as exc:
            log.warning("similar tastes unavailable, so left out: %s", exc)
    context = scoring_context(DEFAULT_PERSONA, profile, history, peers)
    # A guest who tapped through the taste starter (api/taste.py) has said what they like;
    # their picks are kept with the session, and count exactly as a signed-in user's would.
    if "taste" not in context:
        try:
            told = load_contract(session_id, "taste_start")
        except Exception as exc:  # a starter that can't be read just leaves taste unknown
            log.warning("the taste starter's picks could not be read: %s", exc)
            told = None
        if told and told.get("vector"):
            context["taste"] = told["vector"]
            context["importance"] = told.get("importance") or context.get("importance")
    try:
        signals = ui_signals(profile, history, intent, context)
    except Exception as exc:  # the screen falls back to its fixed layout
        log.warning("layout signals unavailable: %s", exc)
        signals = {}

    try:
        save_contract(session_id, "grounded_intent", intent)
        save_contract(session_id, "scoring_context", context)
        save_contract(session_id, "ui_signals", signals)  # what this request's screens adapt to
        save_contract(session_id, "approved", [])  # approvals belong to one recommendation
        if location is not None:
            save_location(session_id, location)
        else:
            location = load_location(session_id)
    except Exception as exc:
        log.error("Tier 1a failed: %s", exc)
        raise HTTPException(500, f"Intent parsing failed: {exc}")

    # Stage 2: Neo4j hard constraints, then each dish's distance from the user; far-off
    # restaurants drop out when closer ones match
    try:
        evaluation = run_anchoring_pipeline(intent)
        if hasattr(evaluation, "model_dump"):
            evaluation = evaluation.model_dump()
        candidates = with_distances(evaluation.get("safe_candidates") or [], location)
        evaluation["safe_candidates"] = nearby(candidates)
        # "Near me" with nowhere to measure from: say so rather than ignore it.
        if location is None and query_words.asks_for_nearby(said):
            said_so = "I don't know where you are, so choose your area to sort by distance."
            evaluation["message"] = " ".join(
                s for s in (said_so, evaluation.get("message") or "") if s
            )
        # The counts for the walkthrough, and, where the request couldn't be met in full,
        # the other ways to read it with the dish each would give.
        evaluation.update(trade_offs.examine(evaluation, context, location))
        save_contract(session_id, "candidate_evaluation", evaluation)
    except Exception as exc:
        log.error("Tier 1b failed: %s", exc)
        raise HTTPException(503, f"Neo4j query failed — is the database running? ({exc})")

    # Stage 3: ranking
    try:
        run_debate_pipeline(session_id)
    except Exception as exc:
        log.error("Tier 2 failed: %s", exc)
        raise HTTPException(500, f"Debate pipeline failed: {exc}")

    blueprint = load_contract(session_id, "decision_blueprint")
    if not blueprint:
        raise HTTPException(500, "Pipeline completed but decision_blueprint was not created.")
    if hasattr(blueprint, "model_dump"):
        blueprint = blueprint.model_dump()

    # Enrich with fulfillment data (recipe + restaurants)
    blueprint = enrich_blueprint(blueprint)

    winner = blueprint.get("winning_dish") or {}
    log.info("─── recommendation complete → winner: %s ───", winner.get("name", "?"))
    events.record(session_id, user_id, events.query_event(session_id, intent, blueprint))
    blueprint.pop("all_candidate_scores", None)  # never sent; candidate_count carries the size
    return blueprint
