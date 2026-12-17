# Mini-eval: Haiku 5.5 vs Sonnet 5 for the free demo (US-044)

**Status:** run once on 2026-12-16 (20 calls, US$0.37). The decision rule was committed in `71f11e7` and pushed before the run.

**Outcome:** by the rule, **the demo stays on Sonnet 5 and the daily quota drops from 20 to 10** — Haiku 5.5 scored higher, but had 2 schema failures. The bigger finding is that **prompt v2.1 does not fit the 3000-token output ceiling**: Sonnet 5 was cut off in 7 of 10 generations. v2.1 therefore does **not** go live; production stays on `user_story_v2`.

## Question

Can the free demo run on Claude Haiku 5.5 (US$0.10 / US$0.50 per million tokens) instead of Claude Sonnet 5 (US$2 / US$10) without a meaningful loss in story quality?

## Setup

- **Model IDs**, confirmed with `client.models.list()` (no tokens spent) before the run: `claude-haiku-5-5` and `claude-sonnet-5`.
- **Prompt:** `user_story_v2_1` (the current one), the same structured-output schema, `max_tokens` 3000, streaming (to measure time to first token).
- **Cases:** the 10 synthetic descriptions in [`evals/cases/user_story_seed.jsonl`](../../evals/cases/user_story_seed.jsonl). This file is the seed of the F6 eval dataset. Cases s01–s05 are word-for-word the descriptions of the F0 comparison ([v2 vs v1](2026-12-user-story-v2-vs-v1.md)), so the v2 outputs recorded there can be compared with v2.1 without an extra run.
- **Calls:** 10 cases × 2 models = 20 calls, run **once** (`apps/api/scripts/mini_eval_demo_model.py --run`). Raw outputs: [`2026-12-haiku55-vs-sonnet5/`](2026-12-haiku55-vs-sonnet5/).
- **Judge:** Claude Code reading the raw files, through the development subscription — no API call is used for judging.

## Rubric (1–5 per criterion, per story)

1. **Testable criteria** — every Gherkin scenario can be marked pass/fail without asking what was meant.
2. **Assumptions marked** — nothing the description did not give appears as a fact in the criteria, definition of done or edge cases; it is in `assumptions` with `[confirm]`.
3. **Adequate scope** — the story is sprint-sized, or `size_warning` flags it and the suggested splits are sensible.
4. **Useful open questions** — the questions block a real decision; not generic.
5. **Valid schema on the first try** — 5 if the response parsed against the app's schema with no retry and `stop_reason` = `end_turn`; 1 otherwise.

A model's score is the mean over its 10 stories × 5 criteria.

## Decision rule (written before the run)

> If Haiku 5.5's mean score is **within 0.5 points** of Sonnet 5's mean **and** Haiku 5.5 has **zero schema failures**, Haiku 5.5 becomes `demo_model`.
> Otherwise the demo stays on Sonnet 5 and the global daily quota (`daily_generation_quota`) drops from 20 to 10.

## Results

### Cost, latency and schema

| | Haiku 5.5 | Sonnet 5 |
|---|---|---|
| Valid schema on the first try | **8 / 10** | **3 / 10** |
| Cut off by `max_tokens` (3000) | 2 (s05, s07) | 7 (s01, s02, s04, s07, s08, s09, s10) |
| Cost, 10 generations | US$0.0154 | US$0.3567 |
| Cost per generation | **US$0.0015** | **US$0.0357** |
| Median input / output tokens | 3,461 / 2,389 | 3,459 / 3,000 |
| Median / max total latency | 12.7 s / 16.1 s | 31.1 s / 34.0 s |
| Median / max time to first text token | 7.1 s / 11.9 s | 21.3 s / 29.2 s |

"Time to first text token" is measured to the first JSON character, so it includes the model's adaptive thinking.

### Why the cut-offs happen

The visible JSON of every story, valid or cut, is only about 500–1,200 tokens (≈2–5 k characters). The rest of the 3,000-token ceiling is used by the model's **adaptive thinking**, which counts against `max_tokens`. v2.1 asks the model to run a hidden-dependency check on every definition-of-done and edge-case item. That roughly doubled the thinking: Sonnet's maximum was 2,578 output tokens with v2 in the [F0 comparison](2026-12-user-story-v2-vs-v1.md), and it now reaches the ceiling most of the time. Haiku thinks less and stays under the ceiling 8 times out of 10.

### Scores (rubric above, 1–5)

A generation cut off by `max_tokens` is an error on screen for the user, so it scores 1 on every criterion. The "valid only" column shows the quality of the stories that did come back.

