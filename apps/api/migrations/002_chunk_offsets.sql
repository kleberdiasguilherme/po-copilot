-- 002_chunk_offsets: where each chunk starts and ends in its document (US-050).
--
-- With these offsets the whole document can be rebuilt from its chunks
-- (app/chunking.py, rebuild_text), so reindexing (F1 Session 5) does not need
-- the document text stored a second time; ADR-011's storage estimate counts the
-- text once. NOT NULL is safe: no endpoint wrote chunks before this migration.

ALTER TABLE chunks ADD COLUMN IF NOT EXISTS char_start integer NOT NULL;
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS char_end integer NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chunks_char_offsets_check'
          AND conrelid = 'chunks'::regclass
    ) THEN
        ALTER TABLE chunks ADD CONSTRAINT chunks_char_offsets_check
            CHECK (char_start >= 0 AND char_end > char_start);
    END IF;
END
$$;
