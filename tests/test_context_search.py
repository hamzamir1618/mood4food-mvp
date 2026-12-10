"""
Searching by meaning (tier_1/context_search.py, tier_2/semantic_index.py): what it searches for,
what it must leave alone, and that it only ever narrows what Tier 1 let through. The real
embedding model is used only where the test is about what it finds; those need no database.
"""

import csv

import numpy as np
import pytest

from tier_1 import context_search, domain, query_words
from tier_1.contracts.schemas import Candidate
from tier_1.keyword_extractor import KeywordExtractorImpl
from tier_2 import semantic_index
from tier_2.scoring import Preferences, build_preferences, rank, semantic_term


def dish(uid: str, name: str, **extra) -> dict:
    return {
        "dish_id": uid,
        "name": name,
        "category": "desi_traditional",
        "price_pkr": 900.0,
        "price_status": "trusted",
        "macros": {"calories": 550, "protein_g": 20, "carbs_g": 45, "fat_g": 22},
        "nutrition_confidence": "high",
        "taste_profile": {"salty": 0.4, "umami": 0.3, "spice": 0.3},
        "taste_source": "original",
        "ingredients": [],
        **extra,
    }


@pytest.fixture
def model():
    """The real model, or a skip where it can't be downloaded."""
    try:
        index = semantic_index.SemanticIndex()
        index._loaded = True  # no prebuilt vectors: the test's own dishes are embedded
        index.embed_texts(["soup"])
    except Exception as exc:
        pytest.skip(f"the embedding model isn't available: {exc}")
    return index


# ── What there is to search for ──────────────────────────────────────────────
@pytest.mark.parametrize(
    "text",
    ["biryani", "something spicy under 1000", "chicken karahi for two", "no onion", "not spicy",
     "something without chicken", "cheap vegan food", ""],
)  # fmt: skip
def test_a_request_the_rules_read_in_full_is_not_searched_by_meaning(text):
    assert context_search.meaning(text) == ""


@pytest.mark.parametrize(
    ("text", "kept", "cut"),
    [
        ("rainy evening, no onion", "rainy", "onion"),
        ("something for a rainy evening without chicken", "rainy", "chicken"),
        ("a picnic but no nuts, garlic or egg", "picnic", "egg"),
        ("freezing outside and I have a nut allergy", "freezing", "nut"),
    ],
)
def test_what_is_refused_never_reaches_the_model(text, kept, cut):
    said = context_search.meaning(text)
    assert kept in said
    assert cut not in said


def test_what_follows_a_refusal_is_still_wanted():
    assert "chicken" in context_search.without_refusals("no onions, chicken please")


def test_not_feeling_well_is_not_a_refusal():
    assert "sick" in context_search.meaning("i'm not feeling well")


def test_roman_urdu_is_put_into_english():
    said = context_search.meaning("barish mein kuch garam")
    assert "rain" in said and "barish" not in said


def test_hot_weather_is_not_spice():
    assert "hot" in context_search.meaning("so hot today")
    assert KeywordExtractorImpl().extract("so hot today").mood_vector.spice == 0
    assert KeywordExtractorImpl().extract("something hot").mood_vector.spice == 1.0


@pytest.mark.parametrize("text", ["I have a cold", "it's cold outside", "cold weather food"])
def test_a_cold_day_or_a_cold_is_not_a_cold_dish(text):
    assert not query_words.wants_cold(text)


@pytest.mark.parametrize("text", ["something cold", "I'd have a cold drink", "iced coffee"])
def test_a_cold_dish_still_is(text):
    # Found by name now (symbolic_anchoring.SERVED_COLD), so no longer something it can't do
    assert query_words.wants_cold(text) and query_words.unsupported(text) == []


# ── It only narrows ──────────────────────────────────────────────────────────
@pytest.fixture
def scored(monkeypatch):
    """Similarity by number: dish 0 is the closest."""
    monkeypatch.setattr(
        semantic_index,
        "score_query_candidates",
        lambda q, cs: {c["dish_id"]: 1 - int(c["dish_id"]) / 1000 for c in cs},
    )


def test_it_returns_only_dishes_it_was_given(scored):
    given = [dish(str(i), f"Dish {i}") for i in range(250)]
    kept, step = context_search.nearest(given, "something for a rainy evening")
    assert len(kept) == context_search.KEEP
    assert all(any(k is g for g in given) for k in kept)
    assert [k["dish_id"] for k in kept[:2]] == ["0", "1"]
    assert step["count"] == len(kept) and "rainy" in step["asked"]


def test_a_dish_tier_1_found_close_is_never_dropped(scored):
    given = [dish(str(i), f"Dish {i}") for i in range(250)]
    given[240]["closeness"] = 0.5
    kept, _ = context_search.nearest(given, "something for a rainy evening")
    assert given[240] in kept


