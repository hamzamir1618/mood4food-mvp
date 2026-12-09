"""
Typed text that changes the request on screen (dialogue/followup.py). In the examiner's run
"same but in G-9" started over, and "ok what if I go to 4000" was refused as not about food.
"""

import fakeredis
import pytest

from dialogue import critiques, followup
from dialogue.pool import allows
from dialogue.state import Adjustments
from tests.chat_double import client, pick_after, say


@pytest.mark.parametrize(
    "text",
    [
        "same but in G-9",
        "ok what if I go to 4000",
        "and make it vegetarian",
        "what about something sweet",
        "actually under 1000",
        "cheaper",
        "a bit spicier",
    ],
)
def test_these_read_as_follow_ups(text):
    assert followup.is_followup(text)


@pytest.mark.parametrize(
    "text", ["something spicy", "something healthy", "chicken karahi for two", "so hungry"]
)
def test_these_are_requests_of_their_own(text):
    assert not followup.is_followup(text)


def test_the_change_drops_the_words_that_only_make_it_a_follow_up():
    assert followup.the_change("same but in G-9") == "in G-9"
    assert followup.the_change("ok what if I go to 4000") == "I go to 4000"
    assert followup.the_change("something spicy") == "something spicy"


@pytest.fixture
def redis(monkeypatch):
    fake = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("tier_1.contracts.session_store.get_redis", lambda: fake)


HELD = {
    "raw_input": "spicy chicken under 800, no nuts",
    "budget_max_pkr": 800.0,
    "preferred_category": "chicken",
    "mood_vector": {"spice": 0.9},
    "allergens_pruned": ["nuts"],
    "is_halal": True,
    "set_aside": ["budget"],
}


def test_what_the_follow_up_states_replaces_and_the_rest_is_kept(redis):
    merged = followup.merged("s", HELD, {"budget_max_pkr": 4000.0}, "what if I go to 4000")
    assert merged["budget_max_pkr"] == 4000.0
    assert merged["preferred_category"] == "chicken"
    assert merged["mood_vector"] == {"spice": 0.9}
    assert merged["allergens_pruned"] == ["nuts"] and merged["is_halal"]
    assert merged["then_said"] == ["what if I go to 4000"]
    assert merged["raw_input"] == HELD["raw_input"]
    assert "budget" not in merged["set_aside"]  # a new limit is asked for again


def test_a_follow_up_adds_rules_and_can_take_one_back(redis):
    more = followup.merged("s", HELD, {"is_vegetarian": True}, "and make it vegetarian")
    assert more["is_vegetarian"] and more["allergens_pruned"] == ["nuts"]
    fewer = followup.merged("s", HELD, {}, "same but nuts are fine now")
    assert fewer["allergens_pruned"] == []


def test_fancier_is_a_refinement_the_other_way_from_cheaper():
    assert critiques.parse("something fancier") == "fancier"
    assert critiques.parse("less expensive") == "cheaper"
    change = critiques.adjustment("fancier", {"price_pkr": 900.0}, {})
    adj = Adjustments().merged(change)
    assert not allows(adj, {"price_pkr": 800.0}) and allows(adj, {"price_pkr": 1200.0})


INTENTS = {
    "spicy desi food under 2000": {
        "mood_vector": {"spice": 0.9},
        "preferred_category": "desi",
        "budget_max_pkr": 2000.0,
    },
    "I go to 4000": {"budget_max_pkr": 4000.0},
}


def test_through_chat_a_follow_up_keeps_the_request_and_changes_one_thing(monkeypatch):
    chat = client(monkeypatch, INTENTS)
    pick_after(chat, "spicy desi food under 2000")
    reply = say(chat, text="ok what if I go to 4000", new=True)
    assert reply["type"] == "recommendation"  # never "not about food"
    used = chat.seen[-1]
    assert used["budget_max_pkr"] == 4000.0
    assert used["preferred_category"] == "desi"
    assert used["then_said"] == ["ok what if I go to 4000"]
    walk = next(
        b for b in reply["recommendation"]["layout"]["blocks"] if b["type"] == "walkthrough"
    )
    assert any(
        "Then you said “ok what if I go to 4000”" in s["text"] for s in walk["props"]["steps"]
    )


def test_through_chat_a_bare_cheaper_refines_without_a_new_search(monkeypatch):
    chat = client(monkeypatch, INTENTS)
    first = pick_after(chat, "spicy desi food under 2000")
    searches = len(chat.seen)
    reply = say(chat, text="cheaper", new=True)
    assert len(chat.seen) == searches
    before = first["recommendation"]["winning_dish"]["price_pkr"]
    assert reply["recommendation"]["winning_dish"]["price_pkr"] < before


def test_without_a_pick_on_screen_a_follow_up_is_just_a_request(monkeypatch):
    chat = client(monkeypatch, INTENTS)
    pick_after(chat, "same but spicy")
    assert chat.seen[-1]["raw_input"] == "same but spicy"


def test_taking_a_rule_back_is_a_follow_up_that_asks_for_nothing_new(monkeypatch):
    chat = client(monkeypatch, {"something sweet, no onion": {"allergens_pruned": ["onion"]}})
    pick_after(chat, "something sweet, no onion")
    assert followup.the_change("forget the onion thing, onions are fine now") == ""
    reply = say(chat, text="forget the onion thing, onions are fine now", new=True)
    assert reply["type"] == "recommendation"
    used = chat.seen[-1]
    assert used["raw_input"] == "something sweet, no onion"  # the request it follows
    assert "onion" not in used["allergens_pruned"]
    assert not used.get("preferred_category")  # not read as a request for onions


def test_a_budget_answered_to_a_question_is_kept_by_a_follow_up(monkeypatch):
    chat = client(monkeypatch, {"make it spicy": {"mood_vector": {"spice": 0.9}}})
    reply = say(chat, text="I'm hungry", new=True)
    answered = []
    while reply["type"] == "question":
        question = reply["question"]
        chip = next((c for c in question["chips"] if "Rs" in c["label"]), question["chips"][0])
        answered.append(chip["label"])
        reply = say(chat, answer={"question": question["id"], "value": chip["value"]})
    if not any("Rs" in a for a in answered):
        pytest.skip("no budget question was asked of this pool")
    say(chat, text="actually make it spicy", new=True)
    used = chat.seen[-1]
    assert used["mood_vector"]["spice"] == 0.9
    assert used["budget_max_pkr"]  # the answered limit, kept


def test_a_word_asked_twice_is_said_once():
    from tier_1.asks import Ask, phrase

    asks = [
        Ask("cuisine:pizza", "cuisine", "pizza", "pizza"),
        Ask("dish:pizza", "dish", "pizza", "pizza"),
    ]
    assert phrase(asks) == "pizza"
