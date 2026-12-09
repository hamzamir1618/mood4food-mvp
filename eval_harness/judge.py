"""
A page for a person to judge the returned dishes blind (EVAL_SPEC.md §2c): each held-out query's
top 3 from every run given, pooled, without saying which version returned which dish, in a
shuffled order. One dish at a time: relevant, not relevant, or can't tell. The page exports
relevance.jsonl, which goes in eval/labels/; the report then computes precision@3.

    python -m eval_harness.judge eval/runs/<run_B0> eval/runs/<run_S>

The page holds held-out queries, so it's written to data_review/ (not committed) and the
console shows counts only. Dish-query pairs already in eval/labels/relevance.jsonl are left out.
"""

import csv
import hashlib
import json
import random
import sys
from pathlib import Path

from eval_harness.report import RELEVANCE, judgements, load, queries
from eval_harness.run import DATASET
from eval_harness.runner import ROOT

K = 3
OUT = ROOT / "data_review" / "judging" / "judge_relevance.html"


def dish_cards() -> dict[str, dict]:
    out = {}
    with open(DATASET, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out[r["dish_uid"]] = {
                "name": r["dish_name"],
                "restaurant": r["restaurant_name"],
                "area": r["restaurant_area"],
                "category": r["category"],
                "price": round(float(r["price_rs"])) if r["price_rs"] else None,
                "serves": r["serves_max"] or r["serves_min"],
                "ingredients": json.loads(r["ingredients"] or "[]"),
                "included": r["included_items"],
            }
    return out


def items(runs: list[Path]) -> list[dict]:
    qs, done, dishes = queries(), judgements(), dish_cards()
    pairs = {}
    for run in runs:
        results, _ = load(run)
        for r in results:
            q = qs.get(r["id"])
            if not q or q["expected_behaviour"] != "recommend" or not q.get("relevance_criteria"):
                continue
            for d in r["returned"][:K]:
                if (r["id"], d) not in done:
                    pairs[(r["id"], d)] = {
                        "query_id": r["id"],
                        "dish_id": d,
                        "query": q["query"],
                        "criteria": q["relevance_criteria"],
                        "dish": dishes.get(d, {"name": d}),
                    }
    out = list(pairs.values())
    random.Random(len(out)).shuffle(out)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    runs = [Path(a) for a in sys.argv[1:]]
    if not runs:
        sys.exit("name one or more run folders")
    todo = items(runs)
    data = json.dumps(todo, ensure_ascii=False).replace("</", "<\\/")
    key = hashlib.sha256(
        json.dumps([(i["query_id"], i["dish_id"]) for i in todo]).encode()
    ).hexdigest()[:12]
    page = (
        Path(__file__)
        .with_name("judge_template.html")
        .read_text(encoding="utf-8")
        .replace("__ITEMS__", data)
        .replace("__KEY__", key)
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(
        f"{len(todo)} dishes to judge across {len({i['query_id'] for i in todo})} queries "
        f"({len(judgements())} already in {RELEVANCE.relative_to(ROOT)})."
    )
    print(f"page: {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
