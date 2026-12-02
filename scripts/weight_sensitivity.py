"""
How much the pick depends on the chosen weights, and on the aggregation itself.

    python -m scripts.weight_sensitivity        # writes data/golden/weight_sensitivity.md

The candidates for each request are fetched once, by the real Tier 1, then ranked again and again:
  - with each weight cut by half, cut by a quarter, raised by a quarter, raised by half;
  - by a plain average of the same utilities, by the same weights without the confidences, and by
    TOPSIS with the same weights.

The requests are the golden set's, whose checks say whether a pick is right, and a few that
describe a situation, which have no checks: for them the question is only whether the pick moves.
This measures stability. It says nothing about accuracy, and no weight was chosen from it.
A pick that changes matters less when the new one scored nearly the same, so each change also
gives the gap: how far below the pick the new one was, by the model as it stands.
"""

import logging
import math
import statistics
import sys
from contextlib import contextmanager
from dataclasses import replace

import fakeredis
from neo4j import GraphDatabase

from config import settings
from scripts import golden_set
from tier_1.contracts import session_store
from tier_1.contracts.schemas import CandidateEvaluation, GroundedIntent
from tier_2 import scoring

OUT = golden_set.GOLDEN_DIR / "weight_sensitivity.md"
FACTORS = (0.5, 0.75, 1.25, 1.5)
SITUATIONS = (
    "warm comfort food for a rainy evening",
    "it is freezing outside",
    "i have a sore throat",
    "friends are coming over to watch cricket",
    "just finished a workout",
    "something refreshing in this heat",
    "it's my mother's birthday",
    "heavy nashta",
)
CORE = {"health": "w_health", "budget": "w_budget", "taste": "w_taste"}
CONSTANTS = {
    "meaning (0.25)": ("SEMANTIC_WEIGHT",),
    "context (0.10 / 0.30)": ("CONTEXT_WEIGHT", "CONTEXT_WEIGHT_EXPLICIT"),
    "craved flavour (4)": ("CRAVING_IMPORTANCE",),
    "worst macro's share (0.5)": ("WORST_MACRO_SHARE",),
}
TERMS = ("health", "budget", "taste", "context", "semantic", "distance")


def pools() -> list[dict]:
    """Each request with its candidates and preferences, as the app would rank them."""
    from tier_1.symbolic_anchoring import run_anchoring_pipeline

    cases = [*golden_set.CASES, *(golden_set.case(q, q, {}) for q in SITUATIONS)]
    out = []
    for c in cases:
        intent = {**GroundedIntent().model_dump(), "raw_input": c["query"], **c["intent"]}
        evaluation = CandidateEvaluation.model_validate(run_anchoring_pipeline(intent))
        out.append(
            {
                "case": c,
                "intent": intent,
                "candidates": evaluation.model_dump()["safe_candidates"],
                "prefs": scoring.build_preferences(intent, c["context"]),
                "golden": c in golden_set.CASES,
            }
        )
    return out


@contextmanager
def scaled(names: tuple[str, ...], factor: float):
    before = {n: getattr(scoring, n) for n in names}
    for n, v in before.items():
        setattr(scoring, n, v * factor)
    try:
        yield
    finally:
        for n, v in before.items():
            setattr(scoring, n, v)


def with_core(prefs, term: str, factor: float):
    """One of the three core weights scaled; the three still sum to 1."""
    weights = {**prefs.weights, CORE[term]: prefs.weights[CORE[term]] * factor}
    total = sum(weights.values())
    return replace(prefs, weights={k: v / total for k, v in weights.items()})


# ── Other ways to combine the same utilities ─────────────────────────────────
def _weights(prefs) -> dict[str, float]:
    explicit = prefs.meal or prefs.wants_filling
    return {
        **{t: prefs.weights[k] for t, k in CORE.items()},
        "context": scoring.CONTEXT_WEIGHT_EXPLICIT if explicit else scoring.CONTEXT_WEIGHT,
        "semantic": scoring.SEMANTIC_WEIGHT,
        "distance": scoring.DISTANCE_WEIGHT,
    }


def _live(s: dict) -> dict[str, float]:
    return {t: s[f"u_{t}"] for t in TERMS if s.get(f"u_{t}") is not None}


def plain_average(ranked: list[dict], prefs) -> dict:
    return max(ranked, key=lambda s: statistics.fmean(_live(s).values()))


def no_confidence(ranked: list[dict], prefs) -> dict:
    w = _weights(prefs)

    def total(s):
        live = _live(s)
        den = sum(w[t] for t in live)
        return sum(w[t] * u for t, u in live.items()) / den if den else 0.5

    return max(ranked, key=total)


