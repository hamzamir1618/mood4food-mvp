"""
Hybrid semantic–symbolic context retrieval for Mood4Food.

Uses ONNXMiniLM_L6_V2 (384-dim dense sentence embeddings, ONNX Runtime, no PyTorch) to
embed each dish's full culinary context — name, cuisine, ingredients, flavour profile,
nutrition band, portion/sharing context, and weather/occasion suitability — and score
Tier 1's safe candidates by cosine similarity to the user's natural-language request.

Tier 1 (Neo4j symbolic anchoring) remains the sole hard safety filter: semantic search
never bypasses allergies, diet, halal, or budget ceilings.

The dish vectors are built offline (pipeline/build_embeddings.py) and seeded into the graph with
the dishes (pipeline/seed.py), because the image holds no restaurant data. A machine that built
them reads the file instead. Only the request, and a handful of dishes newer than the vectors,
are ever embedded while someone waits.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

DEFAULT_INDEX_PATH = Path("data/dish_embeddings.npz")
DEFAULT_CSV_PATH = Path("data/dishes_v2.csv")

# Calibrated cosine similarity band for MiniLM-L6-v2 on short food queries vs dish docs.
# Fixed bounds (rather than per-query min-max) prevent unrelated queries from inflating
# a poor match to 1.0.
SEMANTIC_FLOOR = 0.15
SEMANTIC_CEIL = 0.62

# Dishes with no prebuilt vector embedded during a request, at most. Embedding the whole menu took
# over three minutes on a laptop; past this, those dishes sit the term out instead.
RUNTIME_LIMIT = 64
RETRY_S = 60  # how long to leave the graph alone after its vectors couldn't be read
# Below this, nothing on the menus is like the request, so its closeness to them is noise.
MIN_BEST = 0.30
# A situation a request describes: this close to it, and this near the closest one. "Freezing
# outside" is 0.74 from cold weather and 0.48 from hot, and only the first is meant.
SITUATION_FLOOR = 0.40
SITUATION_SPAN = 0.10

# Queries shorter than this or purely punctuation carry too little semantic signal.
MIN_QUERY_CHARS = 3

CATEGORY_CONTEXT = {
    "desi_traditional": "Pakistani desi traditional spicy karahi curry biryani barbecue local food",
    "afghan": "Afghan traditional charcoal grill pulao kebab hearty meat dish",
    "chinese_asian": "Chinese Thai Asian wok stir fry noodles rice dumplings oriental",
    "continental_upscale": "Continental European fine dining steak grill pasta western",
    "middle_eastern": "Middle Eastern Turkish Arabic shawarma grill pide hummus mezze",
    "fast_food": "Fast food burger fries crispy fried chicken casual comfort food",
    "pizza": "Italian pizza cheesy baked crust sharing comfort food",
    "cafe_bakery": "Cafe bakery breakfast dessert sweet coffee pastry light bite",
    "beverages": "Drink beverage refreshment cold hot",
    "side_addon": "Side dish accompaniment bread naan starter",
}

_WARM_COMFORT_RE = re.compile(
    r"\b(soup|yakhni|karahi|nihari|haleem|daal|dal|curry|stew|ramen|chai|khichdi|biryani|pulao)\b",
    re.I,
)
_SOUPY_RE = re.compile(r"\b(soup|yakhni|shorba|khichdi|daal|dal|broth|porridge|chowder)\b", re.I)
_BREAKFAST_RE = re.compile(
    r"\b(breakfast|nashta|halwa|puri|paratha|omelette|omellete|"
    r"pancake|waffle|shakshuka|french toast|chai)\b",
    re.I,
)
_FRESH_COOL_RE = re.compile(
    r"\b(salad|raita|lassi|smoothie|ice[- ]cream|kulfi|cold|iced|lemonade|mojitos?|cooler|"
    r"mocktail|juice|lime soda|frosted)\b",
    re.I,
)


# The parts of a dish's description a reason can name: what the model reads, and how a sentence
# says it. Each is put on a dish by a rule over its recorded data (`dish_facets`), never by the
# model, so naming one is a statement about the dish.
FLAVOUR_FACETS = ("spicy", "mild", "sweet", "tangy", "savoury")
FACETS = {
    "spicy": ("spicy hot fiery chatpata masala", "a spicy dish"),
    "mild": ("mild gentle not spicy", "a mild dish"),
    "sweet": ("sweet dessert treat sugary meetha", "something sweet"),
    "tangy": ("tangy sour zesty citrus khatta", "something tangy"),
    "savoury": ("savoury rich hearty umami", "something savoury and rich"),
    "protein": ("high protein gym post-workout muscle building", "high in protein"),
    "light": ("light low calorie healthy diet office lunch", "a light dish"),
    "hearty": ("filling hearty heavy meal comfort food dinner", "a filling, hearty dish"),
    "low_carb": ("low carb keto friendly", "low in carbs"),
    "sharing": ("sharing group family platter for two or more", "a dish for sharing"),
    "vegan": ("vegan plant-based", "a vegan dish"),
    "vegetarian": ("vegetarian meatless", "a vegetarian dish"),
    "warming": (
        "warm comforting rainy cold weather winter",
        "a warming dish for cold or rainy weather",
    ),
    "breakfast": ("breakfast morning nashta brunch", "a breakfast dish"),
    "cooling": ("cool refreshing summer hot weather", "something cool for hot weather"),
    "soothing": ("soft soupy easy to eat when unwell", "a soft, soupy dish"),
    "dessert": ("birthday celebration treat", "a dessert"),
}
# The facets people ask for by describing a situation, and the situations. A dish's whole
# description is long, so one part of it counts for little: "it is freezing outside" was no
# closer to a soup than to a salad. Each part is therefore compared with the request on its own.
SITUATIONS = {
    "warming": (
        "it is cold, raining or freezing outside",
        "something warm and comforting in winter",
    ),
    "cooling": ("it is very hot outside in the summer heat", "something cold and refreshing"),
    "soothing": (
        "I am ill, unwell or have a cold or a sore throat",
        "something gentle and easy to eat when sick",
    ),
    "sharing": (
        "friends, family or guests are coming over",
        "food for a group, a party or watching a match together",
    ),
    "breakfast": ("breakfast first thing in the morning", "a desi nashta"),
    "protein": (
        "after the gym, a workout or playing sport",
        "high protein food to build muscle",
    ),
    "light": (
        "a light meal that won't make me sleepy at work",
        "something light and healthy",
    ),
    "hearty": ("I am starving and exhausted after a long day", "filling comfort food"),
    "dessert": ("a birthday or an anniversary", "a dessert to cheer me up or celebrate"),
}


def _as_float(val, default: float = 0.0) -> float:
    try:
        return float(val) if val not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _as_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("true", "1", "yes")


def dish_facets(dish: dict) -> list[str]:
    """Which FACETS a dish has, from its recorded flavours, nutrition, servings and name."""
    name = (dish.get("dish_name") or dish.get("name") or "").strip()
    # A CSV row has taste_* columns; a candidate has a taste_profile.
    tp = dish.get("taste_profile") if isinstance(dish.get("taste_profile"), dict) else {}
    spice, sweet, sour, umami, salty = (
        _as_float(tp.get(k, dish.get(f"taste_{k}")))
        for k in ("spice", "sweet", "sour", "umami", "salty")
    )
    macros = dish.get("macros") if isinstance(dish.get("macros"), dict) else {}
    kcal = _as_float(macros.get("calories", dish.get("calories")))
    protein = _as_float(macros.get("protein_g", dish.get("protein_g")))
    carbs = _as_float(macros.get("carbs_g", dish.get("carbs_g")))
    vegan = _as_bool(dish.get("is_vegan"))
    has = {
        "spicy": spice >= 0.45,
        "mild": spice <= 0.15 and sweet < 0.4,
        "sweet": sweet >= 0.45,
        "tangy": sour >= 0.35,
        "savoury": umami >= 0.45 or salty >= 0.45,
        "protein": protein >= 30,
        "light": 0 < kcal <= 450,
        "hearty": kcal >= 650,
        "low_carb": 0 < carbs <= 20 and protein >= 15,
        "sharing": _as_float(dish.get("serves_max"), 1.0) >= 2,
        "vegan": vegan,
        "vegetarian": not vegan and _as_bool(dish.get("is_vegetarian")),
        "warming": bool(_WARM_COMFORT_RE.search(name)),
        "breakfast": bool(_BREAKFAST_RE.search(name)),
        "cooling": bool(_FRESH_COOL_RE.search(name)),
        "dessert": sweet >= 0.45 and (dish.get("category") or "") == "cafe_bakery",
        "soothing": spice < 0.45 and bool(_SOUPY_RE.search(name)),
    }
    return [k for k in FACETS if has[k]]


def dish_document(dish: dict) -> str:
    """
    Turns a dish record (either a dishes_v2.csv row or a Tier 1 candidate dict) into a
    rich contextual text document for dense semantic embedding.
    """
    name = (dish.get("dish_name") or dish.get("name") or "").strip()
    cat = (dish.get("category") or "").strip()
    cat_desc = CATEGORY_CONTEXT.get(cat, cat.replace("_", " "))

    raw_ing = dish.get("ingredients")  # a JSON list in the CSV, a list on a candidate
    if isinstance(raw_ing, str) and raw_ing.startswith("["):
        raw_ing = json.loads(raw_ing)
    if isinstance(raw_ing, list):
        ing_str = ", ".join(str(x) for x in raw_ing[:14])
    else:
        ing_str = str(raw_ing or "").replace(";", ", ")

    facets = dish_facets(dish)
    flavours = [FACETS[f][0] for f in facets if f in FLAVOUR_FACETS]
    context = [FACETS[f][0] for f in facets if f not in FLAVOUR_FACETS]
    parts = [name]
    if cat_desc:
        parts.append(f"Cuisine: {cat_desc}")
    if ing_str:
        parts.append(f"Ingredients: {ing_str}")
    if flavours:
        parts.append(f"Flavour: {', '.join(flavours)}")
    if context:
        parts.append(f"Context: {', '.join(context)}")
    return ". ".join(p for p in parts if p)


def document_hash(dish: dict) -> str:
    """Identifies the description a vector was built from, so a stale one is never seeded."""
    return hashlib.sha256(dish_document(dish).encode("utf-8")).hexdigest()[:16]


def _l2_normalize(mat: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return mat / norms


class SemanticIndex:
    """Lazy-loaded ONNX MiniLM-L6-v2 semantic index over Mood4Food dishes."""

    def __init__(self, index_path: Path = DEFAULT_INDEX_PATH):
        self.index_path = Path(index_path)
        self._ef = None
        self._ids: list[str] = []
        self._id_to_row: dict[str, int] = {}
        self._vectors: np.ndarray | None = None  # float32 unit vectors, shape (N, 384)
        self._loaded = False
        self._retry_at = 0.0
        self._query_cache: dict[str, np.ndarray] = {}
        self._facets: np.ndarray | None = None

    def _get_ef(self):
        if self._ef is None:
            from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

            self._ef = ONNXMiniLM_L6_V2()
        return self._ef

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """
        Unit vectors, one per text. The model class pads every text to 256 tokens, which made an
        eight-word request cost as much as a page; padding to the longest in the batch gives the
        same vectors several times faster.
        """
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        ef = self._get_ef()
        ef._download_model_if_not_exists()
        tokenizer = ef.tokenizer
        tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        out = []
        for start in range(0, len(texts), 32):
            encoded = tokenizer.encode_batch([str(t) for t in texts[start : start + 32]])
            ids = np.array([e.ids for e in encoded], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
            hidden = ef.model.run(
                None,
                {
                    "input_ids": ids,
                    "attention_mask": mask,
                    "token_type_ids": np.zeros_like(ids),
                },
            )[0]
            pooled = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            out.append(pooled.astype(np.float32))
        return _l2_normalize(np.vstack(out))

    def _ensure_loaded(self) -> None:
        if self._loaded or time.monotonic() < self._retry_at:
            return
        try:
            found = self._from_file() if self.index_path.exists() else self._from_graph()
        except Exception as exc:
            log.warning("dish vectors couldn't be read, will try again: %s", exc)
            self._retry_at = time.monotonic() + RETRY_S
            return
        self._loaded = True
        if not found:
            return
        self._ids, vecs = found
        self._vectors = _l2_normalize(vecs)
        self._id_to_row = {uid: i for i, uid in enumerate(self._ids)}
        log.info("loaded %d dish embeddings", len(self._ids))

    def _from_file(self) -> tuple[list[str], np.ndarray]:
        data = np.load(self.index_path, allow_pickle=False)
        ids = [str(x) for x in data["dish_ids"].tolist()]
        return ids, np.asarray(data["vectors"], dtype=np.float32)

    def _from_graph(self) -> tuple[list[str], np.ndarray] | None:
        """The vectors seeded with the dishes, float16 bytes on each :Dish."""
        from accounts.store import get_driver

        with get_driver().session() as session:
            rows = [
                (r["id"], r["v"])
                for r in session.run(
                    "MATCH (d:Dish) WHERE d.embedding IS NOT NULL "
                    "RETURN d.dish_uid AS id, d.embedding AS v"
                )
            ]
        if not rows:
            log.warning("the graph holds no dish vectors; build them, then seed it")
            return None
        vecs = np.vstack([np.frombuffer(bytes(v), dtype=np.float16) for _, v in rows])
        return [uid for uid, _ in rows], vecs.astype(np.float32)

    def _query_vector(self, query: str) -> np.ndarray:
        key = query.lower()
        vec = self._query_cache.get(key)
        if vec is None:
            vec = self.embed_texts([query])[0]
            if len(self._query_cache) >= 128:
                self._query_cache.clear()
            self._query_cache[key] = vec
        return vec

    def situations(self, query: str) -> dict[str, float]:
        """The facets the request's situation calls for, and how close it is to each."""
        keys = [k for k, texts in SITUATIONS.items() for _ in texts]
        if self._facets is None:
            self._facets = self.embed_texts([t for texts in SITUATIONS.values() for t in texts])
        best: dict[str, float] = {}
        for key, sim in zip(keys, self._facets @ self._query_vector(query)):
            best[key] = max(best.get(key, -1.0), float(sim))
        top = max(best.values())
        return {k: v for k, v in best.items() if v >= SITUATION_FLOOR and v >= top - SITUATION_SPAN}

    def _add_runtime_candidates(self, missing: list[dict]) -> None:
        """Embeds any candidates absent from the prebuilt file and caches them in memory."""
        if not missing:
            return
        docs = [dish_document(c) for c in missing]
        new_ids = [str(c.get("dish_id") or c.get("dish_uid") or "") for c in missing]
        new_vecs = self.embed_texts(docs)
        start = len(self._ids)
        self._ids.extend(new_ids)
        for offset, uid in enumerate(new_ids):
            self._id_to_row[uid] = start + offset
        if self._vectors is None or len(self._vectors) == 0:
            self._vectors = new_vecs
        else:
            self._vectors = np.vstack([self._vectors, new_vecs])

    def score_candidates(self, query: str, candidates: list[dict]) -> dict[str, float]:
        """
        {dish_id: similarity} for each candidate: the request against the dish's description, or
        against a situation the request describes and the dish suits, whichever is closer. {} when
        search is off, the request has too little text, or nothing is like it.
        """
        if not is_enabled():
            return {}
        q = (query or "").strip()
        if len(q) < MIN_QUERY_CHARS or not candidates:
            return {}

        self._ensure_loaded()

        missing = [
            c
            for c in candidates
            if str(c.get("dish_id") or c.get("dish_uid") or "") not in self._id_to_row
        ]
        if len(missing) > RUNTIME_LIMIT:
            log.warning("%d dishes have no vector, so they sit the search out", len(missing))
        elif missing:
            self._add_runtime_candidates(missing)

        if self._vectors is None or not self._id_to_row:
            return {}

        q_vec = self._query_vector(q)
        rows = []
        valid_ids = []
        for c in candidates:
            uid = str(c.get("dish_id") or c.get("dish_uid") or "")
            idx = self._id_to_row.get(uid)
            if idx is not None:
                rows.append(idx)
                valid_ids.append(uid)

        if not rows:
            return {}

        sub = self._vectors[rows]  # shape (M, 384)
        sims = sub @ q_vec  # cosine similarity (unit vectors)
        asked = self.situations(q)
        by_id = {str(c.get("dish_id") or c.get("dish_uid") or ""): c for c in candidates}
        scores = {}
        for uid, sim in zip(valid_ids, sims):
            suits = [asked[f] for f in dish_facets(by_id[uid]) if f in asked] if asked else []
            scores[uid] = max([float(sim), *suits])
        return scores if max(scores.values()) >= MIN_BEST else {}


