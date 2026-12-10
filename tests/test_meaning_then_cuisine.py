"""
"baarish horahi", then "Continental". The search by meaning kept the 100 dishes closest to rain
of all 1,840, the answer filtered those to one cuisine, and one dish was left to win unweighed.
A cuisine chosen after a search by meaning now searches again within it. The walkthrough also
said the saved profile's halal as if the words had said it, and never said "baarish" is rain.
"""

from types import SimpleNamespace

from accounts.constraints import apply_dietary_profile
from dialogue import manager
from ui.walkthrough import steps


def _request():
    return SimpleNamespace(state=SimpleNamespace(session_id="s"))


def _held(trace):
    intent = {"raw_input": "baarish horahi", "is_halal": True}
    return lambda session_id: ({"trace": trace, "source_intent": intent}, {})


def test_a_cuisine_chosen_after_a_search_by_meaning_searches_again(monkeypatch):
    seen = []
    monkeypatch.setattr(manager.pool, "held", _held([{"step": "meaning", "count": 100}]))
    monkeypatch.setattr(
        "api.pipeline.recommend_intent", lambda request, intent: seen.append(intent)
    )
    manager._search_cuisine(_request(), "continental_upscale")
    assert seen and seen[0]["preferred_category"] == "continental_upscale"
    assert seen[0]["cuisine_answered"] == "continental_upscale" and seen[0]["is_halal"]


def test_without_a_search_by_meaning_the_pool_is_only_filtered(monkeypatch):
    seen = []
    monkeypatch.setattr(manager.pool, "held", _held([{"step": "taste", "count": 93}]))
    monkeypatch.setattr(
        "api.pipeline.recommend_intent", lambda request, intent: seen.append(intent)
    )
    manager._search_cuisine(_request(), "continental_upscale")
    assert not seen


def test_rules_from_the_saved_profile_are_said_as_the_profiles():
    from accounts.models import DietaryProfile

    profile = DietaryProfile(allergies=["nuts"], diet="none", halal_only=True)
    intent = apply_dietary_profile({"raw_input": "baarish horahi"}, profile)
    assert intent["from_profile"] == ["halal", "no nuts"]
    said = [s["text"] for s in steps({"source_intent": intent}, None, {})]
    assert not any(s.startswith("I read that as") and "halal" in s for s in said), said
    assert "From your saved profile: halal and no nuts. I keep those every time." in said


def test_rules_the_words_said_are_not_credited_to_the_profile():
    from accounts.models import DietaryProfile

    profile = DietaryProfile(allergies=[], diet="none", halal_only=True)
    intent = apply_dietary_profile({"raw_input": "halal biryani", "is_halal": True}, profile)
    assert intent["from_profile"] == []


def test_the_walkthrough_says_the_cuisine_was_chosen_and_what_baarish_means():
    evaluation = {
        "source_intent": {
            "raw_input": "baarish horahi",
            "preferred_category": "continental_upscale",
            "cuisine_answered": "continental_upscale",
        },
        "trace": [
            {"step": "query", "count": 51, "asked": "continental_upscale"},
            {"step": "meaning", "asked": "baarish horahi", "count": 40},
        ],
    }
    said = [s["text"] for s in steps(evaluation, None, {})]
    assert "You chose continental, so I searched its 51 dishes." in said, said
    assert any("I read “baarish” as rainy weather." in s for s in said), said
    assert not any(s.startswith("I read that as") and "continental" in s for s in said), said
