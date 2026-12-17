-- 005_story_versions: every generation, edit and refinement of a stored story (US-058).
--
-- A version is a snapshot of the story as the screen showed it, with who made
-- it (the AI or the user), the action and the section it touched. It hangs
-- from the story and from the workspace with ON DELETE CASCADE: deleting the
-- story, "Delete workspace" and the 7-day retention remove its versions too.
--
-- The application keeps the newest versions only (per story and per
-- workspace, see app/stories.py), so the table stays small on the free plan.

CREATE TABLE IF NOT EXISTS story_versions (
    id uuid PRIMARY KEY,
    story_id uuid NOT NULL REFERENCES stories (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    number integer NOT NULL CHECK (number >= 1),
    author text NOT NULL CHECK (author IN ('ai', 'user')),
    action text NOT NULL CHECK (
        action IN (
            'generate', 'edit', 'shorten', 'split', 'remove_assumptions',
            'add_questions', 'criteria_only'
        )
    ),
    section text CHECK (section IS NULL OR char_length(section) BETWEEN 1 AND 64),
    story jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (story_id, number)
);

CREATE INDEX IF NOT EXISTS story_versions_workspace_idx ON story_versions (workspace_id, created_at);
