"""
"Hot" in a name that is the temperature (pipeline/taste_rules.served_hot). Hot Gulab Jamun was
rated spicy, so it could answer "something spicy". The app corrects it as it reads the graph.
Also here: a request with emoji can't fail on a console that can't show them.
"""

import io

import pytest

from pipeline.taste_rules import served_hot


@pytest.mark.parametrize(
    "name, category, ingredients",
    [
        ("Hot Gulab Jamun", "cafe_bakery", ["wheat flour", "milk", "ghee", "sugar"]),
        ("Hot Chocolate", "beverages", ["milk", "chocolate"]),
        ("Hot Spanish Latte", "beverages", ["milk", "coffee"]),
        ("Sliced Beef In Hot Plate (Half)", "chinese_asian", ["beef", "garlic"]),
        ("Hot Plate Lobster", "continental_upscale", ["lobster", "butter"]),
    ],
)
def test_these_are_served_hot_not_spicy(name, category, ingredients):
    assert served_hot(name, category, ingredients)


@pytest.mark.parametrize(
    "name, category, ingredients",
    [
        ("Hot & Sour Soup", "chinese_asian", ["chicken", "vinegar"]),
        ("Hot And Spicy Braised Chicken", "chinese_asian", ["chicken", "chilli sauce"]),
        ("Chicken In Hot Garlic Sauce", "chinese_asian", ["chicken", "chilli sauce"]),
        ("Hot Chilies Chicken", "chinese_asian", ["chicken", "green chilli"]),
        ("Chef Hot Mezz Small", "other", []),  # unknown: left as the data has it
        ("Chicken Karahi", "desi_traditional", ["chicken"]),
    ],
)
def test_these_keep_their_spice(name, category, ingredients):
    assert not served_hot(name, category, ingredients)


def test_in_the_real_graph_hot_gulab_jamun_is_not_spicy():
    try:
        from accounts.store import get_driver

        driver = get_driver()
        driver.verify_connectivity()
    except Exception:
        pytest.skip("Neo4j isn't running")
    from tier_1.symbolic_anchoring import query_safe_candidates

    found = query_safe_candidates([], 999999, "gulab jamun", driver=driver)
    hot = [c for c in found if c["name"].lower().startswith("hot gulab jamun")]
    assert hot, [c["name"] for c in found]
    assert all(c["taste_profile"]["spice"] == 0.0 for c in hot)


def test_a_console_that_cant_show_emoji_never_fails_a_request():
    from orchestrator import never_fail_on_text

    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    with pytest.raises(UnicodeEncodeError):
        console.write("🍕🔥 under Rs. 800/-")
    never_fail_on_text(console)
    console.write("🍕🔥 under Rs. 800/-")  # no error now
    console.flush()
