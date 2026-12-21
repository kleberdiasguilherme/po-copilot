# PO Copilot — Roadmap

## Evolution plan (December 2026) — current

PO Copilot is becoming a practical AI Product Manager toolkit: each competence shows up as a workflow, not a training module. The plan is organized by phase and by session (one pull request of 2–4 hours each), with no dates on purpose. The status of each module on the site comes from [`apps/web/src/app/status.ts`](../apps/web/src/app/status.ts); this table and the README change in the same pull request that delivers.

Status legend: ✅ live · 🚧 in progress · 🔨 planned

| Order | Phase | Status | Done when |
|---|---|---|---|
| — | M1 User Story Generator | ✅ Live | Public URL, streaming, copy as Markdown/JSON |
| 1 | F0 Trust in the generator | 🚧 In progress | A visitor understands the product in 30 s; nothing is lost on reload; assumptions are marked |
| 2 | F0B Cost + bring your own AI key | 🚧 In progress | Demo model chosen by measurement, with a cap; the user's key works and is never stored |
| 3 | F1 Minimal RAG with sources | ✅ Live | An answer cites the passage, or says "not found" without inventing |
| 4 | F2 Stories with evidence | 🚧 In progress | Every statement has a source or is marked as an assumption |
| 5 | F3 Feedback synthesizer | 🚧 In progress | An opportunity traces back to the original feedback |
| 6 | F4 Explainable backlog | 🚧 In progress | The ranking explains each position; the human decision is recorded |
| 7 | F5 Connected roadmap | 🚧 In progress | Every item points to an objective or metric; impact shown before confirming |
| 8 | F6 Evals and quality | 🚧 In progress | A prompt or model change requires an eval report in the PR |
| 9 | F7 Agents with approval | 🚧 In progress | No external action without approval; everything auditable |
| 10 | F8 Production, cost, guardrails | 🚧 In progress | Cost, quality and value on the same dashboard |
| 11 | F9 Pilot and case study | 🚧 In progress (pilot invites and forms live; case study draft v0 at `/case`, built from the records; portfolio drafts — README "What the numbers say", LinkedIn post, CV lines, retrospective — every number sourced; the pilot is next) | A case with evidence, limitations and next steps |

User stories continue from US-037. F0 covers US-037 to US-043; F0B covers US-044 to US-047.

F0B session 1 (US-044): the [Haiku 5.5 vs Sonnet 5 mini-eval](evals/2026-12-haiku55-vs-sonnet5.md) kept the demo on Sonnet 5 with a daily cap of 10. Its 10 seed cases in `evals/cases/` are the start of the F6 dataset.

F0B session 2 (US-045): the API accepts the visitor's own Anthropic key (`X-User-Api-Key`, optional `X-User-Model`) on both generation endpoints. Those generations skip the demo's daily quota, have their own per-IP limit and their own error messages, and the key is masked in every log line ([ADR-009](adr/ADR-009-demo-model-and-bring-your-own-key.md)). The screen to enter a key came in session 3.

F0B session 3 (US-046, US-047): the generator has a "Use your own Anthropic key" panel (password field with show/hide and clear; kept in `sessionStorage` by default, `localStorage` only with "Remember on this browser"; model picker with the measured cost per story) and an always-visible mode indicator ("Free demo — N generations left…" or "Using your key — <model>"). `GET /api/quota` reports the free generations left for the caller's IP and for the day without consuming either. When the demo limit is reached, the message offers the visitor's own key. F0B stays 🚧 until the phase's manual test (one story with your own key, one on the demo, both visible in the Render log).

F0B follow-up (17/12, [ADR-010](adr/ADR-010-thinking-disabled-and-haiku-demo.md)): generations now run with the model's thinking disabled, which had been eating the 3,000-token ceiling. The [re-run of the mini-eval](evals/2026-12-thinking-disabled.md) gave 20 of 20 valid stories, so prompt v2.1 (numeric success metric, clickable splits, no hidden dependencies in the definition of done) is live, the demo moved to Haiku 5.5 and the daily cap went back to 20.

F1 session 1 ([ADR-001](adr/ADR-001-retrieval-pgvector-neon-voyage.md)): Neon + pgvector and Voyage `voyage-4-lite` verified without a payment method; retrieval will be semantic, with Postgres full-text as the named fallback.

