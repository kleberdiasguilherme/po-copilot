# PO Copilot — case study (draft)

> **Draft for human review** · built by `python -m case.build` from the records of 2026-12-21 · pilot pending.
> Every number has its source next to it. The text lives in `case/narrative.md`; the numbers come from the ADRs, `evals/history.csv`, the `/api/metrics` snapshot and the pilot report. Only synthetic data was used to build and test the product.

## 1. Problem

A Product Owner spends a large part of the week writing: user stories with acceptance criteria, summaries of customer feedback, a ranked backlog, a roadmap that someone outside the team can read. That is exactly where a generic AI chat is most tempting and least trustworthy. It writes fluent text that turns guesses into requirements ("the user is logged in"), invents a metric target nobody gave it, and hides where each claim came from. A story that reads well but carries an invented requirement costs more in refinement than one written by hand.

So the problem is not "write faster". It is: **can an AI assistant produce a draft a PO can review quickly, without having to re-check every sentence for things it made up?**

The project had two constraints that shaped every choice: one person building it, and no cost beyond a small prepaid API credit, with hosting on free plans _(source: [ADR-000](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-000-base-architecture.md), [ADR-007](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-007-free-hosting-and-cost-guards.md))_.

## 2. Hypothesis

An AI product-management tool earns trust when three things hold:

- **Every claim is traceable.** It either cites a source the user can open (a document passage, a feedback row) or is marked as an assumption to confirm. Questions stay questions.
- **The model does not do the arithmetic.** Rankings, clusters and counts are computed in code; the model names, explains and drafts, and what it says about numbers is checked against the table.
- **Nothing leaves the tool without a person approving it.** The AI prepares; the human approves, edits or discards each step, and that is recorded.

If that holds, a PO gets a reviewable draft faster without giving up control. The evals test the "trustworthy" half. The pilot is what tests the "faster" half, for one user only — the author — and it has not run yet (see section 7).

## 3. Architecture

- **Web and API on free plans.** A Next.js site on Vercel and a FastAPI service on Render's free plan, with cost guards in code: a token ceiling per generation, per-IP and daily limits, and the prepaid balance as the hard stop ([ADR-000](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-000-base-architecture.md), [ADR-007](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-007-free-hosting-and-cost-guards.md), [ADR-016](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-016-demo-limits-for-evaluators.md)).
- **The model call.** Claude through the Anthropic API with structured outputs, streamed to the screen as partial JSON, with thinking disabled for generations ([ADR-005](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-005-structured-output.md), [ADR-006](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-006-streaming-partial-json.md), [ADR-010](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-010-thinking-disabled-and-haiku-demo.md)). The free demo runs on the cheaper model; a visitor can bring their own key and pick another ([ADR-009](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-009-demo-model-and-bring-your-own-key.md), [ADR-015](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-015-multi-provider-byok-behind-the-eval-gate-login-not-needed-yet.md)).
- **Retrieval.** Postgres with pgvector on Neon and Voyage embeddings. Below a similarity threshold the model is not called at all and the answer is "not enough evidence"; every quote in an answer is checked word for word against its passage ([ADR-001](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-001-retrieval-pgvector-neon-voyage.md)).
- **Anonymous workspaces** with a token and automatic deletion, instead of accounts ([ADR-011](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-011-anonymous-workspaces-retention-limits.md)).
- **Code first, model second.** Feedback is clustered in code and the model only names the themes; RICE and WSJF are computed in code and the model only explains the ranking ([ADR-012](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-012-feedback-themes-clustered-in-code.md)).
- **Evals as a gate.** A synthetic dataset, deterministic checks in CI and a rubric judge; a prompt or model change cannot merge without a report ([ADR-013](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md)).
- **Agents with approval.** A fixed workflow, not an agent choosing its tools: it stops at every step for approval and keeps an audit trail; sending to Linear needs an explicit confirmation ([ADR-014](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-014-orchestrated-workflow-with-per-step-approval.md)).
- **LLMOps without third parties.** Cost, latency, errors and votes come from the product's own usage events into a `/metrics` panel; no Sentry, no PostHog ([ADR-002](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-002-llmops-observability-guardrails-cost.md)).

## 4. Decisions

Every decision that shaped the product is an Architecture Decision Record. An accepted ADR is never edited: a new one supersedes it, so the trail of changed minds stays visible. ADR-003 (fine-tuning) is reserved and was left out of this evolution on purpose.

