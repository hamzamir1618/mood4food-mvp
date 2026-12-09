"""
Places named in a request (tier_1/places.py, api/pipeline._place). "Near Blue Area" and "in
Lahore" were ignored in silence, and "blue" was searched for by meaning.
"""

import pytest

from tier_1 import places
from tier_1.context_search import context_words
from tier_1.contracts.schemas import GroundedIntent
from tier_1.symbolic_anchoring import relaxation_sentence


def test_an_islamabad_place_is_found_with_its_point():
    here = places.landmark("cheap desi lunch near Blue Area")
    assert here["label"] == "Blue Area" and 33.6 < here["lat"] < 33.8
    assert places.landmark("near centaurus")["label"] == "Centaurus"
    assert places.landmark("something in G-6")["label"] == "G-6"
    assert places.landmark("something spicy") is None


def test_another_city_is_found_and_a_sector_without_a_point_is_named():
    assert places.city("best restaurant in Lahore") == "Lahore"
    assert places.city("something spicy") is None
    assert places.landmark("in F-9") is None and places.sector_named("in F-9") == "F-9"


def test_place_words_are_not_searched_by_meaning():
    assert "blue" not in context_words("cheap desi lunch near Blue Area")


def _read(monkeypatch, text, intent=None):
    from api import pipeline

    monkeypatch.setattr(
        "tier_1.multi_modal_ingestion.run_ingestion_pipeline",
        lambda **k: {**GroundedIntent().model_dump(), "raw_input": text, **(intent or {})},
    )
    monkeypatch.setattr(pipeline, "_known_areas", lambda: [])
    return pipeline.read_request(text)


def test_a_meal_word_is_not_the_category_and_the_cuisine_is(monkeypatch):
    intent, location = _read(
        monkeypatch, "cheap desi lunch near Blue Area", {"preferred_category": "lunch"}
    )
    assert intent["preferred_category"] == "desi_traditional"
    assert location["label"] == "Blue Area"
    assert intent["place"] == {"kind": "landmark", "name": "Blue Area"}


def test_a_city_the_menus_dont_cover_is_said(monkeypatch):
    intent, location = _read(monkeypatch, "best restaurant in Lahore")
    assert location is None and intent["place"] == {"kind": "city", "name": "Lahore"}
    said = relaxation_sentence([], "", intent)
    assert "I only know Islamabad menus" in said and "Lahore" in said


def test_a_sector_with_no_point_is_said(monkeypatch):
    intent, location = _read(monkeypatch, "biryani in F-9")
    assert location is None
    assert "I don't know where F-9 is" in relaxation_sentence([], "", intent)


@pytest.mark.parametrize("text", ["near Blue Area", "in Lahore", "in F-9"])
def test_the_walkthrough_says_where_it_measured_from(monkeypatch, text):
    from ui.walkthrough import steps

    intent, _ = _read(monkeypatch, text)
    said = [s["text"] for s in steps({"source_intent": intent}, None, {})]
    assert any(intent["place"]["name"] in s for s in said), said
