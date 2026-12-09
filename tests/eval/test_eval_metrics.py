"""
Contract tests for eval_harness.metrics (EVAL_SPEC.md §2a.6, §2c.3, §2e).

These fail until eval_harness/metrics.py is implemented. Each test imports the module itself,
so every test fails on its own instead of the whole file failing at collection.
"""

import importlib

import pytest


def _metrics():
    return importlib.import_module("eval_harness.metrics")


# ── Precision@k ──────────────────────────────────────────────────────────────
class TestPrecisionAtK:
    def test_all_top_k_relevant(self):
        assert _metrics().precision_at_k(["a", "b", "c"], {"a", "b", "c"}, 3) == 1.0

    def test_partial_hits(self):
        p = _metrics().precision_at_k(["a", "x", "b", "y", "z"], {"a", "b"}, 5)
        assert p == pytest.approx(2 / 5)

    def test_only_the_top_k_count(self):
        assert _metrics().precision_at_k(["x", "y", "z", "a"], {"a"}, 3) == 0.0

    def test_k_larger_than_pool_keeps_k_as_denominator(self):
        # Two relevant dishes returned, k = 5: returning fewer is not rewarded.
        assert _metrics().precision_at_k(["a", "b"], {"a", "b"}, 5) == pytest.approx(0.4)

    def test_empty_pool_with_relevant_items_is_zero(self):
        assert _metrics().precision_at_k([], {"a"}, 3) == 0.0

    def test_zero_relevant_items_is_undefined_not_zero(self):
        assert _metrics().precision_at_k(["a", "b"], set(), 3) is None

    def test_empty_pool_and_zero_relevant_is_undefined(self):
        assert _metrics().precision_at_k([], set(), 5) is None

    def test_duplicate_ids_cannot_inflate_hits(self):
        assert _metrics().precision_at_k(["a", "a", "b"], {"a"}, 3) == pytest.approx(1 / 3)

    @pytest.mark.parametrize("k", [0, -1])
    def test_non_positive_k_is_rejected(self, k):
        with pytest.raises(ValueError):
            _metrics().precision_at_k(["a"], {"a"}, k)

    def test_inputs_are_not_mutated(self):
        returned, relevant = ["a", "b"], {"a"}
        _metrics().precision_at_k(returned, relevant, 1)
        assert returned == ["a", "b"] and relevant == {"a"}


class TestMeanPrecision:
    def test_undefined_queries_are_excluded_from_the_mean(self):
        assert _metrics().mean_precision([1.0, None, 0.5]) == pytest.approx(0.75)

    def test_all_undefined_is_none(self):
        assert _metrics().mean_precision([None, None]) is None

    def test_no_queries_is_none(self):
        assert _metrics().mean_precision([]) is None


# ── Constraint violation rate ────────────────────────────────────────────────
class TestConstraintViolationRate:
    """Each item is one returned dish: {constraint key: "pass" | "violation" | "unknown"}."""

    def test_no_returned_dishes_is_undefined_never_zero(self):
        assert _metrics().constraint_violation_rate([]) is None

    def test_all_clean_is_exactly_zero(self):
        dishes = [{"budget": "pass"}, {"allergen:nuts": "pass", "vegan": "pass"}]
        assert _metrics().constraint_violation_rate(dishes) == 0.0

    def test_share_of_dishes_that_violate(self):
        dishes = [{"budget": "pass"}, {"allergen:nuts": "violation"}]
        assert _metrics().constraint_violation_rate(dishes) == pytest.approx(0.5)

    def test_a_dish_with_several_violations_counts_once(self):
        dishes = [{"budget": "violation", "allergen:nuts": "violation"}, {"budget": "pass"}]
        assert _metrics().constraint_violation_rate(dishes) == pytest.approx(0.5)

    def test_unknown_counts_as_violation_by_default(self):
        dishes = [{"halal": "unknown"}, {"budget": "pass"}]
        assert _metrics().constraint_violation_rate(dishes) == pytest.approx(0.5)

    def test_lenient_reading_ignores_unknown(self):
        dishes = [{"halal": "unknown"}, {"budget": "pass"}]
        rate = _metrics().constraint_violation_rate(dishes, unknown_as_violation=False)
        assert rate == 0.0

    def test_dishes_for_queries_without_constraints_are_not_in_the_denominator(self):
        assert _metrics().constraint_violation_rate([{}, {"budget": "violation"}]) == 1.0

    def test_only_unconstrained_dishes_is_undefined(self):
        assert _metrics().constraint_violation_rate([{}, {}]) is None


# ── SUS ──────────────────────────────────────────────────────────────────────
class TestSusScore:
    def test_all_neutral_is_fifty(self):
        assert _metrics().sus_score([3] * 10) == 50.0

    def test_best_possible_is_hundred(self):
        assert _metrics().sus_score([5, 1] * 5) == 100.0

    def test_worst_possible_is_zero(self):
        assert _metrics().sus_score([1, 5] * 5) == 0.0

    def test_mixed_example(self):
        # odd items 4 -> 3 each (15), even items 2 -> 3 each (15); 30 * 2.5
        assert _metrics().sus_score([4, 2] * 5) == 75.0

    @pytest.mark.parametrize("responses", [[3] * 9, [3] * 11, []])
    def test_wrong_number_of_items_is_rejected(self, responses):
        with pytest.raises(ValueError):
            _metrics().sus_score(responses)

    @pytest.mark.parametrize("bad", [0, 6, 3.5, None])
    def test_out_of_range_or_non_integer_item_is_rejected(self, bad):
        with pytest.raises(ValueError):
            _metrics().sus_score([3] * 9 + [bad])
