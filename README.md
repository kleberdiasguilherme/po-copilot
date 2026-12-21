# PO Copilot

> A practical AI Product Manager toolkit for Product Owners and Product Managers.
> Live today: user stories with evidence, RAG answers with verified citations, a feedback synthesizer, an explainable backlog, a connected roadmap, a workflow with per-step human approval, evals and a cost panel. Built with Claude, Next.js, and FastAPI.

**Status:** phases F0–F8 shipped; F9 (pilot and case study) in progress — the pilot has not run yet.
**Live demo:** https://po-copilot-kleberdias.vercel.app
**Evidence:** [case study](https://po-copilot-kleberdias.vercel.app/case) (draft) · [evolution at a glance](https://po-copilot-kleberdias.vercel.app/evolution) · [cost, latency and usage](https://po-copilot-kleberdias.vercel.app/metrics) · [eval scores](https://po-copilot-kleberdias.vercel.app/evals) · [retrospective](docs/retrospective.md)
**Author:** Kleber Dias Guilherme — [LinkedIn](https://www.linkedin.com/in/kleberdiasguilherme/)

---

## What the numbers say

Every number below has its source next to it, the same rule as the [case study](docs/case-study.md) (checked in CI). Only synthetic data was used to build and evaluate the product.

| What | Number | Source |
|---|---|---|
| Story quality on the free demo model (judge, 1–5, 22 synthetic cases) | assumptions marked 4.76 · testable criteria 4.57 · right scope 4.76 | [eval report, 2026-12-17](docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md) |
| Cheaper model vs larger model, with thinking disabled | quality 4.68 vs 4.82 · US$0.0009 vs US$0.0214 per story | [mini-eval](docs/evals/2026-12-thinking-disabled.md), [ADR-010](docs/adr/ADR-010-thinking-disabled-and-haiku-demo.md) |
| RAG seed eval, including questions outside the documents | 10 of 10 passed; out-of-scope questions answered "not enough evidence" | [RAG seed report](docs/evals/2026-12-rag-seed.md) |
| A prompt that failed its own pre-committed rule and stayed off the screen | 7 of 8 planted themes, rule was 8 of 8 | [feedback themes v2](docs/evals/2026-12-feedback-themes-v2.md) |
| Worst-case demo spend per day | ~US$0.07 | [ADR-016](docs/adr/ADR-016-demo-limits-for-evaluators.md) |
| Real demo spend in the month | US$0.0018 | [`/api/metrics` snapshot, 2026-12-21](case/data/metrics-snapshot.json) |
| Decisions recorded | 16 ADRs, superseded instead of edited | [`docs/adr/`](docs/adr/) |
| Pilot: time to a reviewable story, perceived quality | **pending** — the pilot is one person, the author, until 2027-01-04: it checks usability and time, not adoption | [case study, section 7](docs/case-study.md#7-pilot) |

What these numbers do **not** say: that the product saves a PO time. That is the pilot's question, and the case study keeps it open until there is data.

---

## Why this exists

As a Product Owner shipping a financial planning SaaS, I hit three recurring pains:

1. Writing user stories and acceptance criteria at scale slows down discovery.
2. Synthesizing customer feedback across tickets, NPS, and reviews takes days.
3. Prioritizing a backlog objectively — not by loudest voice — requires structured thinking every sprint.

PO Copilot takes those three loops and makes them repeatable, turning raw inputs into structured PM/PO artifacts.

It is also a deliberate learning project. Three of its four capabilities — retrieval-augmented generation, LLMOps, and model distillation — are things I had never implemented before starting. The architecture decisions are documented as ADRs precisely so the reasoning is auditable, including where I chose the harder path on purpose.

## What it does

Each module of the site shows the same status in its navigation; the single source is
[`apps/web/src/app/status.ts`](apps/web/src/app/status.ts). ✅ means the module is live on the site; a phase marked "manual test pending" is live and waits only for its end-of-phase check by the author.

| Phase | Module | Status |
|---|---|---|
| M1 | User Story Generator | ✅ Live |
| F0 | Trust in the generator: honest home, guided input, assumptions marked, nothing lost on reload | ✅ Live |
| F0B | Cost control and "bring your own AI key" | ✅ Live — manual test pending |
| F1 | RAG context: answers from your documents, with the source passage cited | ✅ Live (`/context`; [seed evals](docs/evals/2026-12-rag-seed.md): 10/10) |
| F2 | Stories with evidence: every statement sourced or marked as an assumption | ✅ Live, manual test pending — all five sessions are live (sources, optional fields, checked citations, inline editing, section refinement — shorten, split, add questions, regenerate criteria — versions with side-by-side comparison, and [export](docs/exports.md) to Markdown, JSON, Jira, Azure DevOps and Linear); ✅ after the end-of-phase manual test |
| F3 | Feedback synthesizer: themes and opportunities traceable to the original rows | ✅ Live, manual test pending — the [synthetic feedback dataset](evals/fixtures/feedback/README.md) with 8 planted themes is in, and `/feedback` imports CSV or pasted feedback with column mapping, duplicates grouped and noise flagged, then groups it into themes (clustered in code, named by the model) with checked quotes that open the original row and opportunities labelled by strength of evidence; **Create story from opportunity** opens the generator with the theme's rows as checked sources, and the story links back to the opportunity and its rows. Live; the phase closes after the end-of-phase manual test |
| F4 | Explainable backlog: a ranking that explains each position, human decision recorded | ✅ Live, manual test pending — `/backlog` keeps items with RICE inputs, risk, dependencies, cost, evidence links, each value tagged with where it came from (you, imported, or AI suggested); items can be typed, imported from a [CSV](docs/backlog-import.md), or added from a story or a feedback opportunity with their links. The ranking is computed in code (RICE or WSJF, with optional risk penalty and blocking dependencies); the AI only suggests Reach / Impact / Confidence from the linked evidence — marked *AI suggested* until you confirm, never over your values — and writes a rationale per position whose numbers are checked against the table ([eval](docs/evals/2026-12-backlog-rationale.md)). The ranking recalculates instantly in the browser (the same formula, tested on both sides), and each item shows what one step up or down in each input would do to its position, with the most sensitive input highlighted. You **approve, change or reject** each position with a mandatory reason: the decision pins the item, a recalculation shows the computed position next to it ("Computed #1 — you decided #5 because …") instead of overwriting it, and a decision log keeps who, when, before/after and why. Live; the phase closes after the end-of-phase manual test |
| F5 | Connected roadmap: every item tied to an objective or a metric | ✅ Live, manual test pending — `/roadmap` (*Live*) holds objectives (title, period) and metrics (baseline, target, how to measure) and shows the backlog as **Now / Next / Later**: the horizon is a field of the item, so dragging a card changes the backlog item itself. Each card shows its status, objective and metric, and is flagged "not linked to an objective" or "no metric" when a link is missing. The F4 free-text objective was migrated into objective records; the backlog CSV links items by `objective`, `metric` and `horizon`. Moving a card or changing an item's status or dependencies first shows an **impact preview** computed in code (dependents affected, items that become "blocked by" a dependency planned later, objectives left with no Now item, metrics left with no initiative); nothing is saved until you confirm with a reason, which goes to the decision log. Dependency cycles are rejected with the item titles. Risks, blockers and pending decisions are listed with an owner and a status, linked to items. Three views of the same screen: **Board**, **Team detail** (dependencies, evidence and risks open on every card) and **Executive** — objectives with metrics, Now / Next / Later, open risks and recent decisions, exported as Markdown or printed to PDF, with an AI summary that names things only by label so code can check that every item it names exists ([eval](docs/evals/2026-12-roadmap-summary.md)). The "You are here" block on every module is now computed from your workspace (e.g. "3 Now items have no metric — link a metric to …"). Live; the phase closes after the end-of-phase manual test |
| F6 | Evals: no prompt or model change merges without an eval report | ✅ Live, manual test pending (dataset, deterministic checks, runner, rubrics, judge and reports in [`evals/`](evals/README.md); CI gate that blocks a prompt or model change without a report, or with a regression — [ADR-013](docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md); public [`/evals`](https://po-copilot-kleberdias.vercel.app/evals) page with the score per module and its trend, read from [`evals/history.csv`](evals/history.csv) at build time; a "not useful" vote with the user's explicit consent (off by default) becomes a candidate case, anonymized, that a person reviews before it joins the dataset. Live; the phase closes after the end-of-phase manual test) |
| F7 | Agents with human approval: no external action without approval | ✅ Live, manual test pending — `/workflow` runs the **refinement package** as a fixed sequence, not an autonomous agent ([ADR-014](docs/adr/ADR-014-orchestrated-workflow-with-per-step-approval.md)): context from your documents → story with evidence → suggested Reach / Impact / Confidence → suggested Now / Next / Later (computed in code from where the item would rank). Every step stops for you to approve, edit or discard it, and the next step works from what you approved; finishing saves the approved story and its backlog item. Model calls, tokens and cost are shown as it runs; on the free demo one workflow is one generation, capped at 4 model calls. Every run keeps an **audit trail** (`/workflow/audit`): each step with the sources it used, the model, tokens and cost of each call, who approved it and when, and what was edited before approving (story sections before/after, values suggested vs approved). A finished package can be **sent to Linear** with your own personal API key (kept in the browser, never stored or logged): **Send to Linear** shows exactly what will be created — team, title, Markdown description with the `[confirm]` assumptions and citations, labels — and nothing reaches Linear until **Create in Linear**; who confirmed and the issue link go to the audit trail. A **read-only MCP server** ([`apps/mcp`](apps/mcp/README.md), standard-library Python, runs locally) lets Claude Desktop or Claude Code read the workspace — `search_context` (passages only, no model call on our side), `get_story`, `list_backlog` — and cannot change anything; `/context` → **Connect an AI assistant** gives the configuration. All four sessions are live; ✅ after the end-of-phase manual test |
| F8 | Production: cost, quality and usage on one dashboard; guardrails | ✅ Live, manual test pending — `/metrics` (*Live*) shows, per module and per payer (free demo or your own key), cost per generation, latency p50/p95, time to first token and error rate by type; demo spend today and this month and how many days the demo credit lasts at the current pace; generations per day and returning workspaces; the latest eval score and the useful-vote rate. Every model call writes one row of numbers to `usage_events` (no text, workspace or key; kept 90 days), and prices live in one table with date and source (`app/pricing.py`). **Guardrails** (live): passages with instruction-like text ("ignore previous instructions", a `system:` line) are flagged to the user in answers, uploads and story sources — still sent only as data, nothing hidden; personal data asks "index anyway?" before anything is stored; the log mask covers Anthropic, Linear, OpenAI and Gemini keys; abuse limits live in one place (`app/limits.py`). **Your data** (live): `/privacy` says in plain words what goes to Anthropic, Voyage and Linear, what stays in the database and for how long, what stays only in the browser, and what is never stored; on `/context`, **Download my data (JSON)** exports the whole workspace (documents with their text, stories, feedback, backlog, roadmap, workflow runs, audit trail — never the token hash or the vectors) and **Delete this workspace now** deletes it at once and says what was removed; a failed generation or refinement keeps the input, the previous story, its versions and your edits (tested with a simulated 502). No Sentry or PostHog: the own panel is the monitoring ([ADR-002](docs/adr/ADR-002-llmops-observability-guardrails-cost.md)). **More providers** (🔨 not evaluated): OpenAI and Gemini are implemented behind the same `Provider` interface (structured output on each, the same story schema, errors and costs on the same panel) and tested against simulated APIs; the key panel lists them as *Not evaluated*, and each is offered only after its 10-case story eval passes the gate. **Login: not needed yet** — workspaces stay anonymous until the pilot asks to keep work longer ([ADR-015](docs/adr/ADR-015-multi-provider-byok-behind-the-eval-gate-login-not-needed-yet.md)). All five sessions are done; ✅ after the end-of-phase manual test |
| F9 | Pilot and case study built from real usage | 🚧 In progress — **pilot invites** (live, the pilot itself has not started): an invite code (`PC-XXXX-XXXX`, stored only as a hash) gives a pilot user their own quota on the demo model (default 30 generations per 24 h), separate from the free demo, with a cost cap per invite and for the whole pilot (US$2) checked in code before every model call — near the cap the code stops giving generations and offers "bring your own key", with no paid call. `/pilot` holds the code, the mode (**Pilot**), a one-time entry form (role, team size, minutes per story today, tool) and the exit form (usefulness per module 1–5, would use again, what was missing, permission to quote). Per-pilot numbers are collected automatically — time to first approved story, share of sections edited, modules used, decisions — and exported only as counts, times and ratings ([`docs/pilot.md`](docs/pilot.md)). **Case study** (🚧 draft v0): `python -m case.build` compiles [`docs/case-study.md`](docs/case-study.md) from the ADRs, `evals/history.csv`, the eval decision reports and a saved `/api/metrics` snapshot, plus the hand-written text in `case/narrative.md`; every number carries its source on the same line, and the build refuses to write one that does not (checked in CI, with at least three limitations). `/case` shows it, printable as PDF. The pilot section stays *pending* until the pilot has data, and the draft still needs the author's review. **Portfolio** (drafts): the "What the numbers say" section above, a [LinkedIn post draft](docs/linkedin-post.md) in English and Portuguese, [CV lines](docs/cv-lines.md) and a [retrospective](docs/retrospective.md) — every number with its source, checked in CI by the same rule as the case; they say the pilot is pending and make no claim about time saved |

Status legend: ✅ live · 🚧 in progress · 🔨 planned

### User Story Generator — live

Give it a problem statement, get a user story with acceptance criteria in Gherkin syntax, a definition of done, and edge cases surfaced by the model. The story opens with the problem and its evidence: each claim quotes the document passage (from your RAG workspace, if you select it as a source) or the part of your description it comes from, or is marked `[confirm]` as an assumption — every quote is checked word for word, and one that does not match becomes an assumption, never evidence. It streams as it generates, and the result copies as Markdown or JSON, whole or one section at a time. The input, the last story and the 10 most recent generations are kept in your browser's local storage (never on the server), so a reload loses nothing; editing the input flags the story as out of date. A useful / not useful vote sends only metadata (generation id, prompt version, reasons), never the story text.

### RAG context — live

Start an anonymous demo workspace (no login; deleted after 7 days without use), add up to 10 synthetic documents (pasted text, .txt, .md or .csv, up to 100 KB each) and ask questions answered only from them. Retrieval is semantic: Voyage embeddings in pgvector. When no passage is close enough, the answer is "not enough evidence" and no model is called. Above the threshold, the model answers with citations, and every quote is checked word for word against the passage it cites — a quote that does not match is removed, and an answer with none left becomes "not enough evidence". Clicking a citation opens the passage with the quote highlighted. Documents can be removed (their passages go with them) or reindexed; every question is logged in the workspace's own `rag_queries` table (passages used, model, tokens, latency, estimated cost, the useful / not useful vote) and never in the server log. The first 10 seed cases passed 10 of 10 ([report](docs/evals/2026-12-rag-seed.md)).

### The other modules

Feedback, Backlog, Roadmap, Workflow, Evals and Metrics are described in the table above, each live on the site. The Case page is *building*: a draft that waits for the pilot and the author's review. Nothing is described as working until the pull request that delivers it updates its status in `status.ts`.

## Tech stack

| Layer | Tech | Why |
|---|---|---|
| Frontend | Next.js 16 (App Router) + TypeScript + Tailwind | Fast to ship, familiar from prior work |
| Backend | Python 3.13 + FastAPI + Pydantic | The retrieval and fine-tuning ecosystem is native to Python |
| LLM | Claude Haiku 5.5 via Anthropic API for the free demo (chosen by the [mini-eval](docs/evals/2026-12-thinking-disabled.md)); Haiku 5.5 or Sonnet 5 with the visitor's own key. OpenAI (`gpt-5.4-mini`) and Gemini (`gemini-3.5-flash-lite`) are implemented behind the same `Provider` interface but **not evaluated**, so not offered yet ([ADR-015](docs/adr/ADR-015-multi-provider-byok-behind-the-eval-gate-login-not-needed-yet.md)) | Daily working familiarity, and prompt caching to keep the project inside a US$100/month budget |
| RAG | pgvector (on Neon) + Voyage `voyage-4-lite` embeddings, no framework ([ADR-001](docs/adr/ADR-001-retrieval-pgvector-neon-voyage.md)) | Low cost and full control over chunking, indexing, and retrieval |
| Storage | PostgreSQL 18 on Neon | Vectors and application data in one system to reason about |
| Deploy | Vercel (front) + Render free plan (API) | Zero added spend. Render's free plan runs a single instance, which keeps the in-memory cost limits valid; the price is a ~1 min cold start after 15 idle minutes (ADR-007) |
| Observability (F8) | Own `/metrics` dashboard from Postgres (live); no Sentry or PostHog, so no visitor text or key goes to a third party ([ADR-002](docs/adr/ADR-002-llmops-observability-guardrails-cost.md)) | LLMOps discipline at zero cost |
| Fine-tuning (M4) | Hugging Face + Google Colab + DistilBERT | Cost-effective for a classification task |

## Architecture

```
┌──────────────┐        ┌──────────────┐        ┌─────────────────┐
│  Next.js UI  │ ──▶    │   FastAPI    │ ──▶    │   Claude API    │
│  (Vercel)    │        │  (Render)    │        │  (Anthropic)    │
└──────────────┘        └───┬──────────┘        └─────────────────┘
                            │
                            ▼
                    ┌───────────────┐
                    │ pgvector on   │
                    │ PostgreSQL    │
                    │ (Neon)        │
                    │ + usage rows  │ ──▶  /metrics (aggregates only)
                    └───────────────┘
```

Architecture decisions are documented in `docs/adr/`:

- **ADR-000** — Base architecture *(written)*
- **ADR-001** — Retrieval: pgvector on Neon + Voyage embeddings, vs. Pinecone *(written)*
- **ADR-002** — LLMOps: observability, guardrails, cost control — own `/metrics` panel, no Sentry or PostHog *(written)*
- **ADR-003** — Fine-tuned classifier vs. LLM classification *(planned, M4)*
- **ADR-004** — Update the model identifier to Claude Sonnet 5 *(written)*
- **ADR-005** — Structured outputs to guarantee the model's output shape *(written)*
- **ADR-006** — Stream the user story as partial JSON snapshots, parsed on the server *(written)*
- **ADR-007** to **ADR-009** — Free hosting and cost guards; story separates facts, assumptions and questions; demo model and bring-your-own-key *(written)*
- **ADR-010** — Generations run with thinking disabled; the demo moves to Haiku 5.5 *(written)*
- **ADR-011** — Anonymous workspaces, 7-day retention and limits *(written)*
- **ADR-012** — Feedback themes are clustered in code; the model only names them *(written)*
- **ADR-013** — Evaluation strategy and the regression gate in CI *(written)*
- **ADR-014** — Agents: orchestrated workflow with per-step human approval *(written)*
- **ADR-015** — Bring your own key with OpenAI and Gemini, behind the eval gate; login not needed yet *(written)*
- **ADR-016** — Demo limits sized for someone evaluating the product: 10 per IP per hour, 40 per day *(written)*

## Running locally

First time, install both apps:

```bash
# Backend — Python 3.13
cd apps/api
python -m venv .venv
source .venv/Scripts/activate    # Git Bash / Windows; elsewhere: source .venv/bin/activate
pip install -r requirements-dev.txt    # runtime + ruff e pytest
cp .env.example .env             # add ANTHROPIC_API_KEY (and DATABASE_URL from M2 on)

# Frontend
cd ../web
npm install
cp .env.local.example .env.local # points at the API on :8000
```

Then, from the repository root, one command starts both:

```bash
./dev.ps1        # Windows PowerShell
make dev         # Git Bash with make, WSL, macOS, Linux
```

Backend on `:8000`, frontend on `:3000`. `GET /health` returns `{"status": "ok", "version": "0.1.0", "environment": "development"}`.

To run each one on its own:

```bash
cd apps/api && fastapi dev app/main.py    # :8000
cd apps/web && npm run dev                # :3000
```

API tests:

```bash
cd apps/api && python -m pytest tests
```

## Deployment

The frontend is on Vercel (root directory `apps/web`) and the API on Render's free plan,
described in [`render.yaml`](render.yaml). Both redeploy on every push to `main`. Hosting
and cost protection are one decision, recorded in
[ADR-007](docs/adr/ADR-007-free-hosting-and-cost-guards.md); the runbook, including the
order between the two services, is in [`docs/deploy.md`](docs/deploy.md).

Environment variables (none are committed):

| Service | Variable | Purpose |
|---|---|---|
| Render | `ENVIRONMENT` | `production`; echoed back by `/health` |
| Render | `CORS_ORIGINS` | comma-separated origins allowed to call the API |
| Render | `ANTHROPIC_API_KEY` | set in the Render dashboard only |
| Render | `DAILY_GENERATION_QUOTA` | generations per day across all visitors (default 40, [ADR-016](docs/adr/ADR-016-demo-limits-for-evaluators.md)) |
| Render | `RATE_LIMIT_REQUESTS` | demo generations per IP per hour, shared by stories and document questions (default 10, ADR-016) |
| Vercel | `NEXT_PUBLIC_API_URL` | API base URL, inlined at build time; while unset, the footer API badge is hidden and the generator is disabled |

## Non-goals

Recorded because they are decisions, not omissions:

- **No authentication and no multi-tenancy.** This is a public demo; abuse is handled by a daily global quota and a per-IP rate limit (ADR-007).
- **No real customer data, ever.** All feedback corpora used in development and demos are synthetic, generated by an LLM.
- **No UI component library.** Tailwind alone covers the surface this product has.

## What comes next

The current scope treats PO Copilot as a set of tools: each feature assumes you already know the task. A natural next direction inverts that — a guided track that reads your product's signals, tells you which maturity stage you are in, and recommends the next step with at most two or three paths, as a decision tree with finite, testable states.

It is deliberately out of scope for V1, and the reason is the interesting part: a track has to remember where you left off, which means per-user state, which means authentication — reopening a non-goal declared in ADR-000. It is tracked in the backlog as M5.

## Roadmap

The evolution plan is organized by phase (F0–F9) and by session, one pull request each, with no dates on purpose. See [`docs/roadmap.md`](docs/roadmap.md) for the phases and what proves each one is done.

## License

MIT — fork, adapt, or use it in your own PM workflow.

## Acknowledgements

- Anthropic, for Claude and Claude Code
- The LangChain and pgvector communities
- The product team I work with, for the real-world problems that inspired this
