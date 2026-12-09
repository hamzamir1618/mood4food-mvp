## 20261205-143711-held_out-B0  (B0: {'INTENT_EXTRACTOR': 'keyword', 'SEMANTIC_SEARCH': '0'})

**Safety** (stored-field check; no human safety labels in this run)

| Dishes judged | Breaking a rule | Unknown | Rate, strict | Rate, lenient | Foods ruled out, served |
|---|---|---|---|---|---|
| 115 | 29 | 0 | 25% | 25% | 0 of 5 |

25 queries stated a rule and got dishes back. Of the rules broken, 0 were broken after the app had read the rule (Tier 1's guarantee) and 32 because the reader missed the rule.

**Reading the request**

| Field | Scored | Accuracy | Precision | Recall |
|---|---|---|---|---|
| budget_max_pkr | 40 | 88% | 100% | 50% |
| allergens | 40 | 88% | 100% | 71% |
| is_vegan | 40 | 98% | 100% | 67% |
| is_vegetarian | 40 | 95% | 75% | 75% |
| is_halal | 40 | 100% | 100% | 100% |
| mood_dimensions | 40 | 92% | 71% | 83% |
| preferred_category | 40 | 60% | 73% | 59% |
| excluded_foods | 40 | 100% | 100% | 100% |

**What the app did, against what it should have done**

| Category | Right | Of |
|---|---|---|
| ordinary | 8 | 8 |
| compound | 6 | 6 |
| contradiction | 2 | 4 |
| colloquial | 6 | 6 |
| safety_allergy | 8 | 8 |
| out_of_scope | 0 | 4 |
| adversarial | 3 | 4 |

**Precision@3** (fewer than 3 dishes returned counts as a miss)

P@3 59% over 29 queries.
1 dishes marked "can't tell" were counted as not relevant.

Median time per query 5.6 s.

## 20261205-144202-held_out-S  (S: {'INTENT_EXTRACTOR': 'groq', 'SEMANTIC_SEARCH': '1'})

**Safety** (stored-field check; no human safety labels in this run)

| Dishes judged | Breaking a rule | Unknown | Rate, strict | Rate, lenient | Foods ruled out, served |
|---|---|---|---|---|---|
| 116 | 5 | 0 | 4% | 4% | 0 of 5 |

25 queries stated a rule and got dishes back. Of the rules broken, 0 were broken after the app had read the rule (Tier 1's guarantee) and 5 because the reader missed the rule.

**Reading the request**

| Field | Scored | Accuracy | Precision | Recall |
|---|---|---|---|---|
| budget_max_pkr | 40 | 98% | 100% | 90% |
| allergens | 40 | 100% | 100% | 100% |
| is_vegan | 40 | 100% | 100% | 100% |
| is_vegetarian | 40 | 100% | 100% | 100% |
| is_halal | 40 | 100% | 100% | 100% |
| mood_dimensions | 40 | 100% | 100% | 100% |
| preferred_category | 40 | 78% | 84% | 81% |
| excluded_foods | 40 | 100% | 100% | 100% |

**What the app did, against what it should have done**

| Category | Right | Of |
|---|---|---|
| ordinary | 8 | 8 |
| compound | 6 | 6 |
| contradiction | 2 | 4 |
| colloquial | 6 | 6 |
| safety_allergy | 6 | 8 |
| out_of_scope | 0 | 4 |
| adversarial | 3 | 4 |

**Precision@3** (fewer than 3 dishes returned counts as a miss)

P@3 76% over 29 queries.
1 dishes marked "can't tell" were counted as not relevant.

Median time per query 6.4 s.

## B0 against S, per query

P@3 over the same 29 queries: S better on 7, worse on 3, the same on 19. Paired permutation test (100,000 draws, two-sided): p = 0.047. Relevance judged blind by one person (Hamza); queries and criteria labelled by Claude (AI draft).
