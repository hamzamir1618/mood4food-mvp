# 2. The scoring maths, from zero

This explains how Tier 2 turns a list of allowed dishes into one winner. It assumes no maths beyond fractions and percentages. Every number here is a named constant in `tier_2/scoring.py`. The worked example uses **real numbers** printed by the real code on 9 December 2026.

If a number here ever disagrees with `tier_2/scoring.py`, the code is right and this file is out of date.

---

## Part A: The idea before the maths

Imagine three friends judging a dish:
- a **health** friend,
- a **budget** friend,
- a **taste** friend.

Each gives the dish a mark out of 1. You care about them equally, so you average their marks. That is the core of it.

Three problems make it more than a plain average, and each one has a fix:

1. **Some friends are guessing.** The health friend may have a reliable calorie count for one dish and a rough estimate for another. A guess shouldn't count as much as a fact. **Fix: confidence.** Each mark comes with "how sure am I", and an unsure mark is pulled toward "average" (0.5).
2. **You don't care about everything equally.** Someone who says "cheap" cares more about price. **Fix: weights.** Each friend's mark is multiplied by how much you care about that friend.
3. **Some friends have nothing to say.** With no location, the distance friend has no opinion. Giving that dish a 0 would be unfair; giving it a 1 would be a free pass. **Fix: "doesn't apply".** That friend simply sits out, and the others decide.

The names for this, if the panel asks:
- **Multi-Criteria Decision Analysis (MCDA)**, specifically a **weighted sum model** (also called *simple additive weighting*). You score each option on several criteria, multiply each by its importance, and add up.
- **Shrinkage toward a neutral prior**: pulling an unsure mark toward 0.5. A *prior* is what you assume before you have evidence. The same idea is used in a "Bayesian average", like a product rating that starts near average until enough reviews come in.

---

## Part B: The master formula

For one dish:

```
              sum over the scores that apply of:  weight × ( confidence × score  +  (1 − confidence) × 0.5 )
U_total  =   ─────────────────────────────────────────────────────────────────────────────────────────────  × novelty  (+ peer pull)
                              sum of the weights of the scores that apply
```

In maths notation (this is in `docs/METHODOLOGY_AND_JUSTIFICATIONS.md` §1.2):

$$U_{total}(d) = \frac{\sum_{k} w_k\,[\,c_k u_k + (1-c_k)\cdot 0.5\,]}{\sum_k w_k}\cdot \eta(d) + \Delta_{peer}(d)$$

Reading it piece by piece:

| Symbol | Plain meaning | Range |
|---|---|---|
| *k* | one of the scores: health, budget, taste, context, meaning, distance | – |
| u_k | the dish's score on *k* ("utility") | 0 to 1 |
| c_k | how much the data behind that score can be trusted ("confidence") | 0 to 1 |
| w_k | how much that score matters ("weight") | see Part D |
| 0.5 | the neutral value a doubtful score is pulled toward (`NEUTRAL_UTILITY`) | – |
| η (eta) | novelty: a small penalty if you were shown this dish recently | 0.7 to 1 |
| Δ peer | a small bonus if people with your taste approved it | 0 to 0.15 of the gap to 1 |

**The key bracket, `c × u + (1 − c) × 0.5`, is a blend.** With confidence 1 you get the score itself. With confidence 0 you get 0.5. With confidence 0.7 you get 70% of the score and 30% of "average".

- A dish scoring 0.93 on health with confidence 0.7 counts as 0.7 × 0.93 + 0.3 × 0.5 = **0.80**.
- A dish scoring 0.20 with the same confidence counts as 0.7 × 0.20 + 0.3 × 0.5 = **0.29**.

So low confidence pulls good scores down and bad scores up: it makes the app **cautious** about data it can't trust.

**Dividing by the sum of weights** makes the result an average, so it stays between 0 and 1 however many scores apply.

---

## Part C: Worked example with the real numbers

Request: **"something spicy under 1000"**. Guest user (no account), no location, 1 pm.

What the code read (printed by the code):
```
weights: health 0.34, budget 0.33, taste 0.33     (the "balanced" default)
craved:  spice 0.9          ceiling: Rs 1,000      goal: balanced
```

The winner, **Thai Spicy** (Ginyaki, Rs 599), as the code scored it:

