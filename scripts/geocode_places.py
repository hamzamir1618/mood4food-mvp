"""
One-off: the coordinates of the Islamabad places people name that aren't restaurant areas
(tier_1/places.py), from OpenStreetMap's Nominatim. Run once; the output is pasted into
tier_1/places.py with the date. Nominatim's policy: at most one request a second.

    python -m scripts.geocode_places
"""

import json
import time
import urllib.parse
import urllib.request

QUERIES = {
    "Blue Area": "Blue Area, Islamabad",
    "Centaurus": "The Centaurus, Islamabad",
    "Jinnah Super": "Jinnah Super Market, Islamabad",
    "Kohsar Market": "Kohsar Market, Islamabad",
    "Super Market": "Super Market, F-6, Islamabad",
    "Aabpara": "Aabpara Market, Islamabad",
    "Faisal Mosque": "Faisal Mosque, Islamabad",
    "Daman-e-Koh": "Daman-e-Koh, Islamabad",
    "Pakistan Monument": "Pakistan Monument, Islamabad",
    "Lake View Park": "Lake View Park, Islamabad",
    "Giga Mall": "Giga Mall, Islamabad",
    "Safa Gold Mall": "Safa Gold Mall, Islamabad",
    "Rawalpindi": "Rawalpindi, Punjab, Pakistan",
    "E-7": "E-7, Islamabad",
    "E-11": "E-11, Islamabad",
    "F-9": "F-9, Islamabad",
    "G-6": "G-6, Islamabad",
    "G-8": "G-8, Islamabad",
    "G-10": "G-10, Islamabad",
    "H-8": "H-8, Islamabad",
    "H-9": "H-9, Islamabad",
    "I-9": "I-9, Islamabad",
    "I-10": "I-10, Islamabad",
    "D-12": "D-12, Islamabad",
}


def main() -> None:
    out = {}
    for name, query in QUERIES.items():
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json", "limit": 1, "countrycodes": "pk"}
        )
        req = urllib.request.Request(url, headers={"User-Agent": "places-geocoder/1.0 (one-off)"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            found = json.load(resp)
        if found:
            out[name] = (round(float(found[0]["lat"]), 5), round(float(found[0]["lon"]), 5))
            print(f'    "{name}": {out[name]},  # {found[0]["display_name"][:70]}')
        else:
            print(f"    # {name}: not found")
        time.sleep(1.1)


if __name__ == "__main__":
    main()
