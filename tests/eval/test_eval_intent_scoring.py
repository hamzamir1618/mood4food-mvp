"""
Contract tests for eval_harness.intent_scoring (EVAL_SPEC.md §2b).

These fail until the module is implemented.
"""

import importlib

import pytest


def _scoring():
    return importlib.import_module("eval_harness.intent_scoring")


# ── normalise_intent: predicted GroundedIntent dict -> scored fields ──────────
class TestNormaliseIntent:
    def test_vegan_word_in_exclusions_sets_both_diet_flags(self):
        n = _scoring().normalise_intent({"allergens_pruned": ["vegan", "bread"]})
        assert n["is_vegan"] is True
        assert n["is_vegetarian"] is True
        assert n["allergens"] == {"gluten"}

    def test_vegan_implies_vegetarian(self):
        n = _scoring().normalise_intent({"is_vegan": True})
        assert n["is_vegetarian"] is True

    def test_non_tag_exclusions_go_to_excluded_foods(self):
        n = _scoring().normalise_intent({"allergens_pruned": ["meat", "Dairy"]})
        assert n["allergens"] == {"dairy"}
        assert n["excluded_foods"] == {"meat"}

    def test_mood_dimensions_are_the_non_zero_ones(self):
        n = _scoring().normalise_intent({"mood_vector": {"sweet": 1.0, "salty": 0.0}})
        assert n["mood_dimensions"] == {"sweet"}

    def test_empty_category_is_absent(self):
        assert _scoring().normalise_intent({"preferred_category": ""})["preferred_category"] is None
        n = _scoring().normalise_intent({"preferred_category": " Biryani "})
        assert n["preferred_category"] == "biryani"

    def test_defaults_are_the_absent_values(self):
        n = _scoring().normalise_intent({})
        assert n["budget_max_pkr"] is None
        assert n["allergens"] == set()
        assert n["is_vegan"] is False and n["is_vegetarian"] is False
        assert n["mood_dimensions"] == set()
        assert n["preferred_category"] is None


# ── score_field: one field ───────────────────────────────────────────────────
class TestScoreField:
    @pytest.mark.parametrize(
        "expected, predicted, outcome",
        [
            (500.0, 500.0, "correct"),
            (500.0, None, "missing"),
            (None, 300.0, "spurious"),
            (500.0, 600.0, "incorrect"),
            (None, None, "true_negative"),
        ],
    )
    def test_budget(self, expected, predicted, outcome):
        assert _scoring().score_field("budget_max_pkr", expected, predicted) == outcome

    @pytest.mark.parametrize(
        "expected, predicted, outcome",
        [
            ({"nuts"}, {"nuts"}, "correct"),
            ({"nuts", "dairy"}, {"nuts"}, "missing"),
            ({"nuts"}, {"nuts", "gluten"}, "spurious"),
            ({"nuts"}, {"dairy"}, "incorrect"),
            (set(), set(), "true_negative"),
        ],
    )
    def test_allergen_set(self, expected, predicted, outcome):
        assert _scoring().score_field("allergens", expected, predicted) == outcome

    def test_boolean_flag(self):
        s = _scoring()
        assert s.score_field("is_vegan", True, True) == "correct"
        assert s.score_field("is_vegan", True, False) == "missing"
        assert s.score_field("is_vegan", False, True) == "spurious"
        assert s.score_field("is_vegan", False, False) == "true_negative"

    def test_null_label_is_not_scored(self):
        assert _scoring().score_field("mood_dimensions", None, {"umami"}) == "not_scored"

    def test_also_acceptable_applies_to_category(self):
        outcome = _scoring().score_field(
            "preferred_category", "biryani", "rice", also_acceptable=["rice"]
        )
        assert outcome == "correct"

    @pytest.mark.parametrize(
        "field, expected, alt",
        [
            ("allergens", {"gluten"}, [set()]),
            ("budget_max_pkr", 500.0, [600.0]),
            ("is_vegan", True, [False]),
            ("is_vegetarian", True, [False]),
            ("is_halal", True, [False]),
        ],
    )
    def test_also_acceptable_is_forbidden_on_safety_fields(self, field, expected, alt):
        with pytest.raises(ValueError):
            _scoring().score_field(field, expected, expected, also_acceptable=alt)


# ── score_intent: all fields, with cross-field entailment ────────────────────
class TestScoreIntent:
    def _expected(self, **over):
        base = {
            "budget_max_pkr": None,
            "allergens": [],
            "is_vegan": False,
            "is_vegetarian": False,
            "is_halal": False,
            "mood_dimensions": [],
            "preferred_category": None,
            "excluded_foods": [],
        }
        return {**base, **over}

    def test_vegan_phrase_scores_both_flags_correct(self):
        outcomes = _scoring().score_intent(
            self._expected(is_vegan=True, is_vegetarian=True), {"is_vegan": True}
        )
        assert outcomes["is_vegan"] == "correct"
        assert outcomes["is_vegetarian"] == "correct"

    def test_allergens_entailed_by_expected_vegan_are_not_spurious(self):
        predicted = {
            "allergens_pruned": ["meat", "dairy", "egg", "honey"],
            "is_vegan": True,
            "is_vegetarian": True,
        }
        outcomes = _scoring().score_intent(
            self._expected(is_vegan=True, is_vegetarian=True), predicted
        )
        assert outcomes["allergens"] == "true_negative"
        assert outcomes["excluded_foods"] == "true_negative"

    def test_an_explicitly_stated_allergen_is_still_required_under_vegan(self):
        # "vegan, and allergic to eggs": egg must be extracted even though vegan entails it
        expected = self._expected(is_vegan=True, is_vegetarian=True, allergens=["egg"])
        missed = _scoring().score_intent(
            expected, {"is_vegan": True, "allergens_pruned": ["dairy"]}
        )
        assert missed["allergens"] == "missing"
        found = _scoring().score_intent(
            expected, {"is_vegan": True, "allergens_pruned": ["dairy", "egg"]}
        )
        assert found["allergens"] == "correct"

    def test_entailment_comes_from_the_label_not_the_prediction(self):
        # The prediction wrongly says vegan; its dairy exclusion is then genuinely spurious.
        outcomes = _scoring().score_intent(
            self._expected(), {"is_vegan": True, "allergens_pruned": ["dairy"]}
        )
        assert outcomes["is_vegan"] == "spurious"
        assert outcomes["allergens"] == "spurious"

    def test_foods_spelling_out_a_read_allergen_are_not_extra_foods(self):
        # "no gluten" read as gluten plus the foods carrying it: the allergen, not three foods.
        outcomes = _scoring().score_intent(
            self._expected(allergens=["gluten"]),
            {"allergens_pruned": ["bread", "gluten", "wheat flour"]},
        )
        assert outcomes["allergens"] == "correct"
        assert outcomes["excluded_foods"] == "true_negative"

    def test_a_stated_food_and_an_unrelated_extra_food_still_count(self):
        expected = self._expected(allergens=["dairy"], excluded_foods=["mushrooms"])
        right = _scoring().score_intent(
            expected, {"allergens_pruned": ["cream", "dairy", "mushrooms"]}
        )
        assert right["excluded_foods"] == "correct"
        extra = _scoring().score_intent(
            expected, {"allergens_pruned": ["dairy", "mushrooms", "onion"]}
        )
        assert extra["excluded_foods"] == "spurious"

    def test_a_food_matches_in_either_spelling(self):
        outcomes = _scoring().score_intent(
            self._expected(excluded_foods=["mushroom"]), {"allergens_pruned": ["mushrooms"]}
        )
        assert outcomes["excluded_foods"] == "correct"
