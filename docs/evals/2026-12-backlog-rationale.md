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

Run once on 2026-12-17, model `claude-haiku-5-5`, **US$0.0016** in total (1 rationale call: 2,145 input / 954 output tokens, 5.3 s; 3 suggestion calls). Raw output: `2026-12-backlog-rationale/results.json`.

| Check | Result |
|---|---|
| Rationale verified (≥ 7 of 8) | **8 of 8**, all on the first attempt — no retry was needed |
| Suggestions valid (3 of 3) | **3 of 3** |
| Confidence strong (S1) > weak (S2) | **70 > 35** |
| Confidence with no evidence (S3) ≤ 50 | **15** |
| Reach ≥ theme rows | **S1 300 ≥ 55; S2 300 ≥ 10** |

**Decision: both pass.** The "Explain the ranking (AI)" and "Suggest Reach / Impact / Confidence (AI)" buttons ship on `/backlog`.

### What the rule does not catch (read the outputs)

- **Rationale.** Every paragraph quoted its own four inputs and only table numbers, including the decimal score (56.25 → 33.75 with the 0.6 risk factor) and the dependency that places "Guided onboarding checklist" at #8 although its score (50) is higher than #7's (19.2). But the model ignored two style instructions: it **repeated the item titles** and wrote the **internal labels** ("It depends on R5"). After the run, without a new call, the code now replaces `R5` with the item's title and position (`readable_labels`), because the screen never shows the labels. One paragraph has an awkward phrase ("A high-risk-free but medium risk factor of 0.8"); the numbers are right.
- **Suggestions.** S1 and S2 both got **reach 300**: the model treated the theme's rows as a floor, as asked, but the step from 55 (or 10) rows to 300 is a judgment, and it says so in the reason ("extrapolated from the 55 rows"). Impact went `high` / `medium` / `medium`, which matches the evidence (slow, not blocking; discomfort; convenience). The reasons cite only numbers that are in the evidence (55, 10, "20 to 30 seconds", which is in the feedback rows).
- The verification is by value, so a paragraph could still attribute another item's number to the wrong item (for example "ahead of the item with Reach 300" when that is not the item ahead). The rule requires its **own** inputs next to their names, which is what the Gherkin scenario asks; cross-item comparisons are allowed only with numbers that exist in the table.
- One run of 8 + 3 cases with one model is a smoke test, not a benchmark. The F6 evals will re-run these cases as part of the regression gate.
