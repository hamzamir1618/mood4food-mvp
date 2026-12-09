"""
Two asks that pull against each other are said plainly, with the side kept, and "surprise me"
draws from the top few rather than giving the same dish every time.
"""

import random

import pytest

from tier_1 import query_words
from tier_1.contracts.schemas import GroundedIntent
from tier_2.consensus_manager import SURPRISE_FROM, surprise, surprises


@pytest.mark.parametrize(
    "text, ids",
    [
        ("cheap but the most expensive thing you have", ["price"]),
        ("healthy deep-fried snack", ["fried"]),
        ("not spicy but hot", ["spice"]),
        ("I'm diabetic, gulab jamun please", ["sugar"]),
        ("it's so hot outside, something not spicy", []),  # the weather, not the food
        ("something cheap and healthy", []),
        ("healthy, nothing fried", []),
    ],
)
def test_pairs_that_pull_apart_are_found(text, ids):
    assert [t["id"] for t in query_words.opposites(text)] == ids


def _read(monkeypatch, text, intent=None):
    from api import pipeline

    monkeypatch.setattr(
        "tier_1.multi_modal_ingestion.run_ingestion_pipeline",
        lambda **k: {**GroundedIntent().model_dump(), "raw_input": text, **(intent or {})},
    )
    monkeypatch.setattr(pipeline, "_known_areas", lambda: [])
    return pipeline.read_request(text)[0]


def test_not_spicy_but_hot_reads_hot_as_served_hot(monkeypatch):
    intent = _read(monkeypatch, "not spicy but hot", {"mood_vector": {"spice": 0.9}})
    assert intent["mood_vector"]["spice"] == 0.0
    assert intent["tensions"][0]["id"] == "spice"


def test_the_tension_is_said_in_the_notice_and_the_walkthrough(monkeypatch):
    from tier_1.symbolic_anchoring import relaxation_sentence
    from ui.walkthrough import steps

    intent = _read(monkeypatch, "I'm diabetic, gulab jamun please")
    assert "I can't judge what's safe for diabetes" in relaxation_sentence([], "", intent)
    said = [s["text"] for s in steps({"source_intent": intent}, None, {})]
    assert any("diabetes" in s for s in said)


def test_surprise_me_applies_only_when_nothing_else_is_asked():
    assert surprises({"raw_input": "surprise me", "surprise": True})
    assert not surprises(
        {
            "raw_input": "surprise me, something spicy",
            "surprise": True,
            "mood_vector": {"spice": 0.9},
        }
    )
    assert not surprises({"raw_input": "something spicy"})


def test_surprise_draws_from_the_top_few():
    ranked = [
        {"name": f"Dish {i}", "restaurant_name": f"R{i}", "u_total": 1 - i / 10} for i in range(9)
    ]
    random.seed(4)
    winners = {
        surprise({"ranked": ranked, "winner": ranked[0]})["winner"]["name"] for _ in range(40)
    }
    assert len(winners) > 1
    assert winners <= {f"Dish {i}" for i in range(SURPRISE_FROM)}
