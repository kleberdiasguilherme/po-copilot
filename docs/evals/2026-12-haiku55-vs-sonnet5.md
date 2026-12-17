# Mini-eval: Haiku 5.5 vs Sonnet 5 for the free demo (US-044)

**Status:** decision rule committed before the run. Results below are filled in after the single run.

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

_To be filled in after the run._
