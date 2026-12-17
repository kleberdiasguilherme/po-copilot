-- 009_backlog_items: backlog items with per-field provenance (F4-S1, US-065).
--
-- The RICE inputs (reach, impact, confidence, effort) are nullable: an item can
-- exist before anyone estimated it. The ranking is computed in code (F4-S2),
-- never stored here.
--
-- `provenance` says where each filled field came from:
-- {"reach": "human" | "ai_suggested" | "imported", ...}. A field with no value
-- has no entry. The AI never overwrites a field whose provenance is "human".
--
-- `evidence` is a list of links: [{"kind": "story" | "opportunity" |
-- "feedback" | "url", "ref": "...", "label": "..."}].
--
-- Links to a story and to an opportunity keep a snapshot (`story`,
-- `opportunity`) so the item still says where it came from after the story is
-- deleted or the themes are generated again (ON DELETE SET NULL on the link
-- column only; the workspace column stays).
--
-- Everything hangs from the workspace with ON DELETE CASCADE (ADR-011).

CREATE TABLE IF NOT EXISTS backlog_items (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    -- The `id` column of an imported CSV: dependencies in the file point to it.
    external_id text CHECK (external_id IS NULL OR char_length(external_id) BETWEEN 1 AND 64),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 160),
    description text NOT NULL DEFAULT '' CHECK (char_length(description) <= 2000),
    reach double precision CHECK (reach IS NULL OR reach >= 0),
    impact double precision CHECK (impact IS NULL OR impact IN (0.25, 0.5, 1, 2, 3)),
    confidence double precision CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 100)),
    effort double precision CHECK (effort IS NULL OR effort > 0),
    risk text CHECK (risk IS NULL OR risk IN ('low', 'medium', 'high')),
    dependencies uuid[] NOT NULL DEFAULT '{}',
    estimated_cost double precision CHECK (estimated_cost IS NULL OR estimated_cost >= 0),
    evidence jsonb NOT NULL DEFAULT '[]',
    status text NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'ready', 'in_progress', 'done', 'dropped')),
    provenance jsonb NOT NULL DEFAULT '{}',
    story_generation_id text,
    story jsonb,
    opportunity_id uuid REFERENCES feedback_opportunities (id) ON DELETE SET NULL,
    opportunity jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (workspace_id, story_generation_id)
        REFERENCES stories (workspace_id, generation_id) ON DELETE SET NULL (story_generation_id)
);

CREATE INDEX IF NOT EXISTS backlog_items_workspace_idx ON backlog_items (workspace_id, created_at);
CREATE INDEX IF NOT EXISTS backlog_items_opportunity_idx ON backlog_items (opportunity_id)
    WHERE opportunity_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS backlog_items_story_idx ON backlog_items (workspace_id, story_generation_id)
    WHERE story_generation_id IS NOT NULL;
