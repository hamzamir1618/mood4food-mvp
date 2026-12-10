# 1. How a request becomes a dish

This is the whole journey, from the words you type to the one dish on screen. Each step says what happens, why, and which file does it. The maths of the scoring step is in [2_THE_SCORING_MATH.md](2_THE_SCORING_MATH.md).

Checked against the code on branch `final-eval` on 9 December 2026.

---

## The big idea in one paragraph

Mood4Food uses a language model (an LLM) for one thing only: **reading your sentence** and filling in a form (budget, allergies, flavour, kind of food). Everything after that is **fixed rules and arithmetic** over a database of real dishes from real Islamabad menus. Because the rules are fixed, every pick can be explained, tested and repeated. This is the claim to defend in front of the panel. The LLM never picks the dish, and it never writes the explanation.

There are three stages, called **tiers**:

| Tier | Job | Analogy |
|---|---|---|
| **Tier 1** | Read the request, then **remove** every dish that is not allowed or doesn't match | A bouncer with a list |
| **Tier 2** | **Score and rank** what is left; the top one wins | A judge with a scorecard |
| **Tier 3** | Add the details: restaurant, map, recipe | A waiter bringing the plate |

The most important rule between the tiers: **Tier 2 can only rank what Tier 1 let through. It can never add a dish.** So if Tier 1 removed everything with peanuts, no peanut dish can ever win, whatever it would have scored. Safety is a filter, not a score.

---

## Running example

Throughout, we follow one real request: **"something spicy under 1000"**.

Real result (local app, 9 Dec 2026): 530 dishes allowed → 93 that are properly spicy → winner **Thai Spicy** from Ginyaki, Rs 599, total score 0.885.

---

## Step 0: The conversation layer decides what kind of message this is

**File:** `dialogue/manager.py` (`handle`)

Before anything is searched, the app asks: is this a new request, an answer to a question I asked, a tap on a button like "cheaper", or a follow-up like "same but in G-9"?

- A follow-up changes the request you already made (`dialogue/followup.py`).
- A message that isn't about food ("what's the weather") is politely refused (`tier_1/domain.py`).
- Rules you said earlier in the session ("I'm allergic to peanuts") are remembered and added to every later request until you tap **Start over** (`dialogue/memory.py`). Remembering can only **add** rules, never remove them silently.

## Step 1: Read the sentence (the only LLM call)

**Files:** `tier_1/groq_extractor.py` (the LLM), `tier_1/keyword_extractor.py` (the backup), `api/pipeline.py` (`read_request`)

The sentence goes to a language model (`openai/gpt-oss-120b`, served free by Groq). It returns a filled-in form, called the **intent**. For our example, roughly:

```
budget_max_pkr: 1000
mood_vector:    { spice: 0.9 }      ← "how much of each flavour you want", 0 to 1
preferred_category: none
allergens: none, vegan: no, vegetarian: no, halal: no
```

If the LLM is down or rate-limited, a **keyword reader** (plain pattern matching, no AI) fills the same form. The app still works, just reads less.

Then **rules read what the form has no box for** (`tier_1/query_words.py`, `api/pipeline.py`):
- "cheap" with no number, "healthy", "filling", "fancy";
- a place ("near Blue Area"), a group ("for 4");
- a flavour you *don't* want ("not too spicy");
- contradictions ("cheap but most expensive"), which are pointed out, not ignored.

One safety detail: the budget ceiling is a hard filter, so it must come from **your** words, never from the model guessing.

## Step 2: Tier 1, the safety filter (database query)

**File:** `tier_1/symbolic_anchoring.py` (`run_anchoring_pipeline`, `query_safe_candidates`, the `SAFE_FOR_THE_USER` query)

The dishes live in a **graph database** (Neo4j). One query removes, all at once:

- every dish with an allergen you named. A dish whose allergens are **unknown** is also removed when you named any allergy: "we don't know" is treated as "not safe";
- non-vegan / non-vegetarian / non-halal dishes, if you asked for that;
- foods you excluded ("no beef");
- dishes over your budget;
- side orders and add-ons (it recommends meals), and drinks unless you named a drink.

Example: 1,840 recommendable dishes → **530** under Rs 1,000 with no other rules.

**These rules are never loosened.** Everything after this point may be loosened when too little is left, but never allergies, diet or halal.

## Step 3: Tier 1, the matching filters (these *can* be loosened)

Still in `run_anchoring_pipeline`. Each filter narrows the list further, **only if at least 3 (sometimes 5) dishes are left**; otherwise it is skipped and the app tells you what it gave up. That message is the **relaxation notice**.

In order:
1. **Kind of food** ("chinese", "desi"): keep that category.
2. **A dish by name** ("biryani"): keep dishes with that name.
3. **An ingredient named** ("chicken karahi" → karahis that say chicken).
4. **Flavour**: the strongest flavour you asked for must be at least **0.4** on the dish's 0-to-1 scale. Example: 530 → **93** spicy dishes. Two flavours ("sweet and spicy") must both be ≥ 0.4.
5. **Desi sweets**: "desi" + "sweet" keeps halwa, kheer, gulab jamun and the like by name.
   **Served cold**: "something cold" keeps dishes whose names say they're cold (salads, raita, chaat, kulfi, sushi), because no data says how a dish is served. If the cold dishes are in another cuisine, the trade-off box offers to switch: "Try Chinese or Asian instead".
