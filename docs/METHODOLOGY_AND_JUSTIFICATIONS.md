# Methodology, Architectural Justifications & Viva Defense Reference

This document provides the formal mathematical, architectural, and methodological justifications for Mood4Food's design decisions, written for both the final-year project report and the oral defense panel.

---

## 1. Why Nash Equilibrium Was Replaced by Confidence-Weighted MCDA

### 1.1 Mathematical Invalidity of Nash Equilibrium Here

An early project proposal framed Tier 2 ranking as a "Nash Equilibrium debate loop" between Health, Budget, and Taste agents. During implementation and verification, that framing was formally rejected because single-user food recommendation violates the structural axioms of a non-cooperative game $\mathcal{G} = (N, \{S_i\}, \{u_i\})$:

1. **No independent strategic players:** In a Nash Equilibrium, each player $i \in N$ independently chooses a strategy $s_i^* \in S_i$ that is a best response to the other players' strategies:
   $$u_i(s_i^*, s_{-i}^*) \ge u_i(s_i, s_{-i}^*) \quad \forall s_i \in S_i.$$
   In dish recommendation, "Health", "Budget", and "Taste" are **evaluation criteria of a single decision-maker**, not autonomous strategic agents with conflicting private payoff matrices. A dish's calorie count does not choose a strategy in response to its price.
