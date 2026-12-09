"""
Taste corrections read off a dish's name, shared by the dataset build (pipeline/build_dataset.py)
and the app (tier_1/symbolic_anchoring.py), so the two can't drift apart.

"Hot" in a name is sometimes the temperature: Hot Gulab Jamun, Hot Chocolate, a hot latte, beef
on a hot plate. The taste pass read them all as spicy (0.6), so "something spicy" could be
answered with a hot chocolate. A drink, a sweet or a hot plate with no chilli among its
ingredients and nothing else in its name that says heat is not spicy.
"""

import re

_HOT = re.compile(r"\bhot\b", re.I)
_HEAT_SAID = re.compile(
    r"spic|chil|sour|szechuan|schezwan|sauce|fire|piccante|jalape|peri|wings|nashville", re.I
)
_HOT_PLATE = re.compile(r"\bhot\s+plate\b", re.I)
_CHILLI = ("green chilli", "chilli sauce")


def served_hot(name: str, category: str, ingredients: list[str] | None) -> bool:
    """Whether "hot" in this dish's name is its temperature, not its spice."""
    name = name or ""
    if not _HOT.search(name) or _HEAT_SAID.search(name):
        return False
    if any(i in _CHILLI for i in ingredients or []):
        return False
    return category in ("beverages", "cafe_bakery") or bool(_HOT_PLATE.search(name))
