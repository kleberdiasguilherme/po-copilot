-- 001_init: the F1 schema (US-048, US-049; ADR-001, ADR-011).
--
-- Applied by app/migrations.py on startup, inside one transaction, and recorded
-- in schema_migrations. Every statement is also idempotent on its own (IF NOT
-- EXISTS), so a half-applied database from a crash can still be finished.
--
-- Everything a visitor puts in hangs from workspaces with ON DELETE CASCADE:
-- deleting a workspace (7-day retention, or the visitor's own delete) removes
-- its documents, chunks and questions in one statement.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS workspaces (
    id uuid PRIMARY KEY,
    -- sha256 of the token, hex. The token itself is shown once and never stored.
    token_hash text NOT NULL CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz NOT NULL DEFAULT now()
);

-- The lazy retention delete scans by last use.
CREATE INDEX IF NOT EXISTS workspaces_last_used_at_idx ON workspaces (last_used_at);

CREATE TABLE IF NOT EXISTS documents (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    source_format text NOT NULL CHECK (source_format IN ('paste', 'txt', 'md', 'csv')),
    -- 100 KB of text per document (ADR-011). The API checks it first; this is
    -- the last line.
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 102400),
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS documents_workspace_id_idx ON documents (workspace_id);

CREATE TABLE IF NOT EXISTS chunks (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    -- Repeated from the document so retrieval filters one table (ADR-001: a
    -- filtered sequential scan, no vector index yet).
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    text text NOT NULL,
    source_title text NOT NULL,
    token_count integer NOT NULL CHECK (token_count >= 0),
    -- voyage-4-lite, 1024 dimensions (ADR-001). Null until embedded.
    embedding vector(1024),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, position)
);

CREATE INDEX IF NOT EXISTS chunks_workspace_id_idx ON chunks (workspace_id);

-- One row per question (F1 Session 5 fills it). The question is the visitor's
-- text, so it goes with the workspace.
CREATE TABLE IF NOT EXISTS rag_queries (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    question text NOT NULL,
    chunk_ids uuid[] NOT NULL DEFAULT '{}',
    model text,
    mode text CHECK (mode IN ('demo', 'byok')),
    input_tokens integer,
    output_tokens integer,
    latency_ms integer,
    estimated_cost_usd numeric(10, 6),
    not_found boolean NOT NULL,
    citations_removed integer NOT NULL DEFAULT 0,
    vote text CHECK (vote IN ('useful', 'not_useful')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS rag_queries_workspace_id_idx ON rag_queries (workspace_id);

-- The F0 vote on a generated story (US-042), moved from the log to a table.
-- Only metadata: no story text, no description, no IP. Not tied to a
-- workspace, so retention does not touch it.
CREATE TABLE IF NOT EXISTS feedback (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    generation_id text NOT NULL CHECK (generation_id ~ '^[0-9a-f]{32}$'),
    prompt_version text NOT NULL,
    vote text NOT NULL CHECK (vote IN ('useful', 'not_useful')),
    reasons text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