def topsis(ranked: list[dict], prefs) -> dict:
    """Closeness to the best value of every term and distance from the worst (Hwang & Yoon)."""
    w = _weights(prefs)
    used = [t for t in TERMS if any(s.get(f"u_{t}") is not None for s in ranked)]
    rows = [[0.5 if (u := s.get(f"u_{t}")) is None else u for t in used] for s in ranked]
    norms = [math.sqrt(sum(r[i] ** 2 for r in rows)) or 1.0 for i in range(len(used))]
    rows = [[w[t] * r[i] / norms[i] for i, t in enumerate(used)] for r in rows]
    best = [max(col) for col in zip(*rows)]
    worst = [min(col) for col in zip(*rows)]

    def closeness(i):
        up, down = math.dist(rows[i], best), math.dist(rows[i], worst)
        return down / (up + down) if up + down else 0.0

    return ranked[max(range(len(ranked)), key=closeness)]


# ── Reporting ────────────────────────────────────────────────────────────────
def compare(name: str, picks: list, held: list[dict], driver) -> str:
    """One row: how many picks changed, the gap where they did, and the golden set's checks."""
    changed, gaps, passed, total, safe, rules = 0, [], 0, 0, 0, 0
    for pick, h in zip(picks, held):
        if pick["dish_id"] != h["base"][0]["dish_id"]:
            changed += 1
            of = {s["dish_id"]: s["u_total"] for s in h["base"]}
            gaps.append(h["base"][0]["u_total"] - of[pick["dish_id"]])
        if h["golden"]:
            d = golden_set._dish(driver, pick["dish_id"])
            checks = [fn(d) for _, fn in h["case"]["expect"]]
            passed, total = passed + sum(map(bool, checks)), total + len(checks)
            checks = [fn(d) for _, fn in golden_set.safety_checks(h["intent"])]
            safe, rules = safe + sum(map(bool, checks)), rules + len(checks)
    gap = f"{statistics.median(gaps):.3f} / {max(gaps):.3f}" if gaps else "–"
    return f"| {name} | {changed} of {len(held)} | {gap} | {passed}/{total} | {safe}/{rules} |"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    logging.disable(logging.WARNING)
    session_store._redis_client = fakeredis.FakeRedis(decode_responses=True)
    held = [h for h in pools() if h["candidates"]]
    for h in held:
        h["base"] = scoring.rank(h["candidates"], h["prefs"])
        # Meaning's scores don't depend on any weight: found once, reused for every ranking.
        if h["prefs"].query_text:
            from tier_2.semantic_index import score_query_candidates, situations

            q = h["prefs"].query_text
            h["prefs"] = replace(
                h["prefs"],
                semantic_scores=score_query_candidates(q, h["candidates"]),
                situations=situations(q),
            )

    def ranked_with(change=lambda p: p):
        return [scoring.rank(h["candidates"], change(h["prefs"]))[0] for h in held]

    driver = GraphDatabase.driver(
        settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD)
    )
    head = [
        "| Change | Pick changed | Gap, median / largest | Relevance checks | Safety checks |",
        "|---|---|---|---|---|",
    ]
    try:
        lines = [
            f"{len(held)} requests: {sum(h['golden'] for h in held)} golden, "
            f"{sum(not h['golden'] for h in held)} situations. Meaning applies to "
            f"{sum(bool(h['prefs'].semantic_scores) for h in held)} of them, taste to "
            f"{sum(h['base'][0]['u_taste'] is not None for h in held)}.",
            "",
            *head,
            compare("as it is", ranked_with(), held, driver),
        ]
        for term in CORE:
            for f in FACTORS:
                picks = ranked_with(lambda p, t=term, f=f: with_core(p, t, f))
                lines.append(compare(f"{term} × {f}", picks, held, driver))
        for label, names in CONSTANTS.items():
            for f in FACTORS:
                with scaled(names, f):
                    lines.append(compare(f"{label} × {f}", ranked_with(), held, driver))
        lines += ["", *head]
        for label, pick in (
            ("plain average", plain_average),
            ("same weights, no confidences", no_confidence),
            ("TOPSIS, same weights", topsis),
        ):
            # The closest to a request that had to be widened come first whatever the score.
            picks = []
            for h in held:
                top = h["base"][0].get("closeness") or 0.0
                tied = [s for s in h["base"] if (s.get("closeness") or 0.0) == top]
                picks.append(pick(tied, h["prefs"]))
            lines.append(compare(label, picks, held, driver))
    finally:
        driver.close()
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
