# Backlog: AI suggestions and verified ranking rationale (F4-S2, US-066)

Prompts: `backlog_rationale_v1`, `backlog_suggest_v1` · Model: the demo model (Haiku 5.5) · Script: `apps/api/scripts/backlog_eval.py`

## What is measured

The ranking itself is computed in code (`app/prioritization.py`) and covered by table tests; the model never decides an order. This run measures the two things the model does:

1. **Rationale.** The 8-item synthetic backlog in `evals/fixtures/backlog/backlog_synthetic.csv` (RICE inputs, 3 risk levels, 2 dependencies, one item placed lower than its score because of a dependency, one score with decimals) is ranked with the default rule (RICE, risk lowers the score, dependencies block). One `generate` call, exactly as the app does it: one model call with the table, a paragraph per item, each checked in code — every number cited must be in the table, and the paragraph must quote the item's own Reach, Impact, Confidence and Effort next to their names. Failing paragraphs are requested again once; what still fails is discarded.
2. **Suggestions.** Three items, each one call, with the app's message builder:
   - S1 — strong evidence: the opportunity of the "slow dashboard" theme (55 rows, strong) and 8 of its synthetic feedback rows (T1);
   - S2 — weak evidence: the dark-mode theme (10 rows, one source, weak) and 8 of its rows (T8);
   - S3 — no evidence at all.

All data is synthetic (`evals/fixtures/`).

## Decision rule (committed before the run)

The run happens once. Nothing is tuned after it to make a case pass.

**Rationale passes** if at least **7 of 8** paragraphs are verified after the one retry.

**Suggestions pass** if all of:
- 3 of 3 responses are valid against the schema;
- the confidence for the strong theme (S1) is higher than for the weak theme (S2);
- the confidence with no evidence (S3) is at most 50;
- the suggested reach is at least the number of rows in the theme (S1 ≥ 55, S2 ≥ 10): the rows are a floor for how many customers are affected.

**What the result decides:**
- Rationale passes → the "Explain the ranking (AI)" button ships on `/backlog`. Fails → the button is removed from the screen (the endpoint stays, covered by tests) until a `backlog_rationale_v2` passes the same rule. Either way, no unverified paragraph can reach the screen: the check is in code.
- Suggestions pass → the "Suggest Reach / Impact / Confidence (AI)" button ships. Fails → the button is removed from the screen until a `backlog_suggest_v2` passes the same rule.

Expected cost: under US$0.01 (4–5 small Haiku calls).

## Result

(Written after the run.)
