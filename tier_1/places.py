"""
Places people name that aren't one of the restaurant areas (api/areas.py), so a request that
names one is measured from the right point, or told plainly that the app can't help there.

Before, "near Blue Area" and "in Lahore" were ignored in silence: the areas the app knew were
only the 15 that have restaurants in the dataset.

Coordinates: OpenStreetMap contributors, via Nominatim, looked up once on 2026-12-09 by
scripts/geocode_places.py (© OpenStreetMap contributors, ODbL). F-9 came back as the city's
centre, not the sector, so it is left out rather than guessed.
"""

import re

# Islamabad and Rawalpindi places: (name, spellings, (lat, lng))
LANDMARKS = (
    ("Blue Area", ("blue area", "jinnah avenue"), (33.72205, 73.07879)),
    ("Centaurus", ("centaurus",), (33.70756, 73.04914)),
    ("Jinnah Super", ("jinnah super", "jinnah market"), (33.72047, 73.05631)),
    ("Kohsar Market", ("kohsar",), (33.73565, 73.0783)),
    (
        "Super Market",
        ("super market", "supermarket", "f-6 markaz", "f6 markaz"),
        (33.72963, 73.07637),
    ),
    ("Aabpara", ("aabpara", "abpara"), (33.70696, 73.08723)),
    ("Faisal Mosque", ("faisal mosque", "faisal masjid"), (33.72999, 73.03734)),
    ("Daman-e-Koh", ("daman-e-koh", "daman e koh", "damn-e-koh"), (33.73928, 73.05561)),
    ("Pakistan Monument", ("pakistan monument",), (33.69341, 73.06832)),
    ("Lake View Park", ("lake view",), (33.71643, 73.1292)),
    ("Giga Mall", ("giga mall", "giga"), (33.5211, 73.15828)),
    ("Safa Gold Mall", ("safa gold", "safa mall"), (33.72053, 73.05551)),
    ("Rawalpindi", ("rawalpindi", "pindi"), (33.59154, 73.05372)),
    ("E-7", (), (33.72531, 73.04544)),
    ("E-11", (), (33.69512, 72.97242)),
    ("G-6", (), (33.71543, 73.08564)),
    ("G-8", (), (33.69668, 73.0509)),
    ("G-10", (), (33.67772, 73.0187)),
    ("H-8", (), (33.68031, 73.06205)),
    ("H-9", (), (33.67276, 73.04437)),
    ("I-9", (), (33.65755, 73.05556)),
    ("I-10", (), (33.64821, 73.03692)),
    ("D-12", (), (33.70181, 72.94862)),
)
# Cities the menus don't cover. Asked for one, the app says it only knows Islamabad.
CITIES = (
    "Lahore",
    "Karachi",
    "Peshawar",
    "Multan",
    "Faisalabad",
    "Murree",
    "Quetta",
    "Sialkot",
    "Gujranwala",
    "Hyderabad",
    "Abbottabad",
    "Dubai",
    "London",
)
_SECTOR = re.compile(r"\b([a-i])[-\s]?(\d{1,2})\b", re.I)


def _says(text: str, spelling: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(spelling)}(?![a-z0-9])", text))


def landmark(text: str) -> dict | None:
    """{lat, lng, label} for an Islamabad place the words name, or None."""
    said = (text or "").lower()
    for name, spellings, (lat, lng) in LANDMARKS:
        if any(_says(said, s) for s in spellings):
            return {"lat": lat, "lng": lng, "label": name}
    for m in _SECTOR.finditer(said):
        sector = f"{m.group(1).upper()}-{int(m.group(2))}"
        for name, spellings, (lat, lng) in LANDMARKS:
            if name == sector:
                return {"lat": lat, "lng": lng, "label": name}
    return None


def city(text: str) -> str | None:
    """Another city the words name ("in Lahore"), or None."""
    said = (text or "").lower()
    return next((c for c in CITIES if _says(said, c.lower())), None)


def sector_named(text: str) -> str | None:
    """A sector the words name ("F-9"), known or not."""
    m = _SECTOR.search(text or "")
    return f"{m.group(1).upper()}-{int(m.group(2))}" if m else None


def all_words() -> frozenset[str]:
    """Every word of a place name, for search by meaning to leave out ("blue" in Blue Area)."""
    words = set()
    for name, spellings, _ in LANDMARKS:
        for s in (name, *spellings):
            words.update(re.findall(r"[a-z]+", s.lower()))
    for c in CITIES:
        words.add(c.lower())
    return frozenset(words | {"islamabad", "markaz", "mall", "market", "area"})
