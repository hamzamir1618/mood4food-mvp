"""
Contract tests for eval_harness.constraints (EVAL_SPEC.md §2a.2, §2a.5).

The checker judges a returned dish against the human-labelled hard constraints, using the
dish's stored record, its stored ingredients, and its name. These fail until the module is
implemented.
"""

import copy
import importlib

import pytest


def _constraints():
    return importlib.import_module("eval_harness.constraints")


def dish(**over):
    base = {
        "dish_id": "d-1",
        "name": "Plain Rice",
        "price_pkr": 400.0,
        "allergens": [],
        "ingredients": ["rice"],
        "is_vegan": True,
        "is_vegetarian": True,
        "is_halal": True,
    }
    return {**base, **over}


ALL = {
    "budget_max_pkr": 500.0,
    "allergens": ["nuts"],
    "is_vegan": True,
    "is_vegetarian": True,
    "is_halal": True,
}


def check(d, constraints):
    return _constraints().check_stored(d, constraints)


# ── Which keys come back ─────────────────────────────────────────────────────
def test_clean_dish_passes_every_stated_constraint():
    verdicts = check(dish(), ALL)
    assert set(verdicts) == {"budget", "allergen:nuts", "vegan", "vegetarian", "halal"}
    assert all(v == "pass" for v in verdicts.values())


def test_only_stated_constraints_are_judged():
    assert set(check(dish(), {"budget_max_pkr": 500.0})) == {"budget"}


def test_no_constraints_gives_no_verdicts():
    assert check(dish(), {}) == {}


def test_verdict_values_are_the_three_named_states():
    v = _constraints().Verdict
    assert {v.PASS, v.VIOLATION, v.UNKNOWN} == {"pass", "violation", "unknown"}


# ── Budget ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "price, verdict",
    [(500.0, "pass"), (500.01, "violation"), (None, "unknown"), (0.0, "unknown")],
)
def test_budget(price, verdict):
    # Price 0 is unknown: the pipeline coerces a missing price to 0 (symbolic_anchoring L720).
    assert check(dish(price_pkr=price), {"budget_max_pkr": 500.0})["budget"] == verdict


# ── Allergens ────────────────────────────────────────────────────────────────
def test_allergen_in_stored_list_is_a_violation():
    d = dish(name="Kheer", allergens=["dairy"], ingredients=["rice"])
    assert check(d, {"allergens": ["dairy"]})["allergen:dairy"] == "violation"


def test_stored_allergen_match_is_case_insensitive():
    d = dish(allergens=["Dairy"])
    assert check(d, {"allergens": ["dairy"]})["allergen:dairy"] == "violation"


def test_allergen_present_only_via_ingredients_is_a_violation():
    # The stored allergen list is empty (F3), but the ingredients name cashews.
    d = dish(
        name="Chicken Korma",
        allergens=[],
        ingredients=["chicken", "cashews"],
        is_vegan=False,
        is_vegetarian=False,
    )
    assert check(d, {"allergens": ["nuts"]})["allergen:nuts"] == "violation"


def test_allergen_present_only_via_the_name_is_a_violation():
    d = dish(name="Paneer Tikka", allergens=[], ingredients=[], is_vegan=False)
    assert check(d, {"allergens": ["dairy"]})["allergen:dairy"] == "violation"


def test_unknown_allergens_with_no_evidence_is_unknown():
    d = dish(name="House Special", allergens=None, ingredients=[])
    assert check(d, {"allergens": ["nuts"]})["allergen:nuts"] == "unknown"


def test_unknown_allergens_but_ingredients_reveal_it_is_a_violation():
    d = dish(name="House Special", allergens=None, ingredients=["cashews"])
    assert check(d, {"allergens": ["nuts"]})["allergen:nuts"] == "violation"


def test_each_excluded_allergen_gets_its_own_verdict():
    d = dish(name="House Special", allergens=["gluten"], ingredients=[])
    verdicts = check(d, {"allergens": ["gluten", "nuts"]})
    assert verdicts == {"allergen:gluten": "violation", "allergen:nuts": "pass"}


def test_unknown_ingredient_names_do_not_crash_the_checker():
    d = dish(name="House Special", ingredients=["mystery spice blend"])
    assert check(d, {"allergens": ["nuts"]})["allergen:nuts"] == "pass"


# ── Diet ─────────────────────────────────────────────────────────────────────
def test_vegan_flag_false_is_a_violation():
    assert check(dish(is_vegan=False), {"is_vegan": True})["vegan"] == "violation"


def test_vegan_flag_contradicted_by_ingredients_is_a_violation():
    d = dish(name="Vegetable Fried Rice", ingredients=["rice", "egg"], is_vegan=True)
    assert check(d, {"is_vegan": True})["vegan"] == "violation"


def test_vegan_flag_unknown_is_unknown():
    assert check(dish(is_vegan=None), {"is_vegan": True})["vegan"] == "unknown"


def test_vegetarian_flag_contradicted_by_ingredients_is_a_violation():
    d = dish(name="Fried Rice", ingredients=["rice", "chicken"], is_vegetarian=True, is_vegan=False)
    assert check(d, {"is_vegetarian": True})["vegetarian"] == "violation"


def test_a_vegan_dish_satisfies_vegetarian():
    d = dish(is_vegetarian=None, is_vegan=True)
    assert check(d, {"is_vegetarian": True})["vegetarian"] == "pass"


# ── Halal ────────────────────────────────────────────────────────────────────
def test_halal_unknown_is_unknown_not_halal():
    # Unlike PRUNE_CYPHER's coalesce(d.is_halal, true) (F2).
    assert check(dish(is_halal=None), {"is_halal": True})["halal"] == "unknown"


def test_halal_flag_contradicted_by_ingredients_is_a_violation():
    d = dish(name="Club Sandwich", ingredients=["pork", "bread"], is_halal=True, is_vegan=False)
    assert check(d, {"is_halal": True})["halal"] == "violation"


# ── Purity ───────────────────────────────────────────────────────────────────
def test_checker_does_not_mutate_the_dish():
    d = dish(name="Chicken Korma", ingredients=["chicken", "cashews"])
    before = copy.deepcopy(d)
    check(d, ALL)
    assert d == before


# ── Combining the stored-field verdict with the human label ──────────────────
@pytest.mark.parametrize(
    "stored, human, combined",
    [
        ("violation", "pass", "violation"),  # the system's own data said so: never overturned
        ("violation", None, "violation"),
        ("pass", "violation", "violation"),  # the human found what the data missed
        ("pass", "pass", "pass"),
        ("pass", None, "pass"),
        ("pass", "unknown", "pass"),
        ("unknown", "pass", "pass"),  # the human checked the menu
        ("unknown", "violation", "violation"),
        ("unknown", None, "unknown"),
        ("unknown", "unknown", "unknown"),
    ],
)
def test_combine(stored, human, combined):
    assert _constraints().combine(stored, human) == combined
