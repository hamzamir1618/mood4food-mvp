"""
The labelled workbook into the query set: checked, split at random within each category into
development and held-out queries, the held-out file locked, and 20 queries drawn for a person to
label again without seeing the first labels (EVAL_SPEC.md §3).

    python -m eval_harness.prepare --workbook <kit.xlsx>
        --labelled-by "Claude (AI draft)" --locked-by <name>      (one line)

It prints counts and problems only, never a query or a label: whoever tunes the app mustn't
read the held-out set. It refuses to overwrite a set that already exists.
"""

import argparse
import json
import random
import sys
from datetime import date

from eval_harness.runner import DEFAULT_HELD_OUT_PATH, DEFAULT_LOCK_PATH, ROOT, canonical_sha256

TAGS = ("dairy", "egg", "fish", "shellfish", "gluten", "nuts", "soy", "sesame")
MOODS = ("sweet", "salty", "sour", "bitter", "umami", "spice")
DIETS = ("is_vegan", "is_vegetarian", "is_halal")
BEHAVIOURS = ("recommend", "abstain", "explain_conflict", "clarify")
DEV_SHARE = 0.6
CHECK_SIZE = 20
DEV_PATH = ROOT / "eval" / "dev" / "queries.jsonl"
SPLIT_PATH = ROOT / "eval" / "SPLIT.json"
CHECK_PATH = ROOT / "data_review" / "check_sample" / "queries_to_check.json"


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _mark(v) -> str:
    """A tick cell as "x", "?" or "": what the kit's dropdowns allow, read leniently."""
    t = _text(v).lower()
    if t in ("", "no", "n", "false", "0", "-"):
        return ""
    if t == "?":
        return "?"
    if t in ("x", "yes", "y", "true", "1", "✓"):
        return "x"
    raise ValueError(f"isn't x, yes, ? or blank: {t[:12]!r}")


def _list(v) -> list[str]:
    return [p.strip().lower() for p in _text(v).split(";") if p.strip()]


def entry(row: dict, labelled_by: str) -> dict:
    """One workbook row as a query-set entry (EVAL_SPEC.md §3.3), as the helper exports it."""
    allergens = {t: _mark(row[t]) for t in TAGS}
    diets = {d: _mark(row[d]) for d in DIETS}
    moods = {m: _mark(row[m]) for m in MOODS}
    budget, category, foods = (
        _text(row["budget_max_pkr"]),
        _text(row["preferred_category"]),
        _text(row["excluded_foods"]),
    )
    ambiguous = []
    if budget == "?":
        ambiguous.append("budget_max_pkr")
    if "?" in allergens.values():
        ambiguous.append("allergens")
    ambiguous += [d for d in DIETS if diets[d] == "?"]
    if "?" in moods.values():
        ambiguous.append("mood_dimensions")
    if category == "?":
        ambiguous.append("preferred_category")
    if foods == "?":
        ambiguous.append("excluded_foods")
    vegan = diets["is_vegan"] == "x"
    if vegan and "is_vegetarian" in ambiguous:
        ambiguous.remove("is_vegetarian")

    def label(field, value):
        return None if field in ambiguous else value

    if budget not in ("", "?"):
        budget_value = float(budget.replace(",", ""))
        if budget_value <= 0:
            raise ValueError("budget isn't above 0")
    else:
        budget_value = None
    behaviour = _text(row["expected_behaviour"]).lower()
    if behaviour not in BEHAVIOURS:
        raise ValueError("expected_behaviour isn't one of the four")
    criteria = _text(row["relevance_criteria"])
    ids = _list(row["relevant_ids"])
    none = criteria.upper() == "NONE"
    if behaviour == "recommend" and not (criteria or ids):
        raise ValueError("recommend, but no relevance criteria, ids or NONE")
    also_moods = [[m.strip() for m in a.split("+")] for a in _list(row["also_ok_moods"])]
    if any(m not in MOODS for a in also_moods for m in a):
        raise ValueError("also_ok_moods names something that isn't a taste")
    return {
        "id": _text(row["id"]),
        "category": _text(row["category"]),
        "query": _text(row["query"]),
        "expected_intent": {
            "budget_max_pkr": label("budget_max_pkr", budget_value),
            "allergens": label("allergens", [t for t in TAGS if allergens[t] == "x"]),
            "is_vegan": label("is_vegan", vegan),
            "is_vegetarian": True
            if vegan
            else label("is_vegetarian", diets["is_vegetarian"] == "x"),
            "is_halal": label("is_halal", diets["is_halal"] == "x"),
            "mood_dimensions": label("mood_dimensions", [m for m in MOODS if moods[m] == "x"]),
            "preferred_category": label("preferred_category", category.lower() or None),
            "excluded_foods": label("excluded_foods", _list(foods)),
        },
        "ambiguous": ambiguous,
        "also_acceptable": {
            "preferred_category": _list(row["also_ok_category"]),
            "mood_dimensions": also_moods,
        },
        "expected_behaviour": behaviour,
        "relevant_ids": ids or None,
        "relevance_criteria": None if none or not criteria else criteria,
        "notes": _text(row["notes"]),
        "labelled_by": labelled_by or _text(row["labelled_by"]),
        "labelled_at": _text(row["labelled_at"])[:10],
    }


