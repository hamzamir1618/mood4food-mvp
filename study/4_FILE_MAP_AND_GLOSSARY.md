# 4. File map and glossary

## Which file does what

Ordered as a request flows. **Bold** files are the ones worth reading line by line for the maths.

| Stage | File | What it does |
|---|---|---|
| Entry | `orchestrator.py` | Starts the web server (FastAPI) and connects every route |
| Entry | `api/chat.py` | The `/chat` endpoint the app talks to |
| Conversation | `dialogue/manager.py` | Decides what each message is: new request, answer, button, follow-up |
| Conversation | `dialogue/questions.py` | Counterfactual question choice |
| Conversation | `dialogue/critiques.py`, `dialogue/state.py`, `dialogue/pool.py` | "Cheaper", "spicier"… and the current pick |
| Conversation | `dialogue/memory.py`, `dialogue/followup.py` | Remembered rules, typed follow-ups |
| Reading | `tier_1/groq_extractor.py` | The only runtime LLM call |
| Reading | `tier_1/keyword_extractor.py` | The non-AI fallback reader |
| Reading | `tier_1/query_words.py`, `tier_1/places.py` | Rules for words the form has no box for |
| Reading | `tier_1/domain.py` | Refuses messages that aren't about food |
| Pipeline | `api/pipeline.py` | Runs the whole chain for one request |
| Tier 1 | **`tier_1/symbolic_anchoring.py`** | The database query and the filtering funnel (`run_anchoring_pipeline`) |
| Tier 1 | `tier_1/asks.py` | Splits a request into asks; closeness 1 / 0.5 / 0 |
| Tier 1 | `tier_1/context_search.py` | Search by meaning: keeps the 100 closest |
| Location | `api/location.py` | Haversine distance, the 10 km rule |
| Tier 2 | **`tier_2/scoring.py`** | Every score, every constant, the master formula (`score_dish`), ranking (`rank`), reasons |
| Tier 2 | `tier_2/consensus_manager.py` | Runs the ranking, builds the shortlist and the stretch pick |
| Tier 2 | `tier_2/semantic_index.py` | The embedding model and cosine calibration |
| Tier 2 | `tier_2/context.py` | Hour, live weather, recent history |
| Tier 2 | `tier_2/trade_offs.py` | "Nothing fits everything: which would you change?" |
| Tier 1/2 | `tier_1/persona_manager.py` | The 7 personas and their weights |
| Tier 3 | `tier_3/fulfillment_engine.py` | Restaurant details, map, recipe |
| Learning | **`accounts/learning.py`** | Taste update, importance, weight nudge, peers |
| Learning | `accounts/taste_index.py` | ChromaDB similar-taste lookup |
| Explaining | `ui/walkthrough.py`, `ui/provenance.py`, `ui/compose.py` | Walkthrough, "how we know this", screen layout |
| Data | `pipeline/` | Builds the dataset and loads Neo4j (offline) |
| Frontend | `frontend/src/` | React app; `frontend/android/` is the Capacitor Android wrap |
| Tests | `tests/` | About 900 automated tests |

## Docs worth reading (all current as of 9 Dec 2026)

| Doc | What's in it |
|---|---|
| `docs/DECISION_CORE.md` | The full technical spec of the scoring, written by the team |
| `docs/METHODOLOGY_AND_JUSTIFICATIONS.md` | The formula in maths notation, why each constant, why not Nash, a viva cheat-sheet (§8) |
| `docs/CONVERSATION.md` | Questions, critiques, the turn contract |
| `docs/LEARNING.md` | The learning rules |
| `docs/DATA_PIPELINE.md`, `docs/PHASE1_DATA_DECISIONS.md`, `docs/ENRICHMENT_METHODOLOGY.md` | The data |
| `docs/DIAGNOSTIC_HISTORY.md` | Past bugs and why things are the way they are |
| `docs/SERVER_DRIVEN_UI.md` | How the server composes the screen |
| `eval/EVAL_SPEC.md`, `eval/runs/*.md` | Evaluation design and results |
| `_private/VIVA_PREP.md` | The team's own viva prep (not in git) |

## Names in the code that sound misleading

| In the code | What it really is |
|---|---|
| "agent", "Health Agent", `AGENTS` | One of the three main scores. There are no independent agents. |
| `run_debate`, "debate", "consensus" | Ranking by the weighted formula. The name is left over from the dropped Nash-equilibrium idea. |
| "symbolic anchoring" | Tier 1: the rule-based database filter |
| "grounded intent" | The filled-in form from reading the request |
| "candidate evaluation", "decision blueprint" | Tier 1's output (the allowed dishes) and Tier 2's output (the ranked result) |
| "relaxation" | A soft filter skipped because too few dishes were left |
| `u_total` | The final score of a dish |

## Glossary (plain words)

| Term | Meaning |
|---|---|
| **AMDR** | Healthy ranges for the share of calories from protein, carbs and fat |
| **Ablation** | Turning one part off to measure what it adds |
| **Baseline** | A simple system to compare against (here: keyword search) |
| **Collaborative filtering** | Recommending what similar people liked |
| **Confidence** | How much a score's underlying data can be trusted, 0 to 1 |
| **Constraint (hard / soft)** | Hard: must hold (allergy). Soft: wanted if possible (spicy). |
| **Cosine similarity** | How alike two lists of numbers are in direction; 1 is identical |
| **Counterfactual** | "What would happen if…": used to choose questions |
| **Cypher** | Neo4j's query language |
| **Embedding** | A list of numbers representing the meaning of a text |
| **Exponential moving average** | Updating an average by moving part-way toward each new value |
| **Graph database** | A database of nodes and links (Neo4j) |
| **Haversine** | Formula for distance between two points on a sphere |
| **Intent extraction** | Turning a sentence into a structured form |
| **Inverse-variance weighting** | Trusting consistent signals more than noisy ones |
| **L1 / Manhattan distance** | Adding up the sizes of the differences, position by position |
| **LLM** | Large language model (here gpt-oss-120b via Groq) |
| **MCDA / weighted sum model** | Score options on several criteria, weight, add up |
| **Neuro-symbolic** | Combining neural models (fuzzy) with rules (guaranteed) |
| **Percentile rank** | The share of options a value beats |
| **Prior** | What you assume before evidence; here 0.5 |
| **Provenance** | Where a piece of data came from |
| **Redis** | Fast in-memory store, used for session state |
| **Relaxation** | Loosening a soft filter when too little is left |
| **Revealed preference** | Learning what someone values from what they choose |
| **Shrinkage** | Pulling an uncertain estimate toward a neutral value |
| **Utility** | A score from 0 (worst) to 1 (best) for one criterion |
| **XAI** | Explainable AI |
