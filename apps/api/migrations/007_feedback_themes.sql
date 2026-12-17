-- 007_feedback_themes: themes and opportunities from imported feedback (F3, US-062, US-063).
--
-- One theme run per workspace: generating again replaces the previous run
-- (the run row is deleted and its themes go with it). Every theme lists its
-- rows (feedback_theme_items), so each theme and each quote can be traced back
-- to the original feedback row. Clearing the feedback deletes the runs too.
--
-- The embeddings of the feedback rows are NOT stored: they are computed again
-- on each run (free Voyage tokens), so 2,000 rows x 1,024 floats per workspace
-- never reach the Neon free storage (ADR-012).
--
-- Everything hangs from the workspace with ON DELETE CASCADE (ADR-011).

CREATE TABLE IF NOT EXISTS feedback_theme_runs (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL UNIQUE REFERENCES workspaces (id) ON DELETE CASCADE,
    prompt_version text NOT NULL,
    model text,
    mode text CHECK (mode IS NULL OR mode IN ('demo', 'byok')),
    cluster_threshold real NOT NULL,
    -- Feedback rows in the workspace when the run was made: a different count
    -- later means the themes are stale (an import happened after them).
    total_rows integer NOT NULL CHECK (total_rows >= 0),
    clustered_rows integer NOT NULL CHECK (clustered_rows >= 0),
    unclustered_items integer NOT NULL CHECK (unclustered_items >= 0),
    current_period text,
    previous_period text,
    input_tokens integer,
    output_tokens integer,
    estimated_cost_usd double precision,
    latency_ms integer,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS feedback_themes (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES feedback_theme_runs (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 1),
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    summary text NOT NULL CHECK (char_length(summary) <= 400),
    sentiment text CHECK (sentiment IS NULL OR sentiment IN ('negative', 'mixed', 'neutral', 'positive')),
    named boolean NOT NULL,
    coherent boolean NOT NULL,
    row_count integer NOT NULL CHECK (row_count >= 1),
    unique_count integer NOT NULL CHECK (unique_count >= 1),
    segments jsonb NOT NULL,
    sources jsonb NOT NULL,
    -- {"current_period", "previous_period", "current", "previous", "direction"} or null.
    trend jsonb,
    strength text NOT NULL CHECK (strength IN ('strong', 'medium', 'weak')),
    strength_reason text NOT NULL,
    -- [{"item_id", "quote", "origin": "model" | "central"}], each checked against the row.
    quotes jsonb NOT NULL,
    quotes_removed integer NOT NULL DEFAULT 0,
    UNIQUE (run_id, position)
);

CREATE INDEX IF NOT EXISTS feedback_themes_workspace_idx ON feedback_themes (workspace_id, position);

CREATE TABLE IF NOT EXISTS feedback_theme_items (
    theme_id uuid NOT NULL REFERENCES feedback_themes (id) ON DELETE CASCADE,
    item_id uuid NOT NULL REFERENCES feedback_items (id) ON DELETE CASCADE,
    -- Went to the model as one of the theme's samples.
    is_sample boolean NOT NULL DEFAULT false,
    PRIMARY KEY (theme_id, item_id)
);

CREATE INDEX IF NOT EXISTS feedback_theme_items_item_idx ON feedback_theme_items (item_id);

CREATE TABLE IF NOT EXISTS feedback_opportunities (
    id uuid PRIMARY KEY,
    theme_id uuid NOT NULL REFERENCES feedback_themes (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 1),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    hypothesis text NOT NULL CHECK (char_length(hypothesis) BETWEEN 1 AND 500),
    UNIQUE (theme_id, position)
);
