# Feedback themes v2 and opportunity → story (F3-S4, US-064)

**Dataset:** `evals/fixtures/feedback/saas_feedback_synthetic.csv` (300 rows, 8 planted themes), the same as [the S3 run](2026-12-feedback-themes.md).
**Script:** `apps/api/scripts/feedback_theme_eval.py --run --prompt feedback_theme_v2` — the same path as the app. Clustering is unchanged (centred vectors, threshold 0.10, cached Voyage vectors), so the 12 groups are the ones in the S3 report.
**Why:** with `feedback_theme_v1`, the model flagged two clean planted themes (T5 SSO/2FA, 95% pure; T7 integrations, 100% pure) as `coherent: false`, and v1 tells it to return no opportunity then. Those themes had nothing to turn into a story. `feedback_theme_v2` asks for 1–3 opportunities whenever more than half of the samples share a topic, and keeps `coherent: false` for groups of unrelated rows.

## Decision rule (committed before the paid run)

The paid run is **one** invocation, once: 12 theme calls with `feedback_theme_v2` on Haiku 5.5, then 2 stories generated from opportunities. A planted theme is **found** with the S3 rule (one theme has it as the majority with purity ≥ 60% and recall ≥ 50%).

**`feedback_theme_v2` goes live** (becomes `PROMPT_NAME`) only if all of these hold; otherwise v1 stays live and v2 is merged unused, with the reason below:

1. **Planted themes found:** at least 6 of 8 (the phase target; the clustering is deterministic, so this should repeat the S3 result of 8).
2. **Valid output:** at least 11 of 12 theme calls valid.
3. **Opportunities:** every found planted theme has at least one opportunity.
4. **Mixed groups still flagged:** at least 2 of the 3 groups whose majority is `other` (singletons) come back `coherent: false`.
5. **Quotes:** at least 90% of the model quotes found word for word in the cited row.

**Opportunity → story** (informs the feature, does not gate the prompt). For the found themes that match T1 (the largest) and T5 (the one without opportunity under v1), the first opportunity becomes a story exactly as the app does it: `feedback_story.story_description` as the description, the theme's sample rows as sources `S1…Sn` (`feedback_story.feedback_passages`), prompt `user_story_v3`, quotes checked by `verify_evidence`. It passes when:

6. both stories are valid, and each has **at least one evidence claim citing a feedback row** whose quote is verified word for word (`from_sources ≥ 1`).

7. **Cost:** ≤ US$0.03 for the whole invocation (the session budget).

If a criterion fails, the feature still ships (quotes are checked in code, strength is computed in code), and the failure is reported with what to change. There is no second paid run in this session.

## Result (one run, 17/12, after commit `7c183c6`)

12 theme calls + 2 story calls on Haiku 5.5: **US$0.0077** (themes US$0.0050, stories US$0.0027), 9.8 s for the themes. Raw output: [`2026-12-feedback-themes-v2/run.json`](2026-12-feedback-themes-v2/run.json).

| # | Rows | Majority | v2 name | `coherent` | Opportunities (v2) | Opportunities with v1 (S3) |
|---|---|---|---|---|---|---|
| 1 | 44 | T1 | Slow dashboard loading | yes | 2 | yes |
| 2 | 42 | T2 | Billing and invoice discrepancies | yes | 2 | yes |
| 3 | 38 | T3 | Mobile app crashes and data issues | yes | 2 | yes |
| 4 | 30 | T4 | Broken CSV and Excel exports | yes | 2 | yes |
| 5 | 22 | T5 | SSO login and 2FA failures | **yes** | **2** | **none** |
| 6 | 18 | other | Mixed feature requests | no | 0 | 0 |
| 7 | 13 | T7 | Mixed integration failures | **no** | **0** | none |
| 8 | 13 | T8 | Dark mode and display customization | **yes** | **2** | **none** |
| 9 | 12 | T1 | Slow task views and filters | yes | 3 | yes |
| 10 | 11 | other | Mixed positive feedback | no | 0 | 0 |
| 11 | 11 | T6 | Confusing first-time setup | yes | 3 | yes |
| 12 | 6 | other | Mixed feedback on speed | no | 0 | 0 |

### Against the rule

1. **Planted themes found — pass.** 8 of 8 (same groups as S3).
2. **Valid output — pass.** 12 of 12.
3. **Opportunities on every found theme — FAIL.** 7 of 8. T5 and T8 now have opportunities, but **T7 (integrations, 100% pure) is still `coherent: false` with none**. The model's summary explains why: "a scattered set of integration problems across calendar, Slack, Zapier and Outlook, with no single issue covering most samples". It reads "the same topic" as "the same problem", and a group about one product area with several failing integrations does not count for it.
4. **Mixed groups still flagged — pass.** 3 of 3 `other` groups are `coherent: false`.
5. **Quotes — pass.** 36 of 36 found word for word (none removed).
6. **Opportunity → story — pass.** Both stories valid. T1 ("Speed up dashboard initial load"): 5 evidence claims, **5 citing feedback rows**, all verified, all from T1 rows (one quote in Portuguese, copied as is). T5 ("Fix SSO provisioning for new users"): 4 evidence claims, **3 citing feedback rows** (all T5) and 1 the description; 0 downgraded. The T1 story also added "[confirm] the feedback rows are representative … not measured load times" on its own, which is the intended reading of a feedback row.
7. **Cost — pass.** US$0.0077 of US$0.03.

**Decision, by the committed rule: `feedback_theme_v2` does not go live.** `PROMPT_NAME` stays `feedback_theme_v1`; v2 is merged unused. v2 is better than v1 on this dataset (opportunities on 7 of 8 found themes against 5 of 8) and it did not break the mixed groups, but the rule asked for 8 of 8 and the rule was written before the run.

**What to change next (needs a new paid run, not in this session):** a `feedback_theme_v3` that defines the majority topic as "the same product area or job to be done" (several integrations failing is one topic: integrations), with an example, and the same rule. A code-only alternative is to always ask for opportunities and let `coherent` be only the label, which would put opportunities on the `other` groups too (they are labelled as mixed on the screen).
