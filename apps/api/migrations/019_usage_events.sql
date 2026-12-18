-- 019_usage_events: one row per model call, for the /metrics panel (F8-S1, US-084).
--
-- Written by app/usage.py after each API request that called a model. Only
-- numbers and labels: no prompt, no answer, no description, no key, no IP and
-- no workspace id. That is why it is not tied to a workspace and survives the
-- 7-day retention (ADR-011), like the `feedback` votes; rows older than 90
-- days are purged (usage.RETENTION_DAYS).

CREATE TABLE IF NOT EXISTS usage_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Groups the calls of one API request: "generations" on the panel are
    -- requests, not calls (feedback themes make up to 12 calls in one).
    request_id text NOT NULL CHECK (request_id ~ '^[0-9a-f]{32}$'),
    module text NOT NULL
        CHECK (module IN ('story', 'rag', 'feedback', 'backlog', 'roadmap', 'workflow')),
    mode text NOT NULL CHECK (mode IN ('demo', 'byok')),
    model text NOT NULL CHECK (char_length(model) BETWEEN 1 AND 100),
    input_tokens integer CHECK (input_tokens >= 0),
    output_tokens integer CHECK (output_tokens >= 0),
    -- Null when the model has no price (app/pricing.py) or the call failed.
    estimated_cost_usd numeric(12, 6) CHECK (estimated_cost_usd >= 0),
    latency_ms integer CHECK (latency_ms >= 0),
    -- Streaming calls only.
    first_token_ms integer CHECK (first_token_ms >= 0),
    stop_reason text CHECK (char_length(stop_reason) <= 40),
    error_kind text CHECK (error_kind IN (
        'auth', 'credit', 'rate_limit', 'timeout', 'connection',
        'provider_unavailable', 'bad_request', 'invalid_output', 'other'
    )),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS usage_events_created_at_idx ON usage_events (created_at);
