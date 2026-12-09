"""
The rules a person has told us this session, kept until they tap Start over.

Typed text starts a fresh request, so before this "I'm allergic to peanuts" and then "give me
kung pao chicken" served peanuts: the second request had never heard of the first. An allergy,
a diet, halal and a food left out are rules, so they now carry from one request to the next.
Carrying only adds, as a saved profile does (accounts/constraints.apply_dietary_profile): the
one way a rule goes is the person saying so ("onions are fine now", "I'm not vegetarian any
more"; query_words.dropped_rules), or Start over (POST /chat/reset).
"""

import logging

from tier_1 import query_words

log = logging.getLogger(__name__)

CONTRACT = "remembered_rules"
KEEP_FOR = 12 * 3600  # a demo or a day's use; Start over clears it sooner
DIETS = ("vegan", "vegetarian", "halal")


def _empty() -> dict:
    return {"allergens": [], "vegan": False, "vegetarian": False, "halal": False}


def load(session_id: str) -> dict:
    from tier_1.contracts.session_store import load_contract

    try:
        kept = load_contract(session_id, CONTRACT)
    except Exception as exc:  # unreadable memory is no memory; the request's own rules still hold
        log.warning("remembered rules could not be read: %s", exc)
        kept = None
    return {**_empty(), **(kept or {})}


def forget(session_id: str) -> None:
    from tier_1.contracts.session_store import get_redis

    get_redis().delete(f"{session_id}:{CONTRACT}")


def _same(term: str, word: str) -> bool:
    """Whether a dropped word names a kept term: "onions" names "onion", "peanuts" names "nuts"."""
    from pipeline.ingredients import SPELLING_TO_NAMES

    term, word = term.lower(), word.lower()
    if term.rstrip("s") == word.rstrip("s"):
        return True
    if word.rstrip("s").endswith("nut") and term == "nuts":
        return True
    return term in SPELLING_TO_NAMES.get(word, ()) or term in SPELLING_TO_NAMES.get(
        word.rstrip("s"), ()
    )


def words(rules: dict) -> list[str]:
    """The rules as the person would say them: ["vegetarian", "no nuts"]."""
    out = [d for d in DIETS if rules.get(d)]
    if "vegan" in out and "vegetarian" in out:
        out.remove("vegetarian")
    out += [f"no {a}" for a in rules.get("allergens") or [] if a not in DIETS]
    return out


def carry(session_id: str, intent: dict) -> dict:
    """
    The request with the session's earlier rules added, less any the words take back. Records
    which came from earlier (intent["remembered"]) and keeps the union for the next request.
    """
    said = str(intent.get("raw_input") or "")
    dropped = query_words.dropped_rules(said)
    earlier = load(session_id)
    kept_allergens = [
        a for a in earlier["allergens"] if not any(_same(a, w) for w in dropped["foods"])
    ]
    now = {str(a).strip().lower() for a in intent.get("allergens_pruned") or []} - {""}
    merged = dict(intent)
    merged["allergens_pruned"] = sorted(now | set(kept_allergens))
    from_earlier = {"allergens": sorted(set(kept_allergens) - now)}
    for diet in DIETS:
        before = bool(earlier[diet]) and diet not in dropped["diets"]
        merged[f"is_{diet}"] = bool(intent.get(f"is_{diet}")) or before
        from_earlier[diet] = before and not intent.get(f"is_{diet}")
    merged["remembered"] = words(from_earlier)
    if dropped["foods"] or dropped["diets"]:
        log.info("the words take back %s", dropped)
    if merged["remembered"]:
        log.info("carried from earlier in the session: %s", merged["remembered"])
    from tier_1.contracts.session_store import save_contract

    try:
        save_contract(
            session_id,
            CONTRACT,
            {
                "allergens": merged["allergens_pruned"],
                **{d: merged[f"is_{d}"] for d in DIETS},
            },
            ttl_seconds=KEEP_FOR,
        )
    except Exception as exc:
        log.warning("rules could not be kept for the next request: %s", exc)
    return merged


def summary(session_id: str) -> list[str]:
    """What is being kept, for the home screen."""
    return words(load(session_id))
