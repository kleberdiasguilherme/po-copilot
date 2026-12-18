-- 018_audit_log_export: the Linear export enters the audit trail (F7-S3, US-081).
--
-- Exporting a finished workflow writes two events: step 'export' with action
-- 'approved' (who confirmed exactly what would be created) and action
-- 'exported' (the issue Linear created: identifier and link). Only the step and
-- action lists change; the approval rules of 017 stay as they are.
-- Postgres names a column CHECK "<table>_<column>_check", so these are the 017 ones.

ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS audit_log_step_check;
ALTER TABLE audit_log ADD CONSTRAINT audit_log_step_check
    CHECK (step IN ('context', 'story', 'priority', 'horizon', 'package', 'export'));

ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS audit_log_action_check;
ALTER TABLE audit_log ADD CONSTRAINT audit_log_action_check
    CHECK (action IN ('found', 'generated', 'suggested', 'approved', 'edited', 'discarded', 'saved', 'exported'));
