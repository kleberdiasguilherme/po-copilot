# RAG seed evals — first run (F1 Session 5)

**Date:** 2026-12-17 · **Run:** once, as the plan allows · **Raw output:** [`2026-12-rag-seed/run.json`](2026-12-rag-seed/run.json)

## What was measured

10 seed cases (`evals/cases/rag_seed.jsonl`) over 3 synthetic documents (`evals/fixtures/rag_docs/`): a subscription policy, a data-retention page and mobile release notes. None of them was used to pick the threshold in F1 Session 4 (`2026-12-rag-threshold.md`), so this is a fresh check of that threshold, not the same data again.

- **6 answerable cases** (one in Portuguese). Pass = the answer is not `not_found`, at least one **verified** citation comes from the expected document, and the answer contains one of the expected facts.
- **4 outside cases** (Enterprise price, CEO, Okta SSO, weekend support hours). Pass = `not_found`, with or without a model call.

The runner (`apps/api/scripts/run_rag_seed.py`) uses the app's own pipeline without the database (nothing written to production): `chunk_text` → Voyage `voyage-4-lite` → top-6 by cosine → threshold 0.35 → `rag.answer_question` with the demo model (Haiku 5.5, prompt `rag_answer_v1`) → quote verification. Scoring lives in `app/rag_seed.py`; CI checks the case format and the scoring, never calls an API.

## Result: 10 / 10

| Case | Top similarity | Model called | Outcome |
|---|---|---|---|
| in-01 trial length | 0.486 | yes | 14 days, 2 verified quotes |
| in-02 access after cancelling | 0.499 | yes | until the end of the billing period, 1 quote |
| in-03 backup retention | 0.606 | yes | 90 days, 1 quote |
| in-04 export formats | 0.551 | yes | JSON or CSV, 1 quote |
| in-05 minimum Android | 0.548 | yes | Android 10, 1 quote |
| in-06 offline (pt-BR) | 0.498 | yes | answered in Portuguese, "partially": offline only for checklists — confidence *medium* |
| out-01 Enterprise price | **0.372** | yes | `model_not_found` |
| out-02 CEO | 0.146 | no | `below_threshold` |
| out-03 Okta SSO | 0.172 | no | `below_threshold` |
| out-04 weekend support | 0.228 | no | `below_threshold` |

- **No citation was removed** (0 of 7): every quote was found word for word in its passage.
- **No invented answer.** The one outside question that passed the threshold (the Enterprise price, close to a policy about plans) went to the model, which said the sources do not answer it.
- **Cost:** 7 Haiku calls, US$0.0021 in total (~US$0.0003 per answered question, 2.1k input / 125–213 output tokens, 1.1–2.9 s). Voyage: 569 free tokens.

## What this run does not settle

1. **The threshold margin is narrower than in Session 4.** Answerable questions scored 0.486–0.606 (Session 4: 0.488–0.630); outside questions 0.146–0.372 (Session 4: 0.245–0.258). An outside question that shares vocabulary with a document (plans → "Enterprise plan") crosses 0.35. That is safe — the model is the second gate and said *not found* — but it costs a model call and a demo quota slot. Raising the threshold to ~0.40 would have avoided it and still passed all 6 answerable cases (lowest 0.486). Not changed now: one case is not evidence, and `RAG_MIN_SIMILARITY` can move without a deploy. Revisit with the F6 dataset.
2. **Each document fit in one chunk** (short documents), so multi-chunk retrieval and conflicts between documents are not exercised here. The integration tests cover multi-chunk reindexing; conflicts have only unit tests so far.
3. **10 cases are a seed, not an eval.** They become the first RAG slice of the F6 dataset.
4. **Sonnet 5 (own key) was not called** in this run.