6. **Flavours you don't want** ("not sweet") are removed.
7. **Cooking method** ("grilled", "not fried").
8. **Closeness**: if something had to be loosened, each dish gets a "how much of what you asked does it meet" count, and those closest go first.
9. **Search by meaning**: words no rule understands ("for a rainy evening") are compared by an AI embedding model (see file 3). Only the 100 closest dishes are kept. It runs last, so it can only narrow, never add.

Every step is recorded in a **trace**, which becomes the "how I got here" walkthrough on screen (`ui/walkthrough.py`).

## Step 4: Distance (if you gave a location)

**File:** `api/location.py`

Each restaurant's straight-line distance from you is worked out with the **haversine formula** (distance on a sphere, "as the crow flies"). Restaurants over **10 km** are dropped, unless nothing nearer matches.

## Step 5: If nothing fits everything, offer trade-offs

**File:** `tier_2/trade_offs.py`

When the request can't be met in full ("spicy chicken under 200"), the app tries changing **one thing at a time** (raise the budget to the smallest round price that fits / forget one ask), ranks each version, and offers up to 3 choices, each with the dish it would give. You choose what to give up; the app doesn't guess.

## Step 6: Ask a question, only if it would change the answer

**File:** `dialogue/questions.py`

Before showing a pick, the app may ask **at most 2 questions** (budget, flavour, cuisine, who's eating). It doesn't ask from a script. For each possible question it **pretends you gave each answer**, re-ranks the top 150 dishes, and counts how many answers would change the winner. It asks only if **at least half** the answers would change the pick. This is called **counterfactual question selection**: "would knowing this change my mind?"

Example: for "give me smth desi and fast food and sweet" (no budget given) the app asked "Roughly how much do you want to spend?", because the answers would change the pick. For "something spicy under 1000" a budget is already given, so it isn't asked.

## Step 7: Tier 2, score and rank

**Files:** `tier_2/scoring.py` (all the maths), `tier_2/consensus_manager.py` (runs the ranking)

Each of the 93 dishes gets scores between 0 and 1 for:

| Score | Question it answers |
|---|---|
| **taste** | How close is its flavour to what you asked for? |
| **budget** | How well does its price fit your limit? |
| **health** | How healthy is it, for your goal? |
| **context** | Does it suit the time of day, the weather, a meal? |
| **meaning** | How close is it to the words no rule could read? |
| **distance** | How near is the restaurant? |

Each score also has a **confidence** (how much the data behind it can be trusted). The scores are combined into one total, the **U_total**. Highest wins. Ties are broken by the other scores, then alphabetically, so the same request always gives the same answer.

The full maths, worked by hand with the real numbers, is in [2_THE_SCORING_MATH.md](2_THE_SCORING_MATH.md).

Result: **Thai Spicy 0.885**, Dumpling in Schezuan Sauce 0.832, Spicy Pepper Fish 0.822.

## Step 8: Build the shortlist

**File:** `tier_2/consensus_manager.py` (`shortlist`, `without_sizes`)

- The top 5 are shown, with sizes of the same dish merged ("Fajita (Medium)" and "Fajita (Large)" count once).
- The 5th place may be a **stretch**: the best dish from a kind of food none of the others are, scoring at least 80% of the winner, labelled "Something different". This avoids a **filter bubble**.
- "Surprise me" picks randomly among the top 5. Every other request is deterministic.

## Step 9: Tier 3, details

**File:** `tier_3/fulfillment_engine.py`

Adds restaurant details, a map link and a recipe for the winner.

## Step 10: Explain

**Files:** `tier_2/scoring.py` (`summary`, the `reasons`), `ui/walkthrough.py`, `ui/` (the screen layout)

Every sentence on screen is built from the numbers by fixed templates, not written by the AI:
- **Summary:** "It comes in Rs 401 under your limit, and is a balanced meal, at around 1,035 kcal."
- **Reasons per score:** "You asked for spicy, and this is strongly spicy."
- **Walkthrough:** "I started from all 1,840 dishes… 93 of them are properly spicy… Thai Spicy came out on top."

## Step 11: After the pick

- **Sliders** (health / price / taste) re-rank the same list instantly with new weights (`api/recalculate.py`).
- **Buttons** like "cheaper", "spicier", "fancier", "something different" refine the request (`dialogue/critiques.py`).
- **"This one"** (approve) teaches the app your taste (`accounts/learning.py`, see file 3).

---

## The one-minute version for the panel

> "The LLM only fills in a form from your sentence. Tier 1 is a database filter: allergies, diet, halal and budget remove dishes outright and are never relaxed; softer wishes narrow the list only while at least three dishes are left. Tier 2 scores each remaining dish on taste, price, health, context, meaning and distance, each from 0 to 1 with a confidence, and combines them with a confidence-weighted average. The highest wins. Every sentence of explanation is generated from those numbers by templates, so everything you see can be traced back to data and a rule."
