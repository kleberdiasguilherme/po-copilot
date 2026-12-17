-- 006_feedback_items: raw feedback imported into a workspace (F3, US-061).
--
-- One row per imported line, with the original row id (when the file has one)
-- and the line number, so every theme can be traced back to the row it came
-- from. Cleaning never deletes: duplicates point to the first row of their
-- group (duplicate_of) and noise is flagged (noise_reason).
--
-- Everything hangs from the workspace with ON DELETE CASCADE: "Delete
-- workspace" and the 7-day retention remove the feedback too (ADR-011).
--
-- Not the same as the `feedback` table (votes on a story, F0/F1).

CREATE TABLE IF NOT EXISTS feedback_imports (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    source_format text NOT NULL CHECK (source_format IN ('csv', 'paste')),
    row_count integer NOT NULL CHECK (row_count >= 1),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS feedback_imports_workspace_idx ON feedback_imports (workspace_id);

CREATE TABLE IF NOT EXISTS feedback_items (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    import_id uuid NOT NULL REFERENCES feedback_imports (id) ON DELETE CASCADE,
    -- 1-based line of the item in what was imported (CSV data row or pasted line).
    row_number integer NOT NULL CHECK (row_number >= 1),
    -- The id column of the file, when mapped. Null for pasted text.
    original_id text CHECK (original_id IS NULL OR char_length(original_id) BETWEEN 1 AND 128),
    text text NOT NULL CHECK (char_length(text) BETWEEN 1 AND 2000),
    feedback_date date,
    source text CHECK (source IS NULL OR char_length(source) BETWEEN 1 AND 64),
    segment text CHECK (segment IS NULL OR char_length(segment) BETWEEN 1 AND 64),
    noise_reason text CHECK (noise_reason IS NULL OR noise_reason IN ('too_short', 'placeholder')),
    duplicate_of uuid REFERENCES feedback_items (id) ON DELETE SET NULL,
    duplicate_kind text CHECK (duplicate_kind IS NULL OR duplicate_kind IN ('exact', 'near')),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((duplicate_of IS NULL) = (duplicate_kind IS NULL)),
    UNIQUE (import_id, row_number)
);

CREATE INDEX IF NOT EXISTS feedback_items_workspace_idx ON feedback_items (workspace_id, import_id, row_number);
CREATE INDEX IF NOT EXISTS feedback_items_duplicate_idx ON feedback_items (duplicate_of);
