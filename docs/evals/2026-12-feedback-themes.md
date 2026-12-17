# Feedback themes on the synthetic dataset (F3-S3, US-062/US-063)

**Dataset:** `evals/fixtures/feedback/saas_feedback_synthetic.csv` (300 rows, 8 planted themes, 30 singletons, 30 noise, 13 exact duplicates).
**Answer key:** `saas_feedback_labels.csv`, read only by the script, never sent to the app or the model.
**Script:** `apps/api/scripts/feedback_theme_eval.py` — the same path as the app: `parse_csv` → noise → duplicates → canonical rows → Voyage `voyage-4-lite` vectors → clustering in code → one model call per theme (`feedback_theme_v1`, Haiku 5.5).

## Decision rule (committed before the paid run)

A planted theme is **found** when one generated theme has it as the majority label with purity ≥ 60% and covers ≥ 50% of its rows.

The paid run is **one** call per theme (at most 12), once. It passes when all of these hold:

1. **Clustering:** at least 6 of the 8 planted themes found (the target of the phase).
2. **Valid output:** at least 11 of 12 theme calls return a valid response (the others fall back to "Unnamed theme" with a verbatim quote from the most central row).
3. **Quotes:** at least 90% of the quotes the model returns are found word for word in the cited row, and every theme shows at least one quote.
4. **Names:** for at least 6 of the found themes, the model's name describes the planted theme (manual check against the README table).
5. **Evidence and trend, computed in code:** the theme matched to T8 is a *weak hypothesis* (single source); T1 is *rising* and T7 is *falling*.
6. **Cost:** ≤ US$0.07 for the run (the session's budget).

Informational, not gating: how many of the groups whose majority is `other` (singletons) the model marks as `coherent: false`.

If a criterion fails, the feature still ships (quotes are checked and evidence strength never depends on the model), and the failure is reported with what to change. There is no second paid run in this session.

## Calibration of the clustering threshold (free, offline)

The vectors of the 257 canonical rows (270 non-noise rows minus 13 duplicate copies) cost 2,594 Voyage tokens (free tier). The sweep runs offline on cached vectors (`--embed` once, then `--sweep`).

**Raw cosine (no centering):** every pair of feedback rows sits around 0.3–0.5, so themes either merge into one blob (≤ 0.45) or split by language before they gather (≥ 0.575). Best: 7 of 8 at 0.55, with 27 rows left out and 3 spurious groups.

**Centred vectors** (subtract the mean vector of the workspace, normalize again): what is common to all feedback goes away, and the cosine measures what sets a row apart.

| Threshold | Themes | Planted found | Groups with `other` majority | Rows left out |
|---|---|---|---|---|
| 0.050 | 8 | 6 | 2 | 0 |
| 0.075 | 12 | 7 | 3 | 0 |
| **0.100** | **12** | **8** | **3** | **10** |
| 0.125 | 12 | 7 | 2 | 22 |
| 0.150 | 12 | 6 | 2 | 45 |
| 0.200 | 12 | 4 | 2 | 88 |

**Chosen: 0.10, centred.** 0.075–0.125 all find 7–8, so the choice is not on a knife edge.

At 0.10 (rows include duplicate copies):

| # | Rows | Majority | Purity | Recall |
|---|---|---|---|---|
| 1 | 44 | T1 | 98% | 78% |
| 2 | 42 | T2 | 100% | 91% |
| 3 | 38 | T3 | 95% | 95% |
| 4 | 30 | T4 | 90% | 87% |
| 5 | 22 | T5 | 95% | 84% |
| 6 | 18 | other | 56% | — |
| 7 | 13 | T7 | 100% | 87% |
| 8 | 13 | T8 | 62% | 80% |
| 9 | 12 | T1 | 75% | 16% |
| 10 | 11 | other | 100% | — |
| 11 | 11 | T6 | 100% | 55% |
| 12 | 6 | other | 33% | — |

Known limits: T1 splits in two (44 + 12 rows); T6 (onboarding) is found with 55% recall, near the cut; three groups come from singletons (`other`), which is what the `coherent` field asks the model to flag.

## Paid run (once, 17/12, after commit `dd8bfca`)

12 calls to Haiku 5.5 in parallel (4 at a time): **US$0.0046**, 8.3 s wall time. Raw output: [`2026-12-feedback-themes/run.json`](2026-12-feedback-themes/run.json).

| # | Rows | Majority | Model name | `coherent` | Trend (Oct → Nov) | Strength (code) |
|---|---|---|---|---|---|---|
| 1 | 44 | T1 | Slow dashboard loading | yes | rising | strong |
| 2 | 42 | T2 | Billing and invoice discrepancies | yes | stable | strong |
| 3 | 38 | T3 | Mobile app crashes and sync failures | yes | stable | strong |
| 4 | 30 | T4 | CSV export data problems | yes | stable | strong |
| 5 | 22 | T5 | Mixed SSO and 2FA login issues | **no** | stable | strong |
| 6 | 18 | other | Mixed feature requests | no | stable | strong |
| 7 | 13 | T7 | Broken calendar and Slack integrations | **no** | falling | medium |
| 8 | 13 | T8 | Mixed display and feature requests | no | rising | medium |
| 9 | 12 | T1 | Slow task views and loading | yes | rising | medium |
| 10 | 11 | other | Mixed positive comments | no | falling | medium |
| 11 | 11 | T6 | Confusing first-time setup | yes | stable | medium |
| 12 | 6 | other | Mixed support and performance feedback | no | falling | medium |

### Against the rule

1. **Clustering — pass.** 8 of 8 planted themes found.
2. **Valid output — pass.** 12 of 12.
3. **Quotes — pass.** 36 of 36 model quotes found word for word in the cited row (none removed, no fallback quote), every theme shows 3.
4. **Names — pass.** 8 of 8 found themes are named after the planted theme (T8's name, "display and feature requests", is the loosest: it mentions dark mode only in the summary).
5. **Evidence and trend — partial.** T1 rising and T7 falling: pass. **T8 is not a weak hypothesis**: the cluster pulled in 5 singleton rows from other sources (purity 62%), so it has 3 sources and is *medium* in code. The weak-hypothesis rule itself works (unit tests: 3 rows from one source → weak), but on this dataset the T8 group is not clean enough to trigger it.
6. **Cost — pass.** US$0.0046 of the US$0.07 budget.

Informational: the model marked the 3 `other`-majority groups as `coherent: false` (3 of 3), **but also two clean planted themes** (T5, 95% pure; T7, 100% pure) and T8. Because the prompt tells it to return no opportunities when `coherent` is false, those themes came back with none.

### What changed after the run (code only, no new paid call)

During the run, `coherent: false` also forced the strength to *weak* and moved the theme to the end of the list. With two clean themes wrongly flagged, that hid real evidence, and it let the model decide the strength, which the plan reserves for code. **After the run, `coherent` is only a label on the screen** ("the model thinks these rows may mix topics"). Strength and order come from code alone; the table above shows the code values.

Not fixed in this session (it needs a prompt change and a new paid run): with `feedback_theme_v1`, a theme flagged `coherent: false` has no opportunities. A `feedback_theme_v2` should always ask for opportunities on groups with a clear majority topic, and keep `coherent` for the singleton groups only.
