-- 008_story_opportunity: a story created from a feedback opportunity (F3-S4, US-064).
--
-- `opportunity_id` links the story to the opportunity it came from, so the
-- opportunity can list its stories and the story can lead back to the theme and
-- its original feedback rows.
--
-- Generating the themes again replaces the run, and its opportunities go with
-- it (007). The link then becomes NULL (ON DELETE SET NULL): the story is never
-- deleted by a theme run. `opportunity` keeps a snapshot of what the link
-- pointed to ({"opportunity_id", "title", "theme_id", "theme_name"}), so the
-- story still says where it came from, and the feedback rows it cited stay in
-- `sources` with their item ids.
--
-- Both columns are nullable and added in place: no existing row changes.

ALTER TABLE stories
    ADD COLUMN IF NOT EXISTS opportunity_id uuid
        REFERENCES feedback_opportunities (id) ON DELETE SET NULL;

ALTER TABLE stories ADD COLUMN IF NOT EXISTS opportunity jsonb;

CREATE INDEX IF NOT EXISTS stories_opportunity_id_idx ON stories (opportunity_id)
    WHERE opportunity_id IS NOT NULL;
