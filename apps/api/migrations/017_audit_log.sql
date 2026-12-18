-- 017_audit_log: the audit trail of the refinement workflow (F7-S2, US-082).
--
-- One row per event of a workflow run: what a step found or generated, and
-- what the user approved, edited or discarded before the next step started.
-- Rows are written in the same transaction as the step itself (app/audit.py),
-- so the trail never disagrees with the run.
--
-- Inputs and outputs are ids and numbers, never the visitor's text: the text
-- stays in workflow_runs, and the audit screen resolves the source ids against
-- the passages saved there. The trail leaves with its run (only the newest
-- runs of a workspace are kept) and with the workspace (ADR-011).

CREATE TABLE IF NOT EXISTS audit_log (
    id uuid PRIMARY KEY,
    -- Order of the events: several are written in one transaction.
    seq bigint GENERATED ALWAYS AS IDENTITY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES workflow_runs (id) ON DELETE CASCADE,
    step text NOT NULL
        CHECK (step IN ('context', 'story', 'priority', 'horizon', 'package')),
    action text NOT NULL
        CHECK (action IN ('found', 'generated', 'suggested', 'approved', 'edited', 'discarded', 'saved')),
    -- Ids and numbers the step worked from (generation id, prompt version...).
    inputs jsonb NOT NULL DEFAULT '{}',
    -- Ids and numbers the step produced (suggested values, item id...).
    outputs jsonb NOT NULL DEFAULT '{}',
    -- The chunk ids of the passages the step used.
    source_ids jsonb NOT NULL DEFAULT '[]',
    model text,
    input_tokens integer CHECK (input_tokens >= 0),
    output_tokens integer CHECK (output_tokens >= 0),
    estimated_cost_usd numeric(12, 6) CHECK (estimated_cost_usd >= 0),
    -- Approvals only: who approved, when, and what was changed before it.
    approver text CHECK (char_length(approver) BETWEEN 1 AND 80),
    approved_at timestamptz,
    edits jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((action IN ('approved', 'edited', 'discarded')) = (approver IS NOT NULL)),
    CHECK ((approver IS NULL) = (approved_at IS NULL)),
    CHECK (model IS NOT NULL OR (input_tokens IS NULL AND output_tokens IS NULL))
);

CREATE INDEX IF NOT EXISTS audit_log_run_idx ON audit_log (run_id, seq);