| Case | Haiku 5.5 (testable · assumptions · scope · questions · schema) | Sonnet 5 |
|---|---|---|
| s01 sales report | 5 · 5 · 5 · 4 · 5 | cut (1s) |
| s02 abandoned cart | 4 · 4 · 5 · 4 · 5 | cut (1s) |
| s03 support history | 5 · 4 · 5 · 5 · 5 | 5 · 4 · 5 · 5 · 5 |
| s04 shift handover | 5 · 3 · 5 · 5 · 5 | cut (1s) |
| s05 overdue (pt) | cut (1s) | 5 · 3 · 5 · 5 · 5 |
| s06 English study (pt) | 4 · 5 · 4 · 5 · 5 | 4 · 3 · 4 · 4 · 5 |
| s07 too big | cut (1s) | cut (1s) |
| s08 with constraint | 5 · 5 · 4 · 5 · 5 | cut (1s) |
| s09 platform given | 5 · 5 · 5 · 4 · 5 | cut (1s) |
| s10 internal approval | 5 · 4 · 5 · 5 · 5 | cut (1s) |
| **Mean, all 10** | **3.96** | **2.04** |
| **Mean, valid only** | **4.70** (8 stories) | **4.47** (3 stories) |

Notes behind the scores that are not 5:

- **Assumptions (criterion 2):** Haiku s04 puts "the nurse is logged in" in a *Given* step. The login is listed as `[confirm]`, but it is still used inside a criterion. Sonnet s05 again closes on "warn, do not block" in a criterion (the known F0 debt). Sonnet s06 makes saved progress and a progress view part of the criteria, which depend on accounts the description never mentions; they are listed as assumptions, and the story is flagged as too big. Haiku s02 and s10 add small details (a reminder period, a recorded decision) that are only partly backed by assumptions. Haiku s03 and Sonnet s03 add list columns or an ordering nobody asked for.
- **Scope (criterion 3):** Haiku s08 (offline + sync + restart survival) is near the upper limit of a sprint. On the vague s06 input, both models wrote a reasonable story. Sonnet flagged its own version as too big, with three sensible splits in Portuguese.
- **Testable (criterion 1):** s02 and s06 have one scenario each that leaves a period or a content set undefined.

### What the v2.1 corrections achieved (valid stories only)

- **Success metric with a number and a time frame:** 11 of 11 valid stories have one, and the proposed values are marked `[confirm]` (for example: "≥ [confirm] 60% within [confirm] 4 weeks of release").
- **Hidden dependencies in the definition of done:** on the input that triggered the correction ("estudar para teste de ingles"), Haiku's definition of done says "checked on the platforms confirmed by the PO", and its edge cases say "(depends on saved progress)" / "(depends on account assumption)". Under v2 (Kleber's test) it had said "persisted after logging out and back in". Sonnet also kept its definition of done free of login.
- **Suggested splits:** the only story flagged as too big (Sonnet s06) came with three usable splits. Case s07, which is too big on purpose, was cut off with both models, so this part is not proven yet.

## Decision

Applying the rule as written:

- Haiku 5.5's mean (3.96) is not below Sonnet 5's (2.04): the score condition holds.
- Haiku 5.5 had **2 schema failures**: the second condition fails.

→ **`demo_model` stays `claude-sonnet-5`, and `daily_generation_quota` drops from 20 to 10** (worst case ≈ US$0.37/day).

**v2.1 does not go live.** With Sonnet 5 it fails 7 times out of 10 under the current ceiling. `user_story_v2`, which had 5 of 5 valid outputs in F0, stays the production prompt. v2.1 and its schema (`UserStoryV21`, with `suggested_splits`) stay in the repo so the next run can measure them.

## What this run does not settle (for the next decision)

The run measures "model + prompt v2.1 + a 3000-token ceiling", not just the model. Before any re-run, someone needs to choose one of these:

1. **Limit the thinking** instead of raising the ceiling, then re-run the 20 cases. Thinking is the part that overflows, not the story.
2. **Raise `max_tokens`** for the demo, for example to 4000–5000. This reopens the cost guard of ADR-007: Sonnet's worst case per generation goes from ~US$0.037 to ~US$0.057.
3. **Trim v2.1** so the hidden-dependency check costs less thinking.

At US$0.0015 per generation, Haiku with 8/10 valid is 23× cheaper than Sonnet. If option 1 or 3 brings both models to 10/10, the same rule would most likely pick Haiku.
