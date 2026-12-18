# Rubric — Feedback themes and opportunities

What the judge reads for each case: the selected rows of
`evals/fixtures/feedback/saas_feedback_synthetic.csv` (the case's `input.select`), and the
run line (`output.themes`: name, summary, coherent, quotes, opportunities, row_keys).
The planted labels (`saas_feedback_labels.csv`) are the answer key for the deterministic
checks; the judge may read them to understand a case, but scores what the theme says
about its rows.

A line with `error` is not scored: write `"skipped"` (see `JUDGE.md`).

Scores: 5 excellent · 4 good, a minor slip · 3 usable, a real gap · 2 poor · 1 wrong.

## Criteria

### faithful_themes — Themes faithful to their quotes
Main criterion: yes

Each theme's name and summary say what its quoted rows say: the same problem, the same
strength, nothing generalised beyond them. A group of unrelated rows is marked as mixed
(`coherent: false`) instead of being given a made-up common subject.

- 5: every name and summary is supported by its quotes; mixed groups are flagged.
- 3: one theme overstates or merges two different complaints.
- 1: themes describe problems the rows do not mention, or noise is presented as a theme.

### useful_opportunities — Useful opportunities
Main criterion: no

Each opportunity is a problem worth solving that follows from its theme, phrased so a PO
could write a story from it, without inventing a solution the rows never ask for.

- 5: every coherent theme has 1–3 clear, distinct opportunities grounded in the rows.
- 3: opportunities are vague ("improve the experience") or repeat the theme name.
- 1: opportunities are unrelated to the rows, or missing on clear themes.
