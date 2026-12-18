-- 013_roadmap_decisions: confirmed roadmap changes go to the decision log
-- (F5-S2, US-072).
--
-- A change to an item's horizon, status or dependencies is previewed first
-- (dependents affected, items that become blocked, objectives left with no
-- Now item, metrics left with no initiative) and only saved when the user
-- confirms it with a reason. The confirmation is a row in backlog_decisions
-- with action 'roadmap': `before` and `after` hold the changed fields and
-- `after.impact` the preview that was confirmed.
--
-- 'roadmap' rows never pin a ranking position: app/backlog_store.py
-- current_decisions only reads the ranking actions.

ALTER TABLE backlog_decisions DROP CONSTRAINT IF EXISTS backlog_decisions_action_check;
ALTER TABLE backlog_decisions
    ADD CONSTRAINT backlog_decisions_action_check
    CHECK (action IN ('approve', 'change', 'reject', 'clear', 'roadmap'));
