# ADR-012: Feedback themes are clustered in code, the model only names them

## Status

Accepted — 2026-12-17

Supersedes: none. Superseded by: none. Builds on ADR-001 (Voyage embeddings), ADR-007 (cost guards), ADR-009 (demo + bring your own key) and ADR-011 (workspaces and limits).

## Context

F3 turns imported feedback (up to 2,000 rows per workspace) into themes and opportunities. Each theme must show its volume, segment and source split, trend and quotes that trace back to the original rows, and each opportunity an honest strength of evidence.

The obvious shortcut is to send every row to the model and ask it to group them. That fails on our constraints:

- **Cost grows with the rows.** 2,000 rows are ~60k input tokens per run, on a demo paid from a small prepaid balance.
- **Counts are not reliable.** A model asked "how many rows are about billing" estimates; the PM needs exact counts, by segment, source and month, and the list of rows behind each number.
- **Traceability.** "Which rows are in this theme" has to be an answer from the database, not from the model's memory of a long prompt.
- **Render free has 512 MB and 0.1 CPU**, so no scikit-learn or heavy clustering libraries.

## Decision

1. **Vectors:** the clean rows (noise excluded; duplicate copies excluded, since they repeat a row word for word) are embedded with Voyage `voyage-4-lite` in batches, on each run. The vectors are **not stored**: 2,000 × 1,024 floats per workspace would not fit the Neon free storage across 200 workspaces, and recomputing costs free tokens (~2.6k tokens for the 300-row dataset).
2. **Clustering in numpy:** agglomerative, average cosine linkage (Lance-Williams update, nearest-neighbour cache), on vectors **centred on the workspace mean**. Without centring, every pair of feedback rows sits at cosine 0.3–0.5 and themes merge or split by language. Threshold 0.10, calibrated on the synthetic dataset (8 of 8 planted themes found; 0.075–0.125 all find 7–8). A group becomes a theme with ≥ 3 distinct rows; at most 12 themes.
3. **Statistics in code:** volume (duplicate copies count), segment and source split, trend (latest month vs the one before: rising/falling only with ≥ 30% and ≥ 3 rows of change).
4. **One model call per theme** (`feedback_theme_v1`, structured output) with at most 12 samples: the 10 rows closest to the centre and the 2 farthest. It returns a name, summary, sentiment, up to 3 quotes and 1–3 opportunity hypotheses. Quotes are checked word for word against the cited row (as in F1); if none survives, the start of the most central row is shown instead, marked as such.
5. **Strength of evidence in code, never by the model:** strong (≥ 15 rows and ≥ 2 sources), weak hypothesis (< 5 rows, or a single or unknown source), medium otherwise. The model's `coherent` flag is only a label on the screen.
6. **Demo limits of their own:** a run makes up to 12 small calls (~US$0.005 on Haiku, worst case ~US$0.007), so it has a separate limit — 2 runs per IP per hour and 5 per day across all visitors (worst case ~US$0.035/day) — instead of eating the story generator's quota. With the visitor's key, the BYOK limit applies.
7. **One run per workspace,** stored (migration 007) with its rows, quotes and opportunities; generating again replaces it, a new import marks it stale, clearing the feedback deletes it.

## Consequences

- The cost of a run depends on the number of themes (≤ 12), not on the number of rows.
- Every count on the screen is exact and every theme lists its rows.
- The threshold is tuned on one synthetic dataset. Real feedback with other wording or lengths may need another threshold; changing it is a measured decision (`apps/api/scripts/feedback_theme_eval.py --sweep`).
- Embedding 2,000 rows takes ~10 Voyage requests; the free tier's rate limit is undocumented, so a large first run can hit the 60-second retry cap and answer 503 (nothing is charged in that case).
- Peak memory: ~23 MB for clustering 2,000 rows (measured with tracemalloc), plus ~65 MB for the Python lists of floats the Voyage response is parsed into.
- Groups made of unrelated singletons can still become "themes"; the model flags them as possibly mixed, but the label is not always right (it also flagged two clean themes in the first run — docs/evals/2026-12-feedback-themes.md).
