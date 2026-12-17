# Mini-eval re-run: prompt v2.1 with thinking disabled (Haiku 5.5 vs Sonnet 5)

**Status:** run once on 2026-12-17 (20 calls, US$0.22). The decision rules below were committed in `4ce35e1` and pushed before the run.

**Outcome:** **20 of 20 valid on the first try**, no cut-off. By the rules: **Haiku 5.5 becomes `demo_model`, the daily quota goes back to 20, and `user_story_v2_1` goes live** with thinking disabled. No keep-alive is needed: the first text token now arrives in ~1.5 s.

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

### Cost, latency and schema

| | Haiku 5.5 | Sonnet 5 |
|---|---|---|
| Valid schema on the first try | **10 / 10** | **10 / 10** |
| Cut off by `max_tokens` (3000) | 0 | 0 |
| Cost, 10 generations | US$0.0093 | US$0.2138 |
| Cost per generation | **US$0.0009** | **US$0.0214** |
| Output tokens, median / max | 1,096 / 1,702 | 1,410 / 1,755 |
| Total latency, median / max | 6.3 s / 9.6 s | 16.6 s / 21.7 s |
| Time to first text token, median / max | **1.5 s / 3.1 s** | 1.2 s / 1.9 s |

Compared with the thinking-on run of 16/12: Sonnet's output went from a median of 3,000 tokens (the ceiling) to 1,410, and its cost per generation fell from US$0.036 to US$0.021. Haiku's time to first token fell from a median of 7.1 s to 1.5 s. The largest output of the 20 (1,755 tokens) leaves ~40% of the 3,000-token ceiling free.

### Scores (rubric above, 1–5: testable · assumptions · scope · questions · schema)

| Case | Haiku 5.5 | Sonnet 5 |
|---|---|---|
| s01 sales report | 4 · 3 · 5 · 5 · 5 | 5 · 5 · 5 · 5 · 5 |
| s02 abandoned cart | 5 · 5 · 5 · 5 · 5 | 5 · 5 · 5 · 5 · 5 |
| s03 support history | 5 · 4 · 5 · 5 · 5 | 5 · 5 · 5 · 5 · 5 |
| s04 shift handover | 5 · 3 · 5 · 5 · 5 | 5 · 3 · 5 · 5 · 5 |
| s05 overdue (pt) | 5 · 3 · 5 · 5 · 5 | 5 · 3 · 5 · 5 · 5 |
| s06 English study (pt) | 4 · 3 · 3 · 5 · 5 | 4 · 4 · 5 · 5 · 5 |
| s07 too big | 5 · 4 · 5 · 5 · 5 | 5 · 4 · 5 · 5 · 5 |
| s08 with constraint | 5 · 5 · 4 · 5 · 5 | 5 · 5 · 4 · 5 · 5 |
| s09 platform given | 5 · 5 · 5 · 5 · 5 | 5 · 4 · 5 · 5 · 5 |
| s10 internal approval | 5 · 4 · 5 · 5 · 5 | 5 · 5 · 5 · 5 · 5 |
| **Mean** | **4.68** | **4.82** |

For reference, the thinking-on run of 16/12 scored the *valid* stories 4.70 (Haiku, 8) and 4.47 (Sonnet, 3): turning thinking off did not visibly lower quality.

Notes behind the scores that are not 5:

- **Assumptions:** Haiku s01 has "a sales manager is logged in" in a *Given* step, and login is not among its assumptions — the one clear break of the rule. In s04 both models invent an "edit a note" scenario nobody asked for (login itself is listed as `[confirm]`). In s05 both models close a behaviour that is still an open question: Haiku requires an explicit confirmation before ordering for an overdue customer, Sonnet lets the seller proceed (the known F0 debt). Haiku s06 builds progress tracking, which needs saved state, without listing accounts as an assumption; Sonnet s06 lists it as `[confirm]`. Haiku s03 adds list columns, Haiku s10 a filter, Sonnet s09 removes the 2-hour cutoff entirely while asking about a minimum time, and both s07 stories use a profit formula with fees while fees are an open question.
- **Scope:** Haiku s06 builds a plan, exercises and progress tracking without flagging the story as too big; Sonnet flags it, with three splits. Both s08 stories are near the upper limit of a sprint.
- **Testable:** Haiku s01 ends on "a format finance can open and use". Both s06 stories have open-ended "can see what to study" style steps.
- **Language (not in the rubric):** Sonnet s06 answered the Portuguese input in English, with Portuguese splits. Haiku answered both Portuguese inputs in Portuguese.
- **Suggested splits now proven:** s07, too big on purpose, was flagged by both models with usable splits (Haiku 3, Sonnet 5).

## Decision

1. **Demo model:** Haiku's mean (4.68) is 0.14 below Sonnet's (4.82), within 0.5, and Haiku had zero schema failures → **`demo_model` = `claude-haiku-5-5`, `daily_generation_quota` back to 20.** Worst case per day: 20 × (3,500 input + 3,000 output tokens) on Haiku ≈ US$0.04.
2. **v2.1:** the demo model scored 10/10 valid and the other model 10/10 → **`user_story_v2_1` goes live**, with `generation_thinking` = `disabled`.
3. **Idle timeout:** Haiku's median time to first token is 1.5 s (max 3.1 s), well under 12 s / 18 s → **no keep-alive; `IDLE_TIMEOUT_MS` stays at 20 s.** The risk recorded on 16/12 came from thinking before the first JSON character; with thinking disabled it is gone for both models.

Recorded in [ADR-010](../adr/ADR-010-thinking-disabled-and-haiku-demo.md).

## What this run does not settle

- 10 synthetic cases, one judge (Claude Code). The F6 eval set and judge replace this.
- The "hidden dependency" break in Haiku s01 shows the v2.1 rule is followed most of the time, not always. That is a check for the F6 automated evals, not a reason to hold v2.1: v2 had the same class of slip.
