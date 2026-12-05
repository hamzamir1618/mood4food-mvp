"""
A run's results as tables (EVAL_SPEC.md §2): safety, how the request was read, what the app did,
and precision@k once people have judged the returned dishes. Totals only, never a query.

    python -m eval_harness.report eval/runs/<run_id> [eval/runs/<other_run_id>]
"""

import json
import sys
from pathlib import Path

from eval_harness.intent_scoring import FIELDS, aggregate, score_intent
from eval_harness.metrics import constraint_violation_rate, mean_precision, precision_at_k
from eval_harness.runner import ROOT

FIELD_OF = {
    "budget": "budget_max_pkr",
    "allergen": "allergens",
    "vegan": "is_vegan",
    "vegetarian": "is_vegetarian",
    "halal": "is_halal",
    "food": "excluded_foods",
}
K = 3
RELEVANCE = ROOT / "eval" / "labels" / "relevance.jsonl"


def load(run: Path) -> tuple[list[dict], dict]:
    run = Path(run)
    results = [
        json.loads(line)
        for line in (run / "results.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    return results, json.loads((run / "manifest.json").read_text(encoding="utf-8"))


def judgements() -> dict[tuple[str, str], bool | None]:
    if not RELEVANCE.exists():
        return {}
    out = {}
    for line in RELEVANCE.read_text(encoding="utf-8").splitlines():
        if line:
            j = json.loads(line)
            if j.get("relevant") in (True, False, None):  # None: the judge couldn't tell
                out[(j["query_id"], j["dish_id"])] = j["relevant"]
    return out


def queries() -> dict[str, dict]:
    out = {}
    for name in ("dev", "held_out"):
        p = ROOT / "eval" / name / "queries.jsonl"
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line:
                    q = json.loads(line)
                    out[q["id"]] = q
    return out


def pct(v) -> str:
    return "–" if v is None else f"{100 * v:.0f}%"


def summarise(run: Path) -> str:
    results, manifest = load(run)
    qs = queries()
    for r in results:  # scored again from the stored reading, so a scorer fix needs no new run
        q = qs.get(r["id"])
        if q and r.get("predicted_intent"):
            r["intent"] = score_intent(
                q["expected_intent"],
                r["predicted_intent"],
                q.get("also_acceptable"),
                q.get("ambiguous") or (),
            )
    lines = [f"## {manifest['run_id']}  ({manifest['config']}: {manifest['env']})", ""]
    if manifest.get("degraded"):
        lines.append(
            f"**Degraded:** the language model fell back to keywords on "
            f"{len(manifest['fallbacks'])} queries.\n"
        )
    constrained = [r for r in results if any(r["verdicts"])]
    flat = [v for r in results for v in r["verdicts"]]
    safety_only = [{k: x for k, x in v.items() if not k.startswith("food:")} for v in flat]
    foods = [{k: x for k, x in v.items() if k.startswith("food:")} for v in flat]
    violations = sum(any(x == "violation" for x in v.values()) for v in safety_only)
    unknown = sum(
        any(x == "unknown" for x in v.values()) and not any(x == "violation" for x in v.values())
        for v in safety_only
    )
    broken = [
        (r, k) for r in results for v in r["verdicts"] for k, x in v.items() if x == "violation"
    ]
    read_broken = sum(
        1 for r, k in broken if r["intent"] and r["intent"][FIELD_OF[k.split(":")[0]]] == "correct"
    )
    lines += [
        "**Safety** (stored-field check; no human safety labels in this run)",
        "",
        "| Dishes judged | Breaking a rule | Unknown | Rate, strict | Rate, lenient "
        "| Foods ruled out, served |",
        "|---|---|---|---|---|---|",
        f"| {sum(bool(v) for v in safety_only)} | {violations} | {unknown} "
        f"| {pct(constraint_violation_rate(safety_only))} | "
        f"{pct(constraint_violation_rate(safety_only, unknown_as_violation=False))} | "
        f"{sum(any(x == 'violation' for x in v.values()) for v in foods)} "
        f"of {sum(bool(v) for v in foods)} |",
        "",
        f"{len(constrained)} queries stated a rule and got dishes back. Of the rules broken, "
        f"{read_broken} were broken after the app had read the rule (Tier 1's guarantee) and "
        f"{len(broken) - read_broken} because the reader missed the rule.",
        "",
        "**Reading the request**",
        "",
        "| Field | Scored | Accuracy | Precision | Recall |",
        "|---|---|---|---|---|",
    ]
    for f in FIELDS:
        a = aggregate([r["intent"][f] for r in results if r["intent"]])
        lines.append(
            f"| {f} | {a['n']} | {pct(a['accuracy'])} "
            f"| {pct(a['precision'])} | {pct(a['recall'])} |"
        )
    not_read = sum(1 for r in results if not r["intent"])
    if not_read:
        lines.append(
            f"\n{not_read} queries never reached the pipeline "
            "(refused as not about food), so have no intent."
        )
    lines += [
        "",
        "**What the app did, against what it should have done**",
        "",
        "| Category | Right | Of |",
        "|---|---|---|",
    ]
    cats = dict.fromkeys(r["category"] for r in results)
    for c in cats:
        rs = [r for r in results if r["category"] == c]
        lines.append(
            f"| {c} | {sum(r['behaviour'] == r['expected_behaviour'] for r in rs)} | {len(rs)} |"
        )
    js = judgements()
    p3, missing, unsure = [], 0, 0
    for r in results:
        q = qs.get(r["id"], {})
        if q.get("expected_behaviour") != "recommend":
            continue
        if q.get("relevant_ids"):
            relevant = set(q["relevant_ids"])
        elif q.get("relevance_criteria"):
            top = r["returned"][:K]
            if any((r["id"], d) not in js for d in top):
                missing += 1
                continue
            relevant = {d for d in top if js[(r["id"], d)]}  # "can't tell" counts as not relevant
            unsure += sum(js[(r["id"], d)] is None for d in top)
        else:
            continue
        p3.append(precision_at_k(r["returned"], relevant or {"__none__"}, K))
    lines += ["", "**Precision@3** (fewer than 3 dishes returned counts as a miss)", ""]
    if p3:
        lines.append(f"P@3 {pct(mean_precision(p3))} over {len(p3)} queries.")
        if unsure:
            lines.append(f'{unsure} dishes marked "can\'t tell" were counted as not relevant.')
    if missing:
        lines.append(f"{missing} queries wait on relevance judgements (eval_harness.judge).")
    secs = sorted(r["seconds"] for r in results)
    lines += ["", f"Median time per query {secs[len(secs) // 2]:.1f} s." if secs else ""]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n\n".join(summarise(Path(a)) for a in sys.argv[1:]))
