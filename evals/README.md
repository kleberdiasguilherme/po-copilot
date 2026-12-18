# Evals

How PO Copilot measures whether its AI got better or worse (phase F6). Everything
here is **synthetic** and runs **without an API key**.

| Path | What it is |
|---|---|
| `cases/<module>.jsonl` | The dataset: one case per line, at least 20 per module (`story`, `rag`, `feedback`, `backlog`, `roadmap`). |
| `checks/` | Deterministic checks: one pure function per criterion, standard library only. |
| `check.py` | `python -m evals.check`: runs the checks on outputs that were already generated. |
| `fixtures/` | The synthetic documents, feedback dataset, backlog and roadmaps the cases point to. |
| `tests/` | Tests of the checks and of the dataset (`python -m pytest evals/tests`). |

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
output), `2` bad input. No command here calls an API.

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
| | `no_unconfirmed_dependency` | a `watch_terms` word (login, notification…) is required but is not an assumption, a question or in the input |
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

## Next (F6)

- Session 2: `python -m evals.generate` (with a cost estimate and confirmation before
  any call), rubrics per module, the judge (`JUDGE.md`) and the report.
- Session 3: the regression gate in CI, which never calls a paid API.