2. **No meaningful strategy space or payoff matrix:** The decision variable is a single discrete choice $d \in \mathcal{D}_{\text{safe}}$ from the set of dishes that survive hard constraints. Treating attributes of $d$ as "players" forces artificial payoff functions with no game-theoretic interpretation.
3. **Inefficiency and non-uniqueness:** Non-cooperative Nash Equilibria are not guaranteed to be unique or Pareto-efficient (as in the Prisoner's Dilemma). A recommender system, by contrast, should pick the dish that best fits one user's stated and learned preferences. (A weighted sum with positive weights picks a Pareto-efficient option only where every option is scored on the same terms. Here a term can sit out for one dish and not another, and confidence shrinks utilities, so we don't claim Pareto efficiency for the raw criteria.)

### 1.2 The Valid Replacement: Confidence-Weighted Multi-Criteria Decision Analysis (MCDA)

Mood4Food replaces the invalid game-theoretic framing with **Confidence-Weighted Multi-Criteria Decision Analysis (MCDA)** incorporating **Bayesian-style shrinkage toward a neutral prior** ($u_0 = 0.5$) to handle real-world data uncertainty (OCR menus, estimated nutrition, inferred taste profiles):

$$U_{\text{total}}(d) = \left(\frac{\sum_{k \in \mathcal{A}(d)} w_k \cdot \big[c_k(d)\,u_k(d) + (1 - c_k(d))\,u_0\big]}{\sum_{k \in \mathcal{A}(d)} w_k}\right) \cdot \eta(d) + \Delta_{\text{peer}}(d)$$

where:
- $\mathcal{A}(d)$ is the set of **applicable** criteria for dish $d$ and the current request (`health`, `budget`, `taste`, `context`, `semantic`, `distance`). Criteria with no basis sit out (`applies = False`) rather than fabricating scores (e.g., `taste` sits out for a guest with no craving and no taste history; `distance` sits out when no location is set).
- $u_k(d) \in [0, 1]$ is the criterion-specific utility function.
- $c_k(d) \in [0, 1]$ is the **data confidence** of criterion $k$ for dish $d$, derived directly from data provenance (`price_status`, `nutrition_confidence`, `taste_source`, `location_precision`, `review_status`).
- $u_0 = 0.5$ (`NEUTRAL_UTILITY`) is the shrinkage prior:
  - When $c_k(d) = 1$, the term contributes its full utility $u_k(d)$.
  - When $c_k(d) = 0$ (missing data), the term shrinks to $0.5$ — neither unfairly eliminating a dish (as zero-imputation would) nor giving it a free pass over verified dishes (as dropping the term would).
- $\eta(d) \in \{0.7, 0.8, 0.9, 1.0\}$ is the **novelty decay multiplier** penalizing recently rejected ($0.7$) or recently recommended ($0.8$ within 3 days, $0.9$ within 7 days) dishes.
- $\Delta_{\text{peer}}(d) = (1 - U_{\text{base}}(d)) \cdot 0.15 \cdot \min(1, p_d / 3)$ is an **upward-only collaborative peer pull** from anonymous users with cosine-similar taste vectors ($\ge 0.9$ in ChromaDB), saturating at 3 approvals.

### 1.3 Why This Is Not a "Basic Average"

A plain unweighted average $\frac{1}{K}\sum u_k$ fails in five concrete ways that Mood4Food's model explicitly solves:

| Failure of a basic average | How Mood4Food's MCDA model solves it |
|---|---|
| Missing nutrition/taste data either scores `0` (eliminating valid dishes) or is dropped (inflating unverified dishes). | **Confidence-weighted shrinkage** pulls uncertain terms toward $u_0 = 0.5$ in proportion to $1 - c_k(d)$. |
| Excess fat hides behind two healthy macros (e.g., a 44%-fat dessert scoring 0.81). | **Asymmetric AMDR penalty**: the worst macro *over* its Acceptable Macronutrient Distribution Range carries 50% of the balanced health score on its own (`WORST_MACRO_SHARE = 0.5`), while low-carb dishes are not penalized as unhealthy. |
| Cosine similarity on flavour vectors scores an intensely sweet dessert and a barely sweet side identically (`0.9234`). | **Intensity-aware L1 weighted distance** $u_{\text{taste}} = 1 - \frac{\sum_j \alpha_j |d_j - q_j|}{\sum_j \alpha_j}$ with $4\times$ weight on explicitly craved dimensions (`CRAVING_IMPORTANCE = 4.0`). |
| Flat budget bands make user sliders unresponsive (every dish below median ties at 1.0). | **Continuous band-to-rank blending**: as the budget slider moves past $1/3$, the budget utility smoothly mixes from a target band into empirical price-rank percentile. |
| Asking fixed survey questions wastes turns when the answer cannot change the winner. | **Counterfactual question selection** (`dialogue/questions.py`): simulates each candidate answer over the top 150 dishes and asks a question only if at least 50% of answers change the winning dish (`ASK_THRESHOLD = 0.5`), capped at 2 questions. |

---

## 2. Justification of Weight Assignments and Constants

Every constant in [tier_2/scoring.py](file:///d:/OFFICE%20WORK/FIPE/Code/MVP/tier_2/scoring.py) is named, inspectable, and either derived from domain constraints, empirical calibration, or dynamically overridden by the user:

| Constant / Weight | Value | Justification |
|---|---|---|
| Core weights $(w_h, w_b, w_t)$ | Normalized to sum to `1.0` (default `1/3` each; overridden by sliders, persona, query words, or learned weights) | User-controlled primary trade-off simplex. Query words shift defaults smoothly (`"cheap"` or `"healthy"` → `0.60`; both → `0.40` each; `"fancy"` → budget `0.15`). Moving any slider overrides defaults immediately. |
| `SEMANTIC_WEIGHT` | `0.25` | Sits alongside the `1.0` core simplex (~20% share when active). It applies only to a request with words no rule reads; for any other it sits out. Chosen by judgement; section 2.1 shows how little the pick depends on it. |
| `SEMANTIC_CONFIDENCE` | `0.85` | Dense embeddings are automated semantic estimates, never 1.0 human ground truth; keeping $c < 1$ applies honest shrinkage consistent with the rest of the model. |
| `DISTANCE_WEIGHT` | `0.15` | Tier 1 (`api/location.py`) already prunes restaurants beyond `10 km` when closer options match. Because surviving restaurants are already nearby, a larger distance weight would add a near-constant offset to every dish and mute the user's three sliders. Linearly decays from `1.0` at `≤ 3 km` to `0.0` at `12 km` (matching Islamabad's sector geometry). |
| `CONTEXT_WEIGHT` / `CONTEXT_WEIGHT_EXPLICIT` | `0.10` / `0.30` | Implicit clock/weather signals (e.g., hot afternoon >32°C, cold evening <12°C, late night) are weak nudges (`0.10`) so they never hijack an explicit preference. When the user explicitly names a meal or asks for something *"filling"* (`0.30`), context becomes a primary tie-breaker. |
| `CRAVING_IMPORTANCE` | `4.0` | For a user with a known taste, a craved flavour (*"something spicy"*) gets 44% of the taste weight (`4 / (4 + 5)`): the largest single share, against 11% for each other dimension, but less than the five others together (5.0 would tie them). So the craving leads without erasing the learned taste. For a guest only the craved dimensions count, so this constant changes nothing. |
| `NEUTRAL_UTILITY` | `0.50` | Exact midpoint of $[0, 1]$: maximum-entropy neutral prior for missing data. |
| `PEER_PULL` / `PEER_SATURATION` | `0.15` / `3` | Collaborative signal closes at most 15% of the remaining gap to `1.0`, saturating at 3 similar-taste approvals. Upward-only so cold-start or niche dishes are never penalized for having few users. |
| `NOVELTY` multipliers | `0.7` (rejected), `0.8` (≤3d), `0.9` (≤7d) | Strong enough to prevent recommending the same dish twice in a row while still allowing an overwhelmingly superior match to recover after a week. |
| Provenance confidences | Price: `1.0 / 0.9 / 0.6`; Nutrition: `1.0 / 0.7 / 0.4`; Taste: `0.8 / 0.5 / 0.4 / 0.25`; Auto-imported: `× 0.85` | Directly encodes data lineage: human-verified menu prices carry `1.0`, unverified OCR prices `0.6`; taste values from source templates carry `0.8` (not `1.0`, since no human tasted the dish), down to `0.25` for global priors. |

---

### 2.1 How Much the Pick Depends on These Weights

The weights are judgements, not fitted values, so `scripts/weight_sensitivity.py` measures what happens when each one is wrong. It fetches the real candidates for 31 requests (the 23 golden ones and 8 that describe a situation), then ranks them again with each weight multiplied by 0.5, 0.75, 1.25 and 1.5. The gap is how far below the original pick the new one scored, by the model as it stands.

| Weight | Picks changed, of 31 (× 0.5 / 0.75 / 1.25 / 1.5) | Largest gap |
|---|---|---|
| Health | 12 / 2 / 2 / 3 | 0.053 |
| Budget | 2 / 1 / 4 / 12 | 0.050 |
| Taste | 7 / 2 / 0 / 0 | 0.044 |
| Meaning | 1 / 0 / 0 / 0 | 0.051 |
| Context | 1 / 1 / 0 / 1 | 0.021 |
| Craved flavour | 0 / 0 / 0 / 0 | – |
| Worst macro's share | 1 / 0 / 0 / 0 | 0.023 |

A 25% error in any one weight changes at most 4 of 31 picks, and then by less than 0.01 on a 0–1 score. Halving health or raising budget by half changes 12, usually to a dish scoring within 0.01: many dishes are nearly tied, which is also why the sliders have an effect. Every variation passes the golden set's 36 safety and 29 relevance checks.

The way the terms are combined matters more than the weights. With the same utilities:

| Combination | Picks changed, of 31 | Median / largest gap | Relevance | Safety |
|---|---|---|---|---|
| Plain average | 16 | 0.033 / 0.233 | 28/29 | 36/36 |
| Same weights, no confidences | 15 | 0.040 / 0.113 | 29/29 | 36/36 |
| TOPSIS (Hwang & Yoon, 1981), same weights | 15 | 0.035 / 0.090 | 29/29 | 36/36 |

So this is not a plain average under another name: the two disagree on half the requests. But disagreeing isn't being better, and these checks are too coarse to say which is right (29 of 29 against 28). That needs people's judgements (`eval/EVAL_SPEC.md`). All 31 requests are a guest's, so learned taste and distance aren't exercised, and the gaps are measured by the model itself.

---

## 3. Hybrid Semantic–Symbolic Context Search (Moving Beyond Keyword Matching)

### 3.1 Why Neither Pure Keyword Search nor Pure Vector/LLM Search Is Sufficient

- **Pure keyword matching** fails on contextual, occasion-based, and colloquial queries where the user's words do not appear in the dish name (e.g., *"warm comfort food for a rainy evening"*, *"light healthy office lunch"*, *"heavy desi breakfast nashta"*).
- **Pure vector/LLM search** is unsafe for food recommendation: dense embeddings have poor negation and hard-constraint fidelity (*"peanut-free"* or *"no nuts"* sits close to *"peanut"* in embedding space, risking anaphylaxis).

### 3.2 Mood4Food's Two-Tier Neuro-Symbolic Architecture

```mermaid
flowchart LR
    Q["User Query\n(Plain English / Roman Urdu)"] --> NLU["Stage 1: Intent Extraction\nGroq LLM (fallback: deterministic rules)"]
    NLU --> T1["Tier 1: Symbolic Hard Filter\nNeo4j SAFE_FOR_THE_USER\n(Allergies, Diet, Halal, Budget Ceiling)"]
    T1 -->|"Only 100% Safe Candidates"| T2["Tier 2: Hybrid MCDA + Semantic Scoring\nONNX MiniLM-L6-v2 (384-dim) + Health/Budget/Taste/Context/Distance"]
    T2 --> UI["Server-Driven UI\n1 Pick + Funnel + MCDA Breakdown + 12-Fact Provenance"]
```

- **Tier 1 (Symbolic Hard Safety):** One Neo4j Cypher query (`SAFE_FOR_THE_USER`) removes every dish that violates allergies, diet, halal, or budget ceilings — and withholds dishes with unknown allergens whenever an allergen is excluded. Semantic search **never** overrides Tier 1.
- **What is searched by meaning** (`tier_1/context_search.py`): only the part of a request no rule reads. *"Something spicy under 1000"* is read in full by rules and is never embedded. *"Something for a rainy evening, no chicken"* is searched for *"something for a rainy evening"*: what the request refuses is cut out first, because an embedding can't read "no" (*"no onion"* sits next to Onion Rings), and Tier 1 excludes it. Roman Urdu is put into English first (*"barish"*, *"nashta"*), from a fixed glossary.
- **Retrieval:** among the dishes Tier 1 let through, the 100 closest in meaning are kept. It can only narrow, so it can't bring back a dish a rule removed. A dish's similarity is the higher of two: the request against its whole description, and the request against each **situation** the dish suits. The second is there because one part of a long description counts for little: before it, *"it is freezing outside"* scored about zero for every dish. The nine situations are written by hand, as 18 sentences (`SITUATIONS` in `tier_2/semantic_index.py`); that request nearly repeats one of them, so it shows the mechanism and is not evidence that it generalises.
- **What a dish suits is decided by rule, not by the model** (`dish_facets`): warming (a soup, a karahi, a pulao by name), for sharing (serves two or more), high in protein (30 g or more) and so on. The model only decides which situation the request describes. So a reason such as *"Like what you described: a warming dish for cold or rainy weather"* states something recorded about the dish.
- **Vectors:** `pipeline/build_embeddings.py` embeds all 2,545 dishes offline with **`ONNXMiniLM_L6_V2`** (384 dimensions, ONNX Runtime, no PyTorch), and `pipeline/seed.py` writes each to its dish in Neo4j, where its description hasn't changed since. Only the request is embedded while someone waits. Memory on Render's free tier hasn't been measured.
- **Calibration:** similarities map through fixed bounds (`[0.15, 0.62]` → `[0, 1]`), not per-query min–max, and when nothing reaches 0.30 the term sits out instead of ranking noise. These bounds were set by hand on example requests.
- **The food check:** a request with no food word (*"it is freezing outside"*) is let in when it is closer to situations people eat in than to other subjects. *"What is the capital of France"* is still refused.
- **Baseline:** `SEMANTIC_SEARCH=0` switches all of it off. With it off, the golden set's 23 picks are the same as before this work. With it on, two change (*"comfort food"* and *"a heavy protein meal for the gym"*), and the checks are 36/36, 29/29 and 92/92 either way.
- **How far it generalises:** 14 phrasings tried after it was built: 5 found the right situation (*"caught in a downpour"*, *"got the flu"*, *"I can barely swallow"*, *"cousins are visiting"*, *"snow on the Margallas"*), 1 was debatable (*"need to stay awake in class"*: light), 1 was wrong (*"I'm shivering"*: cooling) and 7 found none. A small, informal check by the authors.
- **What isn't known:** whether people prefer the results. The golden set has no request that only describes a situation. The labelled evaluation (`eval/EVAL_SPEC.md`) is what will say. *"Romantic"* is not searched: the app has no data on a restaurant's atmosphere and says so. *"I had a terrible day at work"* is let in, but is like no description closely enough to narrow anything.

---

## 4. The Data Lakehouse (Medallion) Architecture

Mood4Food's offline and online data infrastructure implements the **Medallion Data Lakehouse** pattern (Bronze → Silver → Gold) adapted for zero-cost open infrastructure:

```mermaid
flowchart TD
    subgraph Bronze ["Bronze Zone — Raw Unstructured & External Sources"]
        B1["Menu Photographs\n(48 Islamabad Restaurants)"]
        B2["Raw OCR Extractions\n& Hand-Verified Logs"]
        B3["Open Reference Snapshots\n(USDA SR Legacy, Open Food Facts, OSM)"]
    end

    subgraph Silver ["Silver Zone — Curated, Enriched & Validated (pipeline/)"]
        S1["Controlled Ingredient Vocabulary\n& 8-Group Allergen Inference"]
        S2["USDA Bootstrap-Calibrated Nutrition\n(Fat share: 68% -> 50%; bias +20.1 -> +2.8 pp)"]
        S3["Quarantine Gate\n(247 suspect rows isolated, never deleted)"]
        S4["data/dishes_v2.csv\n(2,545 dishes with 12-fact per-row provenance)"]
    end

    subgraph Gold ["Gold Zone — Multi-Model Serving Layer"]
        G1["Neo4j Knowledge Graph\n(Symbolic constraints, accounts, events)"]
        G2["Dense Vector Index\n(data/dish_embeddings.npz + ChromaDB taste index)"]
        G3["Redis Session Contracts\n(Dialogue state, candidate pools, weather cache)"]
    end

    B1 --> S1
    B2 --> S1
    B3 --> S2
    S1 --> S3
    S2 --> S3
    S3 --> S4
    S4 --> G1
    S4 --> G2
```

- **Why Lakehouse rather than a single SQL table:** Menu data arrives as unstructured photographs and noisy OCR text (Bronze), requires repeatable, auditable enrichment and quarantine with per-field lineage (Silver), and must be queried simultaneously as a **relational/constraint graph** (Neo4j), a **semantic vector space** (MiniLM embeddings + ChromaDB), and **low-latency session state** (Redis) in the Gold serving layer.
- **Data Governance:** Raw data and derived datasets (`data/`, `data_review/`, `handoff_output/`) remain git-ignored to respect ODbL / open-data attribution obligations, while every served dish exposes its full 12-fact provenance dossier on screen (*"How we know this dish"*).

---

## 5. Justification for Representative Stock Imagery

### 5.1 Legal and Ethical Rationale

Mood4Food deliberately does **not** scrape dish photographs from Foodpanda, Google Maps, Instagram, or Facebook:
- Automated scraping of delivery platforms violates Terms of Service and intellectual property rights over commercial restaurant photography.
- Menu photographs collected by the team show printed menu text (names and prices), not individual plated dishes.
- Photos come from two open sources, each shown labelled `"Representative image"`: **Unsplash** (Unsplash License, no credit required) and **Wikimedia Commons** (CC BY, CC BY-SA, CC0 or public domain). Commons photos are the ones Wikipedia's own articles use to show the dish, and each is credited on screen beside the photo, with author, licence and a link, as its licence requires ([tier_1/photo_credits.py](../tier_1/photo_credits.py)).

### 5.2 One Rule: No Photo Is Better Than a Wrong One (revised 2026-12-05)

The panel's criticism, that the stock images don't match the dishes, was correct. Most of the mismatch came from one design choice: a dish whose name matched no photo got its **category's** photo, so every "continental" dish showed a steak (including chicken cordon bleu), every Afghan dish a curry (including mantu dumplings), every drink a cocktail (including mineral water), and every fast-food dish a burger (including fried chicken). Some word groups also shared a photo across different dishes: spring rolls and pakoras showed a samosa, chai showed latte art, kheer and gulab jamun showed a chocolate cake.

The mapper in [tier_1/symbolic_anchoring.py](../tier_1/symbolic_anchoring.py) now follows one rule: a photo goes only on a dish it actually shows.
- **Category photos only where the category is one kind of dish.** That leaves pizza. Every other category's fallback was removed.
- **Each word group narrowed to what its photo shows.** Every photo was checked by eye against the dish names it lands on.
- **The main part of a name decides, never the side.** "Chicken Broast With Fries" is fried chicken, not fries; "Kung Pao Chicken With Egg Fried Rice" is kung pao.
- **Known dishes without an honest photo are blocked**, so a broader word later in the list can't give them a wrong one ("cinnamon roll" never gets the wrap photo).
- **25 new photos from Wikimedia Commons** for dishes Unsplash lacks: chicken tikka and boti, naan, chai in a clay cup, lassi, daal, raita, haleem, chapli kebab, mantu, pakora, spring rolls, gulab jamun, kheer, gajar halwa, kunafa, baklava, cheesecake, fried chicken, nuggets, falafel, fried prawns, fish and chips, plain rice, orange juice and mint margarita.
- Whole-word matching is kept, so `"platter"` never matches `"latte"`.

**Measured on all 2,298 recommendable dishes.** Before: 2,158 had a photo, but 608 of those (26.5%) got their category's photo of a different dish. After: 1,199 have a photo (52%), 17 of them through a category (pizza), and 227 use the new Commons photos. Of the 2,158 dishes that had a photo before, 892 keep the same one, 294 get a correct photo instead of a wrong one, and 972 now show none, because no photo available to us shows that dish. The screen is laid out to work without a photo. Regression tests: [tests/test_representative_image.py](../tests/test_representative_image.py).

---

## 6. Cross-Platform Mobile Architecture (Capacitor)

To deliver a native mobile experience without duplicating UI logic across three codebases, Mood4Food packages its React + Vite frontend using **Capacitor** (`pk.mood4food.app`):
- **Android (built & ready):** Native Gradle project (`frontend/android/`, `minSdk 24` / Android 7.0+, `targetSdk 36`) with automated GitHub Actions APK compilation (`.github/workflows/android-apk.yml`).
- **Native capabilities:**
  - `CapacitorHttp` + `CapacitorCookies` route API requests through Android's native HTTP stack, preserving `httpOnly` `SameSite=lax` session and authentication cookies without weakening backend security.
  - `@capacitor/geolocation` provides native device GPS for distance-based restaurant filtering (`≤ 10 km` radius).
- **iOS readiness:** Because the app is built on standard Capacitor plugins (`@capacitor/core`, `@capacitor/geolocation`), adding the native iOS Xcode target requires only `npx cap add ios` on a macOS build host — zero UI or API rewrite.

---

## 7. Foundational Groundwork & Literature Positioning

Mood4Food builds on four established research areas:
1. **Multi-Criteria Decision Analysis (MCDA) & Utility Theory** (Keeney & Raiffa, 1976; Figueira et al., 2005): Formal additive value functions over heterogeneous objectives (health, cost, taste, distance) with explicit preference weights.
2. **Uncertainty-Aware Recommendation & Shrinkage Estimation** (James–Stein / Bayesian shrinkage toward a neutral prior): Discounting noisy or imputed feature estimates proportionally to provenance confidence so missing data does not distort rankings.
3. **Neuro-Symbolic AI for Safety-Critical Filtering**: Combining neural language/semantic understanding (LLM intent parsing + dense MiniLM embeddings) with deterministic symbolic constraint satisfaction (Neo4j Cypher predicates) so statistical models never override hard dietary/allergy safety rules.
4. **Critique-Based Conversational Recommender Systems** (Burke, 2002; McGinty & Smyth, 2006; Jannach et al., 2021): Bounded mixed-initiative dialogue (at most 2 high-value counterfactual questions) followed by unit-critique refinements (*cheaper, lighter, spicier, milder, more filling, something different*) operating over the held candidate pool.

**Existing empirical verification in the repository:**
- **530+ automated tests** (`pytest`), including candidate contract guards, photo regression tests, semantic search tests, server-driven UI tests, and live browser tests.
- **23-query Golden Set** (`scripts/golden_set.py`): Safety **36/36**, Relevance **29/29**, Plausibility **92/92**.
- **USDA Nutrition Calibration** (`scripts/calibrate_nutrition.py`): 113 local dishes matched against 28 USDA whole-measured restaurant dishes, validated with 2,000 bootstrap resamples (reducing fat-share bias from **+20.1 pp → +2.8 pp**).

---

## 8. 60-Second Spoken Defense Answers (Viva Cheat-Sheet)

- **"Why did you replace Nash Equilibrium?"**
  > *"Nash Equilibrium models independent rational players choosing best-response strategies against each other. In food recommendation, health, budget, and taste aren't strategic opponents — they're criteria of one user's preference ordering, and a Nash equilibrium can even be Pareto-dominated. Confidence-weighted MCDA models what is really there, one person's trade-off between criteria, and lets us shrink uncertain data toward a neutral 0.5 prior."*

- **"Aren't you just using basic averages?"**
  > *"No — if you open 'The scores' on any dish, you can see the exact formula: every term is weighted by user-controlled or learned weights, multiplied by its provenance confidence, and shrunk toward 50 when uncertain. Inside those terms we use asymmetric AMDR macro penalties so high fat can't hide behind carbs, L1 intensity-aware flavour distance instead of cosine, continuous band-to-rank budget blending, novelty decay, ChromaDB peer pull, and 384-dim ONNX semantic similarity."*

- **"Why are you using keyword matching instead of context-based search?"**
  > *"We don't rely on it any more. An LLM reads the sentence, a fixed embedding model finds dishes by meaning, and rules enforce safety and compute the score. It is embedding search over situations we defined by hand: 'caught in a downpour' shares no word with them and still finds warming dishes. It is patchy: of 14 new phrasings, 5 were clearly right and 7 matched no situation, where we narrow nothing rather than guess. 'No onion' never reaches the embedding, because embeddings can't read 'no', and nothing the model finds can bring back a dish the allergy rules removed."*

- **"How did you choose the weights?"**
  > *"By judgement, and we tested how much that matters. Changing any one weight by 25% changes at most 4 of 31 picks, each by less than 0.01. A plain average changes 16 of 31, so the method matters more than the numbers. Which one people prefer is what our labelled evaluation is for."*

- **"Where is your Data Lake concept?"**
  > *"Our pipeline implements a three-zone Medallion Lakehouse: Bronze holds raw menu photographs, OCR logs, and USDA/Open Food Facts snapshots; Silver (`pipeline/` → `dishes_v2.csv`) performs vocabulary normalization, allergen inference, USDA bootstrap calibration, and isolates 247 suspect rows into quarantine with 12-fact per-row provenance; Gold serves the curated data simultaneously through Neo4j, our 384-dim vector index, and Redis session contracts."*

- **"Why stock images, and why did they mismatch?"**
  > *"You were right that they didn't match. We won't scrape restaurant photos, so every photo is an open-licence one, labelled 'Representative image', and the Wikimedia ones carry their photographer's credit. The mismatch came from giving a dish its category's photo when nothing matched its name, so cordon bleu showed a steak and mantu showed a curry. Now a photo goes only on a dish it actually shows: we removed the category fallbacks, checked every photo against the dishes it lands on, and added 25 photos of Pakistani dishes from Wikimedia Commons. About half the dishes have a photo now. The other half have none, because a wrong photo misleads and no photo doesn't."*
