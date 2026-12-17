# ADR-009: Demo model and bring-your-own-key

## Status

Accepted — 2026-12-16

Supersedes: the model line of ADR-004 ("use `claude-sonnet-5`", one model in `anthropic_model`) and the guards table of ADR-007. Neither is edited. Superseded by: none.

## Context

Until F0B every generation was paid by the project's prepaid Anthropic balance (US$4.90 at the start of the evolution plan). That balance is the physical ceiling of the public demo, and it was the only way to use the product. Two consequences:

- **Real use was impossible.** Anyone who liked the generator hit the per-IP limit (3/hour) or the global daily quota and had nowhere to go.
- **Every feature that sends more context costs the project.** F1 (RAG) and F2 (story with evidence) send 3 to 5 times more tokens per call.

F0B separates the two kinds of use: a free demo that a recruiter can try with nothing, paid by the project and capped; and "bring your own AI" for real use, paid by the visitor's own Anthropic account.

## Decision

### 1. One model per mode, in configuration

| Setting | Default | Meaning |
|---|---|---|
| `demo_model` (`DEMO_MODEL`, falls back to the old `ANTHROPIC_MODEL`) | `claude-sonnet-5` | The free demo's model. Chosen by a measured mini-eval, not by opinion. |
| `byok_allowed_models` | `claude-haiku-5-5,claude-sonnet-5` | The models a visitor may pick with their own key. |
| `byok_default_model` | `claude-haiku-5-5` | Used when the visitor does not pick one. |

The [Haiku 5.5 vs Sonnet 5 mini-eval](../evals/2026-12-haiku55-vs-sonnet5.md) applied a rule written before the run (Haiku becomes the demo model if within 0.5 points of Sonnet's mean with zero schema failures). Haiku had 2 schema failures, so the demo stays on Sonnet 5 and the daily quota drops from 20 to 10. Changing `demo_model` again requires a new eval report.

### 2. Bring your own key, per request

- Both generation endpoints accept an optional `X-User-Api-Key` header, and an optional `X-User-Model` validated against `byok_allowed_models`.
- With a user key, the server creates an `AnthropicProvider` **for that request only** (`AnthropicProvider.for_user_key`), with the key passed explicitly. The cached server provider is never used, and the SDK never falls back to the server's `ANTHROPIC_API_KEY`. The key lives as long as the request.
- A key that is not shaped like an Anthropic key (`sk-ant-…`) is rejected with 422 and a fixed message. The received value is never echoed. A model outside the list is 422 too, before any provider is created.
- Without a user key, `X-User-Model` is ignored: the demo always uses `demo_model`.
- An empty `X-User-Api-Key` means demo mode.

### 3. Guards per mode (supersedes the table in ADR-007)

| Guard | Demo (project pays) | Bring your own key (visitor pays) |
|---|---|---|
| `max_tokens` = 3000 | yes | yes — it also keeps one request from holding the 0.1-CPU server for long |
| Global daily quota | 10 generations, all visitors | **not consumed** |
| Per-IP limit | 3 per hour | 30 per hour, a separate counter |
| Prepaid balance | the project's, the absolute ceiling | the visitor's own Anthropic account |

The per-IP limit in BYOK mode protects the free Render instance, not money. It is shared by both endpoints, like the demo's. A request rejected for format or model does not spend it.

Without `ANTHROPIC_API_KEY` on the server, the demo answers 503 and BYOK still works.

### 4. The visitor's account errors are theirs

| Anthropic answer | Our status | Message |
|---|---|---|
| 401 | 401 | "Your API key was rejected by Anthropic." |
| 402 / `billing_error` / 400 "credit balance" | 402 | "Your Anthropic account has no credit left." |
| 429 | 429 | "Your Anthropic account hit its rate limit." |
| anything else | 502 | the existing generic provider message |

In BYOK mode the exhausted balance never becomes "the demo has used up its prepaid credit": the visitor must know the problem is in their own Console, not on this site. On the streaming endpoint the same messages arrive as `error` events.

### 5. The key never reaches a log

- `app/log_redaction.py` replaces the process's `LogRecord` factory. Every record, from any logger (the app's, the SDK's, uvicorn's), is created with `sk-ant-[A-Za-z0-9_-]+` masked as `sk-ant-***` in the message, in each argument and in the formatted exception. Arguments keep their tuple shape and numeric types, because uvicorn's access formatter unpacks them.
- A test sends key `sk-ant-test-123` to a fake Anthropic that answers 401 **with the key in its error message** (the worst case), on both endpoints, with every logger at DEBUG, and asserts that no captured log line contains it. The same test without the factory fails, which was checked.
- The generation log line records `mode=demo|byok`, model, tokens and latency. Never the key.
- CORS already allows any request header (`allow_headers=["*"]`); a test confirms the preflight accepts `X-User-Api-Key` and `X-User-Model`.

## Alternatives considered

- **Call Anthropic directly from the browser with the visitor's key.** No key would ever touch the server. Rejected: it exposes the prompt and the output logic to anyone who opens the dev tools, splits the logic between client and server, and F1 (RAG) needs the server anyway to read the workspace's documents. The key passes through the server but is never stored or logged.
- **A multi-model aggregator (one key, many providers).** Rejected: aggregators do not guarantee structured outputs (ADR-005), which the story schema depends on. A second provider comes in F8 as a real second implementation of the provider interface.
- **Keep one model for everything.** Rejected: the demo must be cheap, and a visitor paying for their own generations should be able to pick the stronger model.

## Consequences

- The project's balance pays only for the capped demo; real use no longer depends on it.
- The key does pass through the server, in memory, during one request. The guarantee is "never stored, never logged", enforced by tests, not "never sent". The UI (F0B session 3) must say exactly that.
- The redaction factory is process-wide. A new logger or library gets it for free; the cost is one regex per log record.
- The in-memory counters still reset when the Render process restarts (ADR-007). For BYOK this costs nothing but server load.

## Related

- ADR-004 — model identifier; its single-model line is superseded here.
- ADR-005 — structured outputs; the reason aggregators are out.
- ADR-007 — free hosting and cost guards; its guards table is superseded here.
- US-044 (#41), US-045 (#43).
