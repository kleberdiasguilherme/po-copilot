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

## Result

(Filled in after the run.)