| ADR | Date | Decision | Status | Source |
|---|---|---|---|---|
| ADR-000 | 2026-09-14 | Base architecture for PO Copilot | Accepted; superseded (all or part) by ADR-001, ADR-002, ADR-004, ADR-007 | [`docs/adr/ADR-000-base-architecture.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-000-base-architecture.md) |
| ADR-001 | 2026-12-17 | Retrieval — pgvector on Neon + Voyage embeddings | Accepted; supersedes (all or part of) ADR-000, ADR-001; superseded (all or part) by ADR-001 | [`docs/adr/ADR-001-retrieval-pgvector-neon-voyage.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-001-retrieval-pgvector-neon-voyage.md) |
| ADR-002 | 2026-12-18 | LLMOps — observability, guardrails and cost control | Accepted; supersedes (all or part of) ADR-000 | [`docs/adr/ADR-002-llmops-observability-guardrails-cost.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-002-llmops-observability-guardrails-cost.md) |
| ADR-004 | 2026-09-24 | Update the model identifier to Claude Sonnet 5 | Accepted; supersedes (all or part of) ADR-000; superseded (all or part) by ADR-009 | [`docs/adr/ADR-004-model-version-update.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-004-model-version-update.md) |
| ADR-005 | 2026-09-25 | Guarantee the model's output structure with structured outputs | Accepted | [`docs/adr/ADR-005-structured-output.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-005-structured-output.md) |
| ADR-006 | 2026-09-29 | Stream the user story as partial JSON snapshots, parsed on the server | Accepted | [`docs/adr/ADR-006-streaming-partial-json.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-006-streaming-partial-json.md) |
| ADR-007 | 2026-10-05 | Host the API on Render's free plan, guarded by in-memory cost limits | Accepted; supersedes (all or part of) ADR-000; superseded (all or part) by ADR-009, ADR-016 | [`docs/adr/ADR-007-free-hosting-and-cost-guards.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-007-free-hosting-and-cost-guards.md) |
| ADR-008 | 2026-12-16 | User story output separates facts, assumptions and open questions | Accepted | [`docs/adr/ADR-008-story-separates-facts-assumptions-questions.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-008-story-separates-facts-assumptions-questions.md) |
| ADR-009 | 2026-12-16 | Demo model and bring-your-own-key | Accepted; supersedes (all or part of) ADR-004, ADR-007; superseded (all or part) by ADR-010 | [`docs/adr/ADR-009-demo-model-and-bring-your-own-key.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-009-demo-model-and-bring-your-own-key.md) |
| ADR-010 | 2026-12-17 | Generations run with thinking disabled; the demo moves to Haiku 5.5 | Accepted; supersedes (all or part of) ADR-009; superseded (all or part) by ADR-016 | [`docs/adr/ADR-010-thinking-disabled-and-haiku-demo.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-010-thinking-disabled-and-haiku-demo.md) |
| ADR-011 | 2026-12-17 | Anonymous workspaces, retention and limits | Accepted | [`docs/adr/ADR-011-anonymous-workspaces-retention-limits.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-011-anonymous-workspaces-retention-limits.md) |
| ADR-012 | 2026-12-17 | Feedback themes are clustered in code, the model only names them | Accepted | [`docs/adr/ADR-012-feedback-themes-clustered-in-code.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-012-feedback-themes-clustered-in-code.md) |
| ADR-013 | 2026-12-17 | Evaluation strategy and regression gate | Accepted | [`docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md) |
| ADR-014 | 2026-12-17 | Agents — orchestrated workflow with per-step human approval | Accepted | [`docs/adr/ADR-014-orchestrated-workflow-with-per-step-approval.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-014-orchestrated-workflow-with-per-step-approval.md) |
| ADR-015 | 2026-12-18 | Bring your own key with OpenAI and Gemini, behind the eval gate; login not needed yet | Accepted | [`docs/adr/ADR-015-multi-provider-byok-behind-the-eval-gate-login-not-needed-yet.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-015-multi-provider-byok-behind-the-eval-gate-login-not-needed-yet.md) |
| ADR-016 | 2026-12-20 | Demo limits sized for someone evaluating the product — 10 per IP per hour, 40 per day | Accepted; supersedes (all or part of) ADR-007, ADR-010 | [`docs/adr/ADR-016-demo-limits-for-evaluators.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-016-demo-limits-for-evaluators.md) |

## 5. Evals

Quality is measured on a fixed, fully synthetic dataset: deterministic checks run in CI for free, and a judge scores each criterion 1 to 5 against a written rubric. A pull request that changes a prompt or a model cannot merge without a new report, and a drop on a main criterion blocks it ([`docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md)).

### Accepted runs

