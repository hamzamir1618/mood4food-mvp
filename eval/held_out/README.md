# Held-out query set: locked

This folder holds the **40 held-out queries** for the Mood4Food evaluation. The full
definitions are in [EVAL_SPEC.md](../EVAL_SPEC.md) §3–§4.

> [!IMPORTANT]
> The held-out set is **never** used for tuning: not for prompts, weights, thresholds,
> keyword lists, category rules, or "just checking one query". Use `eval/dev/queries.jsonl`
> (60 queries) for that. A result measured on queries the system was tuned on is not a
> measurement.

## Files

| File | What |
|---|---|
| `queries.jsonl` | 40 entries, the format in EVAL_SPEC §3.3. **Claude wrote the queries and labels** (an AI draft, owner's decision, 2026-12-02), so they are not independent human labels (see §3.5). A person re-labelled 20 of the 100 blind to measure agreement (§7). |
| `LOCK.json` | `{"sha256", "n_queries", "locked_at", "locked_by"}`. Locked 2026-12-05 by hamzamir1618, hash `04d182aaef0f…`. |
| `README.md` | This file. |

## How the lock works

1. All 100 queries are written and labelled (AI draft, see the table above); the owner then assigns 60 to dev and 40 to held-out by
   stratified random sampling per category with a recorded seed (`eval_harness.prepare`; seed in `eval/SPLIT.json`).
2. The owner computes the canonical hash: SHA-256 of `queries.jsonl` with every `\r\n`
   replaced by `\n`. Git's line-ending conversion on Windows therefore does not trip the
   lock, while any other change does. The hash goes in `LOCK.json`, and both files are
   committed together in one commit.
3. `eval_harness.runner.run_held_out` recomputes the hash **before** running a single query.
   A missing lock, a malformed lock, a missing file or a hash mismatch raises
   `HeldOutLockError`, and nothing runs. There is no force flag and no environment-variable
   override.
4. The lock catches **silent edits**: a relabelled answer, a reworded query, a dropped hard
   case. It cannot stop someone *reading* the queries and tuning toward them. That part is
   discipline: do not open `queries.jsonl` while developing, and do not paste its contents
   into an AI assistant's context.

## Changing the set

Do not edit `queries.jsonl` in place. If the set has a real defect (e.g. a label error found
during the blind audit):

1. Record the defect and the fix in the change log below.
2. Write the corrected file, recompute the hash, and replace `LOCK.json` in the same commit.
3. Treat every earlier held-out result as belonging to the old lock. Results from different
   locks are not compared.

Project rule: files under `eval/held_out/` are read-only for any automated agent. Only the
owner changes them, by the procedure above.

## Change log

| Date | Old hash | New hash | Reason | By |
|---|---|---|---|---|
| (none yet) | | | | |

## Labelling conventions

The owner's answers to Q1–Q15 are in [EVAL_SPEC.md §6](../EVAL_SPEC.md#6-open-questions-for-the-owner-must-be-answered-before-labelling);
the labelling kit's Decisions sheet (D1–D9) holds the conventions the labels follow.
