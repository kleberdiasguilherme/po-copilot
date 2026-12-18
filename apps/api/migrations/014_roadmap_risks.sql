-- 014_roadmap_risks: risks, blockers and pending decisions of the roadmap
-- (F5-S3, US-073).
--
-- A short list per workspace, deleted with it (ADR-011). Each entry may point
-- to one backlog item through a composite foreign key (workspace_id, item_id),
-- so it can never point to another workspace's item; deleting the item only
-- empties the link. The owner is free text (there is no login, ADR-011).

-- The target of the composite key (the id is already unique on its own).
CREATE UNIQUE INDEX IF NOT EXISTS backlog_items_workspace_id_key ON backlog_items (workspace_id, id);

CREATE TABLE IF NOT EXISTS roadmap_risks (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('risk', 'blocker', 'decision')),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    owner text CHECK (owner IS NULL OR char_length(owner) BETWEEN 1 AND 80),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    item_id uuid,
    note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 500),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (workspace_id, item_id)
        REFERENCES backlog_items (workspace_id, id) ON DELETE SET NULL (item_id)
);

CREATE INDEX IF NOT EXISTS roadmap_risks_workspace_idx ON roadmap_risks (workspace_id, created_at);
