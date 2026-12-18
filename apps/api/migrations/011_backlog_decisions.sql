-- 011_backlog_decisions: human decisions on the ranking and a provisional
-- objective/metric field (F4-S4, US-068, US-069).
--
-- A decision approves, changes or rejects the computed position of an item.
-- The reason is mandatory. Decisions are an append-only log: the current
-- decision of an item is its latest row; a "clear" row withdraws it. The
-- ranking applies the current decisions in code (app/prioritization.py
-- apply_decisions), so a recalculation never overwrites them.
--
-- The log outlives the item (item_id ON DELETE SET NULL, with a title
-- snapshot) and goes with the workspace (ADR-011).

ALTER TABLE backlog_items
    ADD COLUMN IF NOT EXISTS objective text
        CHECK (objective IS NULL OR char_length(objective) <= 200);

CREATE TABLE IF NOT EXISTS backlog_decisions (
    id uuid PRIMARY KEY,
    -- Insertion order: breaks ties between decisions made in the same instant.
    seq bigserial NOT NULL,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    item_id uuid REFERENCES backlog_items (id) ON DELETE SET NULL,
    item_title text NOT NULL CHECK (char_length(item_title) BETWEEN 1 AND 160),
    action text NOT NULL CHECK (action IN ('approve', 'change', 'reject', 'clear')),
    -- The pinned position (approve and change); null for reject and clear.
    position integer CHECK (position IS NULL OR position >= 1),
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 500),
    decided_by text NOT NULL CHECK (char_length(decided_by) BETWEEN 1 AND 80),
    -- The ranking options the item was looked at with: {"model": "rice", ...}.
    config jsonb NOT NULL,
    -- {"computed_position", "position", "decision": {"action", "position"} | null}
    before jsonb NOT NULL,
    -- {"position"}: the final position after the decision (null when rejected)
    after jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS backlog_decisions_item_idx
    ON backlog_decisions (workspace_id, item_id, seq DESC);
