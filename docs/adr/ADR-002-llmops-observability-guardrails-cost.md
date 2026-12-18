# ADR-002: LLMOps — observability, guardrails and cost control

## Status

Accepted — 2026-12-18

Supersedes: the "Observability" row of ADR-000 (PostHog for product analytics + Sentry for errors + a custom cost dashboard). Superseded by: none.
Builds on ADR-007 (free hosting and cost guards), ADR-009 (demo model and bring your own key), ADR-010 (thinking disabled, Haiku demo), ADR-011 (anonymous workspaces, retention and limits), ADR-013 (evaluation strategy and regression gate) and ADR-014 (orchestrated workflow with per-step approval).

## Context

ADR-000 planned three observability pieces: PostHog for product analytics, Sentry for errors and a custom dashboard for Anthropic costs. That number, ADR-002, was reserved to close the LLMOps topic at the end of the evolution plan (F8).

By the end of F8 the custom piece covers most of what the other two were for:

- **Usage and cost.** Every model call is a row in `usage_events` (`app/usage.py`): module, mode (demo or the visitor's own key), model, tokens, latency, time to first token and error kind. Never the prompt, the answer or the key. Rows are kept for 90 days. Costs come from one price table (`app/pricing.py`), and a test breaks if a model the API can call has no price.
- **The `/metrics` page** (F8-S1, US-084) shows, from aggregates only: cost per generation, demo cost for the day and the month, p50/p95 latency, time to first token, errors by kind, the `not_found` rate, dropped citations, adoption (generations per day, active workspaces, weekly return), the last eval score per module, the useful-vote rate, and how many days the demo credit lasts at the current rate.
- **Errors.** Error kinds (auth, credit, rate limit, timeout, connection, provider unavailable, bad request, invalid output, plus truncation counted from `stop_reason`) are counted in the same rows and shown on `/metrics`. Stack traces go to the Render log, where every record is masked first (below).

What is left for Sentry is grouping stack traces and alerting. What is left for PostHog is funnels and session-level product analytics. Both would mean sending request data to a third party. The project is a free demo whose visitors paste their own text and, with "bring your own key", their own API keys. Plan rules: no added cost, and "the user's key never goes to a log, the database, Sentry or an error message".

## Decision

1. **Sentry and PostHog are not used.** No SDK, no account, no script on the site. The operator decided this on 2026-12-18. The reason is not a paywall (both have free plans). With the panel in place they add little, and each one is another place where a visitor's text or key could leak through a request body, a breadcrumb or an autocaptured input. Each would also need a cookie or consent story on `/privacy`.
2. **Observability is the project's own:** Postgres plus `/metrics`. Product events (generated, refined, exported, approved) are already rows: `usage_events` per model call, `feedback` votes, `audit_log` for the workflow and Linear exports (ADR-014), `rag_queries`. They hold no user text, so they can be shown publicly as aggregates.
3. **A test keeps it that way.** `apps/api/tests/test_no_external_telemetry.py` fails if a Sentry or PostHog package appears in the API requirements, the MCP server's `pyproject.toml` or the web `package.json`. Adding one means a new ADR that supersedes this one, with the `before_send` filter and the no-cookie, no-PII PostHog setup that F8-S4 described, and tests for both.
4. **The guardrails stay in code, each with tests:**
   - **Secrets:** every log record is masked at the source (`app/log_redaction.py` replaces the process's LogRecord factory), so Anthropic `sk-ant-`, Linear `lin_api_`, OpenAI `sk-` and Gemini `AIza` keys are masked in our messages, SDK exceptions and uvicorn logs alike. Keys are never stored.
   - **Prompt injection from documents:** passages always go to the model inside delimiters, as data. Instruction-like text is flagged to the user without being hidden (`app/injection.py`). No tool or external action is ever triggered by document content: the workflow is a fixed sequence with human approval (ADR-014).
   - **Personal data:** the detector asks before indexing (`app/personal_data.py`). Export and delete-now live on `/privacy` and `/context`.
   - **Abuse limits:** input size, stored items per workspace and calls per flow are in one place (`app/limits.py`). Rate limits per IP and the daily demo quota are in `config.py`, so the operator can change them in Render without a deploy.
5. **Cost control** (ADR-007, ADR-009, ADR-010 and ADR-014, unchanged): a prepaid demo balance with a daily quota and per-IP rate limits, a fixed `max_tokens` per call, thinking disabled, Haiku 5.5 for the demo, the visitor's own key for anything more, at most 4 model calls per workflow run, and the credit projection on `/metrics` as the early warning.
6. **Quality is part of operations** (ADR-013): eval scores per module are on `/metrics` next to cost and latency, and the CI gate blocks a prompt or model change without an eval report.

## Consequences

- Zero added cost and zero new third parties: `/privacy` stays a short list (Anthropic, Voyage, Linear only when the user confirms an export, and the user's own MCP assistant). It now says that no analytics or error-tracking service receives anything.
- No alerting: a spike in errors shows up on `/metrics` and in the Render log, but nobody gets paged. That is acceptable for a demo with no SLA. If a pilot (F9) needs alerts, the cheapest next step is a scheduled check of `/health` and the error rate, before any SDK.
- Stack traces are not grouped or kept beyond what the Render free plan keeps (a few days). Debugging a past error relies on the error kind in `usage_events` and the masked log.
- No funnels or session replay. Adoption is counted (generations, active workspaces, weekly return), not watched.
- Re-adding either tool is a deliberate decision: the dependency test fails until a new ADR exists.
