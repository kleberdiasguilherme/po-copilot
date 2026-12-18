-- 020_pilot: invite codes, entry and exit forms and activity of the pilot
-- (F9-S1, US-090 and US-091).
--
-- Not tied to a workspace: workspaces expire in 7 days (ADR-011) and a pilot
-- lasts 2-3 weeks. The pilot tables hold the invite (the code only as a hash),
-- the two forms and counts of what each pilot did. Never the text of a story,
-- a document or a feedback row.

CREATE TABLE IF NOT EXISTS invites (
    id uuid PRIMARY KEY,
    -- sha256 of the code: the code itself is shown once, by the script.
    code_hash text NOT NULL UNIQUE CHECK (code_hash ~ '^[0-9a-f]{64}$'),
    -- A pseudonym chosen by whoever creates the invite ("pilot-1"), never a name.
    label text NOT NULL CHECK (label ~ '^[a-z0-9-]{1,40}$'),
    daily_quota integer NOT NULL CHECK (daily_quota BETWEEN 1 AND 200),
    cost_cap_usd numeric(8, 4) NOT NULL CHECK (cost_cap_usd > 0),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Which invite paid for a call. Null for the demo and for "bring your own key".
-- ON DELETE SET NULL: deleting an invite keeps the panel's numbers.
ALTER TABLE usage_events
    ADD COLUMN IF NOT EXISTS invite_id uuid REFERENCES invites (id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS usage_events_invite_idx
    ON usage_events (invite_id, created_at) WHERE invite_id IS NOT NULL;

-- Answered once, at the start (US-091). Only choices and a number.
CREATE TABLE IF NOT EXISTS pilot_entry_forms (
    invite_id uuid PRIMARY KEY REFERENCES invites (id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN (
        'product_owner', 'product_manager', 'business_analyst', 'founder', 'other'
    )),
    team_size text NOT NULL CHECK (team_size IN ('1-3', '4-8', '9-15', '16+')),
    -- The pilot's own estimate of the "before".
    minutes_per_story_before integer NOT NULL
        CHECK (minutes_per_story_before BETWEEN 1 AND 2400),
    tool text NOT NULL CHECK (tool IN (
        'jira', 'azure_devops', 'linear', 'notion', 'docs_or_sheets', 'other'
    )),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- At the end. Sending it again replaces it.
CREATE TABLE IF NOT EXISTS pilot_exit_forms (
    invite_id uuid PRIMARY KEY REFERENCES invites (id) ON DELETE CASCADE,
    -- 1-5 per module; null when the pilot did not use it.
    rating_story smallint CHECK (rating_story BETWEEN 1 AND 5),
    rating_rag smallint CHECK (rating_rag BETWEEN 1 AND 5),
    rating_feedback smallint CHECK (rating_feedback BETWEEN 1 AND 5),
    rating_backlog smallint CHECK (rating_backlog BETWEEN 1 AND 5),
    rating_roadmap smallint CHECK (rating_roadmap BETWEEN 1 AND 5),
    rating_workflow smallint CHECK (rating_workflow BETWEEN 1 AND 5),
    would_use_again text NOT NULL CHECK (would_use_again IN ('yes', 'maybe', 'no')),
    -- The only free text of the pilot. Read by hand for the case study; never
    -- part of the aggregated export (pilot.aggregate).
    missing text NOT NULL DEFAULT '' CHECK (char_length(missing) <= 2000),
    quote_permission text NOT NULL CHECK (quote_permission IN ('no', 'anonymous', 'with_name')),
    quote_name text CHECK (char_length(quote_name) BETWEEN 1 AND 100),
    CHECK ((quote_permission = 'with_name') = (quote_name IS NOT NULL)),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- What the pilot did, as counts (US-091). Model calls are already in
-- usage_events (with invite_id); these are the steps that call no model.
CREATE TABLE IF NOT EXISTS pilot_activity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invite_id uuid NOT NULL REFERENCES invites (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('story_saved', 'story_approved', 'decision')),
    module text NOT NULL
        CHECK (module IN ('story', 'rag', 'feedback', 'backlog', 'roadmap', 'workflow')),
    -- story_saved only: the generation id (random hex, no text), so the share
    -- of edited sections counts the last save of each story once.
    story_id text CHECK (story_id ~ '^[0-9a-f]{32}$'),
    -- story_saved only: how many of the story's sections the pilot edited.
    sections_edited smallint CHECK (sections_edited >= 0),
    sections_total smallint CHECK (sections_total >= 0),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS pilot_activity_invite_idx ON pilot_activity (invite_id, created_at);
