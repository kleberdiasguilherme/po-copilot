-- F6-S4 (US-079): a "not useful" vote can carry the user's consent to use the
-- example to improve quality. Off by default; only a consented not-useful vote
-- becomes a candidate eval case (apps/api/scripts/collect_eval_candidates.py).

-- The story vote: with consent, the description that produced the story,
-- already anonymized by the personal data detector before it is stored. The
-- text is purged after 30 days (feedback_store.purge_expired_examples); the
-- vote itself stays, metadata only, as before.
ALTER TABLE feedback
    ADD COLUMN IF NOT EXISTS example_consent boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS example_text text;

ALTER TABLE feedback DROP CONSTRAINT IF EXISTS feedback_example_needs_consent;
ALTER TABLE feedback ADD CONSTRAINT feedback_example_needs_consent CHECK (
    (NOT example_consent OR vote = 'not_useful')
    AND (example_text IS NULL OR example_consent)
);

-- The RAG vote: the question is already stored (and deleted with its
-- workspace after 7 days); consent only marks it as allowed.
ALTER TABLE rag_queries
    ADD COLUMN IF NOT EXISTS example_consent boolean NOT NULL DEFAULT false;
