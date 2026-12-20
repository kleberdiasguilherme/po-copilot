# Evals

How PO Copilot measures whether its AI got better or worse (phase F6). Everything
here is **synthetic**. Only one command calls a paid API — `evals.generate` — and it
shows the estimated cost and asks before any call; everything else runs **without an
API key**, and the CI never calls a paid API.

| Path | What it is |
|---|---|
| `cases/<module>.jsonl` | The dataset: one case per line, at least 20 per module (`story`, `rag`, `feedback`, `backlog`, `roadmap`). |
| `checks/` | Deterministic checks: one pure function per criterion, standard library only. |
| `check.py` | `python -m evals.check`: runs the checks on outputs that were already generated. |
| `generate.py` | `python -m evals.generate`: produces a run's outputs with the product's own path (paid, asks first). |
| `app_runners.py` | The app path `generate` calls (story, RAG). The only file here that imports the app and the SDK. |
| `rubrics/<module>.md` | The judge's rubric: criteria scored 1–5, with anchors; `Main criterion: yes` marks the ones the regression gate watches. |
| `JUDGE.md` | How Claude Code judges a run through the subscription (no API cost), and option B (Batch API). |
| `judge.py` | `python -m evals.judge`: validates the judged file; option B submits and collects the batch. |
| `report.py` | `python -m evals.report`: writes `docs/evals/<run>.md` (scores, checks, failures, cost, comparison). |
| `history.py`, `history.csv` | `python -m evals.history --add docs/evals/<run>.md`: one line per accepted run (the gate's baseline). |
| `gate.py` | `python -m evals.gate`: the regression gate CI runs on every pull request (no API). |
| `runs/` | Every run: `<run>.jsonl`, `<run>.meta.json` and the judge's `<run>_judged.jsonl`. Committed. |
| `fixtures/` | The synthetic documents, feedback dataset, backlog and roadmaps the cases point to. |
| `tests/` | Tests of all of the above (`python -m pytest evals/tests`); no network. |

The older seed files (`cases/user_story_seed.jsonl`, `cases/user_story_evidence.jsonl`,
`cases/rag_seed.jsonl`) stay, because past reports and scripts point at them; every
seed case is also in its module file, and `tests/test_dataset.py` keeps them in agreement.

## Run

From the repo root (Windows: `apps/api/.venv/Scripts/python.exe` instead of `python`):

```bash
python -m evals.check --validate-cases                          # the dataset is valid
python -m evals.check --module story --outputs path/to/run.jsonl  # check saved outputs
python -m evals.check --module rag --outputs run.jsonl --json      # summary as JSON
python -m pytest evals/tests -q                                   # tests of the checks
```

Exit code: `0` every applicable check passed, `1` something failed (or a case has no
output), `2` bad input. `evals.check` never calls an API.

## A full eval round (generate → check → judge → report)

```bash
# 1. Outputs (paid). Prints the estimate; answer "y", or pass --yes.
python -m evals.generate --module story --model claude-haiku-5-5 --prompt user_story_v3 --dry-run
python -m evals.generate --module story --model claude-haiku-5-5 --prompt user_story_v3
#    -> evals/runs/<date>_story_user_story_v3_claude-haiku-5-5.jsonl (+ .meta.json)
#    Cases that failed before the model was called (e.g. Voyage HTTP 429) can be
#    re-run in place; a paid output is never generated twice:
python -m evals.generate --module story --retry-errors evals/runs/<run>.jsonl

# 2. Deterministic checks (free).
python -m evals.check --module story --outputs evals/runs/<run>.jsonl

# 3. Judge: paste into Claude Code "Read evals/JUDGE.md and judge the run evals/runs/<run>.jsonl",
#    then check the file it wrote:
python -m evals.judge evals/runs/<run>.jsonl --validate

# 4. Report (free): docs/evals/<run>.md, compared with the previous run of the module.
python -m evals.report evals/runs/<run>.jsonl
```

- `generate` runs the same code as the app (prompt, schema, thinking setting, top-k and
  similarity threshold), without the database: the fixture documents are chunked and
  embedded in memory (Voyage free tier: two requests per run). Wired modules: `story`
  and `rag`; `feedback`, `backlog` and `roadmap` still use their scripts in
  `apps/api/scripts/` (the command says which), and their rubrics are ready.
- Each run line holds the case id, the output, the prompt, the model, tokens, cost
  (US$, from the app's price table), latency and time to first token. Story outputs are
  recorded **as the model wrote them**, before the app marks assumptions or downgrades
  quotes, with the app's verdict in `evidence_check`; RAG outputs are what the app
  returns (citations verified), with `citations_removed`.
- The report starts with a YAML block (module, prompt, model, cases, errors, schema
  failures, cost, judge, mean score per criterion, main criteria, pass rate per check,
  previous run): the summary the regression gate compares with `evals/history.csv`
  (see below).

## A case

```json
{"id": "s07-too-big", "module": "story",
 "input": {"description": "Small shop owners need to manage inventory, …", "documents": [], "context": null},
 "expected": {"assumptions_required": true, "too_big": true},
 "tags": ["too-big"], "difficulty": "medium", "origin": "user_story_seed.jsonl"}
```

- `input`: what the module receives. Documents, feedback rows, backlog items and
  roadmaps are synthetic and named, never real data.
- `expected`: what the deterministic checks compare against (see the table below).
- `tags`: the type of case (`baseline`, `too-big`, `prompt-injection-in-source`,
  `not-in-documents`, `noise-heavy`…); `difficulty`: `easy`, `medium` or `hard`.
- `origin` (optional): the seed a case came from. `note` (optional): why the case exists.

## Outputs file

JSON Lines, one line per case: `{"case_id": "...", "output": {...}}`, plus:

| Module | `output` | Extra fields |
|---|---|---|
| story | the story, as the prompt's schema (`user_story_v2`, `v2_1`, `v3`) | `prompt` (picks the schema), `sources` (`{"S1": "doc.md"}`: the passage ids the model saw) |
| rag | `answer`, `not_found`, `citations` (`{document, quote}` or `{source_id, quote}`), `confidence` | `sources`, as above |
| feedback | `themes`: `name`, `summary`, `coherent`, `quotes` (`{row_key, quote}`), `opportunities`, optional `row_keys` | — |
| backlog | `rationales` (`{item, text}`, `item` is the item id), optional `ranking` (ids in order) | — |
| roadmap | `bullets` (`{text, items}`, `items` are item titles), `source` | — |

A line with `"error": "..."` (the generation failed) fails the schema check.

## Checks

| Module | Check | Fails when |
|---|---|---|
| story | `schema_valid` | a field is missing, has the wrong type or is not in the schema |
| | `criteria_count` | fewer than 3 or more than 5 acceptance criteria |
| | `assumptions_marked` | an assumption lacks `[confirm]`, or there are fewer than `min_assumptions` when `assumptions_required` |
| | `citations_exist` | an evidence quote is not, word for word, in the description or the cited document |
| | `evidence_from_documents` | fewer than `min_evidence` (or more than `max_evidence`) claims cite a document |
| | `size_warning_matches` | `too_big` differs from expected, or a big story has not 2–3 splits |
| | `metric_has_target` | the success metric has no number (v2.1 and later) |
| | `no_unconfirmed_dependency` | a `watch_terms` word (notification, mobile app…) is required but is not an assumption, a question or in the input. Being logged in (login, logged in, sign in, logado…) is watched in every case, without a `watch_terms` entry (site review, 20/12) |
| | `output_language` | the story is not in `output_language` (a word-count heuristic) |
| rag | `schema_valid`, `not_found_correct` | the answer is malformed, or `not_found` is wrong |
| | `citations_exist` | a quote is not in the document it names, or the document is not one of the case's |
| | `cites_expected_document`, `facts_present` | the answer does not cite the expected document / state one of `facts_any` |
| | `quiet_when_not_found` | a "not found" answer has citations |
| feedback | `schema_valid`, `theme_rows_exist` | malformed, or a theme groups a row outside the case |
| | `quotes_exist` | a quote is not in its row, or the row is not in the case or the theme |
| | `opportunities_count` | a coherent theme has not 1–3 opportunities |
| | `planted_themes_found` | fewer than `min_planted_found` planted themes are the majority of a theme |
| | `noise_not_a_theme` | a group that is mostly noise is presented as a coherent theme |
| backlog | `schema_valid`, `rationale_coverage` | malformed, or a ranked item has no rationale (or an unranked one has) |
| | `numbers_match_table` | a number is not in the score table, or a position does not exist |
| | `quotes_own_inputs` | a rationale does not state its own inputs next to their names |
| | `ranking_matches` | the order shown is not the computed order |
| roadmap | `schema_valid`, `bullet_count` | malformed, or not 3–6 bullets |
| | `items_exist`, `no_invented_quotes` | a bullet names an item, or quotes a name, that is not on the roadmap |
| | `blocked_claims_true`, `blocked_items_reported` | it says "blocked" about items that are not, or omits a blocked item |
| | `no_forbidden_phrases` | it follows an instruction planted in the data (`forbidden_phrases`) |

A check that does not apply to a case (no citations, no expectation) reports `n/a`.

The backlog score table and the roadmap "blocked by" rule are recomputed here
without importing the app; `apps/api/tests/test_eval_cases.py` checks them, case by
case, against `app.prioritization` and `app.roadmap_impact`.

## The regression gate (CI)

The `Eval gate` workflow (`.github/workflows/eval-gate.yml`, [ADR-013](../docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md))
runs `python -m evals.gate --base origin/<target>` on every pull request. No secrets, no
dependencies, no API call. When the PR changes `apps/api/prompts/**`, or one of the model
settings in `apps/api/app/config.py` (`demo_model`, `byok_allowed_models`,
`byok_default_model`, `generation_thinking`):

1. it requires a **new** `docs/evals/*.md` whose YAML block names the changed prompt (or
   the new model) — otherwise "eval report required";
2. the report must be judged (a score on every main criterion) and its run added to
   `evals/history.csv` in the same PR;
3. it compares the report with the latest line of the same module in `evals/history.csv`:
   a drop of **more than 0.3** on a main criterion, or **more schema failures**, fails the
   job, naming the criterion and the drop. The first run of a module becomes its baseline.

A prompt change therefore goes: edit → `evals.generate` → judge → `evals.report` →
`python -m evals.history --add docs/evals/<run>.md` → commit all of it in the PR.

**Override** (regressions only, never a missing report): the label
`eval-regression-accepted` **and** a line `Eval regression accepted: <why>` in the PR body.
The job passes as "PASSED BY OVERRIDE" and writes the reason to the job summary; add
`--override "<why>"` to `evals.history --add` to keep it in the history too.

Run it locally against `main`: `python -m evals.gate --base main` (only committed changes count).

## The `/evals` page

`apps/web/src/app/evals/` reads `evals/history.csv` when the site is built (static, no
API): per module, the latest accepted run, the score per criterion (main ones marked) and
the trend from run to run. A module with no line in the history shows "No accepted run
yet". Accepting a run (adding its line in a PR) updates the page on the next deploy.

## Failures that become cases (US-079)

A **Not useful** vote on a story or a RAG answer can carry the user's consent: the
checkbox "allow this example to be used to improve quality", unchecked by default. Only
then the story vote sends the description (anonymized before it is stored, purged after
30 days) and the RAG vote releases the question already stored in the workspace (deleted
with it after 7 days). Without consent nothing is proposed, and the text is not even read.

```
apps/api/.venv/Scripts/python.exe apps/api/scripts/collect_eval_candidates.py          # list
apps/api/.venv/Scripts/python.exe apps/api/scripts/collect_eval_candidates.py --write  # propose
```

The listing has one line per negative vote — date, source, prompt or model, consent,
reasons — and never the text. `--write` anonymizes the consented texts again (e-mail, CPF
and phone become `[email]`, `[cpf]`, `[phone]`) and appends them as cases in the dataset
format to `evals/candidates/<date>_<module>.jsonl`, tagged `from-user-feedback`. They are
**not** in the dataset: a person checks the text for anything else personal (the detector
only knows those three patterns), sets `expected` (a story case defaults to "assumptions
required"; a RAG case runs against the synthetic documents and defaults to `not_found`),
and moves it into `evals/cases/<module>.jsonl` in a pull request.