| Date | Module | Prompt · model | Cases | Main criteria (1–5) | Cost | Source |
|---|---|---|---|---|---|---|
| 2026-12-17 | story | `user_story_v3` · `claude-haiku-5-5` | 22 cases (1 error, 1 schema failure) | assumptions marked 4.76; testable criteria 4.57; right scope 4.76 | US$0.03 | [`docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md) |

Modules without an accepted judged run: RAG context, Feedback, Backlog, Roadmap. Their datasets and deterministic checks exist; the judged run is still to come _(source: [`evals/history.csv`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv))_.

### Decision reports

Before each paid run that decided something (which model, which prompt goes live), the decision rule was committed first. Several features stayed off the screen because they failed their own rule.

| Report | Source |
|---|---|
| Backlog: AI suggestions and verified ranking rationale (F4-S2, US-066) | [`docs/evals/2026-12-backlog-rationale.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-backlog-rationale.md) |
| Feedback themes v2 and opportunity → story (F3-S4, US-064) | [`docs/evals/2026-12-feedback-themes-v2.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-feedback-themes-v2.md) |
| Feedback themes on the synthetic dataset (F3-S3, US-062/US-063) | [`docs/evals/2026-12-feedback-themes.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-feedback-themes.md) |
| Mini-eval: Haiku 5.5 vs Sonnet 5 for the free demo (US-044) | [`docs/evals/2026-12-haiku55-vs-sonnet5.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-haiku55-vs-sonnet5.md) |
| RAG seed evals — first run (F1 Session 5) | [`docs/evals/2026-12-rag-seed.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-rag-seed.md) |
| RAG answer: similarity threshold and one live end-to-end check (F1 Session 4) | [`docs/evals/2026-12-rag-threshold.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-rag-threshold.md) |
| Eval — roadmap executive summary (F5-S3, US-073) | [`docs/evals/2026-12-roadmap-summary.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-roadmap-summary.md) |
| Targeted refinement — `user_story_refine_v2` against v1 (F2-S5) | [`docs/evals/2026-12-story-refine-v2.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-story-refine-v2.md) |
| Targeted refinement of one section — `user_story_refine_v1` (F2-S4, US-057) | [`docs/evals/2026-12-story-refine.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-story-refine.md) |
| Story output v3 with evidence — v2.1 x v3 (F2-S2, US-055) | [`docs/evals/2026-12-story-v3-evidence.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-story-v3-evidence.md) |
| Mini-eval re-run: prompt v2.1 with thinking disabled (Haiku 5.5 vs Sonnet 5) | [`docs/evals/2026-12-thinking-disabled.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md) |
| User story prompt v1 vs v2 — manual comparison (US-039) | [`docs/evals/2026-12-user-story-v2-vs-v1.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-user-story-v2-vs-v1.md) |

## 6. Metrics

The `/metrics` panel aggregates the product's own usage events — no text, workspace or key ([`docs/adr/ADR-002-llmops-observability-guardrails-cost.md`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-002-llmops-observability-guardrails-cost.md)). These numbers are honest about scale: so far the usage is the author's own testing and a few visitors, not a usage claim. Window: the last 30 days _(source: `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json))_.

| Metric | Value | Source |
|---|---|---|
| rag (demo): generations in the window | 2 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| rag (demo): cost per generation | US$0.0003 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| rag (demo): latency p50 / p95 | 2.1 s / 2.9 s | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| rag (demo): error rate | 0% | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| story (demo): generations in the window | 1 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| story (demo): cost per generation | US$0.0013 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| story (demo): latency p50 / p95 | 8.3 s / 8.3 s | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| story (demo): time to first token p50 | 3.0 s | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| story (demo): error rate | 0% | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Demo spend this month | US$0.0018 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Demo credit remaining | US$4.01 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Days the demo credit lasts at the current pace | 2550 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Active workspaces, last 7 days | 2 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Returning workspaces, last 7 days | 0% | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| RAG questions | 2 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| RAG questions answered “not enough evidence” | 50% | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Useful / not useful votes | 0 | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |
| Demo model | `claude-haiku-5-5` | `/api/metrics` snapshot of 2026-12-21, [`case/data/metrics-snapshot.json`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/case/data/metrics-snapshot.json) |

## 7. Pilot

**Pending.** The invite codes, the entry and exit forms and the per-pilot metrics are built (F9-S1), but the pilot has no usage yet. The pilot is one person: the author of this project, using the product as a PO until 2027-01-04. So it can measure usability and time — how long a reviewable story takes against the entry form, how much of each story gets edited — but not adoption, and not what other POs think. A pilot run by the person who built the tool is biased toward it; read its numbers as a usability check, not as evidence of demand. This section is filled from `pilot_admin.py report` when the pilot ends. Until then this case makes no claim about time saved or perceived quality.

