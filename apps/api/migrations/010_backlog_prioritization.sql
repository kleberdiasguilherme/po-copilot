-- 010_backlog_prioritization: WSJF inputs, AI suggestions and the last ranking
-- rationale (F4-S2, US-066).
--
-- The ranking itself is computed in code (app/prioritization.py) and never
-- stored as truth: `backlog_rankings` only keeps the last rationale the model
-- wrote, with the table it was written from, so the screen can show it again
-- and say when the inputs changed since.
--
-- WSJF inputs use the SAFe modified Fibonacci scale; job size is the item's
-- effort (person-months).
--
-- `suggestions` keeps the reason the AI gave for each suggested value:
-- {"reach": {"value": 800, "reason": "...", "applied": true}, ...}. A value is
-- applied only to a field that was empty or still AI suggested; the field's
-- provenance says "ai_suggested" until the user confirms or edits it.

ALTER TABLE backlog_items
    ADD COLUMN IF NOT EXISTS business_value double precision
        CHECK (business_value IS NULL OR business_value IN (1, 2, 3, 5, 8, 13, 20)),
    ADD COLUMN IF NOT EXISTS time_criticality double precision
        CHECK (time_criticality IS NULL OR time_criticality IN (1, 2, 3, 5, 8, 13, 20)),
    ADD COLUMN IF NOT EXISTS risk_reduction double precision
        CHECK (risk_reduction IS NULL OR risk_reduction IN (1, 2, 3, 5, 8, 13, 20)),
    ADD COLUMN IF NOT EXISTS suggestions jsonb NOT NULL DEFAULT '{}';

-- One row per workspace: generating the rationale again replaces it.
CREATE TABLE IF NOT EXISTS backlog_rankings (
    workspace_id uuid PRIMARY KEY REFERENCES workspaces (id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    config jsonb NOT NULL,
    -- Fingerprint of the computed table (config, positions and inputs): when
    -- the current one differs, the rationale is stale.
    fingerprint text NOT NULL,
    -- [{"item_id", "position", "title", "score", "rationale", "verified", ...}]
    rows jsonb NOT NULL,
    prompt_version text NOT NULL,
    model text,
    mode text,
    input_tokens integer,
    output_tokens integer,
    estimated_cost_usd double precision,
    -- Rationales discarded after the one retry.
    discarded integer NOT NULL DEFAULT 0,
    retried boolean NOT NULL DEFAULT false
);
