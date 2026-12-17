# Mini-eval re-run: prompt v2.1 with thinking disabled (Haiku 5.5 vs Sonnet 5)

**Status:** rule written and pushed before the run. Results below are filled in after the single run.

## Why this run

The [first mini-eval](2026-12-haiku55-vs-sonnet5.md) (16/12) showed that with prompt `user_story_v2_1` and `max_tokens` 3000, the model's adaptive thinking used most of the output budget: Sonnet 5 was cut off in 7 of 10 generations, Haiku 5.5 in 2. On 17/12 Kleber chose option 1 of that report: **limit the thinking**, keep `max_tokens` at 3000.

## What changes in the call

- The free `models.retrieve` call (`mini_eval_demo_model.py --capabilities`) reports for **both** `claude-sonnet-5` and `claude-haiku-5-5`: thinking types `adaptive` ✅, `disabled` ✅, `enabled` ❌ (no fixed budget); effort levels low–max ✅.
- The installed SDK (`anthropic` 1.8.0) has `thinking: {"type": "disabled"}` (`ThinkingConfigDisabledParam`).
- Until now the app sent no `thinking` parameter, and both models thought adaptively. The provider now sends `thinking: {"type": settings.generation_thinking}`, default **`disabled`** — the minimum the API accepts. `max_tokens` stays 3000.

## Setup

Same as the first run, except thinking: the 10 cases of [`evals/cases/user_story_seed.jsonl`](../../evals/cases/user_story_seed.jsonl), prompt `user_story_v2_1` with its schema, `max_tokens` 3000, streaming, 2 models × 10 cases = 20 calls, **run once**. Raw outputs: [`2026-12-thinking-disabled/`](2026-12-thinking-disabled/). Judge: Claude Code reading the files, same 5-criterion rubric as the first run. Expected cost ≤ US$0.40.

## Decision rules (written before the run)

1. **Demo model — the same rule already committed in `71f11e7`:**
   > If Haiku 5.5's mean score is within 0.5 points of Sonnet 5's mean **and** Haiku 5.5 has zero schema failures, Haiku 5.5 becomes `demo_model` (and the daily quota goes back to 20). Otherwise the demo stays on Sonnet 5 and the daily quota stays at 10.
2. **v2.1 goes live** only if the model that ends up as `demo_model` has **10/10** valid on the first try (no cut-off, no schema error) **and** the other model (still selectable with the visitor's own key) has **≥ 9/10**. Otherwise production stays on `user_story_v2`, and `generation_thinking` goes back to `adaptive` by default, because v2 was only ever measured with thinking on.
3. **Idle timeout (`IDLE_TIMEOUT_MS` = 20 s in the web app, time until the first byte):** if the `demo_model`'s median time to first text token is above 12 s, or its maximum above 18 s, the stream gets a keep-alive event before the first token. Otherwise the timeout stays as is, and the measurement is recorded here.

## Results

(filled in after the run)
