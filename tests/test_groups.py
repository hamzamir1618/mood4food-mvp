"""
A party's food and a party's budget. "Dinner for 4 under 5000" was given one Rs 4,795 plate.
"""

import pytest

from dialogue.manager import party_line
from dialogue.pool import candidates_under
from dialogue.questions import stated_party_size
from dialogue.state import Adjustments
from tests.chat_double import client, pick_after
from tier_2.scoring import _cost, group_total, orders

PLATE = {"price_pkr": 1500.0, "serves_min": 1, "serves_max": 1}
PLATTER = {"price_pkr": 4000.0, "serves_min": 4, "serves_max": 4}


@pytest.mark.parametrize(
    "text, party",
    [
        ("dinner for 4 under 5000", 4),
        ("mehmaan aa rahe hain, 6 log, budget 8000", 6),
        ("5 afraad ke liye", 5),
        ("3 bande", 3),
        ("something spicy", None),
    ],
)
def test_the_party_is_read_from_the_words(text, party):
    assert stated_party_size(text) == party


def test_a_plate_for_one_is_ordered_once_per_person_and_a_platter_is_shared():
    assert orders(PLATE, 4) == 4 and group_total(PLATE, 4) == 6000
    assert orders(PLATTER, 4) == 1 and group_total(PLATTER, 4) == 4000
    assert orders(PLATTER, 6) == 2
    assert _cost(PLATE, 1) == (1500.0, 1500.0, 1.0)
    assert _cost(PLATTER, 4)[1] == 1000.0


def test_the_budget_is_what_the_table_pays():
    pool = [{**PLATE, "dish_id": "plate"}, {**PLATTER, "dish_id": "platter"}]
    kept, _, _ = candidates_under(
        pool, {"budget_max_pkr": 5000.0}, {"party_size": 4}, Adjustments()
    )
    assert [c["dish_id"] for c in kept] == ["platter"]
    alone, _, _ = candidates_under(pool, {"budget_max_pkr": 5000.0}, {}, Adjustments())
    assert len(alone) == 2


def test_the_pick_says_what_to_order():
    assert party_line(PLATE, 4) == "For 4: order 4 of these, Rs 6,000 in all."
    assert party_line(PLATTER, 4) == "For 4: one of these is enough, Rs 4,000 in all."
    assert party_line(PLATE, 1) is None


def test_through_chat_dinner_for_four_fits_the_table_budget(monkeypatch):
    chat = client(monkeypatch, {"dinner for 4 under 5000": {"budget_max_pkr": 5000.0}})
    reply = pick_after(chat, "dinner for 4 under 5000")
    dish = reply["recommendation"]["winning_dish"]
    assert group_total(dish, 4) <= 5000
    assert "For 4:" in (reply["reply"] or "")
