"""
"i need chai and cake rusk": chai found every tea with "tea" in its name, and a Peach Iced Tea
won; the cake rusk was dropped without a word. Chai is now hot milk tea, and the other thing
named alongside a drink is said, with whether any menu has it.
"""

import re

import pytest

from tier_1.contracts.schemas import GroundedIntent
from tier_1.symbolic_anchoring import also_asked_sentence, name_pattern


def _java_like(pattern: str) -> re.Pattern:
    # Cypher's =~ is a Java regex on the whole lower-cased name; Python reads this one the same
    return re.compile(pattern.replace(r"\Q", "").replace(r"\E", ""))


@pytest.mark.parametrize(
    "name", ["karak chai", "doodh patti", "regular tea", "cardamom tea", "karak chaye", "tea"]
)
def test_chai_is_hot_milk_tea(name):
    assert _java_like(name_pattern("chai")).fullmatch(name)


@pytest.mark.parametrize(
    "name", ["peach iced tea", "lemon ice tea", "green tea", "black tea", "hibiscus tea"]
)
def test_chai_is_not_an_iced_fruit_green_or_black_tea(name):
    assert not _java_like(name_pattern("chai")).fullmatch(name)


def test_tea_on_its_own_still_finds_every_tea():
    assert _java_like(name_pattern("tea")).fullmatch("peach iced tea")


def _read(monkeypatch, text, intent, on_menus):
    from api import pipeline

    monkeypatch.setattr(
        "tier_1.multi_modal_ingestion.run_ingestion_pipeline",
        lambda **k: {**GroundedIntent().model_dump(), "raw_input": text, **intent},
    )
    monkeypatch.setattr(pipeline, "_known_areas", lambda: [])
    monkeypatch.setattr(pipeline, "_names_a_dish", lambda term: term in on_menus)
    return pipeline.read_request(text)[0]


def test_what_a_drink_is_asked_for_with_is_said(monkeypatch):
    intent = _read(
        monkeypatch, "i need chai and cake rusk", {"preferred_category": "chai"}, {"cake"}
    )
    assert intent["also_asked"] == {
        "words": "cake rusk",
        "drink": "chai",
        "found": False,
        "near": "cake",
    }
    assert also_asked_sentence(intent) == (
        "You also asked for cake rusk, but none of the menus I hold has it (they do have cakes), "
        "so I went with the chai."
    )


def test_a_second_thing_on_the_menus_is_offered_on_its_own(monkeypatch):
    intent = _read(monkeypatch, "chai with samosa", {"preferred_category": "chai"}, {"samosa"})
    said = also_asked_sentence(intent)
    assert said.startswith("You also asked for samosa. I pick one thing at a time")


def test_a_drink_on_its_own_says_nothing_more(monkeypatch):
    intent = _read(monkeypatch, "i need some chai please", {"preferred_category": "chai"}, set())
    assert not intent.get("also_asked") and also_asked_sentence(intent) == ""


def test_the_walkthrough_says_it_too():
    from ui.walkthrough import steps

    intent = {
        "raw_input": "i need chai and cake rusk",
        "preferred_category": "chai",
        "also_asked": {"words": "cake rusk", "drink": "chai", "found": False, "near": None},
    }
    said = [s["text"] for s in steps({"source_intent": intent}, None, {})]
    expected = (
        "You also asked for cake rusk, but none of the menus I hold has it, so I went with the "
        "chai."
    )
    assert expected in said, said


def test_chai_is_searched_as_chai_not_converted_to_tea(monkeypatch):
    intent = _read(monkeypatch, "karak chai", {"preferred_category": "chai"}, set())
    assert intent["preferred_category"] == "chai"
