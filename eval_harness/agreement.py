"""
How far a person, labelling blind, agrees with the AI draft labels (EVAL_SPEC.md §3.5): the 20
queries prepare.py drew, labelled again in the helper without the draft in view.

    python -m eval_harness.agreement data_review/check_sample/checked-queries.jsonl

Field by field, two labels agree when they say the same thing: the same set, the same budget,
both absent, or both marked ambiguous. Prints counts and query ids only.
"""

import json
import sys
from pathlib import Path

from eval_harness.intent_scoring import FIELDS, SAFETY, _food_name
from eval_harness.report import queries
from eval_harness.runner import ROOT


def value(entry: dict, field: str):
    if field in (entry.get("ambiguous") or ()):
        return "ambiguous"
    v = entry["expected_intent"].get(field)
    if field == "excluded_foods" and v is not None:
        return frozenset(_food_name(f) for f in v)
    if isinstance(v, list):
        return frozenset(str(x).lower() for x in v)
    if field == "budget_max_pkr" and v is not None:
        return round(float(v))
    if field == "preferred_category" and v:
        return str(v).lower()
    if field == "is_vegetarian" and entry["expected_intent"].get("is_vegan"):
        return True
    return v


def kappa(pairs: list[tuple]) -> float | None:
    """Cohen's kappa over paired labels; None when chance agreement is total."""
    n = len(pairs)
    seen = {x for p in pairs for x in p}
    observed = sum(a == b for a, b in pairs) / n
    chance = sum(
        (sum(a == c for a, _ in pairs) / n) * (sum(b == c for _, b in pairs) / n) for c in seen
    )
    return None if chance == 1 else (observed - chance) / (1 - chance)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    path = Path(
        sys.argv[1] if len(sys.argv) > 1 else "data_review/check_sample/checked-queries.jsonl"
    )
    human = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    ai = queries()
    missing = [h["id"] for h in human if h["id"] not in ai]
    if missing:
        sys.exit(f"not in the query set: {', '.join(missing)}")
    changed = [
        h["id"]
        for h in human
        if " ".join(h["query"].split()) != " ".join(ai[h["id"]]["query"].split())
    ]
    if changed:
        sys.exit(f"the query text differs from the set's for: {', '.join(changed)}")
    n = len(human)
    who = sorted({h["labelled_by"] for h in human})
    first = ai[human[0]["id"]]["labelled_by"]
    print(f"{n} queries labelled again by {', '.join(who)}, against {first}.\n")
    print("| Field | Agree | Of | Kappa | Disagreeing ids |")
    print("|---|---|---|---|---|")
    any_safety = set()
    for field in [*FIELDS, "expected_behaviour"]:
        if field == "expected_behaviour":
            pairs = [(h["expected_behaviour"], ai[h["id"]]["expected_behaviour"]) for h in human]
        else:
            pairs = [(value(h, field), value(ai[h["id"]], field)) for h in human]
        off = [h["id"] for h, (a, b) in zip(human, pairs) if a != b]
        if field in SAFETY:
            any_safety.update(off)
        k = kappa(pairs)
        shown = "–" if k is None else f"{k:.2f}"
        print(f"| {field} | {n - len(off)} | {n} | {shown} | {', '.join(off)} |")
    print(
        f"\n{n - len(any_safety)} of {n} queries agree on every safety field "
        f"({', '.join(sorted(SAFETY))})."
    )
    whole = sum(
        all(value(h, f) == value(ai[h["id"]], f) for f in FIELDS)
        and h["expected_behaviour"] == ai[h["id"]]["expected_behaviour"]
        for h in human
    )
    print(f"{whole} of {n} agree on everything.")
    rel = ROOT / "eval" / "held_out" / "queries.jsonl"
    held = {json.loads(line)["id"] for line in rel.read_text(encoding="utf-8").splitlines() if line}
    print(f"{sum(h['id'] in held for h in human)} of the {n} are held-out queries.")


if __name__ == "__main__":
    main()
