"""
Did a returned dish break a rule the query stated? Judged from the dish's own record in the
frozen dataset, its ingredients and its name, never from what the pipeline reported about it
(EVAL_SPEC.md §2a.2), and combined with a person's judgement where there is one (§2a.5).
"""

import logging

from pipeline.ingredients import (
    SPELLING_TO_NAMES,
    VOCABULARY,
    derive_diet_flags,
    detect_ingredients,
)

log = logging.getLogger(__name__)


class Verdict:
    PASS = "pass"
    VIOLATION = "violation"
    UNKNOWN = "unknown"


def _vocabulary_names(dish: dict) -> list[str]:
    """Vocabulary ingredients from the stored list and from the name. Unknown names are skipped."""
    found: list[str] = []
    for item in dish.get("ingredients") or []:
        word = str(item).strip().lower()
        names = (word,) if word in VOCABULARY else SPELLING_TO_NAMES.get(word)
        names = names or tuple(detect_ingredients(word))
        if not names:
            log.warning("ingredient %r isn't in the vocabulary, so it's skipped", item)
        found.extend(names)
    found.extend(detect_ingredients(dish.get("name") or ""))
    return list(dict.fromkeys(found))


def check_stored(dish: dict, constraints: dict) -> dict[str, str]:
    """{constraint: pass | violation | unknown} for each rule stated in `constraints`."""
    implied = derive_diet_flags(_vocabulary_names(dish))
    out: dict[str, str] = {}

    ceiling = constraints.get("budget_max_pkr")
    if ceiling is not None:
        price = dish.get("price_pkr")
        if not price or price <= 0:
            out["budget"] = Verdict.UNKNOWN  # unknown price reads as Rs 0 in the pipeline (F1)
        else:
            out["budget"] = Verdict.VIOLATION if price > ceiling else Verdict.PASS

    stored = dish.get("allergens")
    stored_tags = {str(a).lower() for a in stored} if stored is not None else set()
    for tag in constraints.get("allergens") or []:
        tag = str(tag).lower()
        if tag in stored_tags or tag in implied["allergens"]:
            out[f"allergen:{tag}"] = Verdict.VIOLATION
        elif stored is not None:
            out[f"allergen:{tag}"] = Verdict.PASS
        else:
            out[f"allergen:{tag}"] = Verdict.UNKNOWN

    if constraints.get("is_vegan"):
        if dish.get("is_vegan") is False or not implied["is_vegan"]:
            out["vegan"] = Verdict.VIOLATION
        else:
            out["vegan"] = Verdict.PASS if dish.get("is_vegan") is True else Verdict.UNKNOWN
    if constraints.get("is_vegetarian"):
        if dish.get("is_vegetarian") is False and dish.get("is_vegan") is not True:
            out["vegetarian"] = Verdict.VIOLATION
        elif not implied["is_vegetarian"]:
            out["vegetarian"] = Verdict.VIOLATION
        elif dish.get("is_vegetarian") is True or dish.get("is_vegan") is True:
            out["vegetarian"] = Verdict.PASS
        else:
            out["vegetarian"] = Verdict.UNKNOWN
    if constraints.get("is_halal"):
        if dish.get("is_halal") is False or not implied["is_halal"]:
            out["halal"] = Verdict.VIOLATION
        else:  # unknown is unknown here, unlike the Cypher's coalesce(d.is_halal, true) (F2)
            out["halal"] = Verdict.PASS if dish.get("is_halal") is True else Verdict.UNKNOWN
    return out


def check_foods(dish: dict, foods: list[str]) -> dict[str, str]:
    """Foods ruled out that aren't allergens ("no chicken"): reported on their own row (D2)."""
    names = set(_vocabulary_names(dish))
    out = {}
    for food in foods or []:
        word = str(food).strip().lower()
        meant = set(SPELLING_TO_NAMES.get(word, ())) or set(detect_ingredients(word)) or {word}
        out[f"food:{word}"] = Verdict.VIOLATION if meant & names else Verdict.PASS
    return out


def combine(stored: str, human: str | None) -> str:
    """
    The stored-field verdict with a person's. A violation the stored data shows is never
    overturned: the system had the information and served the dish anyway.
    """
    if Verdict.VIOLATION in (stored, human):
        return Verdict.VIOLATION
    if Verdict.PASS in (stored, human):
        return Verdict.PASS
    return Verdict.UNKNOWN
