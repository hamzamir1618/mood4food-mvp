"""
A requested dish or drink is found by whole words in the dish's name, in the real graph.

A substring match read "tea" inside "steamed" and "steak", so "doodh patti" (read as tea) put
Steamed Rice on top. Drinks are picked only when one is asked for by name. These run the real
Cypher against the local Neo4j, because the pattern is a Java regex Python can't check.
"""

import pytest

from tier_1.symbolic_anchoring import DRINK_NAMES, query_safe_candidates


def _graph():
    try:
        from accounts.store import get_driver

        driver = get_driver()
        driver.verify_connectivity()
        return driver
    except Exception:
        pytest.skip("Neo4j isn't running")


def _found(term: str) -> list[dict]:
    return query_safe_candidates([], 999999, term, driver=_graph())


def test_a_word_inside_another_word_is_not_a_match():
    names = [c["name"].lower() for c in _found("tea")]
    assert names, "nothing found for tea"
    assert not any("steamed" in n or "steak" in n for n in names), names


def test_asking_for_tea_by_any_of_its_names_finds_tea():
    for term in ("tea", "chai", "doodh patti"):
        found = _found(term)
        assert any("chai" in c["name"].lower() or "patti" in c["name"].lower() for c in found)
    # Beyond the drinks, only a dish that comes with tea (a breakfast set lists it).
    for c in _found("tea"):
        assert c["category"] == "beverages" or "tea" in (c.get("ingredients") or []), c["name"]


def test_a_drink_is_never_picked_unless_it_was_asked_for():
    assert not any(c["category"] == "beverages" for c in _found(""))
    assert not any(c["category"] == "beverages" for c in _found("biryani"))


def test_a_dish_is_still_found_by_its_name_and_its_plural():
    assert any("biryani" in c["name"].lower() for c in _found("biryani"))
    assert any("wings" in c["name"].lower() for c in _found("wing"))
    # "egg" isn't "eggplant" or "veggie"
    assert not any("eggplant" in c["name"].lower() for c in _found("egg"))


def test_a_drink_named_in_the_words_is_read_when_the_extractor_names_nothing(monkeypatch):
    """Groq sometimes leaves the category empty for "doodh patti"; "doodh" alone read as milk."""
    import tier_1.multi_modal_ingestion as ingestion
    from api.pipeline import read_request

    read = {"as": None}

    def groq(raw_input=None, **_):
        return {"raw_input": raw_input, "preferred_category": read["as"], "allergens_pruned": []}

    def category(text: str, read_as: str | None) -> str:
        read["as"] = read_as
        return read_request(text)[0]["preferred_category"]

    monkeypatch.setattr(ingestion, "run_ingestion_pipeline", groq)
    # Every reading Groq gave "doodh patti" in testing ends in a tea
    for read_as in (None, "tea", "doodh patti", "milk tea", "doodh", "milk"):
        assert category("doodh patti", read_as) in DRINK_NAMES["doodh patti"], read_as
    assert category("a cup of karak chai", None) in ("karak", "chai")
    assert category("no chai, biryani", None) != "chai"
    for read_as in (None, "mango", "mango lassi"):
        assert category("mango lassi", read_as) in ("mango lassi", "lassi"), read_as
    assert category("strawberry shake", None) == "shake"
    # A dish they did say stays what they asked for
    assert category("karahi and chai", "karahi") == "karahi"


def test_named_drink_reads_whole_words_only():
    from tier_1.symbolic_anchoring import named_drink

    assert named_drink("doodh patti") == "doodh patti"
    assert named_drink("cold coffee") == "coffee"
    assert named_drink("steamed rice") is None
    assert named_drink("team lunch") is None


def test_a_named_drink_with_few_matches_stays_a_drink():
    """'mango lassi' matches two drinks; relaxing to every dish picked a pulao."""
    from tier_1.symbolic_anchoring import run_anchoring_pipeline

    _graph()
    for asked, word in (("mango lassi", "lassi"), ("rose lassi", "lassi")):
        out = run_anchoring_pipeline({"preferred_category": asked, "raw_input": asked})
        names = [c["name"].lower() for c in out["safe_candidates"]]
        assert names and all(word in n for n in names), (asked, names[:5])