## 8. Limitations

- **The model's thinking ate the output budget, and I found out late.** In the first demo-model eval, Sonnet 5 was cut off by the token ceiling in 7 of 10 generations _(source: [docs/evals/2026-12-haiku55-vs-sonnet5.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-haiku55-vs-sonnet5.md))_. *Learned:* measure output headroom before choosing a model. With thinking disabled, 20 of 20 generations were valid on the first try _(source: [docs/evals/2026-12-thinking-disabled.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md), ADR-010)_.
- **A better prompt stayed off the screen.** Feedback themes v2 put opportunities on 7 of 8 planted themes, against a rule that asked for 8 of 8; the integrations theme was still judged incoherent _(source: [docs/evals/2026-12-feedback-themes-v2.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-feedback-themes-v2.md))_. *Learned:* a rule written before the run is only worth something if it is kept when the result is inconvenient. v1 is still live.
- **Two refine actions are weaker than they look.** "Remove assumptions" failed twice and is not on the screen; "Shorten" passes, but cut both sections by about 5% against a target of about 70% _(source: [docs/evals/2026-12-story-refine-v2.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-story-refine-v2.md))_. *Learned:* a loose pass criterion ("shorter") lets a disappointing feature through; the next gate has to be stricter.
- **Prompt rules are followed most of the time, not always.** With the "no hidden dependency" rule in the prompt, one story still put "logged in" in a Given step with login missing from its assumptions _(source: [docs/evals/2026-12-thinking-disabled.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md))_. *Learned:* what matters gets a deterministic check in code as well, not only an instruction.
- **The evals are narrow.** Synthetic cases written by the author, one judge, and only one module with an accepted judged run so far _(source: [evals/history.csv](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv), ADR-013)_. *Learned:* the gate prevents silent regressions; it does not prove the product is good for real users.
- **No real usage yet.** The metrics in section 6 are the author's tests and a few visitors, and the pilot has not run. When it does, it is one person, the author of the project, so it checks usability and time, not adoption. *Learned:* this case shows engineering and product judgment, not product–market fit — and says so.
- **The demo limits live in memory on one instance.** A restart resets the counters; the prepaid balance is the only hard ceiling _(source: [ADR-016](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/adr/ADR-016-demo-limits-for-evaluators.md))_. *Learned:* acceptable for a free demo; a paid product would need a shared store.

## 9. What I learned

- **Commit the decision rule before spending money.** Every paid eval had its rule committed first, and several results were accepted even when they kept a feature off the screen (section 5).
- **The cheap model was good enough, and the eval said so.** With thinking disabled, Haiku 5.5 scored a mean of 4.68 against 4.82 for Sonnet 5, at US$0.0009 against US$0.0214 per story _(source: [docs/evals/2026-12-thinking-disabled.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-thinking-disabled.md))_. That decision is what makes a free public demo affordable.
- **"Not found" is a feature.** In the RAG seed run, 10 of 10 cases passed: the four questions outside the documents came back "not enough evidence", three of them without calling the model _(source: [docs/evals/2026-12-rag-seed.md](https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/evals/2026-12-rag-seed.md))_.
- **Let code do what code can check.** Clustering, ranking and quote verification in code made the model's mistakes visible and cheap to catch, instead of hidden in fluent text.
- **Approval beats autonomy for this job.** A fixed workflow that stops at every step is less impressive than an autonomous agent and much easier to trust and audit (ADR-014).
- **Say what is not there.** Statuses on the site, "pending" sections here and "not evaluated" labels for providers kept the product from promising what it did not do.

## 10. Next steps, derived from the data

- Run the pilot and measure time to a reviewable story against the entry form — the half of the hypothesis this case cannot answer yet _(source: pilot report missing or without usage)_.
- Run the first judged eval for RAG context, so a prompt change there is guarded by a score, not only by deterministic checks _(source: [`evals/history.csv`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv))_.
- Run the first judged eval for Feedback, so a prompt change there is guarded by a score, not only by deterministic checks _(source: [`evals/history.csv`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv))_.
- Run the first judged eval for Backlog, so a prompt change there is guarded by a score, not only by deterministic checks _(source: [`evals/history.csv`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv))_.
- Run the first judged eval for Roadmap, so a prompt change there is guarded by a score, not only by deterministic checks _(source: [`evals/history.csv`](https://github.com/kleberdiasguilherme/po-copilot/blob/main/evals/history.csv))_.
- Get quality votes from real use: 0 useful / not useful votes so far, too few for the useful rate to mean anything _(source: `/api/metrics` snapshot of 2026-12-21)_.
