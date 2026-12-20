# ADR-016: Demo limits sized for someone evaluating the product — 10 per IP per hour, 40 per day

## Status

Accepted — 2026-12-20

Supersedes: the per-IP limit and the daily global quota of ADR-007 (and the quota value restated in ADR-010). Superseded by: none. Every other guard of ADR-007 stands: `max_tokens` = 3000 per generation, the prepaid balance as the absolute ceiling, the counters in memory on one instance, and the readable "credit used up" state.

## Context

The site review of 2026-12-20 found that the free demo ran out before a visitor could see the product. The per-IP limit (3 per hour) is shared by the story generator, the RAG questions that call the model, the refine actions and the workflow. A recruiter who asked two questions in `/context` and generated one story got "no generations left this hour" — before trying the feedback themes, the backlog or the roadmap.

The limits were set in ADR-007 for the demo on Sonnet 5 (~US$0.033 worst case per generation). Since ADR-010 the demo runs on Haiku 5.5 (US$0.10 input / US$0.50 output per million tokens, `app/pricing.py`, 2026-12-16), about 20× cheaper per token:

| | Typical | Worst case (3,500 input + 3,000 output tokens) |
|---|---|---|
| One story on Haiku 5.5 | ~US$0.0015 | ~US$0.00185 |
| One RAG answer on Haiku 5.5 | ~US$0.0003 | lower than a story |

## Decision

| Setting (`app/config.py`) | Before | Now |
|---|---|---|
| `rate_limit_requests` (per IP, window 3600 s) | 3 | **10** |
| `daily_generation_quota` (all visitors, 24 h) | 20 | **40** |

- **Worst case per day:** 40 × US$0.00185 ≈ **US$0.07**, ~US$2.2 in a 30-day month if every generation hit the ceiling every day. The typical day is a fraction of that, and the `/metrics` panel shows the real pace and how many days the credit lasts.
- **Why 10 per hour:** enough for an evaluator to ask a few questions, generate and refine a story and run the workflow once in one sitting. With 40 a day in total, four such visitors still fit.
- The feedback themes keep their own limit (2 per IP per hour, 5 per day, ADR-012), because one run makes up to 12 calls. "Bring your own key" keeps its own limit (30 per IP per hour, ADR-009). Pilot invites keep their own quota and cost cap (F9-S1).
- The screen reads the live limit from `/api/quota`; the static texts of the home and the "You are here" block use `DEMO_PER_HOUR` in `apps/web/src/app/status.ts`, and a test fails if it drifts from `config.py`.

## Consequences

- The demo answers more visitors per day, and the money at risk per day goes from ~US$0.04 to ~US$0.07 worst case. The prepaid balance is still the hard ceiling.
- `RATE_LIMIT_REQUESTS` and `DAILY_GENERATION_QUOTA` in the Render panel, if present, still override these defaults. To get the new values, delete them there (or set 10 and 40).
- No prompt or model changes, so no eval report: the eval gate (ADR-013) only watches model settings.
