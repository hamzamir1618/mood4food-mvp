"""
"Something cold and spicy" (tier_1/symbolic_anchoring.SERVED_COLD, tier_1/asks.py "served").

"Cold" used to be only something the app couldn't know, said above the pick and not in the
walkthrough, so the request was read as just "spicy" and a fried aubergine won. No data says how
a dish is served, but a salad, a raita or a kulfi says it by its name. When the cold dishes
are in another cuisine, the trade-offs offer to switch to it.
"""

import pytest

from tier_1 import asks as asking
from tier_1.contracts.schemas import GroundedIntent
from tier_1.symbolic_anchoring import served_cold


@pytest.mark.parametrize(
    "name",
    ["Spicy Kani Salad", "Mint Raita", "Kulfi", "Zen Crunch Maki", "Iced Latte", "Papri Chaat"],
)
def test_a_dish_served_cold_is_known_by_its_name(name):
    assert served_cold(name)


@pytest.mark.parametrize(
    "name", ["Crispy Fried Egg Plant", "Warm Chicken Salad", "Kheer", "Hummus", "Hot Chocolate"]
)
def test_a_dish_that_may_be_warm_is_not(name):
    assert not served_cold(name)


def _read(monkeypatch, text, intent=None):
    from api import pipeline

    monkeypatch.setattr(
        "tier_1.multi_modal_ingestion.run_ingestion_pipeline",
        lambda **k: {**GroundedIntent().model_dump(), "raw_input": text, **(intent or {})},
    )
    monkeypatch.setattr(pipeline, "_known_areas", lambda: [])
    return pipeline.read_request(text)


def test_cold_is_read_as_served_cold_and_is_an_ask(monkeypatch):
    intent, _ = _read(
        monkeypatch, "i need something cold and spicy", {"mood_vector": {"spice": 0.9}}
    )
    assert intent["served"] == "cold"
    asks = asking.asks_of(intent)
    assert [a.id for a in asks] == ["taste:spice", "served:cold"]
    assert asking.phrase(asks) == "spicy and served cold"


def test_a_cold_day_is_not_a_cold_dish(monkeypatch):
    intent, _ = _read(monkeypatch, "it's cold outside, something warm")
    assert not intent.get("served")


def _dish(uid, name, category, price, spice):
    return {
        "dish_id": uid,
        "name": name,
        "category": category,
        "price_pkr": price,
        "taste_profile": {"spice": spice},
        "macros": {"calories": 500, "protein_g": 25, "carbs_g": 55, "fat_g": 18},
        "nutrition_confidence": "medium",
        "price_status": "trusted",
    }


POOL = [
    _dish("a", "Crispy Fried Egg Plant", "continental_upscale", 1399, 0.8),
    _dish("b", "Wing Bite", "continental_upscale", 1200, 0.8),
    _dish("c", "Caesar Salad", "continental_upscale", 1100, 0.0),
    _dish("d", "Spicy Kani Salad", "chinese_asian", 1395, 0.8),
    _dish("e", "Kimchi Salad Beef", "chinese_asian", 1599, 0.7),
]


def test_cold_spicy_dishes_in_another_cuisine_are_offered_as_a_switch():
    from tier_2.trade_offs import applied, options

    intent = {
        "raw_input": "cold and spicy continental",
        "mood_vector": {"spice": 0.9},
        "preferred_category": "continental_upscale",
        "served": "cold",
        "budget_max_pkr": 2000.0,
    }
    offers = {o["id"]: o for o in options(POOL, intent, {})}
    switch = offers["cuisine:continental_upscale"]
    assert switch["label"] == "Try Chinese or Asian instead"
    assert switch["dish"]["name"] == "Spicy Kani Salad"
    assert switch["count"] == 2
    assert switch["then"].startswith("Switching to Chinese or Asian")
    # Choosing it searches that cuisine, so the pick is the one the option named
    changed = applied(intent, switch["change"])
    assert changed["preferred_category"] == "chinese_asian"
    assert [a.id for a in asking.asks_of(changed)][-2:] == ["cuisine:chinese_asian", "served:cold"]
    # ...and giving up "cold" keeps the cuisine
    assert offers["served:cold"]["label"] == "Forget “served cold”"


def test_the_walkthrough_says_how_cold_was_found_and_what_it_cant_do():
    from ui.walkthrough import steps

    evaluation = {
        "source_intent": {"raw_input": "something cold, open now", "served": "cold"},
        "trace": [
            {"step": "query", "count": 1840},
            {"step": "served_cold", "relaxed": False, "count": 75},
        ],
    }
    said = [s["text"] for s in steps(evaluation, None, {})]
    assert any("served cold" in s for s in said if s.startswith("I read that as")), said
    assert any("cold dishes by name" in s and "75" in s for s in said), said
    assert any("opening hours" in s for s in said), said


def test_in_the_real_graph_cold_and_spicy_finds_cold_spicy_dishes():
    try:
        from accounts.store import get_driver

        get_driver().verify_connectivity()
    except Exception:
        pytest.skip("Neo4j isn't running")
    from tier_1.symbolic_anchoring import run_anchoring_pipeline

    found = run_anchoring_pipeline(
        {"raw_input": "cold and spicy", "served": "cold", "mood_vector": {"spice": 0.9}}
    )
    names = [c["name"] for c in found["safe_candidates"]]
    assert len(names) >= 3 and all(served_cold(n) for n in names), names


# ── A food named in Urdu ("tamatar") ────────────────────────────────────────
def test_an_urdu_food_word_is_searched_as_the_ingredient(monkeypatch):
    from api import pipeline

    monkeypatch.setattr(pipeline, "_names_a_dish", lambda term: False)
    intent, _ = _read(monkeypatch, "tamatar", {"preferred_category": "tamatar"})
    assert intent["preferred_category"] == "tomato" and intent["food_said_as"] == "tamatar"
    intent, _ = _read(monkeypatch, "murghi", {"preferred_category": "murghi"})
    assert intent["preferred_category"] == "chicken"


def test_a_word_that_names_dishes_is_searched_as_said(monkeypatch):
    from api import pipeline

    monkeypatch.setattr(pipeline, "_names_a_dish", lambda term: term == "salmon")
    intent, _ = _read(monkeypatch, "salmon", {"preferred_category": "salmon"})
    assert intent["preferred_category"] == "salmon" and not intent.get("food_said_as")


def test_the_walkthrough_says_what_the_word_was_read_as():
    from ui.walkthrough import steps

    intent = {"raw_input": "tamatar", "preferred_category": "tomato", "food_said_as": "tamatar"}
    said = [s["text"] for s in steps({"source_intent": intent}, None, {})]
    assert "I read that as: tomato (you said “tamatar”)." in said, said