def test_a_request_read_in_full_keeps_every_candidate(scored):
    given = [dish(str(i), f"Dish {i}") for i in range(250)]
    assert context_search.nearest(given, "something spicy under 1000") == (given, None)


def test_the_search_is_handed_only_dishes_the_rules_let_through(monkeypatch):
    """It runs on the Cypher filters' output and nothing else: no dish can come back in."""
    from tier_1 import symbolic_anchoring as sa

    safe = [dish(str(i), f"Dish {i}") for i in range(150)]
    seen = []
    monkeypatch.setattr(sa, "query_safe_candidates", lambda *a, **k: list(safe))
    monkeypatch.setattr(sa, "write_candidate_evaluation", lambda *a, **k: None)
    monkeypatch.setattr(
        semantic_index,
        "score_query_candidates",
        lambda q, cs: seen.extend(cs) or {c["dish_id"]: 0.5 for c in cs},
    )
    out = sa.run_anchoring_pipeline({"raw_input": "something for a rainy evening"})
    ids = {c["dish_id"] for c in safe}
    assert {c["dish_id"] for c in seen} <= ids
    assert {c["dish_id"] for c in out["safe_candidates"]} <= ids
    assert out["candidate_count"] == context_search.KEEP
    assert "meaning" in [t["step"] for t in out["trace"]]


def _graph_is_up() -> bool:
    try:
        from accounts.store import get_driver

        get_driver().verify_connectivity()
        return True
    except Exception:
        return False


@pytest.mark.parametrize(
    "rules",
    [
        {"allergens_pruned": ["dairy", "gluten"]},
        {"is_vegan": True},
        {"is_vegetarian": True},
        {"is_halal": True},
        {"budget_max_pkr": 600},
    ],
)
def test_on_the_real_menus_no_rule_is_bypassed(monkeypatch, model, rules):
    if not _graph_is_up():
        pytest.skip("needs the seeded graph")
    from tier_1 import symbolic_anchoring as sa

    intent = {"raw_input": "warm comfort for a freezing rainy evening", **rules}
    on = sa.run_anchoring_pipeline(dict(intent))["safe_candidates"]
    monkeypatch.setenv("SEMANTIC_SEARCH", "0")
    allowed = {c["dish_id"] for c in sa.run_anchoring_pipeline(dict(intent))["safe_candidates"]}
    assert on and {c["dish_id"] for c in on} <= allowed


# ── What the model finds ─────────────────────────────────────────────────────
SOUP = dish("soup", "Chicken Corn Soup", category="chinese_asian")
CAKE = dish("cake", "Chocolate Cake", category="cafe_bakery", taste_profile={"sweet": 0.9})
PLATTER = dish("platter", "Bbq Platter", serves_max=4)
LASSI = dish("lassi", "Mango Lassi", taste_profile={"sweet": 0.5})
MENU = [SOUP, CAKE, PLATTER, LASSI]


@pytest.mark.parametrize(
    ("text", "best"),
    [
        ("it is freezing outside", "soup"),
        ("i have a sore throat", "soup"),
        ("friends are coming over to watch cricket", "platter"),
        ("it's my mother's birthday", "cake"),
        ("so hot today", "lassi"),
    ],
)
def test_a_situation_finds_the_dish_it_calls_for(model, text, best):
    scores = model.score_candidates(text, MENU)
    assert max(scores, key=scores.get) == best


def test_when_nothing_is_like_the_request_the_search_says_nothing(model):
    assert model.score_candidates("quarterly tax return form", MENU) == {}


def test_padding_to_the_longest_gives_the_same_vectors(model):
    texts = ["soup", "warm comfort food for a rainy evening with friends"]
    together = model.embed_texts(texts)
    alone = np.vstack([model.embed_texts([t])[0] for t in texts])
    assert np.allclose(together, alone, atol=1e-5)


def test_a_menu_with_no_vectors_is_not_embedded_while_someone_waits(model):
    menu = [dish(str(i), f"Dish {i}") for i in range(semantic_index.RUNTIME_LIMIT + 1)]
    model.embed_texts(["x"])
    assert model.score_candidates("it is freezing outside", menu) == {}


# ── The score and its reason ─────────────────────────────────────────────────
def prefs(**kw) -> Preferences:
    return Preferences(
        taste={}, weights={"w_health": 1 / 3, "w_budget": 1 / 3, "w_taste": 1 / 3}, goal="balanced",
        **kw,
    )  # fmt: skip


def test_the_reason_names_the_part_that_matched():
    term = semantic_term(SOUP, prefs(semantic_scores={"soup": 0.6}, situations={"warming": 0.7}))
    assert "cold or rainy weather" in term.sentence


