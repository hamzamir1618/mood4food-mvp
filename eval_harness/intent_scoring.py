"""
How well the request was read: the intent Tier 1 receives against the labelled one, field by
field (EVAL_SPEC.md §2b).
"""

from pipeline.ingredients import (
    ALLERGEN_TAGS,
    SPELLING_TO_NAMES,
    VOCABULARY,
    derive_diet_flags,
    detect_ingredients,
)
from tier_1.symbolic_anchoring import EXCLUSION_ALLERGENS, FOOD_GROUPS

FIELDS = (
    "budget_max_pkr",
    "allergens",
    "is_vegan",
    "is_vegetarian",
    "is_halal",
    "mood_dimensions",
    "preferred_category",
    "excluded_foods",
)
SAFETY = frozenset({"budget_max_pkr", "allergens", "is_vegan", "is_vegetarian", "is_halal"})
SETS = frozenset({"allergens", "mood_dimensions", "excluded_foods"})
NO_CEILING = 999_999

# What a labelled diet already rules out. A prediction that also names these isn't wrong, so they
# are dropped from it before scoring, unless the label names them too ("vegan, allergic to eggs").
_SEA = {"fish", "seafood", "shellfish", *FOOD_GROUPS["seafood"]}
_MEAT = {"meat", "red meat", *FOOD_GROUPS["meat"], *FOOD_GROUPS["red meat"]}
VEGETARIAN_RULES_OUT = {"allergens": {"fish", "shellfish"}, "foods": _MEAT | _SEA}
VEGAN_RULES_OUT = {
    "allergens": {"fish", "shellfish", "dairy", "egg"},
    "foods": _MEAT | _SEA | {"egg", "eggs", "dairy", "milk", "cheese", "butter", "honey", "ghee"},
}


def normalise_intent(predicted: dict) -> dict:
    """A GroundedIntent dict as the scored fields, with absent values made explicit."""
    allergens, foods = set(), set()
    vegan = bool(predicted.get("is_vegan"))
    vegetarian = bool(predicted.get("is_vegetarian"))
    for item in predicted.get("allergens_pruned") or []:
        word = str(item).strip().lower()
        if word == "vegan":
            vegan = True
        elif word == "vegetarian":
            vegetarian = True
        elif word in ALLERGEN_TAGS:
            allergens.add(word)
        elif word in EXCLUSION_ALLERGENS:
            allergens.add(EXCLUSION_ALLERGENS[word])
        elif word:
            foods.add(word)
    budget = predicted.get("budget_max_pkr")
    category = str(predicted.get("preferred_category") or "").strip().lower()
    return {
        "budget_max_pkr": float(budget) if budget and budget < NO_CEILING else None,
        "allergens": allergens,
        "is_vegan": vegan,
        "is_vegetarian": vegetarian or vegan,
        "is_halal": bool(predicted.get("is_halal")),
        "mood_dimensions": {
            k for k, v in (predicted.get("mood_vector") or {}).items() if float(v or 0) > 0
        },
        "preferred_category": category or None,
        "excluded_foods": foods,
    }


def _set_outcome(e: set, p: set) -> str:
    if e == p:
        return "correct" if e else "true_negative"
    if p < e:
        return "missing"
    if e < p:
        return "spurious"
    return "incorrect"


def score_field(field: str, expected, predicted, also_acceptable=None) -> str:
    """
    One field's outcome: correct, true_negative, missing, spurious, incorrect, or not_scored
    when the label is None (judged ambiguous). Budget and category are scalars, for which None
    means absent; their ambiguity is passed to `score_intent` instead.
    """
    if also_acceptable and field in SAFETY:
        raise ValueError(f"{field} has exactly one right answer; also_acceptable isn't allowed")
    if field in SETS:
        if expected is None:
            return "not_scored"
        e, p = set(expected), set(predicted or ())
        if any(set(alt) == p for alt in also_acceptable or ()):
            return "correct" if p else "true_negative"
        return _set_outcome(e, p)
    if field in ("is_vegan", "is_vegetarian", "is_halal"):
        if expected is None:
            return "not_scored"
        e, p = bool(expected), bool(predicted)
        return {(1, 1): "correct", (1, 0): "missing", (0, 1): "spurious"}.get(
            (e, p), "true_negative"
        )
    if expected is None and predicted is None:
        return "true_negative"
    if expected is None:
        return "spurious"
    if predicted is None:
        return "missing"
    if field == "budget_max_pkr":
        return "correct" if abs(float(expected) - float(predicted)) < 0.5 else "incorrect"
    if predicted == expected or predicted in (also_acceptable or ()):
        return "correct"
    return "incorrect"


def _food_name(food) -> str:
    word = str(food).strip().lower()
    if word in VOCABULARY:
        return word
    names = SPELLING_TO_NAMES.get(word) or tuple(detect_ingredients(word))
    return names[0] if len(names) == 1 else word


def _allergens_of(food: str) -> set[str]:
    names = SPELLING_TO_NAMES.get(food) or tuple(detect_ingredients(food)) or (food,)
    return set(derive_diet_flags(list(names))["allergens"])


def score_intent(
    expected: dict, predicted: dict, also_acceptable: dict | None = None, ambiguous=()
) -> dict[str, str]:
    """Every field's outcome for one query. `predicted` is the raw GroundedIntent dict."""
    p = normalise_intent(predicted)
    e = {k: expected.get(k) for k in FIELDS}
    if e["is_vegan"]:
        e["is_vegetarian"] = True
    stated_allergens = set(e["allergens"] or ())
    if e["excluded_foods"] is not None:  # one spelling per food on both sides: mushroom, mushrooms
        e["excluded_foods"] = {_food_name(f) for f in e["excluded_foods"]}
    p["excluded_foods"] = {_food_name(f) for f in p["excluded_foods"]}
    stated_foods = set(e["excluded_foods"] or ())
    for diet, rules_out in (("is_vegan", VEGAN_RULES_OUT), ("is_vegetarian", VEGETARIAN_RULES_OUT)):
        if e[diet]:
            p["allergens"] -= rules_out["allergens"] - stated_allergens
            p["excluded_foods"] -= rules_out["foods"] - stated_foods
    # The app spells an allergen out as the foods that carry it ("gluten" → bread, wheat flour).
    # Those foods restate the allergen it read; they aren't foods the person ruled out.
    p["excluded_foods"] = {
        f
        for f in p["excluded_foods"]
        if f in stated_foods or not (_allergens_of(f) & p["allergens"])
    }
    alts = also_acceptable or {}
    out = {}
    for field in FIELDS:
        if field in ambiguous:
            out[field] = "not_scored"
            continue
        alt = alts.get(field) if field in ("preferred_category", "mood_dimensions") else None
        out[field] = score_field(field, e[field], p[field], also_acceptable=alt)
    return out


def aggregate(outcomes: list[str]) -> dict:
    """Accuracy, precision and recall over one field's outcomes; None where undefined."""
    scored = [o for o in outcomes if o != "not_scored"]
    n = {
        k: scored.count(k) for k in ("correct", "true_negative", "missing", "spurious", "incorrect")
    }

    def share(top, bottom):
        return top / bottom if bottom else None

    return {
        "n": len(scored),
        **n,
        "accuracy": share(n["correct"] + n["true_negative"], len(scored)),
        "precision": share(n["correct"], n["correct"] + n["incorrect"] + n["spurious"]),
        "recall": share(n["correct"], n["correct"] + n["incorrect"] + n["missing"]),
    }
