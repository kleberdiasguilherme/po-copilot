# Retrospective — the F0–F9 evolution

> Written at the end of F9-S3 (2026-12-21), before the pilot. Every number has its source next to
> it (checked in CI by `case/tests/test_portfolio.py`). The pilot section of the
> [case study](case-study.md) will add what real users changed in this view.

## What worked

- **Writing the decision rule before spending money.** Every paid eval had its pass rule committed first, so a disappointing result was a decision, not a debate. Feedback themes v2 reached 7 of 8 planted themes against a rule of 8 of 8 and stayed off the screen _(source: docs/evals/2026-12-feedback-themes-v2.md)_.
- **Choosing the model with an eval.** With thinking disabled, the cheaper model scored 4.68 against 4.82 at US$0.0009 against US$0.0214 per story _(source: docs/evals/2026-12-thinking-disabled.md)_. That one result is what makes a free public demo affordable.
- **Code first, model second.** Clustering, RICE/WSJF and quote checks in code made the model's mistakes visible and cheap to catch (ADR-012, ADR-013). "Not enough evidence" without calling the model is a feature, not a failure: in the RAG seed run, 10 of 10 cases passed _(source: docs/evals/2026-12-rag-seed.md)_.
- **One session, one pull request, one decision record.** Small PRs with `Closes #…` and ADRs that are superseded instead of edited kept the history readable: 16 ADRs, each with its date _(source: docs/adr/)_.
- **Honest statuses.** One `status.ts` drives the navigation, the planned pages and the "You are here" block, so the site never showed a module as live before the PR that delivered it.

## What did not work

- **I found the thinking-budget problem late.** Sonnet 5 was cut off by the token ceiling in 7 of 10 generations of the first mini-eval _(source: docs/evals/2026-12-haiku55-vs-sonnet5.md)_. The prompt was fine; the output budget was not measured.
- **Loose pass criteria let weak features through.** "Shorten" passed with cuts of about 5% against a target of about 70% _(source: docs/evals/2026-12-story-refine-v2.md)_, because the rule only asked for "shorter".
- **Prompt rules alone are not enough.** One story still put "logged in" in a Given step with login missing from its assumptions _(source: docs/evals/2026-12-thinking-disabled.md)_; it took a deterministic check in code to catch it.
- **Regressions the tests did not see.** The horizontal scroll on a phone came back after it was fixed once, and Portuguese output mixed English labels; both came from a manual review of the live site (PR #131), not from CI.
- **No real users yet.** The product was built and evaluated on synthetic data only. The metrics snapshot shows 1 demo story generation in 30 days _(source: case/data/metrics-snapshot.json, 2026-12-21)_: the engineering is measured, the value is not.

## What I would do differently

- **Run the pilot earlier.** Invite three people after F2 (story with evidence), not after F8. The case's biggest gap — time saved — is the one only users can fill.
- **Measure output headroom before comparing models**, and write a numeric pass criterion for every feature ("at most 70% of the original length", not "shorter") _(source: the refine target in docs/evals/2026-12-story-refine-v2.md)_.
- **Add a browser check to CI** for layout (page width at 375 px) and for the language of the output, instead of relying on a manual review to catch them.
- **Judge every module once before building the next.** Only the story module has an accepted judged run; RAG, Feedback, Backlog and Roadmap have deterministic checks only _(source: evals/history.csv)_.
