"""
A request that names two flavours: the stronger leads, or both are asked for together.

"Give me something hot and sweet" is read as sweet 1.0 and spice 0.5. The old rule wanted every
other flavour at 0.4 or less, so neither led: nothing narrowed to sweet dishes, the question
offered sandwiches, and the walkthrough said the request named no flavour. "I would like
something hot and sweet" is read as sweet 1.0 and spice 0.8: both strong, so the dishes that are
both (sweet chilli, honey chilli) are what it finds.
"""

import pytest

from tier_1 import asks as asking
from tier_1.symbolic_anchoring import get_dominant_mood, led_flavours
from ui.walkthrough import _read

ZERO = {k: 0.0 for k in ("sweet", "salty", "sour", "bitter", "umami", "spice")}


def mood(**given: float) -> dict:
    return {**ZERO, **given}


@pytest.mark.parametrize(
    "vector, leads",
    [
        (mood(sweet=1.0, spice=0.5), "sweet"),  # "hot and sweet"
        (mood(spice=0.9), "spice"),
        (mood(sweet=0.7, sour=0.4), "sweet"),  # the old rule's own boundary still passes
        (mood(sweet=1.0, sour=0.7), "sweet"),
        (mood(sweet=1.0, sour=1.0), None),  # "sweet and sour": neither leads
        (mood(sweet=0.9, spice=0.7), None),  # too close to call
        (mood(sweet=0.6), None),  # not strong enough to rule dishes out
        ({}, None),
        (None, None),
    ],
)
def test_the_strongest_flavour_leads_when_clearly_ahead(vector, leads):
    assert get_dominant_mood(vector) == leads


def _said(vector: dict, **intent) -> str:
    intent = {"mood_vector": vector, **intent}
    return _read(intent, asking.asks_of(intent))


def test_the_walkthrough_names_the_flavour_that_leads_and_the_one_that_only_counts():
    line = _said(mood(sweet=1.0, spice=0.5))
    assert line.startswith("I read that as: sweet.")
    assert "Spicy counts towards the score too, but doesn't rule dishes out." in line
    assert "no particular" not in line


@pytest.mark.parametrize(
    "vector, asked",
    [
        (mood(sweet=1.0, spice=0.5), ["sweet"]),
        (mood(sweet=1.0, spice=0.8), ["sweet", "spice"]),  # "i would like something hot and sweet"
        (mood(sweet=1.0, sour=1.0), ["sweet", "sour"]),
        (mood(sweet=1.0, sour=1.0, spice=1.0), []),  # too vague to rule anything out
        (mood(sweet=0.6, spice=0.6), []),  # neither strong enough
        (ZERO, []),
    ],
)
def test_one_flavour_leads_or_two_are_asked_for_together(vector, asked):
    assert led_flavours(vector) == asked


def test_two_strong_flavours_are_both_read():
    assert _said(mood(sweet=1.0, spice=0.8)) == "I read that as: sweet and spicy."


def test_two_flavours_too_weak_to_rule_are_said_to_count():
    line = _said(mood(sweet=0.6, sour=0.6))
    assert line == (
        "I read that as: sweet and sour, which count towards the score but don't rule dishes out."
    )


def test_a_request_with_no_flavour_is_still_told_so():
    assert "no particular dish, price or flavour" in _said(ZERO)


def test_a_flavour_set_aside_is_not_mentioned_again():
    line = _said(mood(sweet=1.0, spice=0.5), set_aside=["taste:spice"])
    assert "spicy" not in line.lower()


def test_hot_and_sweet_narrows_to_sweet_dishes_in_the_real_graph():
    from tier_1.symbolic_anchoring import run_anchoring_pipeline

    try:
        from accounts.store import get_driver

        get_driver().verify_connectivity()
    except Exception:
        pytest.skip("Neo4j isn't running")
    out = run_anchoring_pipeline(
        {"raw_input": "give me something hot and sweet", "mood_vector": mood(sweet=1.0, spice=0.5)}
    )
    taste = [s for s in out["trace"] if s.get("step") == "taste"]
    assert taste and taste[0]["asked"] == "sweet" and not taste[0].get("relaxed"), out["trace"]
    sweetness = [
        float(c.get("taste_sweet") or c["taste_profile"]["sweet"]) for c in out["safe_candidates"]
    ]
    assert min(sweetness) >= 0.5, sorted(sweetness)[:5]


def test_hot_and_sweet_read_as_both_finds_dishes_that_are_both():
    from tier_1.symbolic_anchoring import run_anchoring_pipeline

    try:
        from accounts.store import get_driver

        get_driver().verify_connectivity()
    except Exception:
        pytest.skip("Neo4j isn't running")
    out = run_anchoring_pipeline(
        {
            "raw_input": "i would like something hot and sweet",
            "mood_vector": mood(sweet=1.0, spice=0.8),
        }
    )
    taste = [s for s in out["trace"] if s.get("step") == "taste"]
    assert taste[0] == {
        "step": "taste",
        "asked": "sweet+spice",
        "count": len(out["safe_candidates"]),
    }
    for c in out["safe_candidates"]:
        assert c["taste_profile"]["sweet"] >= 0.4 and c["taste_profile"]["spice"] >= 0.4, c["name"]
    names = " ".join(c["name"].lower() for c in out["safe_candidates"])
    assert "chilli" in names or "honey" in names, names
