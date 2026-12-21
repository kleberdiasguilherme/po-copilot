<!--
The text of the case study. `python -m case.build` puts each `## key` block in
its place in docs/case-study.md; the tables and numbers of decisions, evals,
metrics, pilot and next steps are generated from the records.

Rules (US-092): every number has its source on the same line, written as
"_(source: ...)_". The build refuses a line with a number and no source.
Only synthetic data; nothing from any employer or client.
Edit here, then run `python -m case.build` from the repo root.
-->

## problem

A Product Owner spends a large part of the week writing: user stories with acceptance criteria, summaries of customer feedback, a ranked backlog, a roadmap that someone outside the team can read. That is exactly where a generic AI chat is most tempting and least trustworthy. It writes fluent text that turns guesses into requirements ("the user is logged in"), invents a metric target nobody gave it, and hides where each claim came from. A story that reads well but carries an invented requirement costs more in refinement than one written by hand.

So the problem is not "write faster". It is: **can an AI assistant produce a draft a PO can review quickly, without having to re-check every sentence for things it made up?**

The project had two constraints that shaped every choice: one person building it, and no cost beyond a small prepaid API credit, with hosting on free plans _(source: [ADR-000](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-000-base-architecture.md), [ADR-007](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-007-free-hosting-and-cost-guards.md))_.

## hypothesis

An AI product-management tool earns trust when three things hold:

- **Every claim is traceable.** It either cites a source the user can open (a document passage, a feedback row) or is marked as an assumption to confirm. Questions stay questions.
- **The model does not do the arithmetic.** Rankings, clusters and counts are computed in code; the model names, explains and drafts, and what it says about numbers is checked against the table.
- **Nothing leaves the tool without a person approving it.** The AI prepares; the human approves, edits or discards each step, and that is recorded.

If that holds, a PO gets a reviewable draft faster without giving up control. The evals test the "trustworthy" half. The pilot is what tests the "faster" half, for one user only — the author — and it has not run yet (see section 7).

## architecture

- **Web and API on free plans.** A Next.js site on Vercel and a FastAPI service on Render's free plan, with cost guards in code: a token ceiling per generation, per-IP and daily limits, and the prepaid balance as the hard stop ([ADR-000](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-000-base-architecture.md), [ADR-007](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-007-free-hosting-and-cost-guards.md), [ADR-016](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-016-demo-limits-for-evaluators.md)).
- **The model call.** Claude through the Anthropic API with structured outputs, streamed to the screen as partial JSON, with thinking disabled for generations ([ADR-005](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-005-structured-output.md), [ADR-006](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-006-streaming-partial-json.md), [ADR-010](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-010-thinking-disabled-and-haiku-demo.md)). The free demo runs on the cheaper model; a visitor can bring their own key and pick another ([ADR-009](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-009-demo-model-and-bring-your-own-key.md), [ADR-015](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-015-multi-provider-byok-behind-the-eval-gate-login-not-needed-yet.md)).
- **Retrieval.** Postgres with pgvector on Neon and Voyage embeddings. Below a similarity threshold the model is not called at all and the answer is "not enough evidence"; every quote in an answer is checked word for word against its passage ([ADR-001](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-001-retrieval-pgvector-neon-voyage.md)).
- **Anonymous workspaces** with a token and automatic deletion, instead of accounts ([ADR-011](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-011-anonymous-workspaces-retention-limits.md)).
- **Code first, model second.** Feedback is clustered in code and the model only names the themes; RICE and WSJF are computed in code and the model only explains the ranking ([ADR-012](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-012-feedback-themes-clustered-in-code.md)).
- **Evals as a gate.** A synthetic dataset, deterministic checks in CI and a rubric judge; a prompt or model change cannot merge without a report ([ADR-013](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md)).
- **Agents with approval.** A fixed workflow, not an agent choosing its tools: it stops at every step for approval and keeps an audit trail; sending to Linear needs an explicit confirmation ([ADR-014](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-014-orchestrated-workflow-with-per-step-approval.md)).
- **LLMOps without third parties.** Cost, latency, errors and votes come from the product's own usage events into a `/metrics` panel; no Sentry, no PostHog ([ADR-002](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-002-llmops-observability-guardrails-cost.md)).

## limitations

- **The model's thinking ate the output budget, and I found out late.** In the first demo-model eval, Sonnet 5 was cut off by the token ceiling in 7 of 10 generations _(source: [docs/evals/2026-12-haiku55-vs-sonnet5.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-haiku55-vs-sonnet5.md))_. *Learned:* measure output headroom before choosing a model. With thinking disabled, 20 of 20 generations were valid on the first try _(source: [docs/evals/2026-12-thinking-disabled.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md), ADR-010)_.
- **A better prompt stayed off the screen.** Feedback themes v2 put opportunities on 7 of 8 planted themes, against a rule that asked for 8 of 8; the integrations theme was still judged incoherent _(source: [docs/evals/2026-12-feedback-themes-v2.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-feedback-themes-v2.md))_. *Learned:* a rule written before the run is only worth something if it is kept when the result is inconvenient. v1 is still live.
- **Two refine actions are weaker than they look.** "Remove assumptions" failed twice and is not on the screen; "Shorten" passes, but cut both sections by about 5% against a target of about 70% _(source: [docs/evals/2026-12-story-refine-v2.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-story-refine-v2.md))_. *Learned:* a loose pass criterion ("shorter") lets a disappointing feature through; the next gate has to be stricter.
- **Prompt rules are followed most of the time, not always.** With the "no hidden dependency" rule in the prompt, one story still put "logged in" in a Given step with login missing from its assumptions _(source: [docs/evals/2026-12-thinking-disabled.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md))_. *Learned:* what matters gets a deterministic check in code as well, not only an instruction.
- **The evals are narrow.** Synthetic cases written by the author, one judge, and only one module with an accepted judged run so far _(source: [evals/history.csv](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv), ADR-013)_. *Learned:* the gate prevents silent regressions; it does not prove the product is good for real users.
- **No real usage yet.** The metrics in section 6 are the author's tests and a few visitors, and the pilot has not run. When it does, it is one person, the author of the project, so it checks usability and time, not adoption. *Learned:* this case shows engineering and product judgment, not product–market fit — and says so.
- **The demo limits live in memory on one instance.** A restart resets the counters; the prepaid balance is the only hard ceiling _(source: [ADR-016](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-016-demo-limits-for-evaluators.md))_. *Learned:* acceptable for a free demo; a paid product would need a shared store.

## learned

- **Commit the decision rule before spending money.** Every paid eval had its rule committed first, and several results were accepted even when they kept a feature off the screen (section 5).
- **The cheap model was good enough, and the eval said so.** With thinking disabled, Haiku 5.5 scored a mean of 4.68 against 4.82 for Sonnet 5, at US$0.0009 against US$0.0214 per story _(source: [docs/evals/2026-12-thinking-disabled.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md))_. That decision is what makes a free public demo affordable.
- **"Not found" is a feature.** In the RAG seed run, 10 of 10 cases passed: the four questions outside the documents came back "not enough evidence", three of them without calling the model _(source: [docs/evals/2026-12-rag-seed.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-rag-seed.md))_.
- **Let code do what code can check.** Clustering, ranking and quote verification in code made the model's mistakes visible and cheap to catch, instead of hidden in fluent text.
- **Approval beats autonomy for this job.** A fixed workflow that stops at every step is less impressive than an autonomous agent and much easier to trust and audit (ADR-014).
- **Say what is not there.** Statuses on the site, "pending" sections here and "not evaluated" labels for providers kept the product from promising what it did not do.
