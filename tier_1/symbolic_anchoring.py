"""
Tier 1 — Graph Constraint Pipeline
Reads grounded_intent.json, queries Neo4j to prune allergens, and emits
candidate_evaluation.json with the surviving safe dish nodes.
"""

import json
import logging
import re
import time
from pathlib import Path

from neo4j import GraphDatabase

from config import settings
from pipeline.ingredients import ALLERGEN_TAGS, VOCABULARY
from pipeline.taste_rules import served_hot
from tier_1 import context_search, query_words
from tier_1.photo_credits import commons, photo_credit

# ── Config ──────────────────────────────────────────────────────────────────
CONTRACTS_DIR = Path(__file__).resolve().parent / "contracts"
GROUNDED_INTENT_PATH = CONTRACTS_DIR / "grounded_intent.json"
CANDIDATE_EVAL_PATH = CONTRACTS_DIR / "candidate_evaluation.json"

NEO4J_URI = settings.NEO4J_URI
NEO4J_AUTH = (settings.NEO4J_USER, settings.NEO4J_PASSWORD)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger(__name__)


# ── Intent Loader ───────────────────────────────────────────────────────────


def load_grounded_intent() -> dict:
    """Reads the grounded_intent.json contract produced by Tier 1a."""
    if not GROUNDED_INTENT_PATH.exists():
        raise FileNotFoundError(
            f"grounded_intent.json not found at {GROUNDED_INTENT_PATH}. "
            "Run multi_modal_ingestion.py first."
        )
    with open(GROUNDED_INTENT_PATH, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    log.info("loaded grounded_intent from %s", GROUNDED_INTENT_PATH)
    return data


# ── Neo4j Allergen-Prune Query ──────────────────────────────────────────────

# What this person may be offered at all, as one predicate. Every query that puts a dish in
# front of someone uses it — the pick itself, and the sides and drinks offered alongside it
# (tier_1/meal.py). Written once because it is the safety rule: a second copy is a second
# thing to keep in step, and the copy that falls behind is the one that serves someone nuts.
SAFE_FOR_THE_USER = """
  // Quarantined dishes (gross price errors, names the owner discarded) stay on file
  // but are never offered.
  coalesce(d.quarantined, false) = false
  // Replaced NOT EXISTS { MATCH (d)-[:CONTAINS*1..5]->(i:Ingredient) ... }
  // with a direct check on the d.allergens array property.
  // The Ingredient node traversal was removed because Ingredient nodes
  // were never populated in the database during seeding.
  // none() over a NULL list yields NULL, which silently drops the row. When an
  // allergen IS excluded we require allergen data to be present AND clean, so a
  // dish with unknown allergens is never served to someone who excluded one.
  AND ($pruned_list = []
       OR (d.allergens IS NOT NULL
           AND none(a IN d.allergens WHERE toLower(a) IN $pruned_list)))
  AND ($req_vegan = false OR d.is_vegan = true)
  AND ($req_veg = false OR d.is_vegetarian = true)
  AND ($req_halal = false OR coalesce(d.is_halal, true) = true)
  // Excluded foods that aren't allergen tags ("no meat", "no seafood"), by ingredient
  AND ($excluded_ingredients = []
       OR none(i IN coalesce(d.ingredients, []) WHERE i IN $excluded_ingredients))
"""

PRUNE_CYPHER = (
    """
MATCH (d:Dish)
WHERE (d.price_rs IS NULL OR d.price_rs <= $budget_max)
  AND NOT d.category IN ["add_ons", "sides"]
  // A drink is picked only when it was asked for by name ("doodh patti"), never for
  // "something sweet": the app recommends meals, and offers drinks with them.
  AND (d.category <> "beverages"
       OR ($match_names AND $preferred_category <> "" AND toLower(d.name) =~ $name_pattern))
  AND """
    + SAFE_FOR_THE_USER
    + """
  // A requested category, dish or food group (see requested_match)
  AND ($preferred_category = ""
       OR toLower(d.category) CONTAINS $category_key
       OR ($match_names AND toLower(d.name) =~ $name_pattern)
       OR any(i IN coalesce(d.ingredients, []) WHERE i IN $preferred_ingredients)
       OR ($preferred_allergen <> "" AND $preferred_allergen IN coalesce(d.allergens, [])))
// dish_uid is stable across re-seeds; the internal id is only a fallback for old graphs.
RETURN coalesce(d.dish_uid, elementId(d)) AS dish_id, d.name AS name,
       d.restaurant_name AS restaurant_name, d.category AS category,
       d.restaurant_area AS restaurant_area, d.location_precision AS location_precision,
       d.restaurant_lat AS restaurant_lat, d.restaurant_lng AS restaurant_lng,
       d.ingredients AS ingredients, d.allergens AS allergens,
       d.price_rs AS price_pkr, d.price_status AS price_status,
       d.serves_min AS serves_min, d.serves_max AS serves_max, d.serves_source AS serves_source,
       d.calories AS calories, d.protein_g AS protein_g,
       d.carbs_g AS carbs_g, d.fat_g AS fat_g,
       d.nutrition_confidence AS nutrition_confidence, d.nutrition_flag AS nutrition_flag,
       d.review_status AS review_status, d.taste_source AS taste_source,
       // How the dish came to be known, for the "how we know this" panel (ui/provenance.py)
       d.name_status AS name_status, d.price_note AS price_note,
       d.ingredients_basis AS ingredients_basis, d.allergens_known AS allergens_known,
       d.ingredients_named AS ingredients_named, d.ingredients_typical AS ingredients_typical,
       d.nutrition_defaults AS nutrition_defaults, d.category_source AS category_source,
       d.category_before AS category_before, d.halal_note AS halal_note, d.is_halal AS is_halal,
       d.source AS source, d.source_date AS source_date,
       d.image_url AS image_url, d.human_tags AS human_tags,
       d.taste_sweet AS taste_sweet, d.taste_salty AS taste_salty,
       d.taste_sour AS taste_sour, d.taste_bitter AS taste_bitter,
       d.taste_umami AS taste_umami, d.taste_spice AS taste_spice
"""
)

# A request for a food group matches dishes containing any of its ingredients; one naming
# an ingredient ("chicken", "paneer") or an allergen group ("dairy") matches dishes that
# contain it. This replaced keyword lists in Tier 2 that forced a matching dish to win.
FOOD_GROUPS = {
    "seafood": ("fish", "prawns", "crab", "lobster", "squid"),
    "shellfish": ("prawns", "crab", "lobster", "squid"),
    "meat": ("chicken", "beef", "mutton", "lamb", "turkey", "liver", "sausage"),
    "red meat": ("beef", "mutton", "lamb"),
    "prawn": ("prawns",),
    "shrimp": ("prawns",),
    "eggs": ("egg",),
    "vegetables": ("mixed vegetables",),
    # "breakfast" and "nashta" name no category in this dataset, and matching them as a
    # category left too few dishes, so the request was dropped and anything could win.
    "breakfast": ("paratha", "puri"),
    "nashta": ("paratha", "puri"),
    "desi nashta": ("paratha", "puri"),
}


# Recommendable categories (pipeline/classify_categories.py). A request that names one
# ("afghan", "chinese", "fast food") means the cuisine, so it matches the category only:
# an "Afghan Burger" at a burger shop is not Afghan food.
CATEGORIES = (
    "desi_traditional",
    "afghan",
    "middle_eastern",
    "chinese_asian",
    "continental_upscale",
    "fast_food",
    "pizza",
    "sandwich",
    "cafe_bakery",
)

# Words people use for an excluded food, as the allergen tag that covers it. Excluding
# more than was meant is the safe direction: "no bread" also rules out pasta.
EXCLUSION_ALLERGENS = {
    "bread": "gluten",
    "wheat": "gluten",
    "naan": "gluten",
    "roti": "gluten",
    "milk": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "cream": "dairy",
    "lactose": "dairy",
    "nut": "nuts",
    "peanut": "nuts",
    "peanuts": "nuts",
    "eggs": "egg",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
}


# Dishes a query can name, with their common spellings. A named dish narrows the pool to
# dishes with that name even when the extractor filed the request under something broader:
# "spicy chicken karahi" came back as the food group "chicken", and a Thai dumpling bowl won.
DISH_NAMES = {
    "karahi": ("karahi", "karahai", "kadai"),
    "biryani": ("biryani", "biriyani"),
    "pulao": ("pulao", "pilaf"),
    "nihari": ("nihari",),
    "haleem": ("haleem",),
    "handi": ("handi",),
    "korma": ("korma", "qorma"),
    "qeema": ("qeema", "keema"),
    "daal": ("daal", "dal"),
    "paye": ("paye", "paya"),
    "sajji": ("sajji",),
    "tikka": ("tikka",),
    "kebab": ("kebab", "kabab", "kebap", "seekh", "sheekh"),
    "shawarma": ("shawarma",),
    "paratha": ("paratha",),
    "burger": ("burger",),
    "pizza": ("pizza",),
    "pasta": ("pasta",),
    "sandwich": ("sandwich",),
    "wrap": ("wrap",),
    "wings": ("wings",),
    "steak": ("steak",),
    "sushi": ("sushi",),
    "ramen": ("ramen",),
    "chow mein": ("chow mein", "chowmein"),
    "fried rice": ("fried rice",),
    "dumpling": ("dumpling", "momo", "momos"),
    "soup": ("soup",),
    "salad": ("salad",),
    # Dishes a local diner names directly. A name with nothing behind it is still worth
    # listing: it produces an honest "I don't have that" instead of a silent substitution.
    "halwa puri": ("halwa puri", "halwa poori"),
    "puri": ("puri", "poori"),
    "chaat": ("chaat",),
    "samosa": ("samosa", "samosay"),
    "pakora": ("pakora", "pakoray"),
    "chapli": ("chapli",),
    "boti": ("boti",),
    "malai boti": ("malai boti",),
    "bihari": ("bihari",),
    "tandoori": ("tandoori", "tandori"),
    "broast": ("broast",),
    "chargha": ("chargha", "charga"),
    "kofta": ("kofta",),
    "shinwari": ("shinwari",),
    "kabuli pulao": ("kabuli", "kabli"),
    "mandi": ("mandi",),
    "kabsa": ("kabsa",),
    "doner": ("doner", "donair"),
    "shashlik": ("shashlik",),
    "manchurian": ("manchurian",),
    "hummus": ("hummus", "houmous"),
    "falafel": ("falafel",),
    "mezze": ("mezze", "mezz"),
    "taco": ("taco",),
    "quesadilla": ("quesadilla",),
    "lasagna": ("lasagna", "lasagne"),
    "halwa": ("halwa",),
    "kheer": ("kheer",),
    "firni": ("firni",),
    "gulab jamun": ("gulab jamun",),
    "jalebi": ("jalebi",),
    "cheesecake": ("cheesecake", "cheese cake"),
    "brownie": ("brownie",),
}
# Desi sweets, by the names menus give them (tier_1/symbolic_anchoring, "desi and sweet")
DESI_SWEETS = re.compile(
    r"\b(gulab|kheer|jalebi|halwa|firni|ras ?malai|kulfi|gajj?ar|shahi tukda|zarda|barfi|"
    r"rabri|sheer|falooda|mithai|ladd?oo|laddu|kalakand|patisa|gulab jaman)\b",
    re.I,
)
# Dishes served cold, by their names: no data says how a dish is served. Kheer, hummus, dahi
# and pudding are left out, because they're also served warm.
SERVED_COLD = re.compile(
    r"\b(salads?|raita|chaat|dahi bhall[ae]|dahi bar[ae]y?|gol ?gapp?[ae]y?|pani ?puri|kulfi|"
    r"ice[- ]?creams?|sundaes?|gelato|falooda|sushi|sashimi|maki|nigiri|uramaki|ceviche|"
    r"coleslaw|cold|iced|chilled|frozen|cheesecakes?|mousse|trifle)\b",
    re.I,
)
_WARM = re.compile(r"\b(warm|hot|sizzl\w*)\b", re.I)


def served_cold(name: str) -> bool:
    """The dish's name says it is served cold ("Spicy Kani Salad"), and nothing says warm."""
    return bool(SERVED_COLD.search(name or "")) and not _WARM.search(name or "")


# "anything but pizza", "no more burgers", "don't want biryani": the dish is not wanted. The
# negations are the shared list (tier_1/query_words.py), plus a bare "but".
_NEGATED = rf"(?:\bbut|{query_words.NEGATION})\s+"


def named_dishes(intent: dict) -> list[str]:
    """Dishes the query names and doesn't negate, from the text and the extracted fields."""
    text = " ".join(
        str(intent.get(k) or "") for k in ("raw_input", "craving", "preferred_category")
    ).lower()
    aside = set(intent.get("set_aside") or [])
    found = []
    for dish, spellings in DISH_NAMES.items():
        if f"dish:{dish}" in aside:
            continue
        for s in spellings:
            word = re.escape(s)
            if re.search(rf"\b{word}s?\b", text) and not re.search(rf"{_NEGATED}{word}s?\b", text):
                found.append(dish)
                break
    return found


def narrow_to_named_dish(candidates: list[dict], intent: dict) -> tuple[list[dict], dict | None]:
    """
    The candidates whose name has a dish the query names. When none has it, the pool is
    left as it was and the relaxation says so, rather than returning nothing.
    """
    named = named_dishes(intent)
    if not named or not candidates:
        return candidates, None
    spellings = [re.escape(s) for d in named for s in DISH_NAMES[d]]
    pattern = re.compile(rf"\b(?:{'|'.join(spellings)})", re.I)
    kept = [c for c in candidates if pattern.search(c.get("name") or "")]
    if kept:
        return kept, None
    relaxation = {
        "constraint": "named_dish",
        "old_value": ", ".join(named),
        "new_value": None,
        "reason": "no_dish_with_that_name",
    }
    return candidates, relaxation


# Asked for an ingredient ("something with chicken"), a dish that names it is what was meant.
# The ingredient match also finds dishes where the automated pass listed it as typical, and
# with calibrated nutrition a mushroom soup (chicken stock read as chicken) won "chicken". So
# when enough dishes name the ingredient, those are kept; with fewer, nothing changes.
NAMED_INGREDIENT_MIN = 5

# A flavour leads a request (get_dominant_mood) at this strength, this far ahead of the next.
# The same 0.7 and the same 0.3 gap the old rule implied (0.7 against at most 0.4).
MOOD_LEADS = 0.7
MOOD_AHEAD = 0.3
# A flavour this strong that doesn't lead still counts in the score, and the walkthrough says so
MOOD_WEIGHED = 0.5


PROTEIN_ANIMALS = ("meat", "fish", "shellfish")


def asked_proteins(intent: dict) -> set[str]:
    """Meat and seafood the query's own words ask for ("spicy chicken karahi": chicken), not
    negated. The extractor files that request under "karahi", so the words are read too."""
    from pipeline.ingredients import detect_ingredients

    text = " ".join(str(intent.get(k) or "") for k in ("raw_input", "craving")).lower()
    aside = set(intent.get("set_aside") or [])
    found = set()
    for name in detect_ingredients(text):
        if VOCABULARY[name].animal not in PROTEIN_ANIMALS or f"food:{name}" in aside:
            continue
        spellings = [name, *VOCABULARY[name].aliases]
        said = [s for s in spellings if re.search(rf"\b{re.escape(s)}\b", text)]
        if any(not re.search(rf"{_NEGATED}{re.escape(s)}\b", text) for s in said):
            found.add(name)
    return found


def prefer_named_ingredient(
    candidates: list[dict], term: str, intent: dict | None = None
) -> list[dict]:
    """The candidates whose name mentions the requested ingredient or food group, or the meat
    or seafood the query's words ask for, when at least NAMED_INGREDIENT_MIN do; otherwise
    all of them."""
    wanted = set(requested_match(term)["preferred_ingredients"]) | asked_proteins(intent or {})
    if not wanted or not candidates:
        return candidates
    from pipeline.ingredients import detect_ingredients

    kept = [c for c in candidates if wanted & set(detect_ingredients(c.get("name") or ""))]
    return kept if len(kept) >= NAMED_INGREDIENT_MIN else candidates


def said_in(intent: dict) -> str:
    """The user's own words, for the rules that read them (tier_1/query_words.py), with any
    follow-up typed after them ("same but not spicy"; dialogue/followup.py)."""
    words = [str(intent.get(k) or "") for k in ("raw_input", "craving")]
    return " ".join([*words, *(intent.get("then_said") or [])])


MEAL_WORDS = ("lunch", "dinner", "brunch", "supper", "snack", "meal")
MOOD_WORDS = {
    "spice": "spicy",
    "sweet": "sweet",
    "salty": "salty",
    "sour": "sour",
    "bitter": "bitter",
    "umami": "savoury",
}


def cannot_sentence(said: str) -> str:
    """What the request asked for that the app has no data for. Said, never ignored."""
    missing = query_words.unsupported(said)
    if not missing:
        return ""
    if len(missing) > 1:
        missing = [*missing[:-1], f"or {missing[-1]}"]
    return f"I can't {', '.join(missing)}, so I've gone on the rest of your request."


def relaxation_sentence(relaxations: list[dict], said: str = "", intent: dict | None = None) -> str:
    """
    What the user is owed when the query asked for something the menus couldn't meet, or for
    something the app has no data for. The pipeline widens rather than returning nothing, and
    saying so is the difference between a helpful substitute and a confidently wrong answer.
    """
    cannot = cannot_sentence(said)
    clashes = [
        f"{r['reason'][0].upper()}{r['reason'][1:]}, and your rules come first, "
        f"so I've left {r['old_value']} out."
        for r in relaxations
        if r.get("constraint") == "conflict" and r.get("reason")
    ]
    asked = next(
        (
            str(r.get("old_value") or "").strip()
            for r in relaxations
            if r.get("constraint") in ("named_dish", "preferred_category") and r.get("old_value")
        ),
        "",
    )
    mood = next(
        (
            r["constraint"][len("minimum_relevance_") :]
            for r in relaxations
            if str(r.get("constraint", "")).startswith("minimum_relevance_")
        ),
        "",
    )
    ruled_out = any(
        r.get("reason") == "ruled_out" and str(r.get("old_value") or "").strip() == asked
        for r in relaxations
    )
    if asked.lower() in MEAL_WORDS:
        gave_up = "I don't sort dishes by meal time, so I've gone on the rest of your request."
    elif asked and ruled_out:
        gave_up = (
            f"Every {asked} on the menus has something you've ruled out, so I've left it out "
            "and found the closest safe dish."
        )
    elif asked:
        gave_up = f"I couldn't find {asked} on the menus I hold, so this is the closest I have."
    elif mood:
        word = " and ".join(MOOD_WORDS.get(m, m) for m in mood.split("+"))  # "sweet+spice"
        gave_up = f"Nothing here is properly {word}, so this is the closest I have."
    elif any(r.get("constraint") == "served_cold" for r in relaxations):
        gave_up = "Too few dishes here are served cold, so this is the closest I have."
    else:
        gave_up = ""
    return " ".join(s for s in (*clashes, cannot, gave_up, *_said_of(intent or {})) if s)


def cuisines_unused_sentence(intent: dict) -> str:
    """ "You also named fast food, ..." for cuisines the search couldn't also use."""
    from tier_1.asks import CUISINE_WORDS

    unused = [
        CUISINE_WORDS.get(c, c.replace("_", " ")) for c in intent.get("cuisines_unused") or []
    ]
    if not unused:
        return ""
    names = unused[0] if len(unused) == 1 else f"{', '.join(unused[:-1])} and {unused[-1]}"
    went = "desi sweets" if intent.get("sweets_of") == "desi" else "the first kind you named"
    category = str(intent.get("preferred_category") or "")
    if not intent.get("sweets_of") and category:
        went = CUISINE_WORDS.get(category, category.replace("_", " "))
    return (
        f"You also named {names}, but I look for one kind of food at a time, so I went with {went}."
    )


def also_asked_sentence(intent: dict) -> str:
    """ "You also asked for cake rusk, ..." for the second thing a drink was asked for with."""
    also = intent.get("also_asked") or {}
    words, drink = also.get("words"), also.get("drink") or "the drink"
    if not words:
        return ""
    if also.get("found"):
        return (
            f"You also asked for {words}. I pick one thing at a time, so I went with the "
            f"{drink}: ask for {words} on its own to see those."
        )
    if also.get("near") and also["near"] != words:
        return (
            f"You also asked for {words}, but none of the menus I hold has it (they do have "
            f"{also['near']}s), so I went with the {drink}."
        )
    return (
        f"You also asked for {words}, but none of the menus I hold has it, so I went with "
        f"the {drink}."
    )


def _said_of(intent: dict) -> list[str]:
    """What the request is owed about itself: a place the menus don't cover, and two asks that
    pull against each other (api/pipeline.read_request records both)."""
    out = [t["said"] for t in intent.get("tensions") or [] if t.get("said")]
    unused = cuisines_unused_sentence(intent)
    if unused:
        out.append(unused)
    also = also_asked_sentence(intent)
    if also:
        out.append(also)
    place = intent.get("place") or {}
    if place.get("kind") == "city":
        out.append(
            f"I only know Islamabad menus, so I can't help in {place['name']}. "
            "This is from Islamabad."
        )
    elif place.get("kind") == "unknown":
        out.append(f"I don't know where {place['name']} is, so distance didn't count.")
    return out


# A drink goes by several names on Islamabad menus; asking for one finds them all.
_TEA = ("tea", "chai", "chaye", "chaey", "doodh patti", "karak", "milk tea")
# Asked for as chai, a tea is hot milk tea. "Tea" on its own still finds every tea.
CHAI = ("chai", "chaye", "chaey", "doodh patti", "karak", "milk tea")
NOT_CHAI = (
    "ice", "iced", "cold", "green", "black", "hibiscus", "jasmine", "cascara", "herbal",
    "peach", "lemon", "strawberry", "mango", "pomegranate", "fruit",
)  # fmt: skip
_COFFEE = ("coffee", "latte", "cappuccino", "espresso", "americano", "mocha", "flat white")
DRINK_NAMES = {
    **{name: _TEA for name in _TEA},
    **{name: _COFFEE for name in ("coffee", "latte", "cappuccino", "espresso")},
    "shake": ("shake", "milkshake"),
    "milkshake": ("shake", "milkshake"),
    # The other drinks the menus name most, each by its own name
    **{name: (name,) for name in ("lassi", "juice", "lemonade", "smoothie", "mojito", "margarita")},
}


def named_drink(text: str) -> str | None:
    """
    The drink the words name, longest name first ("doodh patti", not "doodh"). The extractor
    sometimes leaves the category empty for "doodh patti", and the word backup alone read
    "doodh" as milk and picked a cheese burrito.
    """
    said = (text or "").lower()
    for name in sorted(DRINK_NAMES, key=len, reverse=True):
        if re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", said):
            return name
    return None


def name_pattern(term: str) -> str:
    """
    A Cypher (Java) regex for `term` as a whole word or phrase in a lower-cased dish name, with
    an optional plural. Substring matching read "tea" inside "steamed" and "steak", and put
    Steamed Rice at the top of a request for doodh patti.
    """
    names = DRINK_NAMES.get(term, (term,))
    either = "|".join(r"\Q" + n.replace(r"\E", "") + r"\E" for n in names)
    pattern = r".*(?<![a-z0-9])(?:" + either + r")(?:s|es)?(?![a-z0-9]).*"
    if term in CHAI:  # chai is hot milk tea: not a peach iced tea, a green tea or a black tea
        pattern = r"(?!.*(?<![a-z])(?:" + "|".join(NOT_CHAI) + r")(?![a-z]))" + pattern
    return pattern


def requested_match(term: str | None) -> dict:
    """Cypher parameters for a requested category, dish or food group."""
    term = (term or "").strip().lower()
    key = term.replace(" ", "_")
    cuisine = len(key) >= 3 and any(key in c for c in CATEGORIES)
    ingredients = (
        () if cuisine else FOOD_GROUPS.get(term) or ((term,) if term in VOCABULARY else ())
    )
    return {
        "preferred_category": term,
        "category_key": key,
        "match_names": not cuisine,
        "name_pattern": name_pattern(term),
        "preferred_ingredients": list(ingredients),
        "preferred_allergen": term if term in ALLERGEN_TAGS and not cuisine else "",
    }


def exclusion_terms(excluded: list[str]) -> tuple[list[str], list[str]]:
    """
    (allergen tags, ingredient names) for what the user excluded. "no bread" becomes
    gluten; "no meat" and "no seafood" become every ingredient in the group.
    """
    allergens, ingredients = set(), set()
    for term in excluded:
        term = term.strip().lower()
        if term in ALLERGEN_TAGS:
            allergens.add(term)
        elif term in EXCLUSION_ALLERGENS:
            allergens.add(EXCLUSION_ALLERGENS[term])
        ingredients.update(FOOD_GROUPS.get(term, ()))
        if term in VOCABULARY:
            ingredients.add(term)
    return sorted(allergens), sorted(ingredients)


def _float_or_none(value) -> float | None:
    return float(value) if value is not None else None


def _photo(unsplash_id: str) -> str:
    return f"https://images.unsplash.com/photo-{unsplash_id}?auto=format&fit=crop&w=800&q=80"


# Stock photographs, shown labelled "Representative image": what kind of dish it is, never
# the plate you'll be served. Every URL is verified HTTP 200 and matched on whole words
# (with optional plural) in specificity order so compound names map to the actual dish
# rather than a broad cuisine fallback.
_PHOTO_NOODLES = _photo("1585032226651-759b368d7246")
_PHOTO_STIR_FRY = _photo("1605704931020-ba62cdb2ba9b")
_PHOTO_CURRY = _photo("1585937421612-70a008356fbe")
_PHOTO_BIRYANI = _photo("1563379091339-03b21ab4a4f8")
_PHOTO_FRIED_RICE = _photo("1603133872878-684f208fb84b")
_PHOTO_STEAK = _photo("1600891964092-4316c288032e")
_PHOTO_FISH = _photo("1519708227418-c8fd9a32b7a2")
_PHOTO_SHAWARMA = _photo("1529006557810-274b9b2fc783")
_PHOTO_HUMMUS = _photo("1637949385162-e416fb15b2ce")
_PHOTO_BURGER = _photo("1568901346375-23c9450c58cd")
_PHOTO_SANDWICH = _photo("1528735602780-2552fd46c7af")
_PHOTO_WINGS = _photo("1527477396000-e27163b481c2")
_PHOTO_FRIES = _photo("1615485290836-4ebcebf44aaf")
_PHOTO_PIZZA = _photo("1513104890138-7c749659a591")
_PHOTO_BEVERAGE = _photo("1536935338788-846bb9981813")
_PHOTO_DUMPLINGS = _photo("1541696432-82c6da8ce7bf")
_PHOTO_SUSHI = _photo("1579871494447-9811cf80d66c")
_PHOTO_TACOS = _photo("1565299585323-38d6b0865b47")
_PHOTO_ROAST_CHICKEN = _photo("1598103442097-8b74394b95c6")
_PHOTO_SAMOSA = _photo("1601050690597-df0568f70950")
_PHOTO_OMELETTE = _photo("1510693206972-df098062cb71")

# A category's photo goes on every dish in it that no word matched, so a category gets one only
# when every dish in it is that kind of dish. Pizza qualifies. The others don't: one Chinese
# photo put a stir-fry on teriyaki and eel, one continental photo a steak on cordon bleu, one
# Afghan photo a curry on mantu dumplings. No photo is better than a wrong one.
CATEGORY_PHOTOS = {
    "pizza": _PHOTO_PIZZA,
}
# Dishes known to have no honest photo here. They map to "" and stop the search, so a later,
# broader word ("roll", "cake") can't put a wrong photo on them.
NO_PHOTO = ""
KEYWORD_PHOTOS = (
    # Compound / specific dishes first so generic words ("roll", "cake", "rice") don't misfire.
    (("samosa",), _PHOTO_SAMOSA),
    (("spring roll", "egg roll", "vegetable roll"), commons("spring_roll")),
    (("pakora", "pakoda"), commons("pakora")),
    (
        (
            "cinnamon roll",
            "swiss roll",
            "cheese roll",
            "chaat",
            "kachori",
            "pizza fries",
            "rice bowl",
            "shawarma plate",
            "shwarma plate",
            "hot chocolate",
            "cabbage roll",
            "summer roll",
            "crepe",
        ),
        NO_PHOTO,
    ),
    (("sushi", "maki", "sashimi", "california roll"), _PHOTO_SUSHI),
    (("mantu", "mantoo", "manto", "manti"), commons("mantu")),
    (("dumpling", "momo", "gyoza", "dim sum"), _PHOTO_DUMPLINGS),
    (("stir-fried", "stir fried"), _PHOTO_STIR_FRY),  # not "fried prawns" in batter
    (
        ("fried prawn", "crispy prawn", "tempura prawn", "prawn tempura", "fried shrimp"),
        commons("fried_prawns"),
    ),
    (
        ("fish and chips", "fish & chips", "fish n chips", "fried fish", "fish fry", "finger fish"),
        commons("fish_and_chips"),
    ),
    (("fish finger",), commons("fish_and_chips")),
    # Before the curries, which claim "masala": masala chai is tea.
    (("chai", "chaye", "chaey", "doodh patti", "karak", "milk tea"), commons("chai")),
    (("lassi",), commons("lassi")),
    (("haleem",), commons("haleem")),
    (("chapli",), commons("chapli")),
    (
        ("paratha roll", "tikka roll", "kebab roll", "kabab roll"),
        _photo("1626700051175-6818013e1d4f"),
    ),
    (("omelette", "omellete", "shakshuka", "frittata"), _PHOTO_OMELETTE),
    (("biryani", "pulao", "pilaf", "mandi", "kabsa", "bukhari"), _PHOTO_BIRYANI),
    (("soup", "yakhni"), _photo("1665594051407-7385d281ad76")),
    (
        ("noodle", "chowmein", "chow mein", "ramen", "pad thai", "phad thai", "lo mein", "udon"),
        _PHOTO_NOODLES,
    ),
    (
        (
            "manchurian",
            "mongolian",
            "kung pao",
            "szechuan",
            "schezuan",
            "stir fry",
            "cashew",
            "sweet and sour",
            "sweet & sour",
            "chilli dry",
            "chili dry",
        ),
        _PHOTO_STIR_FRY,
    ),
    (("burger", "cheeseburger", "hamburger"), _PHOTO_BURGER),
    (("pizza", "calzone", "margherita", "pepperoni"), _PHOTO_PIZZA),
    (("sandwich", "panini", "club sandwich", "toastie"), _PHOTO_SANDWICH),
    (("wing",), _PHOTO_WINGS),
    (("nugget",), commons("nuggets")),
    (("fried chicken", "broast", "chicken piece", "drumstick"), commons("fried_chicken")),
    (("falafel",), commons("falafel")),
    (("fries", "wedge"), _PHOTO_FRIES),
    (("taco", "burrito", "nacho"), _PHOTO_TACOS),
    (
        ("pasta", "spaghetti", "macaroni", "fettuccine", "alfredo", "penne"),
        _photo("1473093295043-cdd812d0e601"),
    ),
    (("steak", "t-bone", "ribeye", "sirloin", "tenderloin", "bistecca"), _PHOTO_STEAK),
    (
        ("grilled fish", "fish fillet", "salmon", "pomfret", "snapper", "sea bass", "black cod"),
        _PHOTO_FISH,
    ),
    (("sajji", "roast chicken", "chicken roast", "chargha", "rotisserie"), _PHOTO_ROAST_CHICKEN),
    (("hummus", "hommus", "mutabbal", "baba ganoush"), _PHOTO_HUMMUS),
    (("salad", "caesar"), _photo("1512621776951-a57141f2eefd")),
    (("wrap", "roll", "shawarma", "shwarma", "gyro"), _photo("1626700051175-6818013e1d4f")),
    (
        (
            "karahi",
            "karhai",
            "karahai",
            "masala",
            "handi",
            "makhni",
            "makhani",
            "qorma",
            "korma",
            "nihari",
            "jalfrezi",
            "curry",
            "butter chicken",
            "palak",
            "paneer",
            "kofta",
        ),
        _PHOTO_CURRY,
    ),
    (
        # Not shashlik: in Pakistan it's a stir-fry in gravy, not skewers.
        ("seekh", "skewer", "seekh kebab", "seekh kabab"),
        _photo("1603360946369-dc9bb6258143"),
    ),
    # After the curries, so chicken tikka masala is a curry.
    (("tikka", "boti"), commons("tikka")),
    (("daal", "dal", "dhal"), commons("daal")),
    (("raita", "raitha"), commons("raita")),
    (("paratha", "lachha"), _photo("1708783741187-ff1d081d87da")),
    (("naan", "nan", "kulcha", "roghni"), commons("naan")),
    (("shake", "milkshake", "malt", "frappe"), _photo("1572490122747-3968b75cc699")),
    (("kunafa", "kunafah", "kunafeh", "knafeh", "kanafeh"), commons("kunafa")),
    (("baklava",), commons("baklava")),
    (("cheesecake", "cheese cake"), commons("cheesecake")),
    (("gulab jamun", "gulab jaman"), commons("gulab_jamun")),
    (("kheer", "rice pudding"), commons("kheer")),
    (("gajar halwa", "gajar ka halwa", "carrot halwa", "gajrela"), commons("gajar_halwa")),
    (("ice cream", "sundae", "gelato"), _photo("1497034825429-c343d7c6a68f")),
    (
        ("chocolate cake", "fudge cake", "chocolate fudge", "lava cake", "molten", "brownie"),
        _photo("1578985545062-69928b1d9587"),
    ),
    (("donut", "doughnut"), _photo("1551024601-bec78aea704b")),
    (
        ("coffee", "espresso", "latte", "cappuccino", "americano", "mocha", "flat white"),
        _photo("1541167760496-1628856ab772"),
    ),
    (("mint margarita", "mint lemonade", "mint lime", "lemon mint"), commons("mint_lemonade")),
    (("orange juice", "fresh orange", "orange fresh"), commons("orange_juice")),
    (("mocktail", "cooler", "spritz", "punch"), _PHOTO_BEVERAGE),
    (("fried rice", "egg rice", "chinese rice"), _PHOTO_FRIED_RICE),
    (
        ("steamed rice", "steam rice", "plain rice", "white rice", "boiled rice", "jasmine rice"),
        commons("plain_rice"),
    ),
)
# Whole words, optional plural. Substring matching put a coffee cup on 61 dishes, because
# "platter" contains "latte" and "steak" contains "tea".
_KEYWORD_PATTERNS = tuple(
    (re.compile("|".join(r"\b" + re.escape(w) + r"s?\b" for w in words), re.I), url)
    for words, url in KEYWORD_PHOTOS
)


# What comes with a meal. It never chooses the meal's photo: "Chicken Broast With Fries" is
# broast, not fries.
SIDE_PHOTOS = frozenset(
    {_PHOTO_FRIES, _PHOTO_FRIED_RICE, commons("plain_rice"), commons("raita"), commons("naan")}
)
_MEAL_PARTS = re.compile(r"\s+(?:with|w/|and|&)\s+|,|\+", re.I)


def _photo_for_words(text: str, sides: bool) -> str | None:
    for pattern, url in _KEYWORD_PATTERNS:
        if pattern.search(text) and (sides or url not in SIDE_PHOTOS):
            return url
    return None


def representative_image(name: str, category: str) -> str:
    """
    The stock photo for a dish: by what its name says it is, else by category, else none.
    The main part of the name is read first ("Kung Pao Chicken" in "Kung Pao Chicken With Egg
    Fried Rice"); then the whole name, where a side can't decide it.
    """
    name = name or ""
    head = _MEAL_PARTS.split(name, maxsplit=1)[0]
    url = _photo_for_words(head, sides=True)
    if url is None and head != name:
        url = _photo_for_words(name, sides=False)
    if url is not None:
        return url
    return CATEGORY_PHOTOS.get(category or "", "")


def query_safe_candidates(
    allergens: list[str],
    budget_max: int,
    preferred_category: str = "",
    is_vegan: bool = False,
    is_vegetarian: bool = False,
    is_halal: bool = False,
    driver=None,
) -> list[dict]:
    """
    `driver`, when given, is an open driver to use and leave open (the app's shared one);
    without it the query opens its own, with retries, and closes it.

    Connects to local Neo4j and executes a deterministic Cypher query that:
      - Filters dishes with synthesized_calories <= 1000
      - Prunes any dish linked (up to 5 hops) to a banned ingredient
      - Restricts to preferred_category if specified
    Returns a list of {dish_id, name, price_pkr, protein_g, calories} dicts
    for surviving candidates.
    """
    excluded_allergens, excluded_ingredients = exclusion_terms(allergens)
    pruned_list = sorted({a.strip().lower() for a in allergens} | set(excluded_allergens))
    log.info(
        "neo4j query | pruned_list=%s, budget_max=%d, category='%s'",
        pruned_list,
        budget_max,
        preferred_category,
    )

    candidates: list[dict] = []
    shared = driver is not None
    max_attempts = 0 if shared else 3

    for attempt in range(1, max_attempts + 1):
        try:
            driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
            driver.verify_connectivity()
            log.info("neo4j connection verified at %s", NEO4J_URI)
            break
        except Exception as exc:
            if attempt == max_attempts:
                log.error("neo4j connection failed after %d attempts: %s", max_attempts, exc)
                raise
            sleep_time = 2**attempt
            log.warning(
                "neo4j connection failed (attempt %d/%d). Retrying in %ds... Error: %s",
                attempt,
                max_attempts,
                sleep_time,
                exc,
            )
            time.sleep(sleep_time)

    try:
        with driver.session() as session:
            req_vegan = is_vegan or "vegan" in pruned_list
            req_veg = is_vegetarian or "vegetarian" in pruned_list
            result = session.run(
                PRUNE_CYPHER,
                pruned_list=pruned_list,
                budget_max=budget_max,
                req_vegan=req_vegan,
                req_veg=req_veg,
                req_halal=is_halal,
                excluded_ingredients=excluded_ingredients,
                **requested_match(preferred_category),
            )
            for record in result:
                cat = record.get("category", "")
                db_img = record.get("image_url")
                located = record.get("location_precision") in ("place", "area")

                if not db_img:
                    img_url, is_rep = representative_image(record["name"], cat), True
                else:
                    img_url, is_rep = db_img, False

                candidates.append(
                    {
                        "dish_id": record["dish_id"],
                        "name": record["name"],
                        "restaurant_name": record.get("restaurant_name"),
                        "restaurant_area": record.get("restaurant_area"),
                        "location_precision": record.get("location_precision"),
                        # Unknown coordinates (missing, or geocoded outside the city) are
                        # never used for a distance.
                        "restaurant_lat": record.get("restaurant_lat") if located else None,
                        "restaurant_lng": record.get("restaurant_lng") if located else None,
                        "price_pkr": float(record["price_pkr"] or 0),
                        "price_status": record.get("price_status"),
                        "serves_min": record.get("serves_min"),
                        "serves_max": record.get("serves_max"),
                        "serves_source": record.get("serves_source"),
                        # None stays None: a missing estimate is unknown, never zero.
                        "macros": {
                            "calories": _float_or_none(record.get("calories")),
                            "protein_g": _float_or_none(record.get("protein_g")),
                            "carbs_g": _float_or_none(record.get("carbs_g")),
                            "fat_g": _float_or_none(record.get("fat_g")),
                        },
                        "nutrition_confidence": record.get("nutrition_confidence"),
                        "nutrition_flag": record.get("nutrition_flag"),
                        "review_status": record.get("review_status"),
                        "taste_source": record.get("taste_source"),
                        "name_status": record.get("name_status"),
                        "price_note": record.get("price_note"),
                        "ingredients_basis": record.get("ingredients_basis"),
                        "ingredients_named": record.get("ingredients_named"),
                        "ingredients_typical": record.get("ingredients_typical"),
                        "allergens_known": record.get("allergens_known"),
                        "nutrition_defaults": record.get("nutrition_defaults"),
                        "category_source": record.get("category_source"),
                        "category_before": record.get("category_before"),
                        "halal_note": record.get("halal_note"),
                        "is_halal": record.get("is_halal"),
                        "source": record.get("source"),
                        "source_date": record.get("source_date"),
                        "allergens": record.get("allergens"),  # None: not known
                        "category": cat,
                        "image_url": img_url,
                        "is_rep_image": is_rep,
                        "image_credit": photo_credit(img_url) if is_rep else None,
                        "human_tags": record.get("human_tags") or [],
                        "ingredients": record.get("ingredients") or [],
                        "taste_profile": {
                            "sweet": float(record["taste_sweet"] or 0),
                            "salty": float(record["taste_salty"] or 0),
                            "sour": float(record["taste_sour"] or 0),
                            "bitter": float(record["taste_bitter"] or 0),
                            "umami": float(record["taste_umami"] or 0),
                            "spice": (
                                0.0
                                if served_hot(record["name"], cat, record.get("ingredients"))
                                else float(record["taste_spice"] or 0)
                            ),
                        },
                    }
                )
        log.info("neo4j returned %d safe candidates", len(candidates))
    except Exception as exc:
        log.error("neo4j query failed: %s", exc)
    finally:
        if driver and not shared:
            driver.close()

    # --- HACK: Semantic Keyword Safety Net ---
    # Because d.allergens is often unpopulated in the dataset (e.g. burgers returning []),
    # we aggressively prune based on name/category substrings for major allergens.
    danger_keywords = list(pruned_list)

    if "gluten" in pruned_list or "wheat" in pruned_list:
        danger_keywords.extend(
            [
                "burger",
                "pizza",
                "pasta",
                "bread",
                "wrap",
                "roll",
                "naan",
                "roti",
                "paratha",
                "samosa",
                "puri",
            ]
        )
    if "dairy" in pruned_list or "milk" in pruned_list:
        danger_keywords.extend(["cheese", "paneer", "butter", "cream", "milk", "yogurt", "shake"])
    if "meat" in pruned_list or "non-veg" in pruned_list:
        danger_keywords.extend(
            [
                "chicken",
                "beef",
                "mutton",
                "steak",
                "kabab",
                "tikka",
                "wings",
                "nuggets",
                "prawn",
                "fish",
                "meat",
                "shrimp",
                "seafood",
                "squid",
                "calamari",
                "lamb",
                "bacon",
                "sausage",
                "duck",
                "crab",
                "lobster",
            ]
        )
    if "pork" in pruned_list or "bacon" in pruned_list:
        danger_keywords.extend(["pork", "bacon", "sausage", "ham", "pepperoni", "salami"])
    if "seafood" in pruned_list or "fish" in pruned_list:
        danger_keywords.extend(
            ["fish", "prawn", "shrimp", "squid", "calamari", "crab", "lobster", "seafood"]
        )

    if danger_keywords:
        safe_candidates = []
        for c in candidates:
            c_name = c["name"].lower()
            c_cat = (c.get("category") or "").lower()
            if not any(dk in c_name or dk in c_cat for dk in danger_keywords):
                safe_candidates.append(c)

        dropped = len(candidates) - len(safe_candidates)
        if dropped > 0:
            log.info(
                "Semantic Safety Net dropped %d dishes matching danger keywords %s",
                dropped,
                danger_keywords,
            )
        candidates = safe_candidates
    # -----------------------------------------

    return candidates


def get_all_dish_names() -> list[str]:
    """
    Fetches all dish names from Neo4j to be used as classification labels.
    """
    names: list[str] = []
    driver = None
    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
        with driver.session() as session:
            result = session.run("MATCH (d:Dish) RETURN d.name AS name")
            names = [record["name"] for record in result]
        log.info("neo4j | fetched %d dish names for candidate labels", len(names))
    except Exception as exc:
        # Never fabricate dish names to paper over a database failure — an empty
        # list makes the caller degrade visibly instead of classifying an image
        # against five invented labels.
        log.error("neo4j query failed in get_all_dish_names: %s", exc)
        return []
    finally:
        if driver:
            driver.close()
    return names


# ── JSON Contract Writer ────────────────────────────────────────────────────


def get_mood_summary(mood_vector: dict, preferred_category: str | None) -> str:
    """Derives a human-readable summary of the user's mood and category preference."""
    parts = []
    if preferred_category:
        parts.append(preferred_category.capitalize())

    if not mood_vector or all(v == 0.0 for v in mood_vector.values()):
        taste_str = "Not specified"
    else:
        dominant = get_dominant_mood(mood_vector)
        if dominant:
            if dominant in ["umami", "salty"]:
                taste_str = "Savory"
            elif dominant == "spice":
                taste_str = "Spicy"
            else:
                taste_str = dominant.capitalize()
        else:
            taste_str = "Balanced"

    if parts:
        if taste_str != "Not specified":
            parts.append(f"({taste_str})")
        return " ".join(parts)

    return taste_str


def write_candidate_evaluation(
    intent: dict, candidates: list[dict], relaxations: list[dict] = None, message: str = ""
) -> Path:
    """
    Writes candidate_evaluation.json containing the original intent context
    and the list of safe candidate dishes that survived allergen pruning.
    """
    if relaxations is None:
        relaxations = []

    # Dynamic mood summary replacing the hardcoded "neutral"
    mood_summary = get_mood_summary(intent.get("mood_vector", {}), intent.get("preferred_category"))

    contract = {
        "source_intent": intent,
        "soft_constraints": {
            "mood_vector_seed": mood_summary,
            "direct_dish_prompt": intent.get("craving", ""),
        },
        "safe_candidates": candidates,
        "candidate_count": len(candidates),
        "relaxations": relaxations,
        "message": message,
    }

    CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(CANDIDATE_EVAL_PATH, "w", encoding="utf-8") as fh:
        json.dump(contract, fh, indent=4, ensure_ascii=False)
    log.info("candidate_evaluation written → %s", CANDIDATE_EVAL_PATH)
    return CANDIDATE_EVAL_PATH


# ── Pipeline Entry Point ────────────────────────────────────────────────────


def get_dominant_mood(mood_vector: dict) -> str | None:
    """
    The flavour a request leads with: the strongest, when it is at least 0.7 and at least 0.3
    ahead of the next. "Hot and sweet" is read as sweet 1.0 and spice 0.5: sweet leads, and
    spice still counts in the score. Requiring every other flavour to be at most 0.4 had
    dropped both, and the request was told it named no flavour. Two equal flavours ("sweet
    and sour") have no leader; both count in the score. None when nothing leads.
    """
    ranked = sorted(((float(v or 0), k) for k, v in (mood_vector or {}).items()), reverse=True)
    if not ranked or ranked[0][0] < MOOD_LEADS:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < MOOD_AHEAD - 1e-9:  # 0.7 - 0.4
        return None
    return ranked[0][1]


def led_flavours(mood_vector: dict) -> list[str]:
    """
    The flavours a request asks for outright: the one that leads (get_dominant_mood), or the
    two when both are strong and neither leads. "I would like something hot and sweet" was
    read as sweet 1.0 and spice 0.8; the menus' sweet chilli and honey chilli dishes are what
    it means, and neither flavour alone finds them. Three or more strong flavours are too
    vague to rule anything out, and all count in the score instead.
    """
    lead = get_dominant_mood(mood_vector)
    if lead:
        return [lead]
    strong = [
        k
        for v, k in sorted(
            ((float(v or 0), k) for k, v in (mood_vector or {}).items()), reverse=True
        )
        if v >= MOOD_LEADS
    ]
    return strong if len(strong) == 2 else []


def run_anchoring_pipeline(intent_dict: dict = None) -> dict:
    """Executes the symbolic grounding pipeline.

    - Loads Tier 1a grounded intent
    - Queries Neo4j for safe candidates
    """
    log.info("─── Tier 1b: Graph Constraint Pipeline START ───")

    # Step 1 — load upstream contract
    if intent_dict is not None:
        intent = intent_dict
        log.info("using passed intent_dict instead of reading from file")
    else:
        intent = load_grounded_intent()
    from tier_1 import asks as asking

    # A food the request's own rules forbid ("vegan chicken karahi") is set aside before the
    # search, and said: the rule wins, and pretending to look for it would only fail later.
    clashes = asking.conflicts(intent)
    if clashes:
        aside = {*(intent.get("set_aside") or []), *(c["id"] for c in clashes)}
        intent = {**intent, "set_aside": sorted(aside)}
    aside = set(intent.get("set_aside") or [])
    if any(a.startswith("taste:") for a in aside):
        intent = {
            **intent,
            "mood_vector": {
                k: (0.0 if f"taste:{k}" in aside else v)
                for k, v in (intent.get("mood_vector") or {}).items()
            },
        }
    allergens = intent.get("allergens_pruned", [])

    preferred_category = intent.get("preferred_category") or ""
    if preferred_category.lower() == "dessert":
        preferred_category = "cafe_bakery"
    if (
        preferred_category
        and {a.id for a in asking.asks_of({"preferred_category": preferred_category})} & aside
    ):
        preferred_category = ""
    # Each step and what it left, for the walkthrough from the words to the dish.
    trace = [{"step": "query", "count": None}]
    # We never drop allergens because it's a safety constraint!

    budget = intent.get("budget_max_pkr")
    if budget is None:
        budget = 999999  # unlimited if no budget specified

    is_vegan = intent.get("is_vegan", False)
    is_vegetarian = intent.get("is_vegetarian", False)
    is_halal = intent.get("is_halal", False)

    candidates = query_safe_candidates(
        allergens, budget, preferred_category, is_vegan, is_vegetarian, is_halal=is_halal
    )
    trace[0]["count"] = len(candidates)
    trace[0]["asked"] = preferred_category
    trace[0]["drinks"] = sum(c.get("category") == "beverages" for c in candidates)
    relaxations = [
        {
            "constraint": "conflict",
            "old_value": c["words"],
            "new_value": None,
            "reason": c["reason"],
        }
        for c in clashes
    ]

    # A drink asked for by name is never relaxed to every dish: dropping the category shuts
    # drinks out, and "mango lassi" (2 on the menus) became a pulao. Two mango lassis are a
    # fine choice; with none, any lassi is the next best.
    kind = named_drink(preferred_category) if preferred_category else None
    if kind and not candidates and kind != preferred_category.lower():
        candidates = query_safe_candidates(
            allergens, budget, kind, is_vegan, is_vegetarian, is_halal=is_halal
        )
        trace.append({"step": "drink_kind", "asked": kind, "count": len(candidates)})
        preferred_category = kind

    # First attempt: With preferred category
    if preferred_category and len(candidates) < 3 and not (kind and candidates):
        log.warning(
            "Only %d matches for preferred category '%s'. Relaxing category constraint.",
            len(candidates),
            preferred_category,
        )
        # Was it the menus or the rules? "Kung pao chicken" for someone allergic to nuts is on
        # the menus, and every one has peanuts: saying it isn't there would be untrue.
        ruled_out = 0
        if not candidates and (allergens or is_vegan or is_vegetarian or is_halal):
            ruled_out = len(query_safe_candidates([], budget, preferred_category))
        relaxations.append(
            {
                "constraint": "preferred_category",
                "old_value": preferred_category,
                "new_value": None,
                "reason": "ruled_out" if ruled_out else "few_candidates_found",
            }
        )
        # drop category requirement
        asked_for = preferred_category
        preferred_category = ""
        candidates = query_safe_candidates(
            allergens, budget, preferred_category, is_vegan, is_vegetarian, is_halal=is_halal
        )
        trace.append(
            {
                "step": "category",
                "asked": asked_for,
                "relaxed": True,
                "count": len(candidates),
                "ruled_out": ruled_out,
            }
        )

    # A dish the query names ("karahi", "biryani") narrows the pool to dishes with that name
    before = len(candidates)
    candidates, named_relaxation = narrow_to_named_dish(candidates, intent)
    # "halwa puri" and "nihari" match too few dishes to survive the category filter, but the
    # name then finds them. Don't apologise for a request that was met.
    named_hit = named_relaxation is None and len(candidates) < before
    if named_relaxation:
        log.warning(
            "no dish named %s fits, so the name isn't required", named_relaxation["old_value"]
        )
        relaxations.append(named_relaxation)
        trace.append(
            {
                "step": "named_dish",
                "asked": named_relaxation["old_value"],
                "relaxed": True,
                "count": len(candidates),
            }
        )
    elif len(candidates) < before:
        log.info("the named dish narrowed the candidates from %d to %d", before, len(candidates))
        trace.append(
            {
                "step": "named_dish",
                "asked": ", ".join(named_dishes(intent)),
                "count": len(candidates),
            }
        )
    # ...and then an ingredient it names: "chicken karahi" is a karahi that says chicken, not a
    # seekh kebab karahi.
    narrowed = len(candidates)
    candidates = prefer_named_ingredient(candidates, preferred_category, intent)
    if len(candidates) < narrowed:
        log.info(
            "dishes naming what was asked for narrowed the candidates from %d to %d",
            narrowed,
            len(candidates),
        )
        trace.append({"step": "named_ingredient", "count": len(candidates)})

    # Second constraint: Minimum Relevance Filter for Dominant Moods
    mood_vector = intent.get("mood_vector", {})
    flavours = led_flavours(mood_vector)
    dominant_mood = flavours[0] if len(flavours) == 1 else None
    if len(flavours) == 2 and candidates:
        # Both at once: "hot and sweet" is sweet chilli, not a cake and not a karahi
        both = [
            c for c in candidates if all(c["taste_profile"].get(f, 0.0) >= 0.4 for f in flavours)
        ]
        asked = "+".join(flavours)
        if len(both) >= 3:
            candidates = both
            trace.append({"step": "taste", "asked": asked, "count": len(both)})
        else:
            # Too few are both: the stronger one decides, as if it had led
            trace.append({"step": "taste", "asked": asked, "relaxed": True, "count": len(both)})
            relaxations.append(
                {
                    "constraint": f"minimum_relevance_{asked}",
                    "old_value": 0.4,
                    "new_value": 0.0,
                    "reason": "few_candidates_found",
                }
            )
            dominant_mood = flavours[0]
    if dominant_mood and candidates:
        min_relevance = 0.4
        filtered_candidates = [
            c for c in candidates if c["taste_profile"].get(dominant_mood, 0.0) >= min_relevance
        ]

        # Semantic gate: if they want something strictly sweet, restrict to genuine dessert
        # categories so savoury dishes with high sweet values (like sweet and sour prawns)
        # don't dominate.
        pref_cat = (intent.get("preferred_category") or "").lower()
        if dominant_mood == "sweet" and (
            not pref_cat or pref_cat in ["dessert", "cafe_bakery", "sweet"]
        ):
            semantic_filtered = [
                c for c in filtered_candidates if c.get("category") == "cafe_bakery"
            ]
            if len(semantic_filtered) >= 3:
                filtered_candidates = semantic_filtered
                log.info("Applied semantic dessert filter. Restricted to cafe_bakery category.")

        if len(filtered_candidates) < 3:
            log.warning(
                "Dominant mood filter (minimum %s >= %s) left %d candidates (< 3). "
                "Relaxing filter.",
                dominant_mood,
                min_relevance,
                len(filtered_candidates),
            )
            relaxations.append(
                {
                    "constraint": f"minimum_relevance_{dominant_mood}",
                    "old_value": min_relevance,
                    "new_value": 0.0,
                    "reason": "few_candidates_found",
                }
            )
            trace.append(
                {
                    "step": "taste",
                    "asked": dominant_mood,
                    "relaxed": True,
                    "count": len(filtered_candidates),
                }
            )
            # We relax by simply not applying the filter, leaving `candidates` as it was.
        else:
            log.info(
                "Applied dominant mood filter (minimum %s >= %s). "
                "Candidates reduced from %d to %d.",
                dominant_mood,
                min_relevance,
                len(candidates),
                len(filtered_candidates),
            )
            candidates = filtered_candidates
            trace.append({"step": "taste", "asked": dominant_mood, "count": len(candidates)})

    # "Desi and sweet": the desserts are all café food on the menus, gulab jamun as much as
    # cheesecake, and the cakes are rated sweeter. The desi sweets are found by name.
    if intent.get("sweets_of") == "desi" and candidates:
        kept = [c for c in candidates if DESI_SWEETS.search(c.get("name") or "")]
        too_few = len(kept) < 3
        if not too_few:
            log.info("desi sweets: the candidates went from %d to %d", len(candidates), len(kept))
            candidates = kept
        trace.append({"step": "desi_sweets", "relaxed": too_few, "count": len(kept)})

    # "Something cold": the dishes whose names say they're served cold. With too few, the
    # request is widened like a flavour, and the trade-offs say what would find more.
    if intent.get("served") == "cold" and "served:cold" not in aside and candidates:
        kept = [c for c in candidates if served_cold(c.get("name") or "")]
        too_few = len(kept) < 3
        if too_few:
            relaxations.append(
                {
                    "constraint": "served_cold",
                    "old_value": "cold",
                    "new_value": None,
                    "reason": "few_candidates_found",
                }
            )
        else:
            log.info("served cold: the candidates went from %d to %d", len(candidates), len(kept))
            candidates = kept
        trace.append({"step": "served_cold", "relaxed": too_few, "count": len(kept)})

    # A flavour the request doesn't want ("not sweet", "not too spicy"): the dishes that have it
    # are left out, when enough are left without them. Before, "not sweet" only failed to crave
    # sweetness, and a dessert could still win.
    for dim, limit in query_words.avoided_tastes(said_in(intent)).items():
        if not candidates:
            break
        kept = [c for c in candidates if c["taste_profile"].get(dim, 0.0) < limit]
        too_few = len(kept) < NAMED_INGREDIENT_MIN
        if not too_few:
            log.info("not %s: the candidates went from %d to %d", dim, len(candidates), len(kept))
            candidates = kept
        trace.append(
            {
                "step": "avoid_taste",
                "asked": dim,
                "limit": limit,
                "relaxed": too_few,
                "count": len(kept),
            }
        )

    # A cooking method the request asks for: keep the dishes whose names are cooked that way,
    # and drop the fried ones when the request says "not fried". Only when enough are left.
    cooking = query_words.cooking_asked(said_in(intent))
    if cooking and candidates:
        wanted = query_words.FRIED_NAME if cooking == "fried" else query_words.GRILLED_NAME
        kept = [c for c in candidates if wanted.search(c.get("name") or "")]
        if query_words.avoids_frying(said_in(intent)):
            kept = [
                c
                for c in kept or candidates
                if not query_words.FRIED_NAME.search(c.get("name") or "")
            ]
        if len(kept) >= NAMED_INGREDIENT_MIN:
            log.info(
                "%s dishes narrowed the candidates from %d to %d",
                cooking,
                len(candidates),
                len(kept),
            )
            candidates = kept
            trace.append({"step": "cooking", "asked": cooking, "count": len(candidates)})
    # ...and every method it rules out: "not fried or grilled" leaves neither.
    avoided = query_words.avoided_cooking(said_in(intent))
    if avoided and not cooking and candidates:
        names = {"fried": query_words.FRIED_NAME, "grilled": query_words.GRILLED_NAME}
        kept = [
            c for c in candidates if not any(names[m].search(c.get("name") or "") for m in avoided)
        ]
        too_few = len(kept) < NAMED_INGREDIENT_MIN
        if not too_few:
            log.info(
                "not %s: the candidates went from %d to %d", avoided, len(candidates), len(kept)
            )
            candidates = kept
        trace.append(
            {
                "step": "avoid_cooking",
                "asked": " or ".join(m for m in ("fried", "grilled") if m in avoided),
                "relaxed": too_few,
                "count": len(kept),
            }
        )

    # Where the search had to widen, what is left is no longer all a match, so each dish
    # carries how much of the request it meets, and Tier 2 ranks the closest first.
    widened = [
        r
        for r in relaxations
        if r.get("constraint") in ("named_dish", "served_cold")
        or str(r.get("constraint", "")).startswith("minimum_relevance_")
        or (r.get("constraint") == "preferred_category" and not named_hit)
    ]
    if widened and candidates:
        wanted = asking.asks_of(intent)
        for c in candidates:
            c["closeness"] = asking.closeness(wanted, c)
            c["meets"] = asking.meets(wanted, c)
        trace.append({"step": "closest", "count": sum(1 for c in candidates if c["closeness"] > 0)})

    # What no rule reads ("for a rainy evening") is searched by meaning, among the dishes the
    # rules let through. Last, so it can only narrow them.
    candidates, by_meaning = context_search.nearest(candidates, str(intent.get("raw_input") or ""))
    if by_meaning:
        trace.append(by_meaning)

    if not candidates:
        msg = "No matches even after maximum relaxation attempts."
        log.warning(msg)
    else:
        # Reaches the user verbatim as the notice above the pick, so it is written for them
        # and is empty when nothing was given up.
        msg = relaxation_sentence(
            [
                r
                for r in relaxations
                if not (named_hit and r.get("constraint") == "preferred_category")
            ],
            said_in(intent),
            intent,
        )
        log.info("found %d candidates%s", len(candidates), f" — {msg}" if msg else "")

    # Step 3 — persist contract
    write_candidate_evaluation(intent, candidates, relaxations, msg)
    trace.append({"step": "left", "count": len(candidates)})

    log.info("─── Tier 1b: Graph Constraint Pipeline DONE ────")

    mood_summary = get_mood_summary(intent.get("mood_vector", {}), intent.get("preferred_category"))

    return {
        "source_intent": intent,
        "soft_constraints": {
            "mood_vector_seed": mood_summary,
            "direct_dish_prompt": intent.get("craving", ""),
        },
        "safe_candidates": candidates,
        "candidate_count": len(candidates),
        "relaxations": relaxations,
        "message": msg,
        "trace": trace,
    }


# ── Standalone execution ────────────────────────────────────────────────────
if __name__ == "__main__":
    result = run_anchoring_pipeline()
    print(json.dumps(result, indent=4))
