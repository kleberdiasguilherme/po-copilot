-- 003_rag_query_details: what rag_queries needs to explain a "not found" (US-053).
--
-- 001 already has the question, the chunk ids, model, mode, tokens, latency,
-- cost, not_found, citations removed and the vote. These two columns say WHY
-- an answer was not found (no model call below the threshold, or the model
-- answered but no quote checked out) and how close the best passage was, so
-- the threshold can be re-measured from real questions without logging text.

ALTER TABLE rag_queries ADD COLUMN IF NOT EXISTS not_found_reason text;
ALTER TABLE rag_queries ADD COLUMN IF NOT EXISTS top_similarity real;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'rag_queries_not_found_reason_check'
          AND conrelid = 'rag_queries'::regclass
    ) THEN
        ALTER TABLE rag_queries ADD CONSTRAINT rag_queries_not_found_reason_check
            CHECK (not_found_reason IN
                ('no_documents', 'below_threshold', 'model_not_found', 'unverified'));
    END IF;
END
$$;
