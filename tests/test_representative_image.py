"""
The stock photo a dish is shown with. Calls the real function: an earlier check re-implemented
the regex instead, passed, and missed that the real one had been corrupted into matching nothing.
"""

import pytest

from tier_1.photo_credits import COMMONS, commons, photo_credit
from tier_1.symbolic_anchoring import CATEGORY_PHOTOS, KEYWORD_PHOTOS, representative_image


def _photo_for(*words):
    return next(url for keys, url in KEYWORD_PHOTOS if set(words) <= set(keys))


BREAD = _photo_for("paratha")
COFFEE = _photo_for("coffee")
KEBAB = _photo_for("seekh")
DONUT = _photo_for("donut")
BIRYANI = _photo_for("biryani")
FRIED_RICE = _photo_for("fried rice")
DUMPLINGS = _photo_for("dumpling")
WINGS = _photo_for("wing")
FISH = _photo_for("grilled fish")
SANDWICH = _photo_for("sandwich")
SAMOSA = _photo_for("samosa")
SPRING_ROLL = _photo_for("spring roll")
FRIES = _photo_for("fries")
CURRY = _photo_for("karahi")
TIKKA = _photo_for("tikka")
CHAI = _photo_for("chai")
SUSHI = _photo_for("sushi")
STIR_FRY = _photo_for("manchurian")
STEAK = _photo_for("steak")


@pytest.mark.parametrize(
    "name, category, expected",
    [
        ("Aloo Paratha", "cafe_bakery", BREAD),
        ("Seekh Kababs", "desi_traditional", KEBAB),  # plurals still match
        ("Iced Coffee", "beverages", COFFEE),
        ("Chocolate Donut", "cafe_bakery", DONUT),
        ("Chicken Biryani", "desi_traditional", BIRYANI),
        ("Egg Fried Rice", "chinese_asian", FRIED_RICE),
        ("Korean Dumpling", "chinese_asian", DUMPLINGS),
        ("Honey Glazed Wings", "chinese_asian", WINGS),
        ("Grilled Fish", "continental_upscale", FISH),
        ("Club Sandwich", "fast_food", SANDWICH),
        ("Spring Rolls", "chinese_asian", SPRING_ROLL),  # not shawarma wrap, not samosa
        ("Sushi Roll", "chinese_asian", SUSHI),  # not shawarma wrap
        ("Chicken Manchurian with Rice", "chinese_asian", STIR_FRY),  # main before side
        ("Chicken Tikka Masala", "desi_traditional", CURRY),  # a curry, not tikka pieces
        ("Malai Boti", "desi_traditional", TIKKA),
        ("Masala Chai", "beverages", CHAI),  # tea, not a curry
    ],
)
def test_a_dish_is_shown_as_what_its_name_says(name, category, expected):
    assert representative_image(name, category) == expected


@pytest.mark.parametrize(
    "name, category, expected",
    [
        ("Dawat Platter", "desi_traditional", ""),  # "platter" contains "latte"
        ("Chicken Steak", "continental_upscale", STEAK),  # "steak" contains "tea"
        ("Steamed White Rice", "chinese_asian", commons("plain_rice")),  # "steamed": "tea"
    ],
)
def test_a_word_inside_another_word_is_not_a_match(name, category, expected):
    assert representative_image(name, category) != COFFEE
    assert representative_image(name, category) == expected


def test_a_mixed_category_gets_no_photo_rather_than_a_wrong_one():
    # Café & bakery holds cakes, parathas and full breakfasts; one photo can't be honest for all.
    assert representative_image("Breakfast For 4 Persons", "cafe_bakery") == ""
    assert representative_image("Aloo Paratha", "cafe_bakery") != DONUT


def test_the_patterns_hold_no_control_characters():
    # A shell heredoc once turned the regex's word boundaries into backspace characters.
    from tier_1 import symbolic_anchoring

    for pattern, _ in symbolic_anchoring._KEYWORD_PATTERNS:
        assert "\x08" not in pattern.pattern
        assert r"\b" in pattern.pattern


def test_a_side_never_chooses_the_meals_photo():
    # The side is what the photo would show, and it isn't the dish.
    assert representative_image("Chicken Broast With Fries", "fast_food") != FRIES
    assert representative_image("Chicken, Large Fries, 2 Drinks", "fast_food") == ""
    assert representative_image("Regular Fries", "fast_food") == FRIES
    assert representative_image("Kung Pao Chicken With Egg Fried Rice", "chinese_asian") == STIR_FRY


def test_only_a_category_of_one_kind_of_dish_has_a_photo():
    # One photo per category put a steak on cordon bleu and a curry on mantu dumplings.
    assert set(CATEGORY_PHOTOS) == {"pizza"}
    assert representative_image("Chicken Cordon Bleu", "continental_upscale") == ""
    assert representative_image("Mineral Water", "beverages") == ""
    assert representative_image("Diavola", "pizza") == CATEGORY_PHOTOS["pizza"]


@pytest.mark.parametrize(
    "name",
    ["Stir-Fried Prawns", "Hot Chocolate", "Chocolate Shake", "Chicken Shashlik", "Lamb Chops"],
)
def test_a_dish_with_no_honest_photo_gets_none_or_its_own(name):
    url = representative_image(name, "")
    assert url not in (_photo_for("fried prawn"), _photo_for("brownie"), KEBAB, STEAK)


def test_every_commons_photo_is_credited_and_others_are_not():
    for key in COMMONS:
        credit = photo_credit(commons(key))
        assert credit["text"].startswith("Photo: ") and "Wikimedia Commons" in credit["text"]
        assert credit["url"].startswith("https://commons.wikimedia.org/wiki/File:")
    assert photo_credit(STEAK) is None  # Unsplash: no credit needed
    assert photo_credit("") is None


def test_nan_is_naan():
    assert representative_image("Chaman Cheese Nan", "breads") == commons("naan")
    assert representative_image("Sada Nan", "") == commons("naan")
