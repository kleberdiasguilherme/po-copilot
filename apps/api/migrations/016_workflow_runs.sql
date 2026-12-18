-- 016_workflow_runs: the "refinement package" workflow (F7-S1, US-080).
--
-- A fixed sequence of steps (context -> story -> priority -> horizon), each
-- one approved, edited or discarded by the user before the next starts
-- (ADR-014). This row keeps what each step produced and what the user
-- approved, so the next step always works from the approved version, and
-- counts the model calls of the run: in the free demo, one run is one
-- generation of the quota, with at most 4 model calls.
--
-- The description and the passages are the visitor's text: they stay here,
-- never in the log, and leave with the workspace (ADR-011). Only the newest
-- runs of a workspace are kept (app/workflow.MAX_RUNS_PER_WORKSPACE).

CREATE TABLE IF NOT EXISTS workflow_runs (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    mode text NOT NULL CHECK (mode IN ('demo', 'byok')),
    -- The last step that produced an output.
    stage text NOT NULL DEFAULT 'context'
        CHECK (stage IN ('context', 'story', 'priority', 'horizon', 'done')),
    description text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 4000),
    -- What each step produced, and what the user approved of it.
    passages jsonb NOT NULL DEFAULT '[]',
    generated jsonb NOT NULL DEFAULT '{}',
    approved jsonb NOT NULL DEFAULT '{}',
    model_calls integer NOT NULL DEFAULT 0 CHECK (model_calls BETWEEN 0 AND 4),
    input_tokens integer NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens integer NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    estimated_cost_usd numeric(12, 6) NOT NULL DEFAULT 0 CHECK (estimated_cost_usd >= 0),
    last_model text,
    -- Demo only: the run already took its one generation from the quota.
    quota_charged boolean NOT NULL DEFAULT false,
    -- The backlog item the finished run created (emptied if it is deleted).
    item_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (mode = 'demo' OR NOT quota_charged),
    FOREIGN KEY (workspace_id, item_id)
        REFERENCES backlog_items (workspace_id, id) ON DELETE SET NULL (item_id)
);

CREATE INDEX IF NOT EXISTS workflow_runs_workspace_idx ON workflow_runs (workspace_id, created_at);