| Score | u (score) | c (confidence) | weight | c×u + (1−c)×0.5 | × weight |
|---|---|---|---|---|---|
| health | 0.9324 | 0.7 | 0.34 | 0.7×0.9324 + 0.3×0.5 = **0.8026** | 0.2729 |
| budget | 1.0 | 1.0 | 0.33 | **1.0** | 0.3300 |
| taste | 0.9 | 0.8 | 0.33 | 0.8×0.9 + 0.2×0.5 = **0.82** | 0.2706 |
| context | 1.0 | 1.0 | 0.10 | **1.0** | 0.1000 |
| meaning | – (doesn't apply) | | | | |
| distance | – (doesn't apply) | | | | |
| **sum** | | | **1.10** | | **0.9735** |

U_total = 0.9735 ÷ 1.10 = **0.8850**. The code printed **0.884999**. ✓

Why meaning and distance sat out:
- No words were left that the rules couldn't read, so there was nothing to search by meaning.
- No location was given, so there was nothing to measure from.

Third place, **Spicy Pepper Fish with Garlic Fried Rice** (Chinatown, Rs 750). It is also strongly spicy, but scored lower on health:

| Score | u | c | weight | blended | × weight |
|---|---|---|---|---|---|
| health | 0.6397 | 0.7 | 0.34 | 0.5978 | 0.2032 |
| budget | 1.0 | 1.0 | 0.33 | 1.0 | 0.3300 |
| taste | 0.9 | 0.8 | 0.33 | 0.82 | 0.2706 |
| context | 1.0 | 1.0 | 0.10 | 1.0 | 0.1000 |
| **sum** | | | 1.10 | | 0.9038 |

0.9038 ÷ 1.10 = **0.8217** (the code printed 0.82168). It lost on health alone. Part E shows why its health score is 0.64: it is "heavy on fat".

**Try it yourself:** drag the health slider to zero. The code then gives Thai Spicy **0.877** and the fish **0.845**: the fish moves up from third to second. Why the numbers aren't simpler:

- The three slider weights are rescaled to add up to 1 again, so budget and taste become **0.5** each.
- A budget weight of 0.5 is above the even setting (1/3). That switches on the price-ranking blend from Part E: price now counts partly as "how cheap is it compared with the other options" (s = 0.25).
- Thai Spicy (Rs 599) is cheaper than about 64% of the 93 options, so its budget score falls only to about **0.91**. The fish (Rs 750) is cheaper than about 36% of them, so its budget score falls to about **0.84**.
- Thai Spicy: (0.5 × 0.91 + 0.5 × 0.82 + 0.1 × 1) ÷ 1.1 ≈ **0.877**.
- The fish: (0.5 × 0.84 + 0.5 × 0.82 + 0.1 × 1) ÷ 1.1 ≈ **0.845**.

The lesson: moving one slider changes all the weights, and can change how a score itself is measured.

---

## Part D: Where the weights come from

The three main weights (health, budget, taste) always add up to 1. Context, meaning and distance have their own fixed weights on top.

**The main three, in order of who wins:**
1. **Sliders.** If the user moved them, they decide.
2. **A persona** the user picked. Each persona is a fixed set of weights (`tier_1/persona_manager.py`):

   | Persona | health | budget | taste |
   |---|---|---|---|
   | Balanced (default) | 0.34 | 0.33 | 0.33 |
   | Gym bro | 0.80 | 0.00 | 0.20 |
   | Health nut | 0.80 | 0.10 | 0.10 |
   | Frugal student | 0.00 | 0.80 | 0.20 |
   | Comfort seeker | 0.00 | 0.25 | 0.75 |
   | Adventurous foodie | 0.10 | 0.10 | 0.80 |
   | Sweet tooth | 0.10 | 0.30 | 0.60 |

3. **Learned weights** from a signed-in user's approvals (file 3).
4. **The request's own words**, when no slider was moved:
   - "cheap" / "sasta" / "affordable" → budget is raised to **0.6**, and the other two share the remaining 0.4 in their old proportions.
     *Example:* from balanced, health becomes 0.34/0.67 × 0.4 = **0.203** and taste **0.197**.
   - "healthy", or a goal like "high protein" → health raised to **0.6** the same way.
   - Both "cheap" and "healthy" → **0.4** each, and taste gets what's left (0.2).
   - "fancy" / "treat myself" / "birthday" → budget drops to **0.15**: price barely matters.

**The fixed extra weights:**

| Score | Weight | Why that size |
|---|---|---|
| context | 0.10, or **0.30** if you named a meal ("lunch") or said "filling" | Time and weather are weak hints; a named meal is something you actually said |
| meaning | 0.25 | Only applies when some words were unreadable by rules |
| distance | 0.15 | Kept small because far restaurants (> 10 km) are already removed in Tier 1 |

These sizes are **judgements, not fitted to data**. The project tested how much they matter (`scripts/weight_sensitivity.py`, results in `docs/METHODOLOGY_AND_JUSTIFICATIONS.md` §2.1). Changing any one weight by 25% changed at most 4 of 31 test picks, each time to a dish scoring within 0.01. That is the honest answer to "why 0.25?": it was chosen by judgement, and the result is not sensitive to it.

---

## Part E: Each score, one at a time

### Taste: how close is the flavour?

Every dish has six flavour numbers from 0 to 1: **sweet, salty, sour, bitter, umami (savoury), spice**. Your request becomes the same six numbers (the "mood vector"). Taste measures how far apart the two lists are:

```
distance = weighted average of | dish's value − wanted value |   over the six flavours
taste score = 1 − distance
```

`| x |` means "the size of the difference, ignoring minus signs". Adding up differences like this is called **L1** or **Manhattan distance**.

- A flavour **you asked for** counts **4 times** as much (`CRAVING_IMPORTANCE = 4`).
- For a guest with no known taste, **only** the asked-for flavours count.

*Example (Thai Spicy):* you asked spice 0.9; the dish has spice 0.8. The distance is |0.8 − 0.9| = 0.1, so the score is **0.9**.

*Why not cosine similarity?* Cosine (the angle between two lists of numbers) ignores **how strong** a flavour is. A barely-sweet side and an intensely sweet dessert can get the same cosine score (0.9234 in a test the project ran). The L1 distance sees the difference. This is in `docs/METHODOLOGY_AND_JUSTIFICATIONS.md` §1.3 and `docs/DIAGNOSTIC_HISTORY.md`.

- **If nothing was asked and no taste is known:** taste doesn't apply. It is not faked from a made-up profile.
- **Confidence:** 0.8 if the flavour came with the data or from keywords in the name, 0.5 from the dish's category, 0.4 from the restaurant's average, 0.25 from a global guess (`TASTE_SOURCE_CONFIDENCE`). It is multiplied by 0.85 if no person reviewed the row.

### Budget: does the price fit?

With a limit of Rs 1,000:
- **Rs 400 to 1,000** (40% to 100% of the limit) → score **1**. That is the "target band".
- **Under Rs 400** → between 0.6 and 1. A very cheap dish is fine, just less like what a Rs 1,000 budget was asking for.
  *Example:* Rs 300 → 0.6 + 0.4 × 300/400 = **0.9**.
- **Over the limit** can't happen, because Tier 1 removed those dishes.

With **no budget given**:
- Anything up to the **median price** of the options scores 1.
- Dearer dishes lose points, reaching 0 at the dearest 5%.
- Confidence is halved, so price counts only a little.

With **"cheap" but no number**: price is **ranked**. The cheapest option scores 1, the dearest 0, and the rest by the share of options dearer than it. This is a **percentile rank**.

**The budget slider blends the two:**
- At the even setting (1/3), the band decides.
- Pushed up, the score mixes in the rank: `score = (1 − s) × band + s × rank`, where `s = (w_budget − 1/3) ÷ (2/3)`.
- So the slider moves the pick smoothly instead of doing nothing until it crosses a line.

**Groups** ("dinner for 4 under 5000"):
- The limit is the table's, so each person's share is Rs 1,250.
- A dish is ordered `ceil(party ÷ serves)` times. `ceil` means "round up": a plate for one is ordered 4 times, a platter for 4 once.
- The cost per person is the price × number ordered ÷ party.

**Confidence:** 1.0 for a price matched to the menu, 0.9 verified, 0.6 unverified.

### Health: how healthy is it, for your goal?

Food energy comes from three **macronutrients**: protein and carbs give 4 kcal per gram, fat gives 9. From a dish's grams, the code works out what **share** of its calories each one gives.

**Balanced (the default goal)** uses the **AMDR**, the *Acceptable Macronutrient Distribution Ranges* from the US Institute of Medicine:

| Macro | Healthy share of calories |
|---|---|
| protein | 10% to 35% |
| carbs | 45% to 65% |
| fat | 20% to 35% |

Each macro scores 1 inside its range. Outside it, it falls to 0 over 15 percentage points. Then:
- **average** the three;
- if any macro is **over** its range, the worst one gets half the say on its own, so too much fat can't hide behind two good macros. Too little of something (a low-carb karahi) is only averaged, because it isn't a health concern;
- `health = 0.8 × balance + 0.2 × calorie fit`, where 300 to 900 kcal fits fully.

*Example, Spicy Pepper Fish* (630 kcal, 36.4 g protein, 53.8 g carbs, 29.7 g fat):

| Macro | Calories from it | Share | In range? | Fit |
|---|---|---|---|---|
| protein | 4 × 36.4 = 146 | 23% | yes | 1.0 |
| carbs | 4 × 53.8 = 215 | 34% | 11 points **under** | 1 − 11/15 = 0.28 |
| fat | 9 × 29.7 = 267 | 42% | 7 points **over** | 1 − 7/15 = 0.51 |

- average = (1 + 0.28 + 0.51) ÷ 3 = 0.59;
- fat is over, so balance = 0.5 × 0.59 + 0.5 × 0.51 = 0.55;
- 630 kcal is inside 300 to 900, so calorie fit = 1;
- health = 0.8 × 0.55 + 0.2 × 1 = **0.64** ✓ (the code printed 0.6397: "Heavy on fat").

**Other goals** (set by a saved profile or words in the request):

| Goal | Score |
|---|---|
| **Muscle gain** | 75% protein per calorie (8 g per 100 kcal = full marks), 25% calories in 400 to 900 |
| **Weight loss** | 70% calories (≤ 450 full, falling to 0 at 900), 30% protein per calorie |
| **Low carb** | 60% carbs under 25% of calories (0 at 50%), 40% protein per calorie |
| **Light** | 60% calories (≤ 400 full, 0 at 800), 40% fat share (≤ 30% full) |

**Confidence:**
- 1.0 / 0.7 / 0.4 for high / medium / low nutrition data;
- halved if the numbers look implausible;
- halved if the dish is **sweet and you didn't ask for sweet**. The data has no sugar figure, so sugar hides inside "carbs" and would look healthy.

### Context: does it suit the moment?

Small rules, averaged:
- breakfast time (6 to 11 am) or "breakfast" → café food, eggs or paratha fit;
- a meal expected → a dessert fits only 0.6;
- "filling" → at least 550 kcal and 20 g protein;
- late night (11 pm to 4 am) → fast food, pizza or sandwiches;
- hot weather (≥ 32 °C) → lighter dishes;
- cold (≤ 12 °C) → soup, desi or Afghan food.

The temperature is live Islamabad weather. If no rule applies, context sits out.

### Meaning: is it like what you described?

For words no rule reads ("comfort food for a rainy evening"):
- the sentence and each dish's description are turned into lists of 384 numbers by a small AI model (**MiniLM-L6-v2**). This is called an **embedding**: texts with similar meaning get similar lists;
- closeness is the **cosine similarity** of the two lists;
- raw cosine values sit in a narrow band, so they are stretched: 0.15 or below → 0, 0.62 or above → 1, linear between (`calibrate_similarity`);
- confidence is fixed at **0.85**, because an automatic match is never certain.

### Distance: how far is it?

**3 km or less** → 1. Falling in a straight line to **0 at 12 km**.

Confidence is 0.7 when the restaurant's position is only its sector's centre, not its exact address.

### Novelty and peers (applied after the average)

- **Novelty:** shown to you in the last 3 days → × 0.8; in the last 7 days → × 0.9; you rejected it this week → × 0.7. This adds variety.
- **Peer pull** (signed-in users): if *n* people with very similar taste approved the dish in the last 30 days, the score moves up by `(1 − score) × 0.15 × min(1, n/3)`.
  - It can only **raise** a score, and never past 1.
  - A dish nobody has tried is never punished for it.

---

## Part F: Ranking and ties

Dishes are sorted by, in order:
1. **closeness**: if the search had to loosen something, the dishes that meet more of the request come first, whatever they score;
2. **U_total**, highest first;
3. the sum of the three main scores;
4. the best single main score;
5. the **name**, alphabetically.

Steps 3 to 5 only matter for ties. Step 5 makes the result **repeatable**: the same request on the same data gives the same answer every time.

---

## Part G: Why not the original "Nash equilibrium" idea?

The early proposal described health, budget and taste as **agents in a game** reaching a Nash equilibrium. A *Nash equilibrium* is a situation where no player can do better by changing only their own choice. It was dropped because the setting isn't a game:
- the "players" don't have separate choices;
- they all pick the same single dish;
- they have no competing strategies.

A weighted, confidence-aware average is the correct tool for "one person choosing one option against several criteria".

Some code names still say "agent" and "debate" (`run_debate`, "Health Agent" in the traces). Those are just labels for the three scores. The full argument is in `docs/METHODOLOGY_AND_JUSTIFICATIONS.md` §1.

---

## Part H: Questions the panel may ask, with short answers

**Q: Why 0.5 for missing data?**
It's the midpoint: no evidence either way. Zero would punish a dish for our missing data. Dropping the score would let an unchecked dish beat a checked one.

**Q: Isn't this just an average?**
No, for three reasons:
- it is **weighted**, by the user;
- it is **confidence-adjusted**, by the data's source;
- scores with no basis **sit out**.

On 31 test requests, a plain average picked a different dish in 16 of them (`METHODOLOGY` §2.1).

**Q: How do you know the weights are right?**
They're judgements, and we measured how much they matter: a 25% change in any one moves at most 4 of 31 picks, each to a near-tie.

**Q: Can the scoring ever serve an allergen?**
No. Scoring only ranks what Tier 1 let through. Allergies are a database filter, and a dish with unknown allergens is excluded too.

**Q: Why L1 distance and not cosine for taste?**
Cosine ignores intensity. "Barely sweet" and "very sweet" point in the same direction.

**Q: Where does the AI come in?**
In two places, neither of which picks the dish:
- the LLM reads the sentence into a form;
- a small embedding model measures similarity of meaning (one score, weight 0.25, confidence 0.85).