def calibrate_similarity(raw_cosine: float) -> float:
    """Maps raw MiniLM cosine similarity from [SEMANTIC_FLOOR, SEMANTIC_CEIL] to [0, 1]."""
    if raw_cosine <= SEMANTIC_FLOOR:
        return 0.0
    if raw_cosine >= SEMANTIC_CEIL:
        return 1.0
    return (raw_cosine - SEMANTIC_FLOOR) / (SEMANTIC_CEIL - SEMANTIC_FLOOR)


def is_enabled() -> bool:
    """Enabled by default; set SEMANTIC_SEARCH=0 for keyword-only ablation runs."""
    return os.getenv("SEMANTIC_SEARCH", "1").strip().lower() not in ("0", "false", "no", "off")


_SINGLETON: SemanticIndex | None = None


def get_semantic_index() -> SemanticIndex:
    global _SINGLETON
    if _SINGLETON is None:
        _SINGLETON = SemanticIndex()
    return _SINGLETON


def score_query_candidates(query: str, candidates: list[dict]) -> dict[str, float]:
    """Convenience entry point used by the pipeline. Never raises — degrades to {}."""
    if not is_enabled():
        return {}
    try:
        return get_semantic_index().score_candidates(query, candidates)
    except Exception as exc:
        log.warning("semantic scoring unavailable, continuing without it: %s", exc)
        return {}


def situations(query: str) -> dict[str, float]:
    """The facets the request's situation calls for. Never raises — degrades to {}."""
    if not is_enabled() or not query:
        return {}
    try:
        return get_semantic_index().situations(query)
    except Exception as exc:
        log.warning("situations unavailable, so the reason names none: %s", exc)
        return {}


def warm() -> None:
    """Loads the model and the vectors ahead of the first request. Never raises."""
    if not is_enabled():
        return
    situations("something warm")
    get_semantic_index()._ensure_loaded()