def test_the_reason_never_names_what_the_dish_is_not():
    term = semantic_term(CAKE, prefs(semantic_scores={"cake": 0.6}, situations={"warming": 0.7}))
    assert "rainy" not in term.sentence


def test_the_term_sits_out_when_rules_read_the_whole_request():
    assert build_preferences({"raw_input": "something spicy under 1000"}).query_text == ""
    assert "rainy" in build_preferences({"raw_input": "rainy evening"}).query_text


def test_the_switch_turns_all_of_it_off(monkeypatch):
    monkeypatch.setenv("SEMANTIC_SEARCH", "0")
    menu = [dish(str(i), f"Dish {i}") for i in range(150)]
    assert context_search.nearest(menu, "it is freezing outside") == (menu, None)
    ranked = rank([SOUP, CAKE], prefs(query_text="it is freezing outside"))
    assert all(r["u_semantic"] is None for r in ranked)
    assert not domain._situation("it is freezing outside")


def test_the_score_survives_the_session_store():
    assert Candidate.model_validate({"u_semantic": 0.6}).model_dump()["u_semantic"] == 0.6


# ── The food check ───────────────────────────────────────────────────────────
@pytest.fixture
def no_graph(monkeypatch, model):
    monkeypatch.setattr(domain, "_menu_words", lambda: frozenset())


@pytest.mark.parametrize(
    "text",
    ["it is freezing outside", "I had a terrible day at work", "guests are coming over",
     "just finished a workout", "it's pouring outside", "barish ho rahi hai"],
)  # fmt: skip
def test_a_situation_people_eat_in_is_let_in(no_graph, text):
    assert domain.check(text).food


@pytest.mark.parametrize(
    "text",
    ["what time is it", "my laptop is broken", "explain quantum physics", "who wrote hamlet",
     "what is the capital of france"],
)  # fmt: skip
def test_anything_else_is_still_refused(no_graph, text):
    assert not domain.check(text).food


# ── The vectors travel with the dishes ───────────────────────────────────────
ROW = {"dish_uid": "u1", "dish_name": "Chicken Corn Soup", "category": "chinese_asian"}


def _npz(path, row, digest):
    np.savez(
        path,
        dish_ids=np.asarray([row["dish_uid"]]),
        vectors=np.ones((1, 384), dtype=np.float16),
        hashes=np.asarray([digest]),
    )


def test_a_current_vector_is_seeded_and_reads_back(monkeypatch, tmp_path):
    from pipeline import paths, seed

    monkeypatch.setattr(paths, "DISH_EMBEDDINGS", tmp_path / "v.npz")
    _npz(tmp_path / "v.npz", ROW, semantic_index.document_hash(ROW))
    stored = seed.vectors_for([ROW])["u1"]
    assert np.frombuffer(stored, dtype=np.float16).shape == (384,)


def test_a_vector_of_an_older_description_is_not_seeded(monkeypatch, tmp_path):
    from pipeline import paths, seed

    monkeypatch.setattr(paths, "DISH_EMBEDDINGS", tmp_path / "v.npz")
    _npz(tmp_path / "v.npz", ROW, semantic_index.document_hash(ROW))
    changed = {**ROW, "dish_name": "Chicken Tikka"}
    assert seed.vectors_for([changed]) == {}


def test_without_the_file_the_vectors_come_from_the_graph(monkeypatch, tmp_path):
    from accounts import store

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def run(self, query):
            return [{"id": "u1", "v": np.ones(384, dtype=np.float16).tobytes()}]

    class Driver:
        def session(self):
            return Session()

    monkeypatch.setattr(store, "get_driver", lambda: Driver())
    index = semantic_index.SemanticIndex(tmp_path / "none.npz")
    index._ensure_loaded()
    assert index._ids == ["u1"]
    assert np.isclose(np.linalg.norm(index._vectors[0]), 1.0, atol=1e-3)


def test_a_graph_that_cant_be_read_is_tried_again_later(monkeypatch, tmp_path):
    from accounts import store

    def down():
        raise RuntimeError("down")

    monkeypatch.setattr(store, "get_driver", down)
    index = semantic_index.SemanticIndex(tmp_path / "none.npz")
    index._ensure_loaded()
    assert not index._loaded
    assert index._retry_at > 0


def test_the_dataset_rows_and_the_documents_agree():
    """The CSV holds ingredients as JSON; the description must hold words, not brackets."""
    try:
        with open(semantic_index.DEFAULT_CSV_PATH, encoding="utf-8") as f:
            row = next(csv.DictReader(f))
    except FileNotFoundError:
        pytest.skip("no dataset on this machine")
    assert "[" not in semantic_index.dish_document(row)
