"""
Print every number behind one recommendation, for checking the study guide by hand.

    python study/worked_example.py "something spicy under 1000" '{"spice": 0.9}' 1000 [category]

Arguments: the request, the flavours wanted as JSON (0 to 1), the budget in rupees or "-" for
none, and optionally a category. It skips the language model: you give the filled-in form
directly, so it costs nothing and gives the same answer every time. Needs the local Neo4j.
The hour is fixed at 1 pm and the weather left out, so context stays predictable.
"""

import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.disable(logging.CRITICAL)

from tier_1.symbolic_anchoring import run_anchoring_pipeline  # noqa: E402
from tier_2.scoring import build_preferences, rank  # noqa: E402

TERMS = ("health", "budget", "taste", "context", "semantic", "distance")


def main() -> None:
    text, mood, budget = sys.argv[1], json.loads(sys.argv[2]), sys.argv[3]
    intent = {
        "raw_input": text,
        "mood_vector": mood,
        "budget_max_pkr": None if budget == "-" else float(budget),
        "preferred_category": sys.argv[4] if len(sys.argv) > 4 else None,
    }
    found = run_anchoring_pipeline(intent)
    print("Tier 1 steps:")
    for step in found["trace"]:
        print("  ", step)
    print("Notice:", found["message"] or "(none)")

    prefs = build_preferences(found["source_intent"], {"hour": 13})
    print("Weights:", {k: round(v, 4) for k, v in prefs.weights.items()})
    print("Goal:", prefs.goal, "| craved:", prefs.craved, "| limit:", prefs.budget_ceiling)

    ranked = rank(found["safe_candidates"], prefs)
    print(f"{len(ranked)} dishes ranked. Top 3:")
    for s in ranked[:3]:
        print("=" * 72)
        print(f"{s['name']} | {s['restaurant_name']} | Rs {s['price_pkr']:,.0f} | {s['category']}")
        print("  taste profile:", s["taste_profile"])
        print("  macros:", s["macros"])
        for k in TERMS:
            u = s[f"u_{k}"]
            if u is not None:
                print(f"  {k:9} score {u:.4f}   confidence {s['confidence'].get(k)}")
        print(f"  U_total {s['u_total']:.6f}   novelty x{s['novelty']}")
        for k, v in s["reasons"].items():
            print(f"   [{k}] {v}")
        print("  Summary:", s["summary"])


if __name__ == "__main__":
    main()
