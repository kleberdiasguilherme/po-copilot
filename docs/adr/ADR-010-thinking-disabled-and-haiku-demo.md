# ADR-010: Generations run with thinking disabled; the demo moves to Haiku 5.5

## Status

Accepted — 2026-12-17

Supersedes: the `demo_model` default and the daily-quota line of ADR-009 (sections 1 and 3: "`claude-sonnet-5`" and "10 generations"). ADR-009 is not edited; the rest of it stands. Superseded by: none.

## Context

The [first mini-eval](../evals/2026-12-haiku55-vs-sonnet5.md) (16/12) found that the app's generation call sent no `thinking` parameter, so both models thought adaptively, and that thinking counts against `max_tokens`. With prompt `user_story_v2_1` and the 3,000-token ceiling of ADR-007, Sonnet 5 was cut off in 7 of 10 generations and Haiku 5.5 in 2. v2.1 stayed out of production, and the demo stayed on Sonnet 5 with a daily quota of 10.

The report offered three ways out: limit the thinking, raise `max_tokens` (reopening ADR-007's cost guard), or trim the prompt. On 17/12 Kleber chose **limit the thinking, keep `max_tokens` at 3000**.

## Decision

### 1. Thinking is disabled in every generation call

- `AnthropicProvider` sends `thinking: {"type": settings.generation_thinking}` in both `complete` and `stream`.
- `generation_thinking` (`GENERATION_THINKING`) accepts `disabled` (default) or `adaptive`. These are the types that the free `models.retrieve` call reports for both `claude-sonnet-5` and `claude-haiku-5-5`; `enabled` (fixed budget) is not supported by either, so the setting rejects it at startup. The installed SDK (`anthropic` 1.8.0) has `ThinkingConfigDisabledParam`; a test against the SDK's real request serialization checks the parameter goes out.
- `disabled` is the minimum the API accepts. `adaptive` stays available from the Render panel as the way back, without a deploy.
- `max_tokens` stays 3000 (ADR-007).

### 2. Demo model and prompt, by the rules written before the re-run

The [re-run](../evals/2026-12-thinking-disabled.md) (20 calls, US$0.22, rules committed in `4ce35e1` before it) gave **20 of 20 valid**, no cut-off, largest output 1,755 tokens. Applying the rules:

| Setting | Before | Now | Why |
|---|---|---|---|
| `demo_model` | `claude-sonnet-5` | **`claude-haiku-5-5`** | Haiku 4.68 vs Sonnet 4.82 (within 0.5), zero schema failures — the same rule as 16/12 |
| `daily_generation_quota` | 10 | **20** | the rule's other branch; worst case ≈ US$0.04/day on Haiku |
| Prompt in production | `user_story_v2` | **`user_story_v2_1`** | demo model 10/10 and the other model 10/10 |

### 3. No keep-alive event

The web app cancels a generation after 20 s without a byte (`IDLE_TIMEOUT_MS`). On 16/12 Sonnet's median time to the first text token was 21 s, almost all thinking. With thinking disabled it is 1.2 s on Sonnet and 1.5 s on Haiku (max 3.1 s). The pre-set threshold (median > 12 s or max > 18 s) is not reached, so no keep-alive event is added and the timeout stays.

## Alternatives considered

- **Raise `max_tokens` to 4000–5000.** Rejected by Kleber: it raises the worst case per generation (ADR-007) to pay for reasoning the output does not show.
- **Keep adaptive thinking with `effort: low`.** Both models accept it, but it still spends an unknown share of the ceiling and still delays the first byte. `disabled` gives a fixed, measured result; `adaptive` stays one variable away.
- **Trim v2.1.** Not needed once the thinking no longer competes for the ceiling.

## Consequences

- Each generation is cheaper and faster: Sonnet from US$0.036 to US$0.021 per story and from 31 s to 17 s median; Haiku from 12.7 s to 6.3 s median, at US$0.0009 per story. The free demo now costs about 1/40 of what it did on Sonnet.
- The structured-output schema keeps `assumptions` before the criteria (ADR-008), so the model still "decides" what is an assumption before writing requirements, without a separate thinking pass. One of 20 stories (Haiku s01) still used an unlisted login in a criterion; the F6 automated checks should catch that class.
- The visitor with their own key gets the same thinking setting; their default model was already Haiku 5.5.
- If the Render panel has `DEMO_MODEL`, `ANTHROPIC_MODEL` or `DAILY_GENERATION_QUOTA`, those override the new defaults. `render.yaml` defines none of them.

## Related

- ADR-005 — structured outputs; ADR-007 — the `max_tokens` cost guard kept here; ADR-008 — the order of the schema fields; ADR-009 — modes and guards, whose model and quota lines are superseded here.
- Reports: [16/12](../evals/2026-12-haiku55-vs-sonnet5.md), [17/12](../evals/2026-12-thinking-disabled.md).
