-- 021_pilot_exit_metrics_evals: the exit form also rates the "Metrics & costs"
-- panel and the Evals page (trial of 21/12: they were missing from "How useful
-- was each module?"). Same scale as the other modules: 1-5, null when the
-- pilot did not use it. Only adds nullable columns: no data is changed.

ALTER TABLE pilot_exit_forms
    ADD COLUMN IF NOT EXISTS rating_metrics smallint CHECK (rating_metrics BETWEEN 1 AND 5);
ALTER TABLE pilot_exit_forms
    ADD COLUMN IF NOT EXISTS rating_evals smallint CHECK (rating_evals BETWEEN 1 AND 5);
