# ADR-013: Evaluation strategy and regression gate

## Status

Accepted — 2026-12-17

Supersedes: none. Superseded by: none. Builds on ADR-007 (cost guards), ADR-009 (demo model and bring your own key) and ADR-010 (thinking disabled, Haiku demo).

## Context

Every phase so far changed a prompt or a model and measured it with a one-off script and a hand-written report. Nothing stopped a later pull request from editing a prompt without measuring it, and nothing compared one measurement with the previous one. F6 adds a dataset per module, deterministic checks, a runner, rubrics and a judge (US-075, US-076). This ADR records how quality is judged and how CI uses the result.

The constraints:

- **Money.** The project's API credit is a small prepaid balance that pays only for what the product does: the demo and the outputs an eval measures. CI runs on every push of every pull request.
- **Secrets.** A CI job with an API key can leak it, and it would spend on pull requests that never merge.
- **Quality is partly subjective.** "Are the acceptance criteria testable" is a judgement; "is the quote in the source" is not.

## Decision

1. **Two kinds of verification.**
   - **Deterministic checks** (`evals/checks/`, standard library only): schema, criteria count, `[confirm]` on assumptions, quotes that exist word for word, `not_found`, numbers that match the score table, items that exist. They are free and run in CI on saved outputs and on the dataset.
   - **A rubric judge** (`evals/rubrics/<module>.md`, 1–5 with anchors) for what code cannot decide. It runs **outside CI, on command**.
2. **Who judges.** By default **Claude Code through the subscription**, following `evals/JUDGE.md`: zero API cost, and a stronger model than the one judged (the demo runs on Haiku 5.5). Option B is Haiku 5.5 through the Batch API (50% cheaper than normal calls), implemented but unused. The judge is never the model being judged unless the run records it (`same_model_as_judged` in the report).
3. **The outputs come from the API.** They are the product being measured, so `python -m evals.generate` runs the app's own code path and is the only paid step: it prints the estimated cost and asks before any call (~US$0.03 for the 22 story cases on Haiku).
4. **CI never calls a paid API.** The regression gate (`python -m evals.gate`, workflow `eval-gate.yml`) has no secrets and installs nothing but Python. It compares files:
   - When a pull request changes `apps/api/prompts/**`, or one of the model settings in `apps/api/app/config.py` (`demo_model`, `byok_allowed_models`, `byok_default_model`, `generation_thinking`, read with `ast`, not imported), it requires a **new** `docs/evals/*.md` whose YAML summary names the changed prompt / the new model. Otherwise: "eval report required". Other settings in `config.py` (rate limits, CORS) need no report; removing a model from the BYOK list needs none either.
   - Every new report must be **judged** (a score for each main criterion) and **added to `evals/history.csv`** in the same PR, so the line lands on `main` exactly when the run is accepted.
   - It is compared with the latest accepted run of the same module in `evals/history.csv`. A drop of **more than 0.3** on any main criterion (`Main criterion: yes` in the rubric), or **more schema failures** than the baseline, fails the job, naming the criterion and the drop. The first run of a module becomes its baseline.
5. **Override, explicit and recorded.** The label `eval-regression-accepted` **plus** a line `Eval regression accepted: <why>` in the PR body. It excuses a regression only, never a missing or unjudged report. The job passes as "PASSED BY OVERRIDE" and writes the reason to the job summary; the label and the body stay on the PR, and `python -m evals.history --add … --override "<why>"` copies the reason into the history line.

## Why 0.3

The scores are means of 1–5 judgements over ~20 cases. One case moving two points moves a 22-case mean by ~0.09, so 0.3 is a change in about three cases, more than one judge's disagreement on a borderline case and less than a criterion getting visibly worse. It is a starting value; changing it is a new ADR with the runs that justify it.

## Consequences

- A prompt edit, even one line, costs one eval round (~US$0.03 on Haiku) and a judging pass through the subscription. That is the point: the plan's test is that a one-line prompt change without a report is blocked.
- The gate trusts the report's YAML block. Someone could write a report by hand; review catches that, and the outputs it points to are committed in `evals/runs/`.
- Scores from different judges are not strictly comparable. The history records the judge on each line, so a jump that coincides with a judge change is visible.
- Schema failures are compared as counts, not per case, and runs with a different number of cases compare as they are.
- Feedback, backlog and roadmap are not yet in `evals.generate`; until they are, a change to their prompts needs a report produced from their older scripts in the same format, or the run waits until those modules are wired.
