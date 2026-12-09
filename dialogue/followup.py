"""
Typed text that changes the request on screen rather than starting a new one.

The request box always starts a fresh request, so "same but in G-9" after "spicy chicken under
800" lost the chicken and the limit, and "ok what if I go to 4000" was refused as not about
food. A message that reads as a follow-up is now merged into the request it follows: what it
states replaces what was there, and everything else is kept. Rules only ever add, as before.
"""

import re

from dialogue import memory

# How a follow-up starts. Leading filler ("ok", "hmm") is skipped first.
FILLER = re.compile(
    r"^(?:(?:ok(?:ay)?|hmm+|alright|right|cool|nice|great|so|well)\b[\s,.!]*)+", re.I
)
STARTS = re.compile(
    r"^(?:same(?:\s+thing)?\s+but|same\s+(?:in|for|under|with|without)|what\s+if|what\s+about|"
    r"how\s+about|and\s+(?:now|also|make|in|for|under|with|without|near)|make\s+it|actually|"
    r"instead|now\s+(?:make|in|for|under|with|without|near|cheaper|spicier)|but\s|also\s|"
    r"can\s+it\s+be|change\s+(?:it|the)|this\s+time)\b",
    re.I,
)


def stripped(text: str) -> str:
    """The follow-up without its leading filler."""
    return FILLER.sub("", (text or "").strip()).strip()


BARE_MAX = 3  # "cheaper", "a bit spicier": a refinement on its own, typed into the box
# Only words that compare with the pick on screen. "Something healthy" is a new request, while
# "healthier" is about this one.
COMPARING = re.compile(
    r"\b(cheaper|fancier|spicier|milder|lighter|healthier|heavier|hotter|less spicy|"
    r"more filling|something else|another one)\b",
    re.I,
)


def is_followup(text: str) -> bool:
    said = stripped(text)
    if STARTS.search(said):
        return True
    from tier_1.query_words import dropped_rules

    taken_back = dropped_rules(said)
    if taken_back["foods"] or taken_back["diets"]:
        return True  # "forget the onion thing": about the request on screen
    return len(said.split()) <= BARE_MAX and bool(COMPARING.search(said))


def the_change(text: str) -> str:
    """What the follow-up asks for, without the words that only make it a follow-up or take a
    rule back ("forget the onion thing" asks for nothing new)."""
    from tier_1.query_words import without_drops

    return without_drops(STARTS.sub("", stripped(text))).strip(" ,.")


def merged(session_id: str, held: dict, reading: dict, text: str) -> dict:
    """
    The held request with the follow-up's reading laid over it: a budget, a category or a
    flavour it states replaces the old one; rules are the union, less any it takes back.
    """
    intent = dict(held)
    intent.pop("chose", None)
    aside = set(intent.get("set_aside") or [])
    if reading.get("budget_max_pkr"):
        intent["budget_max_pkr"] = reading["budget_max_pkr"]
        aside = {a for a in aside if not a.startswith("budget")}
    if reading.get("preferred_category"):
        intent["preferred_category"] = reading["preferred_category"]
        intent["preferred_category_raw_phrase"] = reading.get("preferred_category_raw_phrase")
        aside = {a for a in aside if a.split(":")[0] not in ("cuisine", "dish", "food")}
    mood = {k: float(v or 0) for k, v in (reading.get("mood_vector") or {}).items()}
    if any(v > 0 for v in mood.values()):
        intent["mood_vector"] = mood
        aside = {a for a in aside if not a.startswith("taste:")}
    intent["set_aside"] = sorted(aside)
    intent["then_said"] = [*(held.get("then_said") or []), text]
    # The rules: held ones less any the words take back, then the reading's own, then the
    # session's memory (which also applies the take-backs and keeps the result).
    dropped = memory.query_words.dropped_rules(text)
    intent["allergens_pruned"] = sorted(
        {
            a
            for a in held.get("allergens_pruned") or []
            if not any(memory._same(a, w) for w in dropped["foods"])
        }
        | set(reading.get("allergens_pruned") or [])
    )
    for diet in memory.DIETS:
        kept = bool(held.get(f"is_{diet}")) and diet not in dropped["diets"]
        intent[f"is_{diet}"] = kept or bool(reading.get(f"is_{diet}"))
    raw = intent.get("raw_input")
    carried = memory.carry(session_id, {**intent, "raw_input": text})
    carried["raw_input"] = raw
    carried["remembered"] = held.get("remembered") or []
    return carried