def read_workbook(path, labelled_by: str) -> tuple[list[dict], list[str]]:
    from openpyxl import load_workbook

    ws = load_workbook(path, data_only=True)["Queries"]
    header = [c.value for c in ws[1]]
    entries, problems = [], []
    for cells in ws.iter_rows(min_row=2, values_only=True):
        row = dict(zip(header, cells))
        if not _text(row.get("id")):
            continue
        if not _text(row.get("query")):
            problems.append(f"{row['id']}: no query")
            continue
        try:
            entries.append(entry(row, labelled_by))
        except (ValueError, KeyError) as exc:
            problems.append(f"{row['id']}: {exc}")
    seen = {}
    for e in entries:
        key = " ".join(e["query"].lower().split())
        if key in seen:
            problems.append(f"{e['id']}: the same query as {seen[key]}")
        seen[key] = e["id"]
    return entries, problems


def split(entries: list[dict], seed: int) -> tuple[list[dict], list[dict]]:
    """60% of each category to development, the rest held out, drawn at random."""
    rng = random.Random(seed)
    dev, held = [], []
    for cat in dict.fromkeys(e["category"] for e in entries):
        group = [e for e in entries if e["category"] == cat]
        rng.shuffle(group)
        cut = round(len(group) * DEV_SHARE)
        dev += group[:cut]
        held += group[cut:]
    order = {e["id"]: i for i, e in enumerate(entries)}
    return sorted(dev, key=lambda e: order[e["id"]]), sorted(held, key=lambda e: order[e["id"]])


def write_jsonl(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries).encode("utf-8")
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--labelled-by", required=True, help='e.g. "Claude (AI draft)"')
    ap.add_argument("--locked-by", required=True)
    ap.add_argument("--seed", type=int, default=None, help="recorded; random if not given")
    args = ap.parse_args()
    for p in (DEV_PATH, DEFAULT_HELD_OUT_PATH, DEFAULT_LOCK_PATH):
        if p.exists():
            sys.exit(
                f"{p.relative_to(ROOT)} already exists. "
                "A set is replaced only as eval/held_out/README.md says."
            )
    entries, problems = read_workbook(args.workbook, args.labelled_by)
    if problems:
        print(f"{len(problems)} rows need fixing first (row: problem):")
        print("\n".join(f"  {p}" for p in problems))
        sys.exit(1)
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(2**31)
    dev, held = split(entries, seed)
    write_jsonl(DEV_PATH, dev)
    write_jsonl(DEFAULT_HELD_OUT_PATH, held)
    today = date.today().isoformat()
    lock = {
        "sha256": canonical_sha256(DEFAULT_HELD_OUT_PATH),
        "n_queries": len(held),
        "locked_at": today,
        "locked_by": args.locked_by,
    }
    DEFAULT_LOCK_PATH.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    check = random.Random(seed + 1).sample(entries, min(CHECK_SIZE, len(entries)))
    SPLIT_PATH.write_text(
        json.dumps(
            {
                "seed": seed,
                "made": today,
                "labelled_by": args.labelled_by,
                "dev": [e["id"] for e in dev],
                "held_out": [e["id"] for e in held],
                "checked_by_a_person": sorted(e["id"] for e in check),
                "dev_sha256": canonical_sha256(DEV_PATH),
                "held_out_sha256": lock["sha256"],
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    CHECK_PATH.parent.mkdir(parents=True, exist_ok=True)
    CHECK_PATH.write_text(
        json.dumps(
            {
                "kind": "mood4food-check",
                "queries": [
                    {"id": e["id"], "category": e["category"], "query": e["query"]}
                    for e in sorted(check, key=lambda e: e["id"])
                ],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    cats = {}
    for name, part in (("dev", dev), ("held out", held)):
        for e in part:
            cats.setdefault(e["category"], {"dev": 0, "held out": 0})[name] += 1
    print(f"{len(entries)} queries: {len(dev)} development, {len(held)} held out, seed {seed}.")
    for c, n in cats.items():
        print(f"  {c:16} {n['dev']:3} / {n['held out']}")
    amb = sum(bool(e["ambiguous"]) for e in entries)
    print(
        f"{amb} have a field marked ambiguous. "
        f"Locked: {lock['sha256'][:12]}… ({len(held)} queries)."
    )
    print(f"{len(check)} drawn for a person to check: {CHECK_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
