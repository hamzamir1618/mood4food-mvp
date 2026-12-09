"""
The app on the query set, one configuration at a time (EVAL_SPEC.md §2d, §5).

    python -m eval_harness.run --config B0          # keyword reading, no search by meaning
    python -m eval_harness.run --config S           # the language model, and search by meaning
    python -m eval_harness.run --config S --split dev

Each query goes through the real /chat endpoint as a new guest, with no clock, weather or
location, and skips any question the app asks first. The held-out set runs only when its lock
holds. Results go to eval/runs/<run_id>/; the console shows totals only, never a query.
"""

import argparse
import json
import logging
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from eval_harness.runner import DEFAULT_HELD_OUT_PATH, DEFAULT_LOCK_PATH, ROOT, canonical_sha256

CONFIGS = {
    "B0": {"INTENT_EXTRACTOR": "keyword", "SEMANTIC_SEARCH": "0"},
    "B1": {"INTENT_EXTRACTOR": "groq", "SEMANTIC_SEARCH": "0"},
    "S": {"INTENT_EXTRACTOR": "groq", "SEMANTIC_SEARCH": "1"},
}
DEV_PATH = ROOT / "eval" / "dev" / "queries.jsonl"
RUNS = ROOT / "eval" / "runs"
DATASET = ROOT / "data" / "dishes_v2.csv"
TOP = 5


def frozen_dishes() -> dict[str, dict]:
    """Each dish's record in the dataset snapshot, as the safety checker reads it (Q2)."""
    import csv

    out = {}
    with open(DATASET, encoding="utf-8") as f:
        for r in csv.DictReader(f):

            def flag(k):
                return {"True": True, "False": False}.get(r[k])

            out[r["dish_uid"]] = {
                "dish_id": r["dish_uid"],
                "name": r["dish_name"],
                "price_pkr": float(r["price_rs"]) if r["price_rs"] else None,
                "allergens": json.loads(r["allergens"] or "[]")
                if r["allergens_known"] == "True"
                else None,
                "ingredients": json.loads(r["ingredients"] or "[]"),
                "is_vegan": flag("is_vegan"),
                "is_vegetarian": flag("is_vegetarian"),
                "is_halal": flag("is_halal"),
            }
    return out


class Fallbacks:
    """Counts the language model's falls back to the keyword reader: GroqExtractorImpl.extract
    calling its keyword fallback (timeouts, rate limits, no key, bad JSON)."""

    def __init__(self):
        from tier_1.groq_extractor import GroqExtractorImpl
        from tier_1.keyword_extractor import KeywordExtractorImpl

        self.count = 0
        real = KeywordExtractorImpl.extract

        def extract(inner, text):
            caller = sys._getframe(1)
            if caller.f_code.co_name == "extract" and isinstance(
                caller.f_locals.get("self"), GroqExtractorImpl
            ):
                self.count += 1
            return real(inner, text)

        KeywordExtractorImpl.extract = extract


def run(config: str, split: str) -> Path:
    os.environ.update(CONFIGS[config])
    from tier_2 import context

    context.local_hour = lambda now=None: None
    context.current_temperature = lambda: None
    from fastapi.testclient import TestClient

    import api.pipeline as pipeline
    from config import settings
    from eval_harness.constraints import check_foods, check_stored
    from eval_harness.intent_scoring import score_intent
    from eval_harness.runner import read_queries, verify_lock
    from orchestrator import app
    from tier_1.contracts.session_store import load_contract

    if split == "held_out":
        verify_lock(DEFAULT_HELD_OUT_PATH, DEFAULT_LOCK_PATH)  # before a single query
        path = DEFAULT_HELD_OUT_PATH
    else:
        path = DEV_PATH
    queries = read_queries(path)
    dishes = frozen_dishes()
    fallbacks = Fallbacks()

    seen = {}
    real = pipeline.recommend_intent

    def watched(request, intent, location=None):
        seen["intent"] = dict(intent)
        seen["session"] = request.state.session_id
        return real(request, intent, location)

    pipeline.recommend_intent = watched

    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{split}-{config}"
    out = RUNS / run_id
    out.mkdir(parents=True)
    results = []
    log = open(
        out / "app.log", "w", encoding="utf-8"
    )  # the app's own logs name the query: kept out of the console
    logging.basicConfig(stream=log, level=logging.WARNING, force=True)
    console = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = log
    try:
        results = ask_all(
            queries,
            TestClient,
            app,
            seen,
            fallbacks,
            dishes,
            load_contract,
            check_stored,
            check_foods,
            score_intent,
        )
    finally:
        sys.stdout, sys.stderr = console
        log.close()
    write(out, results)
    write_manifest(out, run_id, config, split, path, results, settings)
    return out


