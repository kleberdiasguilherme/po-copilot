# Pilot playbook (F9)

A small pilot, to measure whether PO Copilot saves time and what is missing. No company pilots
(they would need a contract and real data), no monetization.

**Who the pilot is (decided on 2026-12-21):** one person — the author of the project, using the
product as a PO with the invite `pilot-1` until **2027-01-04**. The original plan was 3 to 5
POs/PMs for 2 to 3 weeks; the tooling below still supports that (5 invites exist), but the case
study reports a one-person pilot run by the person who built the tool. It measures usability and
time, not adoption, and the case says so (section 7).

## How it works

- Each pilot gets an **invite code** (`PC-XXXX-XXXX`). It gives their own quota on the demo model
  (Haiku 5.5): **30 generations per 24 hours** by default, separate from the free demo.
- **Cost cap in code** (`app/pilot.py`, US-090): US$0.40 per invite and **US$2 for the whole
  pilot** (`PILOT_TOTAL_COST_CAP_USD`). Both are checked before every model call, with a US$0.02
  margin (`PILOT_COST_MARGIN_USD`, more than the worst single request), so the invite stops *near*
  the cap: the user sees "The pilot budget is used up… you can keep going with your own Anthropic
  key", and no paid call is made.
- The code is kept only as a SHA-256 hash. The pilot pastes it on **`/pilot`**; it stays in their
  browser and goes in the `X-Invite-Code` header. The mode shows as **Pilot**.
- **Forms** on `/pilot` (US-091): an entry form once (role, team size, minutes to write a
  reviewable story today, tool) and an exit form sent once, at the end of the pilot (usefulness
  1–5 or "did not use" for each module — including the Metrics & costs panel and the Evals page,
  migration 021 — would use again, what was missing, permission to quote: no / anonymous / with
  name). The form says at the top that it is sent at the end, not on the first day.
- **Automatic numbers per pilot** (US-091), never text:
  - time from the first use to the **first approved story** — a story copied or exported on
    `/user-story`, or a package approved in `/workflow`;
  - **share of sections edited** after generation (the last save of each story);
  - **modules used**, generations, model calls and cost;
  - **decisions recorded** (backlog, roadmap, workflow).

## Running it

From the repo root, with `DATABASE_URL` in `apps/api/.env`:

```bash
# One invite per pilot. The label is a pseudonym, never a name. The code is shown ONCE.
apps/api/.venv/Scripts/python.exe apps/api/scripts/pilot_admin.py create --label pilot-1

# Spend per invite and of the whole pilot (no codes).
apps/api/.venv/Scripts/python.exe apps/api/scripts/pilot_admin.py list

# The aggregated numbers (counts, times and ratings only). --write saves
# docs/pilot/pilot-metrics-<date>.json, the source the case study (F9-S2) cites.
apps/api/.venv/Scripts/python.exe apps/api/scripts/pilot_admin.py report --write
```

Options of `create`: `--daily-quota 30`, `--cost-cap-usd 0.40`, `--valid-days 21`.

The "what was missing" answers and the names for quotes are **not** in the report. Read them
directly in the `pilot_exit_forms` table (Neon console → SQL editor) and quote only who allowed it.

## Invite message (send privately, one code per person)

> Hi {first name}! I built **PO Copilot**, a portfolio project that turns raw PO/PM inputs into
> user stories with assumptions and open questions, answers with sources from your documents,
> groups feedback into themes and keeps an explainable backlog and roadmap.
>
> Would you test it for **2 to 3 weeks**, in your normal routine, and answer two short forms?
>
> 1. Open https://po-copilot-kleberdias.vercel.app/pilot and paste your code: **{code}**
> 2. Answer the entry form (1 minute).
> 3. Use it when you write stories or prepare refinement. Worth trying: the User Story
>    Generator (copy or export the story when it is ready), RAG context with a document of your
>    own, Feedback with a CSV, Backlog and Roadmap, and the Workflow with approvals.
> 4. At the end, answer the exit form on the same page (3 minutes).
>
> **Privacy:** use only your own non-confidential material, or the synthetic examples on the
> site — never company data you are not allowed to share. Your text goes to the model provider
> (Anthropic) only to generate the answer; workspaces are deleted after 7 days without use. For
> the pilot I keep only your form answers and counts (no story or document text), deleted 90 days
> after your invite expires. Details: https://po-copilot-kleberdias.vercel.app/privacy
>
> Your code gives you 30 generations a day until **{expiry date}**. Thank you!

## Timeline

| When | What |
|---|---|
| Day 0 | Create the invites, send the messages, check each pilot answered the entry form. |
| Week 1 | `pilot_admin.py list`: anyone with zero generations gets a friendly reminder. |
| Week 2–3 | Same check; ask for the exit form in the last days. |
| End | `pilot_admin.py report --write`, read the "what was missing" answers, then F9-S2 builds the case study draft. |

## Limits worth knowing

- The cap adds up the **estimated** cost of the `usage_events` rows paid by invites (prices in
  `app/pricing.py`). If writing a row fails (it never fails the request), that call is missing
  from the sum; the prepaid Anthropic balance is still the hard ceiling behind it.
- The daily quota counts generations already written; two requests at the same instant can both
  pass. The margin and the per-IP limit keep that small.
- A pilot who pastes their own key uses it instead of the invite: those calls are not charged to
  the pilot and do not count as pilot generations.
- "Minutes per story today" is the pilot's own estimate, and "approved" is a proxy (copied,
  exported or approved in the workflow) — the case study must say so.
