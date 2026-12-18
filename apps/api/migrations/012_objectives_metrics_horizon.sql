-- 012_objectives_metrics_horizon: objectives, metrics and the Now / Next /
-- Later horizon of backlog items (F5-S1, US-070, US-071).
--
-- The roadmap is a view of the backlog, not a separate table: the horizon is a
-- field of the item, with provenance like the others. Objectives and metrics
-- belong to the workspace and go with it (ADR-011).
--
-- Links are composite foreign keys (workspace_id, id), so an item can never
-- point to an objective or a metric of another workspace. Deleting an
-- objective or a metric only empties the link (SET NULL on the link column).
--
-- The provisional free-text objective of F4 (011, US-069) is migrated: each
-- distinct text becomes an objective of its workspace, the item is linked to
-- it and the provenance moves from "objective" to "objective_id". The old text
-- column is left as it was: nothing is deleted.

CREATE TABLE IF NOT EXISTS objectives (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    description text NOT NULL DEFAULT '' CHECK (char_length(description) <= 1000),
    -- Free text: "Q1 2027", "H1", "2027".
    period text CHECK (period IS NULL OR char_length(period) BETWEEN 1 AND 40),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id)
);

CREATE INDEX IF NOT EXISTS objectives_workspace_idx ON objectives (workspace_id, created_at);

CREATE TABLE IF NOT EXISTS metrics (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    objective_id uuid,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    -- Text, not numbers: "3.4%", "12 s", "40 teams".
    baseline text CHECK (baseline IS NULL OR char_length(baseline) BETWEEN 1 AND 60),
    target text CHECK (target IS NULL OR char_length(target) BETWEEN 1 AND 60),
    how_to_measure text NOT NULL DEFAULT '' CHECK (char_length(how_to_measure) <= 500),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, objective_id)
        REFERENCES objectives (workspace_id, id) ON DELETE SET NULL (objective_id)
);

CREATE INDEX IF NOT EXISTS metrics_workspace_idx ON metrics (workspace_id, created_at);

ALTER TABLE backlog_items
    ADD COLUMN IF NOT EXISTS horizon text CHECK (horizon IS NULL OR horizon IN ('now', 'next', 'later')),
    ADD COLUMN IF NOT EXISTS objective_id uuid,
    ADD COLUMN IF NOT EXISTS metric_id uuid;

ALTER TABLE backlog_items
    ADD CONSTRAINT backlog_items_objective_fk FOREIGN KEY (workspace_id, objective_id)
        REFERENCES objectives (workspace_id, id) ON DELETE SET NULL (objective_id),
    ADD CONSTRAINT backlog_items_metric_fk FOREIGN KEY (workspace_id, metric_id)
        REFERENCES metrics (workspace_id, id) ON DELETE SET NULL (metric_id);

-- The free-text objectives become records: one per distinct text per workspace.
INSERT INTO objectives (id, workspace_id, title, created_at, updated_at)
SELECT gen_random_uuid(), t.workspace_id, t.title, t.first_seen, t.first_seen
FROM (
    SELECT workspace_id, btrim(objective) AS title, min(created_at) AS first_seen
    FROM backlog_items
    WHERE objective IS NOT NULL AND btrim(objective) <> ''
    GROUP BY workspace_id, btrim(objective)
) AS t;

UPDATE backlog_items AS b
SET objective_id = o.id,
    provenance = CASE
        WHEN b.provenance ? 'objective'
            THEN (b.provenance - 'objective') || jsonb_build_object('objective_id', b.provenance -> 'objective')
        ELSE b.provenance
    END
FROM objectives AS o
WHERE o.workspace_id = b.workspace_id
  AND o.title = btrim(b.objective)
  AND b.objective_id IS NULL;
