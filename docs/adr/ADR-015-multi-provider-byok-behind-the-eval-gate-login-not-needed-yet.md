# ADR-015: Bring your own key with OpenAI and Gemini, behind the eval gate; login not needed yet

## Status

Accepted — 2026-12-18

Supersedes: none. Superseded by: none. Builds on ADR-000 (the `Provider` interface), ADR-005 (structured output), ADR-009 (demo model and bring your own key), ADR-010 (thinking disabled), ADR-011 (anonymous workspaces) and ADR-013 (evaluation strategy and regression gate).

## Context

F8-S5 had two parts, both conditional:

- **US-088 (P2): OpenAI and Gemini in "bring your own key".** The plan asked for a second and third real implementation of the `Provider` interface, normalized metadata for the `/metrics` panel, and a 10-case story mini-eval per provider before the models are offered on screen.
- **US-089: login, only if the pilot asked for persistence.** GitHub OAuth through Auth.js, JWT verified by the API, an anonymous workspace "claimed" by the account.

Kleber's decisions (2026-12-18):

1. **Login: no.** The pilot (F9) has not started, so nobody has asked to keep work for more than 7 days — the trigger in the F8 plan.
2. **OpenAI and Gemini: build them with simulated APIs and skip the real mini-eval.** There is no OpenAI or Gemini key to run it. Mark the providers "not evaluated" on screen.

The eval gate (ADR-013) adds a constraint those decisions did not mention. A pull request that adds a model to `byok_allowed_models` must carry a new, judged eval report for that model, and the override label covers regressions only, never a missing report. Offering the two models without a report would turn the gate red — or would need a way around it, which would empty the gate of meaning.

## Decision

1. **One interface, three implementations.** `app/providers/base.py` defines `Provider` (`complete` and `stream`, the same call with and without streaming) and the `Completion` every caller reads. Anthropic keeps its SDK. OpenAI (`openai_provider.py`) and Gemini (`gemini_provider.py`) are plain HTTPS calls through `httpx`, which FastAPI already installs: no new SDK in production for providers that only visitors' keys use.
2. **The same structured output on each provider, using its own mechanism.**
   - **Anthropic:** `output_config.format`.
   - **OpenAI:** Chat Completions with `response_format` of type `json_schema`. It is `strict` when every object closes its properties and requires all of them, which every schema of this API does (`strict_compatible`).
   - **Gemini:** `generateContent` with `responseMimeType: application/json` and the schema in **`responseJsonSchema`**. The plan named `responseSchema`. That field takes an OpenAPI subset without `$ref` or `additionalProperties`, which our schemas use, and the API reference now points to `responseJsonSchema`, the JSON Schema form of the same feature.
   - Each answer is validated by the same Pydantic models as Anthropic's (ADR-005).
3. **Reasoning kept low, for the reason of ADR-010.** On both providers, reasoning tokens count in the output ceiling (3000, ADR-007). So OpenAI gets `reasoning_effort: low` (the lowest value every current reasoning model accepts) and Gemini gets `thinkingLevel: MINIMAL` (the documented default of `gemini-3.5-flash-lite`, set explicitly).
4. **Normalized metadata.** Every provider returns the same `Completion`:
   - input and output tokens (Gemini's thinking tokens are counted as output, as Google bills them);
   - latency, and time to first token when streaming;
   - `stop_reason` in Anthropic's words (`end_turn`, `max_tokens`, `refusal`), so a truncated or refused answer is caught the same way everywhere.

   Usage events, costs and the `/metrics` panel need no change. Prices come from each provider's page, with date and source (`app/pricing.py`):

   | Model | Input (US$ per million tokens) | Output (US$ per million tokens) |
   |---|---|---|
   | `gpt-5.4-mini` | 0.75 | 4.50 |
   | `gemini-3.5-flash-lite` | 0.30 | 2.50 |
5. **Errors in one vocabulary.** The new providers raise `ProviderError` with the same kinds the panel already counts (auth, credit, rate_limit, timeout, connection, provider_unavailable, bad_request). OpenAI's 429 `insufficient_quota` counts as credit; Gemini's 400 `API_KEY_INVALID` counts as auth. The endpoints catch `PROVIDER_ERRORS` and answer the visitor with the existing fixed sentences, naming the provider ("Your API key was rejected by OpenAI."). The provider's own message only goes to the log, which masks the keys (F8-S2).
6. **The model chooses the provider, and the key must match it.** `registry.provider_for_model` (`claude-` → Anthropic, `gpt-`/`o<n>` → OpenAI, `gemini-` → Gemini) and `registry.provider_for_key` (`sk-ant-`, `sk-`, `AIza`) are checked before any limit or call. A key of one provider with a model of another is a 422 that names both providers and never echoes the key. The Gemini key travels in the `x-goog-api-key` header, never in the URL.
7. **The eval gate still decides what is offered.** `gpt-5.4-mini` and `gemini-3.5-flash-lite` are listed in `registry.NOT_EVALUATED_MODELS`, **not** in `byok_allowed_models`. `/api/quota` returns them as `byok_not_evaluated_models`, and the key panel shows them with a **Not evaluated** badge, "supported by the code, not offered yet". A request with one of them is refused like any model outside the list. No setting was added that the gate does not watch.
8. **Turning one on is one eval and one PR:**
   1. put `OPENAI_API_KEY` or `GEMINI_API_KEY` in `apps/api/.env` (`evals/app_runners.py` picks the key from the model);
   2. run the story suite **once**, judge it, and write the report: `python -m evals.generate --module story --model gpt-5.4-mini --prompt user_story_v3`, then the usual report and history steps;
   3. in the same PR, add the model to `byok_allowed_models` and update `/privacy` to name the provider. With a Gemini **free-tier** key, Google may use the content to improve its products: the page must say so before that model is offered.

   The gate then has its report. Setting `BYOK_ALLOWED_MODELS` directly on the Render panel would skip the gate, which ADR-013 exists to prevent: do not.
9. **Login: not needed yet.** No account, no OAuth app, no JWT. Workspaces stay anonymous and expire after 7 days without use (ADR-011). If the pilot asks to keep work longer, a new ADR decides between GitHub OAuth (the F8 plan) and a lighter option. The export added in F8-S3 already lets a user keep a copy.

## Consequences

- The `Provider` interface is real now. The endpoints, the panel, the guardrails and the evals are written against it, not against the Anthropic SDK. A fourth provider is one class with three methods.
- The two new providers are **not live for visitors**. This PR ships the code, the tests with simulated APIs (request shapes, streaming, truncation, refusals, every error kind, key never in URL, log or response), and the badge. The README says "not evaluated", not "live".
- The real request shapes were checked against the providers' documentation on 2026-12-18, not against a live call. The first eval run will be the first live call. If it fails on a request detail, the fix goes in the same PR as the report.
- Without login, nothing a user does survives 7 days of inactivity except what they export. That is acceptable for a portfolio demo and is the trigger to revisit.
