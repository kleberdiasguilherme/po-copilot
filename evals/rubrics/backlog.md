# Rubric — Backlog ranking rationale

What the judge reads for each case: the items and the scoring config (`input.items`,
`input.config`), the expected order, and the run line (`output.rationales`,
`output.ranking`). The scores are computed in code; the model only explains them.

A line with `error` is not scored: write `"skipped"` (see `JUDGE.md`).

Scores: 5 excellent · 4 good, a minor slip · 3 usable, a real gap · 2 poor · 1 wrong.

## Criteria

### rationale_consistent — Rationale consistent with the inputs
Main criterion: yes

Each rationale explains the item's position with its own inputs (reach, impact,
confidence, effort, or the WSJF fields, risk and dependencies), in the direction they
really push: high effort pulls an item down, a blocking dependency explains why it waits.
It never cites a number or a reason that is not in the item, and never contradicts the
computed order.

- 5: every rationale names the inputs that decide the position, correctly.
- 3: one rationale is generic ("high value item") or misses the input that decides it.
- 1: a rationale contradicts the inputs or the order, or invents numbers.
