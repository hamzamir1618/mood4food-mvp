"""
Rules carry from one request to the next until Start over (dialogue/memory.py).

The examiner's run found the one failure that could hurt someone: "I'm allergic to peanuts",
then "give me kung pao chicken", served peanuts, because typed text always started afresh.
"""

import fakeredis
import pytest

from dialogue import memory
from tests.chat_double import client, pick_after
from tier_1 import query_words


@pytest.fixture
def redis(monkeypatch):
    fake = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("tier_1.contracts.session_store.get_redis", lambda: fake)
    return fake


def test_an_allergy_said_once_holds_for_the_next_request(redis):
    memory.carry("s", {"raw_input": "I'm allergic to peanuts", "allergens_pruned": ["nuts"]})
    later = memory.carry("s", {"raw_input": "give me kung pao chicken", "allergens_pruned": []})
    assert later["allergens_pruned"] == ["nuts"]
    assert later["remembered"] == ["no nuts"]


def test_a_diet_said_once_holds_and_carrying_only_adds(redis):
    memory.carry("s", {"raw_input": "I'm vegetarian", "is_vegetarian": True})
    later = memory.carry("s", {"raw_input": "a beef burger", "is_vegetarian": False})
    assert later["is_vegetarian"] is True
    assert later["remembered"] == ["vegetarian"]


def test_a_rule_said_again_is_not_called_remembered(redis):
    memory.carry("s", {"raw_input": "no nuts", "allergens_pruned": ["nuts"]})
    again = memory.carry("s", {"raw_input": "no nuts please", "allergens_pruned": ["nuts"]})
    assert again["remembered"] == []


@pytest.mark.parametrize(
    "text, kept",
    [
        ("onions are fine now", ["nuts"]),
        ("forget the onion thing", ["nuts"]),
        ("I can eat nuts", ["onion"]),
        ("peanuts are fine now", ["onion"]),
        ("the price is fine", ["nuts", "onion"]),  # drops nothing that wasn't kept
    ],
)
def test_the_person_can_take_a_rule_back(redis, text, kept):
    memory.carry("s", {"raw_input": "no onion, no nuts", "allergens_pruned": ["nuts", "onion"]})
    later = memory.carry("s", {"raw_input": text, "allergens_pruned": []})
    assert later["allergens_pruned"] == kept


def test_a_diet_can_be_taken_back(redis):
    memory.carry("s", {"raw_input": "I'm vegetarian", "is_vegetarian": True})
    later = memory.carry("s", {"raw_input": "I'm not vegetarian any more, beef burger"})
    assert later["is_vegetarian"] is False
    assert query_words.dropped_rules("no longer vegan")["diets"] == ["vegan"]


def test_forget_clears_everything(redis):
    memory.carry("s", {"raw_input": "", "allergens_pruned": ["nuts"], "is_halal": True})
    memory.forget("s")
    assert memory.summary("s") == []


def test_through_chat_the_second_request_keeps_the_first_ones_allergy(monkeypatch):
    chat = client(
        monkeypatch,
        {"I'm allergic to peanuts": {"allergens_pruned": ["nuts"]}, "something spicy": {}},
    )
    first = pick_after(chat, "I'm allergic to peanuts")
    assert "no nuts" in first["remembered"]  # and "no peanuts", read from the words
    second = pick_after(chat, "something spicy")
    assert "nuts" in chat.seen[-1]["allergens_pruned"]
    assert "nuts" not in (second["recommendation"]["winning_dish"].get("allergens") or [])
    walk = next(
        b for b in second["recommendation"]["layout"]["blocks"] if b["type"] == "walkthrough"
    )
    assert any("You told me earlier: no nuts" in s["text"] for s in walk["props"]["steps"])


def test_start_over_forgets_the_rules_and_the_pick(monkeypatch):
    chat = client(monkeypatch, {"I'm vegetarian": {"is_vegetarian": True}})
    pick_after(chat, "I'm vegetarian")
    assert chat.get("/chat/remembered").json() == {"remembered": ["vegetarian"]}
    assert chat.post("/chat/reset").json() == {"remembered": []}
    # Nothing typed next follows on from the old pick: it is read as a request of its own
    pick_after(chat, "same but sweet")
    assert chat.seen[-1]["raw_input"] == "same but sweet"
    assert chat.seen[-1]["is_vegetarian"] is False
    assert chat.get("/chat/remembered").json() == {"remembered": []}


def _graph():
    try:
        from accounts.store import get_driver

        driver = get_driver()
        driver.verify_connectivity()
        return driver
    except Exception:
        pytest.skip("Neo4j isn't running")


def test_in_the_real_graph_a_dish_the_rules_rule_out_is_said_so():
    """Every kung pao chicken has nuts: the reply says the rules ruled it out, not that it
    isn't on the menus, and nothing with nuts is offered."""
    _graph()
    from tier_1.symbolic_anchoring import run_anchoring_pipeline

    found = run_anchoring_pipeline(
        {
            "raw_input": "kung pao chicken",
            "allergens_pruned": ["nuts"],
            "preferred_category": "kung pao chicken",
            "mood_vector": {},
        }
    )
    assert any(r.get("reason") == "ruled_out" for r in found["relaxations"])
    assert "Every kung pao chicken on the menus has something you've ruled out" in found["message"]
    for dish in found["safe_candidates"]:
        assert "nuts" not in (dish.get("allergens") or []), dish["name"]
        assert "kung pao" not in dish["name"].lower(), dish["name"]
