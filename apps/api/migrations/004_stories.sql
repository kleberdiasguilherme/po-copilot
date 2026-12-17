-- 004_stories: generated stories kept in a workspace, with the user's edits (US-056).
--
-- Without a workspace the story lives only in the browser (localStorage). With
-- one, the browser also saves it here, so the edits survive a cleared browser
-- and Session 4 can hang versions from it. It hangs from workspaces with
-- ON DELETE CASCADE: the 7-day retention and "Delete workspace" remove it too.
--
-- `story` is the JSON the screen renders, edits included. `edited_sections`
-- is the provenance: the sections the user changed by hand, which an AI
-- refinement must not overwrite without the user confirming.

CREATE TABLE IF NOT EXISTS stories (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    generation_id text NOT NULL CHECK (generation_id ~ '^[0-9a-f]{32}$'),
    prompt_version text NOT NULL CHECK (char_length(prompt_version) BETWEEN 1 AND 64),
    input text NOT NULL CHECK (char_length(input) BETWEEN 1 AND 4000),
    story jsonb NOT NULL,
    sources jsonb,
    edited_sections text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, generation_id)
);

CREATE INDEX IF NOT EXISTS stories_workspace_id_idx ON stories (workspace_id);