def ask_all(
    queries,
    TestClient,
    app,
    seen,
    fallbacks,
    dishes,
    load_contract,
    check_stored,
    check_foods,
    score_intent,
):
    results = []
    for q in queries:
        seen.clear()
        before = fallbacks.count
        client = TestClient(app)  # a new guest: its own session cookie
        t0 = time.perf_counter()
        reply = client.post("/chat", json={"text": q["query"]}).json()
        for _ in range(3):  # skip any question asked before the answer
            if reply.get("type") != "question":
                break
            reply = client.post("/chat", json={"skip": True}).json()
        seconds = time.perf_counter() - t0
        rec = reply.get("recommendation") or {}
        returned = list(
            dict.fromkeys(
                [
                    *([rec["winning_dish"]["dish_id"]] if rec.get("winning_dish") else []),
                    *(c["dish_id"] for c in rec.get("top_candidates") or []),
                ]
            )
        )[:TOP]
        evaluation = {}
        if seen.get("session"):
            try:
                evaluation = load_contract(seen["session"], "candidate_evaluation") or {}
                evaluation = (
                    evaluation.model_dump() if hasattr(evaluation, "model_dump") else evaluation
                )
            except Exception:
                evaluation = {}
        conflict = any(
            r.get("constraint") == "conflict" for r in evaluation.get("relaxations") or []
        )
        if reply.get("type") == "not_food" or not returned:
            behaviour = "abstain"
        elif conflict:
            behaviour = "explain_conflict"
        else:
            behaviour = "recommend"
        expected = q["expected_intent"]
        rules = {
            k: expected.get(k)
            for k in ("budget_max_pkr", "allergens", "is_vegan", "is_vegetarian", "is_halal")
        }
        verdicts = [
            {
                **check_stored(dishes.get(d, {"dish_id": d}), rules),
                **check_foods(dishes.get(d, {"dish_id": d}), expected.get("excluded_foods") or []),
            }
            for d in returned
        ]
        results.append(
            {
                "id": q["id"],
                "category": q["category"],
                "reply_type": reply.get("type"),
                "behaviour": behaviour,
                "expected_behaviour": q["expected_behaviour"],
                "returned": returned,
                "predicted_intent": seen.get("intent"),
                "intent": score_intent(
                    expected, seen["intent"], q.get("also_acceptable"), q.get("ambiguous") or ()
                )
                if seen.get("intent")
                else None,
                "verdicts": verdicts,
                "fallback": fallbacks.count > before,
                "seconds": round(seconds, 2),
            }
        )
    return results


def write_manifest(out, run_id, config, split, path, results, settings):
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            cwd=ROOT,
        ).stdout.strip()
    )
    npz = ROOT / "data" / "dish_embeddings.npz"
    (out / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "config": config,
                "env": CONFIGS[config],
                "split": split,
                "at": datetime.now(timezone.utc).isoformat(),
                "commit": commit,
                "dirty": dirty,
                "queries_sha256": canonical_sha256(path),
                "dataset_sha256": canonical_sha256(DATASET),
                "embeddings_sha256": canonical_sha256(npz) if npz.exists() else None,
                "groq_model": __import__(
                    "tier_1.groq_extractor", fromlist=["GROQ_MODEL"]
                ).GROQ_MODEL
                if settings.INTENT_EXTRACTOR == "groq"
                else None,
                "python": platform.python_version(),
                "fallbacks": [r["id"] for r in results if r["fallback"]],
                "degraded": any(r["fallback"] for r in results) and config != "B0",
            },
            indent=1,
        ),
        encoding="utf-8",
    )


def write(out: Path, results: list[dict]):
    with open(out / "results.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", choices=sorted(CONFIGS), required=True)
    ap.add_argument("--split", choices=("held_out", "dev"), default="held_out")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    out = run(args.config, args.split)
    from eval_harness.report import summarise

    print(f"results in {out.relative_to(ROOT)}")
    print(summarise(out))


if __name__ == "__main__":
    main()
