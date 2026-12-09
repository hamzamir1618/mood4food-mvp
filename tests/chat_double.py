"""
/chat on a fixed pool, for tests of what carries from one message to the next. The extractor
and Tier 1 are replaced; everything after them (the session, the memory of rules, follow-ups,
scoring, the conversation) is the real code. Each intent Tier 1 was given is kept, in order.
"""

import fakeredis
from fastapi.testclient import TestClient

from tier_1.contracts.schemas import GroundedIntent

CATEGORIES = ("desi_traditional", "chinese_asian", "fast_food", "cafe_bakery")


def pool() -> list[dict]:
    dishes = []
    for i in range(24):
        category = CATEGORIES[i % 4]
        sweet_shop = category == "cafe_bakery"
        shared = category == "fast_food" and i % 3 == 0
        dishes.append(
            {
                "dish_id": f"d{i}",
                "name": f"Dish {i}",
                "category": category,
                "price_pkr": 300.0 + 150 * i,
                "price_status": "trusted",
                "taste_source": "original",
                "nutrition_confidence": "high",
                "macros": {"calories": 350.0 + 40 * i, "protein_g": 20.0 + i, "carbs_g": 50.0},
                "taste_profile": {
                    "sweet": 0.8 if sweet_shop else 0.1,
                    "salty": 0.5,
                    "sour": 0.2,
                    "bitter": 0.1,
                    "umami": 0.1 if sweet_shop else 0.6,
                    "spice": 0.0 if sweet_shop else (0.1, 0.5, 0.9)[i % 3],
                },
                "serves_min": 3 if shared else 1,
                "serves_max": 4 if shared else 1,
                "ingredients": [],
                # Every third dish has nuts, so a rule about nuts can be seen to hold
                "allergens": ["nuts"] if i % 3 == 1 else [],
                "is_vegetarian": i % 2 == 0,
            }
        )
    return dishes


def client(monkeypatch, intents: dict[str, dict]) -> TestClient:
    """A client whose extractor reads each text in `intents` as given ({} for anything else)."""
    fake_redis = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("tier_1.contracts.session_store.get_redis", lambda: fake_redis)
    seen: list[dict] = []

    def ingest(**kwargs):
        text = kwargs.get("raw_input") or ""
        return {**GroundedIntent().model_dump(), "raw_input": text, **intents.get(text, {})}

    def anchor(intent):  # Tier 1, roughly: rules, the limit and the category
        seen.append(dict(intent))
        budget, category = intent.get("budget_max_pkr"), intent.get("preferred_category")
        banned = set(intent.get("allergens_pruned") or [])
        found = [
            d
            for d in pool()
            if (not budget or d["price_pkr"] <= budget)
            and (not category or category in d["category"])
            and not banned & set(d["allergens"])
            and (not intent.get("is_vegetarian") or d["is_vegetarian"])
        ]
        return {"source_intent": intent, "safe_candidates": found, "message": ""}

    monkeypatch.setattr("tier_1.multi_modal_ingestion.run_ingestion_pipeline", ingest)
    monkeypatch.setattr("tier_1.symbolic_anchoring.run_anchoring_pipeline", anchor)
    monkeypatch.setattr("tier_3.fulfillment_engine.enrich_blueprint", lambda bp: dict(bp))
    monkeypatch.setattr("api.pipeline._known_areas", lambda: [])
    from orchestrator import app

    test_client = TestClient(app)
    test_client.seen = seen
    return test_client


def say(test_client, **turn) -> dict:
    r = test_client.post("/chat", json=turn)
    assert r.status_code == 200, r.text
    return r.json()


def pick_after(test_client, text: str) -> dict:
    """The recommendation a typed request ends in, skipping any question on the way."""
    reply = say(test_client, text=text, new=True)
    while reply["type"] == "question":
        reply = say(test_client, skip=True)
    return reply