F1 session 2 (US-048, US-049, [ADR-011](adr/ADR-011-anonymous-workspaces-retention-limits.md)): the schema (`workspaces`, `documents`, `chunks` with `vector(1024)`, `rag_queries`, `feedback`) lives in plain SQL migrations applied on startup, and CI tests it on a `pgvector/pgvector:pg18` container. `POST /api/workspaces` creates an anonymous workspace (id + token shown once; only the token's hash is stored); a workspace unused for 7 days is deleted with everything in it; limits are 10 documents of up to 100 KB. The story feedback vote is now stored in a table. There is no RAG screen yet: uploading and asking come in sessions 3 and 4.

F1 session 4 (US-051): `POST /api/workspaces/{id}/ask` embeds the question, retrieves the top 6 passages by cosine similarity and, when the best one is below the threshold (0.35, measured in [`docs/evals/2026-12-rag-threshold.md`](evals/2026-12-rag-threshold.md)), answers "not enough evidence" with the closest passages and **no model call**. Above it, the model (free demo or the visitor's own key, same limits as the generator) answers with structured output — answer, citations, confidence, conflicts — and every quote is checked word for word against the cited passage: a quote that does not match is removed, and an answer with none left becomes "not enough evidence". Passages go to the model inside tags as data, never instructions (`prompts/rag_answer_v1.md`). The new `/context` screen lists, adds and removes documents, and shows the answer with clickable citations that open the passage with the quote highlighted. The module stays 🚧 until session 5 (query log, reindex, eval seed) and the manual test.

F1 session 5 (US-052, US-053): every question is stored in the workspace's `rag_queries` table — question, the passages used, model, mode, tokens, latency, estimated cost, `not_found` and why (migration 003), citations removed, the similarity of the best passage — and `PUT /api/workspaces/{id}/queries/{query_id}/vote` records the useful / not useful vote shown under each answer. The question never goes to the server log, and the table goes with the workspace. `POST /api/workspaces/{id}/documents/{doc}/reindex` rebuilds the document from its stored passages, checks it against the upload's sha256, and swaps in new passages and embeddings only if the embedding call succeeds. A removed document is no longer cited (tested end to end). The [RAG seed evals](evals/2026-12-rag-seed.md) — 10 cases over 3 synthetic documents in `evals/` — passed 10 of 10 in their single run, so the module is ✅ live.

F2 session 1 (US-054, absorbs US-036): the generator has a collapsible "Context and optional fields" panel. **Sources:** the documents of the visitor's workspace, all or some; the description is embedded, and the top passages from the selected documents that clear the RAG threshold go to the model inside tags, as data — the same framing as F1. The story shows which passages were sent. **Optional fields:** persona, platform, output language (English or Brazilian Portuguese), constraints, known facts and target metric. Empty fields are never sent, and with no field and no source the model receives exactly the description, as before, so the measured behaviour of prompt v2.1 does not change for anyone who leaves the panel closed. The story does not cite its sources yet: evidence with checked citations is session 2 (prompt v3, with a v2 x v3 comparison).

F2 session 2 (US-055): prompt `user_story_v3` is live. The story opens with **Problem and evidence**: 2–5 claims, each either *evidence* — with a short quote from a selected passage (`S1`, `S2`…) or from the PO's own description — or an *assumption* marked `[confirm]`. Every quote is checked word for word by code, as in F1: a quote that is not in the cited source turns the claim into an assumption, never evidence, and it joins the assumptions to confirm. The success metric gains an optional `baseline` taken from a fact, and a too-big story now comes with `split_suggestion` items (title, reason, and a description that fills the input when clicked). The story is written in the language of the description unless the PO picks one. The [v2.1 x v3 comparison](evals/2026-12-story-v3-evidence.md) (10 cases, 5 with documents, run once on Haiku 5.5) met every rule committed before the run.

F2 session 3 (US-056): every section of a generated story is editable in place — the story itself (title and As a / I want / so that), acceptance criteria (as Gherkin text, checked for a name and at least one Given, When and Then per scenario), definition of done, assumptions (each keeps its `[confirm]` mark), edge cases, open questions, out of scope and the success metric. Only the edited section changes, and it gets an **edited by you** badge; saving without a change does not mark it. The rule that an AI refinement never overwrites an edited section without the user confirming is in place and tested on both sides (`protectEdits` in the web app, `stories.protect_edits` in the API), ready for the refine endpoint of session 4. Without a workspace the edited story stays in the browser; with one, it is also saved to a new `stories` table (migration 004) through `PUT/GET/DELETE /api/workspaces/{id}/stories[/{generation_id}]`, which hangs from the workspace and goes with it after 7 days without use. "Problem and evidence" is not editable on purpose: its quotes are checked by code against the sources.

F2 session 4 (US-057, US-058): **Refine** a single section with `POST /api/user-story/refine` (`user_story_refine_v1`). Only the story summary and the target section go to the model — about a third of the tokens of a full generation, ~US$0.0003 per refinement on Haiku 5.5 — and the answer is a patch for that section alone; the demo quota and the bring-your-own-key limits apply as for generation. A section the user edited is never replaced without confirming ("Keep my edits" / "Replace with the AI version"). The API has five actions; the [refinement run](evals/2026-12-story-refine.md) (10 cases, rule committed before the run) passed **split** and **criteria only**, which are on the screen. **Shorten**, **remove assumptions** and **add questions** failed (the model returned the same text, or replaced the questions instead of adding to them) and stay off the screen until fixed and measured again. **Versions:** every generation, edit and refinement is a version with its author (AI or user), action and section; **Versions** under the story compares any two side by side, highlighting only the sections that changed, with removed and added lines marked. Versions live in the browser, and with a workspace also in a new `story_versions` table (migration 005, cascade from the workspace). Storage caps went down: 20 stories per workspace, 32 KB per story and per set of source passages, the 10 newest versions per story and 30 per workspace.

F2 session 5 (US-059): **Export** a story as Markdown, JSON, a Jira CSV (for the CSV importer, description in wiki markup) plus the wiki markup text itself, an Azure DevOps work-item CSV (Description and Acceptance Criteria as HTML fields) or a Linear issue in Markdown (assumptions and definition of done as checklists). Every format keeps the sections, the `[confirm]` assumptions and the citations, and ends with a **Sources** footer naming each cited document. File or clipboard only — sending to Jira or Linear by API is F7. Each format has a snapshot test whose file doubles as a sample to import; [`docs/exports.md`](exports.md) walks through importing each one. CSV cells that start like a formula are neutralised. Same PR: refine prompt **v2** (`user_story_refine_v2`) drops v1's "return the section as it is" exit, gives each action a target, and keeps the old open questions in code. Its [run](evals/2026-12-story-refine-v2.md) (same 10 cases, rule committed before the run) passed **shorten**, **split**, **add questions** and **criteria only**, which are on the screen; **remove assumptions** failed again and stays API-only. F2 stays 🚧 until the end-of-phase manual test.

F3 session 1 (US-060): a [100% synthetic feedback dataset](../evals/fixtures/feedback/README.md) for a fictional SaaS — 300 rows (`id`, `date`, `source`, `segment`, `nps_score`, `text`), English and Portuguese mixed, over two months. It plants 8 themes with different volumes (55 down to 10 rows), a rising and a falling theme, one theme from a single source (a weak hypothesis), 13 exact duplicates, 30 one-of-a-kind rows and 30 noise rows. The answer key lives in a separate file that never goes to the app, and a test keeps the files and the documented volumes in agreement. The texts were written by Claude Code; the builder script only arranges them and calls no API. The `/feedback` screen stays planned until the import (session 2) and the themes (session 3).

F3 session 2 (US-061): **Import feedback** on the new `/feedback` page (status *Building*): a CSV — the screen reads the header, guesses the column mapping (text, id, date, source, segment; separator `,` `;` or tab) and shows the first rows — or pasted text, one comment per line. `POST /api/workspaces/{id}/feedback/import` takes up to 2,000 rows (1 MB of text) per import and per workspace, and stores them in `feedback_items` (migration 006) with the original row id and line number, in cascade with the workspace. **Cleaning never deletes:** identical text, or a lexical cosine similarity ≥ 0.95 (words and word pairs, hashed into a fixed-size vector in numpy — no API call at import), groups duplicates under their first row and counts them; text that is too short (fewer than 3 words) or placeholder ("ok", "teste", "lorem ipsum") is flagged as noise; the F1 detector warns about personal data with types and counts only. On the synthetic dataset it finds exactly the 13 labelled duplicates and the 30 noise rows. Peak memory of the cleaning step with 2,000 rows: ~32 MB. Themes and opportunities come in session 3.

F3 session 3 (US-062, US-063, [ADR-012](adr/ADR-012-feedback-themes-clustered-in-code.md)): **Generate themes** on `/feedback`. `POST /api/workspaces/{id}/feedback/themes` embeds the clean rows (noise and duplicate copies left out) with Voyage, clusters them **in code** — agglomerative, average cosine linkage on vectors centred on the workspace mean, in numpy — and makes **one model call per theme** (at most 12, prompt `feedback_theme_v1`) with up to 12 sample rows: the 10 closest to the centre and 2 from the edges. Each theme shows its volume (duplicates count), segment and source split, trend (latest month vs the one before), sentiment, up to 3 quotes checked word for word against their rows — click one to open the original row with its id — and opportunity hypotheses with a **strength of evidence computed in code**: strong (≥ 15 rows, ≥ 2 sources), *weak hypothesis* (< 5 rows or a single source) or medium. Filters by segment and source; "Show all rows" lists every row of a theme. Themes are stored per workspace (migration 007), marked stale after a new import and deleted with the feedback. The demo has its own limit for this (2 runs per IP per hour, 5 per day); the visitor's own key works too. The [run on the synthetic dataset](evals/2026-12-feedback-themes.md) (rule committed before it, once, US$0.0046) found 8 of 8 planted themes and kept 36 of 36 quotes; the planted single-source theme came out *medium* instead of weak, because its group absorbed 5 unrelated rows. Peak memory of the clustering with 2,000 rows: ~23 MB. Opportunity → story comes in session 4.

F3 session 4 (US-064): **Create story from opportunity** on `/feedback` opens the generator with the description filled from the opportunity (title, hypothesis, theme and strength of evidence) and the theme's sample rows — up to 12, the ones the model saw when naming the theme — as sources `S1…Sn`. The rows go to the model inside tags as data, like document passages, and each evidence quote is checked word for word against its row; documents are added only if the PO picks some. The story keeps `opportunity_id` and a snapshot of the opportunity (migration 008): it says where it came from and links back to the opportunity on `/feedback`, where the theme lists all its original rows, and each opportunity lists the stories made from it. Generating the themes again deletes the opportunities, never the stories: the link becomes empty, the snapshot and the cited rows stay. The `/feedback` module is now live. Same PR: theme prompt **v2** (`feedback_theme_v2`), which asks for opportunities on every group with a majority topic. Its [run](evals/2026-12-feedback-themes-v2.md) (rule committed before it, once, US$0.0077 with the two stories) found 8 of 8 planted themes and gave opportunities to 7 of 8 (v1: 5 of 8); the integrations theme was still flagged as mixed, so by the rule **v1 stays live** and v2 is merged unused. The two stories made from opportunities cited 5 and 3 feedback rows, all checked. F3 stays 🚧 until the end-of-phase manual test.

F4 session 1 (US-065): **Backlog items** on the new `/backlog` page (status *Building*). Each item has a title and description, the RICE inputs — Reach (people or events per period), Impact (0.25 / 0.5 / 1 / 2 / 3), Confidence (0–100%) and Effort (person-months) — plus risk, dependencies on other items (no self-dependency, no cycles), estimated cost, evidence links and a status. **Every filled field records where its value came from** (`human`, `imported` or `ai_suggested`); an edit marks only the fields whose value changed as `human`, so an imported value that was not touched stays `imported`. Items are typed on screen, imported from a CSV ([column model](backlog-import.md); all or nothing, with the row number of each problem; dependencies between rows by their `id`), or added with **Add to backlog** from a feedback opportunity (title, hypothesis, a link to the opportunity with its theme size and strength, and the theme's sample rows) or at the end of a saved story (links to the story, its opportunity and the feedback rows it cited). Adding the same story or opportunity twice returns the existing item. Links survive their source: deleting the story or generating the themes again empties the link and keeps a snapshot (migration 009). No model call in this session; the ranking computed in code, the AI suggestions and the rationale come in session 2.

F4 session 2 (US-066): **Explainable ranking.** `app/prioritization.py` holds pure functions with table tests: RICE (Reach × Impact × Confidence% ÷ Effort), WSJF ((Business value + Time criticality + Risk reduction) ÷ Effort, SAFe Fibonacci scale; new item fields, migration 010) and configurable weights — risk multiplies the score (low ×1, medium ×0.8, high ×0.6 by default, editable) and dependencies block (an item comes after the open items it depends on). `GET …/backlog/ranking` computes it on every request, with no model, and returns the arithmetic for each row. Two model calls, both on the story generator's limits: **Suggest** (`backlog_suggest_v1`, structured output) proposes Reach, Impact and Confidence from the linked evidence — the theme size and strength, the feedback rows — and writes them only into empty or still-suggested fields as `ai_suggested` (violet on screen) until the user confirms; a value typed, confirmed or imported is never overwritten. **Explain the ranking** (`backlog_rationale_v1`) sends the computed table in one call; each paragraph must quote the item's own inputs next to their names and cite only numbers in the table, checked in code; a failing paragraph is requested again once and then discarded, leaving the code's arithmetic. The last rationale is kept per workspace and flagged as stale when the table changes. The one paid run: 8 of 8 paragraphs verified on the first attempt and 3 of 3 valid suggestions, US$0.0016 ([report](evals/2026-12-backlog-rationale.md)).

F4 session 3 (US-067): **Instant recalculation and sensitivity, no model.** The browser holds a copy of the same formula (`apps/web/src/app/backlog/prioritization.ts`): changing the model, a weight or a value re-ranks the table at once, with no API round trip. Both copies are checked against the same table of cases (`evals/fixtures/backlog/ranking_cases.json`: positions, scores, dependency holds, tie-breaks, missing inputs and the arithmetic text, word for word), so one cannot change without the other failing. **What changes its position?** on each ranked item moves every model input (and the risk, when it weighs) one step down and one step up — Impact on the RICE scale, the WSJF inputs on the Fibonacci scale, Effort on 0.25 / 0.5 / 1 / 2 / 3 / 5 / 8 / 13 / 20, Confidence ±10 points, Reach ±25% — shows the resulting position and highlights the most sensitive input. Clicking a step tries it as an unsaved *what if*: the whole ranking moves, each moved item shows "was #N", and **Save as my values** stores it (provenance `you`) or **Discard** drops it. The saved AI rationale is shown only for the exact table it describes (same options, no pending what-if).

F4 session 4 (US-068, US-069): **Human decision, recorded.** On each ranked item, **Approve, change or reject…** records a decision with a **mandatory reason** (an empty reason is refused on screen, with the field highlighted, and again by the API — nothing is saved) and an optional name. Approve pins the item at its computed position, change pins it at the position you pick, reject takes it out of the order; clearing a decision also needs a reason. Decisions are an append-only log (migration 011, `backlog_decisions`: who, when, the computed and final position before and after, the previous decision, the ranking options and the reason), kept after the item is deleted. A pure function, `apply_decisions`, puts the decisions on top of the computed order — pinned items keep their position, the rest fill the free slots in computed order, and when two decisions ask for the same position the older one keeps it — with a copy in the browser checked against the same shared cases. So a recalculation never overwrites a decision: the item shows "Computed #1 — you decided #5 because …". Items also get a provisional free-text **objective or metric** field (typed or imported, with provenance) next to their links to the story, the opportunity and the feedback rows. No model call. The Backlog module is now **Live**; the phase closes after the end-of-phase manual test.

F5 session 1 (US-070, US-071): **Objectives, metrics and Now / Next / Later.** Migration 012 adds `objectives` (title, description, period) and `metrics` (name, baseline, target, how to measure, optional objective), per workspace and deleted with it, and gives each backlog item a `horizon` (`now`, `next`, `later` or none) and links to one objective and one metric, with provenance like every other field. Links are composite foreign keys (workspace, id), so an item can never point to another workspace's objective; deleting an objective or a metric only empties the links. The roadmap is a view of the backlog, not a separate document: `GET …/roadmap` groups the items by horizon in code (dropped items are counted, not shown) and flags each card with "not linked to an objective" and "no metric". The new `/roadmap` page (status *Building*) has three columns with drag and drop (plus a "Move to" control for keyboard users), a "Not on the roadmap yet" tray, per-card objective and metric links, and the objectives and metrics lists. The provisional free-text objective of F4 was migrated: each distinct text became an objective of its workspace, linked with the same provenance (the old column is kept, nothing deleted). The backlog CSV now links by title: `objective` and `metric` (created if missing) and `horizon`. No model call.

F5 session 2 (US-072): **Dependencies and impact before confirming.** `app/roadmap_impact.py` (pure functions, table tests) holds the dependency graph: a cycle is rejected with the titles that close it ("“A” → “C” → “A”"), on the roadmap preview and on the backlog `PATCH`; an item on the roadmap that is not done is **blocked by** an open dependency planned in a later horizon (Now depending on Next, Later or an unplanned item; Next depending on Later or unplanned) or by a dropped one. Every card shows its "blocked by" and its dependencies. Changing an item's horizon, status (dropping it = out of scope) or dependencies goes through `POST …/roadmap/preview`, which saves nothing and returns the dependents affected, the items that become blocked or unblocked, the objectives left with no Now item and the metrics left with no initiative on the roadmap. `POST …/roadmap/changes` saves the change only with a reason and the fingerprint of the preview the user saw: if the backlog changed in between, nothing is saved (409) and the new preview is shown. The confirmation is a `roadmap` row in the F4 decision log (migration 013), with the before/after values and the confirmed impact; it never pins a ranking position. The `/roadmap` page (drag, "Move to", "Dependencies…") and the backlog edit form both use the preview. No model call.

F5 session 3 (US-073, US-074): **Risks, executive view, team view and a live "You are here".** Migration 014 adds `roadmap_risks`: risks, blockers and pending decisions with an owner (free text — there is no login), an open/closed status, a note and an optional backlog item (composite key; deleting the item only empties the link). `GET …/roadmap` now also returns the risks, the last 10 entries of the decision log in a few words ("placed at #4", "horizon: Now → Later") and each card's evidence (story, opportunity with its theme size, feedback rows). The `/roadmap` page has three views of the same data: **Board**, **Team detail** (dependencies, evidence and open risks expanded on each card) and **Executive** (objectives with their metrics, Now / Next / Later, open risks, recent decisions), which downloads or copies as Markdown and prints to PDF from the browser. **Write the summary** calls `POST …/roadmap/summary` (`roadmap_summary_v1`, the story generator's limits): the model gets each objective, metric, item and open risk with a label and may name things only by label; code keeps a bullet only if every label exists and no quoted title is invented, asks again once for the failing ones, and replaces the labels with the real titles — so the summary can only name items that exist. With no bullet left, the view keeps a summary written by code. The one paid run on 3 synthetic roadmaps (one with prompt injection in titles, a decision and a reason) passed the rule committed before it: 13 of 13 bullets verified on the first try, no instruction from the data followed, US$0.0008 ([report](evals/2026-12-roadmap-summary.md)). **"You are here" is computed from the workspace**: `GET …/progress` returns counts (documents, feedback rows, stories, backlog items, decisions, objectives, metrics) and the titles of the Now items without a metric, without an objective or blocked; `progress.ts` turns them into the current stage, the next step with a link (e.g. "3 Now items have no metric — link a metric to “A”, “B” and “C”."), why, the done criterion and "N of 5 workspace steps done", on every module. Without a workspace the fixed text is shown, and the module's own guidance stays as "On this page". The Roadmap module is now **Live**; the phase closes after the end-of-phase manual test.

F6 session 1 (US-075): **The eval dataset and deterministic checks**, in [`evals/`](../evals/README.md). One JSON Lines file per module in `evals/cases/` — story 22, RAG 22, feedback 21, backlog 21, roadmap 20 cases — each with its input (pointing to the synthetic fixtures by name), what is expected (assumptions required, size, evidence, language, `not_found`, the document to cite, the facts to state, planted themes to find, the computed order, the blocked items, phrases planted in the data that must not be followed) and tags (case type and difficulty). The seeds of F0B, F1, F2, F4 and F5 are consolidated into these files; a test keeps them in agreement. `evals/checks/` has one pure function per criterion — schema, number of criteria, assumptions marked, quotes found word for word in the cited source, evidence from documents, size warning, numeric target, no unconfirmed dependency, output language, `not_found`, expected document and facts, quotes in their feedback rows, 1–3 opportunities per theme, planted themes found, numbers of the backlog rationale in the score table, roadmap items that exist and no invented quote — 33 checks with tests, standard library only. `python -m evals.check --module story --outputs <file>` runs them on outputs already generated, with no API call and no key; on the outputs recorded by the F1 and F2 evals every check passes. A test in `apps/api` compares the dataset's answer keys (backlog order and scores, blocked items) with the app's own functions. Generating outputs, rubrics and the judge come in session 2; the CI gate in session 3.

F6 session 2 (US-076): **Runner, rubrics, judge and report.** `python -m evals.generate --module story --model <id> --prompt user_story_v3` runs the app's own path (prompt, schema, thinking setting, top-k, threshold; documents embedded in memory, no database) on every case and writes `evals/runs/<date>_<module>_<prompt>_<model>.jsonl` with tokens, cost and latency per case; it prints the estimated cost and runs only after an explicit "y" or `--yes` (story and RAG are wired; feedback, backlog and roadmap keep their scripts for now). `evals/rubrics/<module>.md` score 1–5 per criterion, with anchors (RAG: right source, relevance, nothing invented; story: assumptions marked, testable criteria, right scope, evidence grounded; feedback: faithful themes; backlog: rationale consistent; roadmap: dependencies and impact consistent). The judge is Claude Code through the subscription, following `evals/JUDGE.md`; option B (Haiku 5.5 through the Batch API, half price) is `python -m evals.judge --batch`. `python -m evals.report <run>` writes `docs/evals/<run>.md` with a YAML summary on top, scores per criterion, failures with examples, cost and the comparison with the previous run. The proof run — 22 story cases, v3 on Haiku 5.5, US$0.026 — is [2026-12-17_story_user_story_v3_claude-haiku-5-5](evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md): 21 of 22 valid, judge means 4.76 / 4.57 / 4.76 / 4.62.

F6 session 3 (US-077): **The regression gate in CI** ([ADR-013](adr/ADR-013-evaluation-strategy-and-regression-gate.md)). The `Eval gate` workflow runs `python -m evals.gate` on every pull request, with no secrets and no dependencies: it never calls a paid API. When a PR changes `apps/api/prompts/**` or a model setting in `apps/api/app/config.py` (`demo_model`, `byok_allowed_models`, `byok_default_model`, `generation_thinking`), it requires a new `docs/evals/*.md` whose YAML summary names that prompt or model ("eval report required"), judged, and added to `evals/history.csv` (`python -m evals.history --add <report>`) in the same PR. The report is compared with the latest accepted run of its module: a drop of more than 0.3 on a main criterion, or more schema failures, fails the job with what dropped. The override is the label `eval-regression-accepted` plus a line `Eval regression accepted: <why>` in the PR body, recorded in the job summary; it never excuses a missing report. `evals/history.csv` starts with the story proof run of session 2.

F6 session 4 (US-078, US-079): **The `/evals` page and failures that become cases.** `/evals` (now *Live* in the navigation) is a static page built from `evals/history.csv`: for each module, the latest accepted run (prompt, model, cases, errors, schema failures, generation cost, judge), the score of each criterion with the main ones marked, and the trend from run to run, with a drop of more than 0.3 on a main criterion shown as a regression; a module with no accepted run says so. Next to the **Not useful** vote — on a story and on a RAG answer — a new checkbox, unchecked by default, asks to *allow this example to be used to improve quality*. Only with it does the story vote carry the description (it stays metadata only otherwise) or the RAG vote release the stored question; the text is anonymized by the personal data detector (e-mail, CPF, phone become `[email]`, `[cpf]`, `[phone]`) before it is stored, the story text is purged after 30 days, and voting again without the box withdraws the consent (migration 015). `apps/api/scripts/collect_eval_candidates.py` lists every negative vote with its reasons — metadata only — and, with `--write`, writes the consented ones, anonymized again, as cases in the dataset format to `evals/candidates/`. A person checks the text and the `expected` and moves a case into `evals/cases/` in a pull request. No model call. F6 stays 🚧 until the end-of-phase manual test.

F7 session 1 (US-080): **The refinement package** at `/workflow` (*Live* in the navigation), a fixed sequence instead of an autonomous agent ([ADR-014](adr/ADR-014-orchestrated-workflow-with-per-step-approval.md)). Entry gate checked first: F1 retrieval, marked assumptions (F0/F2), the F6 evals and the F4/F5 human approval are all live. Steps: (1) **context** — a vector search in the chosen documents, shown passage by passage, no model; (2) **story with evidence** generated only from the passages the user kept; (3) **suggested Reach, Impact and Confidence** from the approved story, with Effort from the user; (4) **suggested horizon** computed in code from where the item would rank by RICE among the open items, with the reason. Each step waits for approve / edit / discard, the server refuses a step out of order (409, no model call), and the next step always receives the approved version — an edited acceptance criterion is what reaches the value suggestion. Finishing saves the approved story (with its sources and version) and creates the backlog item with the approved values and horizon in one transaction. The run (`workflow_runs`, migration 016) counts model calls, tokens and estimated cost, shown after every step with the mode; in the free demo one workflow is one generation of the quota, with at most 4 model calls. F7 stays 🚧: the audit trail (S2), export to Linear (S3) and the read-only MCP server (S4) are next.

F7 session 2 (US-082): **Audit trail of the workflow.** Table `audit_log` (migration 017): one row per event of a run — what a step found, generated or suggested, and what the user approved, edited or discarded — written in the same transaction as the step, so the trail never disagrees with the run. Each row keeps the step and action, the inputs and outputs as ids and numbers (never the visitor's text), the chunk ids of the sources used, the model, tokens and cost of the call, and, for approvals, who approved (an optional name, or "Anonymous (this workspace)"), when, and what was edited (story sections, priority fields with suggested vs approved value, horizon from → to, passages removed). `GET /api/workspaces/{id}/workflows` lists the runs and `GET …/workflows/{run_id}/audit` returns the timeline, resolving source ids against the passages saved in the run and the story edits into before/after text. The screen `/workflow/audit` shows the timeline with clickable sources; `/workflow` links to it after saving and asks for the optional approver name. F7 stays 🚧: export to Linear (S3) and the read-only MCP server (S4) are next.

F7 session 3 (US-081): **Export to Linear with approval.** A finished workflow (on `/workflow` after saving, and on its audit trail) has a **Send to Linear** panel. **Connect Linear** takes a personal API key with the same rules as "bring your own key": `sessionStorage` by default (`localStorage` only with "Remember"), sent only in the `X-Linear-Api-Key` header of each Linear call, never stored, masked in every log line (`lin_api_***`, tested) and never echoed in an error; **Disconnect** forgets it and reminds you to revoke it in Linear. Connecting lists the key's teams (`POST /api/linear/teams`). **Send to Linear** only builds the confirmation on the server — team, title, a Markdown description from the *approved* story (assumptions with `[confirm]` as checklist, citations, Sources footer) and the labels `po-copilot` and `user-story` — with a hash of exactly that, and makes no request to Linear. **Create in Linear** needs `confirmed: true` and the same hash (a different team or a changed package is refused with 409, nothing sent); labels missing in the team are created in it, then `issueCreate`. Two audit events (migration 018): `export · approved` with who confirmed and `export · exported` with the issue identifier and link. Invalid key, no permission, unknown team, rate limit and Linear down each have their own message. Tests use a simulated Linear (`httpx.MockTransport`); no real Linear call in CI. F7 stays 🚧: the read-only MCP server (S4) is next.

F7 session 4 (US-083, P2): **Read-only MCP server.** [`apps/mcp`](../apps/mcp/README.md) is a local MCP server (stdio, JSON-RPC, Python standard library only — nothing to install) for Claude Desktop and Claude Code, pointing at the public API with the workspace id and token from environment variables. Three tools, all annotated `readOnlyHint`: `search_context` (closest passages with similarity and whether each passes the threshold), `get_story` (the latest saved story or one by id, with its sources, edited sections and the other stories) and `list_backlog` (the ranked backlog in final order, with the user's decisions and reasons, status, horizon, objective and metric). The client has an allow-list of four read routes and refuses anything else before opening a connection; the workspace token goes only in the header and is masked in every message and stderr line (tested). The search needed a new endpoint, `POST /api/workspaces/{id}/context/search`: retrieval only — the query is embedded, no model is called, the demo quota is untouched, nothing is stored, and the log has the numbers but not the query. `/context` has a collapsed **Connect an AI assistant (MCP, read-only)** panel with the Claude Desktop config and the `claude mcp add` command, token masked until **Show token**. A separate CI job runs its tests with a simulated API. All four F7 sessions are live; F7 stays 🚧 until the end-of-phase manual test.

F8 session 1 (US-084): **The /metrics panel.** Prices moved to one table with date and source (`app/pricing.py`); a test fails if the demo model or any "bring your own key" model has no price. The provider reports every model call it makes — model, tokens, estimated cost, latency, time to first token, stop reason and the error type (key rejected, credit, rate limit, timeout, connection, provider unavailable, bad request, invalid output, other) — into a per-request buffer; a pure ASGI middleware tags it with the module from the path and writes it to `usage_events` (migration 019) after the response is sent, so streaming is not delayed and a failed write never fails the request. The table holds no text, workspace id, key or IP, is not tied to a workspace and is purged after 90 days. `GET /api/metrics` (public, cached 60 s per process so reloads do not keep Neon awake) returns only aggregates: per module and payer, generations, cost per generation, latency p50/p95, first-token p50/p95 and error rate; errors by type (plus calls cut at max tokens); demo spend today, this month and since the credit balance was read (`DEMO_CREDIT_BALANCE_USD` / `_AS_OF`), and the days it lasts at the last 7 days' pace; generations per day, active and returning workspaces; RAG "not found" rate and dropped citations; useful-vote rates. The `/metrics` page (now **Live**) adds the latest eval score per module from `evals/history.csv`, read at build time like `/evals`. No model call.

F8 session 2 (US-085): **Guardrails.** *Injection from documents:* passages were already delimited as data (F1); now `app/injection.py`, a small regex detector (English and Portuguese: override phrases, prompt-leak requests, role markers like `system:` or chat-template tokens, "new instructions:"), **flags** instruction-like passages without hiding or rewriting anything — `instruction_like` on every passage of `/ask`, of the context search (MCP) and of a story's sources, an `instruction_warning` on the answer when a flagged passage reached the model, and a note on upload. A test checks that the modules that read document content import no tool module (Linear export, workflow, audit), so content can never trigger an action; the export still needs the user's explicit confirmation. Synthetic attacks live in `evals/fixtures/injection/`; every one is flagged, and none of the benign fixtures is (the F2 planted attack in `story_docs` is caught). No prompt changed, so no eval run was needed. *Personal data:* the upload detector now **asks before indexing** — a 409 with the kinds and counts (never the values) and "Index it anyway?"; nothing is stored or embedded until the user confirms (`?confirm_personal_data=true`). *Secrets:* the log mask also covers OpenAI (`sk-…`, `sk-proj-…`) and Gemini (`AIza…`) keys, besides Anthropic and Linear; a test sweeps a sample log through the real logging pipeline. *Abuse limits:* input sizes, stored items per workspace and model calls per workflow run are in `app/limits.py`, and a test checks each module uses those values (per-IP rate limits stay in `config.py`, overridable on Render). No model call.

F8 session 3 (US-086): **Privacy and data control.** `/privacy` (linked from a new footer on every page and from `/context`) answers in plain words what is sent to Anthropic, Voyage, Linear and, if you connect it, your own MCP assistant, and when; what the database keeps and for how long (workspace: 7 days after last use; opted-in example text: 30 days; usage numbers: 90 days; votes without text); what stays only in the browser (every `localStorage`/`sessionStorage` key, checked by a test against the modules that write them); and what is never stored (your API keys, the workspace token, your IP). `GET /api/workspaces/{id}/export` returns the whole workspace as one JSON file (`app/workspace_data.py`): every table that holds workspace data, with each document's text rebuilt from its passages, and never the token hash or the embedding vectors; `/context` has **Download my data (JSON)**. `DELETE /api/workspaces/{id}` now answers 200 with what it removed (documents, passages, questions, stories, feedback rows, backlog items, workflow runs, other records), counted in the same transaction, and the screen shows it. A database test reads `information_schema` and fails if a table with a `workspace_id` column is missing from the export list, and another checks that nothing of the deleted workspace is left in any of them while another workspace is untouched. *An AI error never erases work:* the refine request moved to a pure function with an injectable `fetch`; tests simulate a 502 (with and without a JSON body), a dropped connection and a malformed answer on a story with a user edit, and check that the story, its versions and the edit are byte-for-byte unchanged and that the message says so. A generation that fails mid-stream now shows the partial text *and* the previous story with its edits, instead of hiding it. No model call.

---

## Original plan (September 2026) — superseded by the evolution plan above

Kept as the historical record of the M0–M4 milestones.

**Projeto:** PO Copilot — Assistente PO/PM com RAG e IA Generativa
**Gerente do Projeto:** Kleber Dias Guilherme
**Data de início (kickoff):** 14/09/2026 — âncora anterior de 31/08 abandonada com 0h executadas; reancorado em 10/09/2026
**Escopo V1 decidido:** vertical slice — M0 + M1 primeiro, decisão de escalar para M2/M3 ao fim da Semana 2
**Nível do produto:** MVP demo público, sem auth e sem multi-tenancy
**Carga semanal:** variável (6-15h) — burndown recalibrado com horas reais a cada semana
**Duração estimada:** 7 semanas (~70-100h totais)
**Repositório:** https://github.com/kleberdiasguilherme/po-copilot (a criar)
**Live demo:** https://po-copilot.vercel.app (a criar)

---

## Visão

Uma plataforma que atua como copiloto do Product Owner / Product Manager, gerando user stories, sintetizando feedback de cliente e apoiando priorização de backlog através de RAG (Retrieval-Augmented Generation) e modelos de linguagem.

## Objetivo Estratégico

**Curto prazo:** portfolio piece diferenciado para candidaturas de PM/PO no mercado japonês, cobrindo skills preferenciais (RAG, LLMOps, liderança de projeto, fine-tuning).

**Médio prazo:** base extensível que pode virar SaaS real ou ser open-sourced.

## Fases de Alto Nível

| Fase | Semanas | Milestone | Skill construída |
|---|---|---|---|
| **M0 — Fundação** | Semana 1 | Setup completo + arquitetura documentada | Engenharia sênior |
| **M1 — First Feature (US Generator)** | Semana 2 | User Story Generator funcional | LLM apps + prompt engineering |
| **M2 — RAG + Feedback Synth** | Semanas 3-4 | RAG rodando + Feedback Synthesizer live | **RAG** |
| **M3 — Backlog Prioritizer** | Semanas 5-6 | RICE score assistente funcional | LLMOps (observabilidade, custos) |
| **M4 — Fine-tuning (opcional)** | Semana 7 | Classifier fine-tuned de feedback | **Fine-tuning + distillation** |

---

## Milestones detalhados

### M0 — Fundação (Semana 1 · 10-12h)

Objetivo: repositório inicializado, arquitetura clara, deploy pipeline funcionando.

**Entregas:**
- Repositório GitHub público com README profissional
- Monorepo Next.js (front) + FastAPI (back)
- CI/CD via GitHub Actions
- Deploy pipeline: Vercel + Railway
- Documentação de arquitetura (ADR-000 base)
- Landing page simples com "coming soon"

### M1 — User Story Generator (Semana 2 · 10-15h)

Objetivo: primeira feature end-to-end funcional, sem RAG ainda.

**Entregas:**
- UI simples: textarea para descrição de problema + botão gerar
- Backend: endpoint POST /api/user-story
- Prompt engineering: prompt versionado que gera user story + AC em Gherkin
- Integração com Claude API (Anthropic)
- Rate limiting básico
- Deploy funcionando em URL pública

**Aprendizado:** LLM app anatomy, structured output, prompt versioning.

### M2 — RAG + Feedback Synthesizer (Semanas 3-4 · 20-25h)

Objetivo: RAG rodando, primeira feature RAG-powered.

**Entregas:**
- pgvector setup (Neon ou Supabase)
- Ingestão: upload de CSV/JSON de feedback → embedding
- LangChain retrieval chain funcionando
- UI de upload + query
- Backend: endpoint POST /api/synthesize-feedback
- Output: temas emergentes, quotes destacados, oportunidades de produto
- Documentação técnica do RAG (ADR-001)

**Aprendizado:** RAG completo, embeddings, vector search, chunking, retrieval-augmented prompts.

### M3 — Backlog Prioritizer + Observabilidade (Semanas 5-6 · 15-20h)

Objetivo: terceira feature + observabilidade em produção.

**Entregas:**
- UI: upload de backlog em CSV/JSON
- Backend: endpoint POST /api/prioritize-backlog
- RAG combina: backlog itens + contexto histórico + feedback
- Output: RICE score sugerido para cada item + justificativa
- **Observabilidade:** PostHog para uso, Sentry para erros, custom dashboard de custos Anthropic
- **LLMOps:** guardrails, retry logic, fallback, prompt caching
- Documentação técnica de LLMOps (ADR-002)

**Aprendizado:** LLMOps sério — observabilidade, custo, guardrails, produção real.

### M4 — Fine-tuning Classifier (Semana 7 · 15-20h) — OPCIONAL

Objetivo: cobrir a 4ª skill guardada (fine-tuning + distillation).

**Entregas:**
- Dataset: 500-1000 exemplos rotulados de feedback (bug / feature / praise / churn)
- Fine-tune de BERT-small ou DistilBERT em Google Colab
- Integração ao pipeline do Feedback Synthesizer
- Comparação: LLM classifier vs. fine-tuned classifier (accuracy, latência, custo)
- Documentação técnica (ADR-003)
- Blog post técnico opcional

**Aprendizado:** fine-tuning na prática + distillation + trade-offs de arquitetura.

---

## Fluxo entre milestones

```
M0 (Setup)
  └─ M1 (User Story Gen) — habilita padrão LLM
       └─ M2 (RAG + Feedback Synth) — habilita RAG pattern
            └─ M3 (Backlog Prioritizer + LLMOps) — habilita produção
                 └─ M4 (Fine-tune, opcional) — cobre skill extra
```

Cada milestone tem valor isolado — mesmo se parar em M2 ou M3, o portfolio já é forte.

---

## Riscos identificados (ver `PO_Copilot_Riscos.xlsx`)

Top 3:
1. **Custo Claude API sair do orçamento** — mitigação: prompt caching + limite de rate
2. **Time em paralelo com aplicações de emprego** — mitigação: milestones pequenos, cada um entregável isolado
3. **Aprendizado LangChain mais lento que estimado** — mitigação: fallback pra chamadas diretas HTTP se necessário

---

## Definição de sucesso

Ao final de M3 (mínimo), o projeto entrega:

- ✅ URL pública funcional (com pelo menos 3 features)
- ✅ GitHub público com README profissional + arquitetura documentada
- ✅ Case study em PDF (2-3 páginas) para colar em cover letter
- ✅ Vídeo demo de 3 minutos (Loom) para email de aplicação
- ✅ Menção verificável no LinkedIn como projeto pessoal
- ✅ Skills demonstráveis: RAG, LLMOps, engenharia end-to-end, product thinking

Ao final de M4 (extended), inclui:

- ✅ Skill adicional: fine-tuning + distillation
- ✅ Blog post técnico opcional
- ✅ Base para conversar em interview sobre trade-offs de arquitetura AI

---

## Métricas semanais (ver `PO_Copilot_Burndown.xlsx`)

- Horas planejadas vs. executadas
- Milestones completados vs. planejados
- Custo real (Anthropic + hosting) vs. orçamento
- Bloqueios ativos
