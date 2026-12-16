# User story prompt v1 vs v2 — manual comparison (US-039)

Date: 2026-12-16 · Model: `claude-sonnet-5` (unchanged; model choice is F0B) · Judge: Claude Code, reading the outputs, no API.

Raw outputs: [`2026-12-user-story-v2-vs-v1/`](2026-12-user-story-v2-vs-v1/) (one JSON per description and version, with tokens, latency and `stop_reason`). Script: `apps/api/scripts/compare_user_story_prompts.py`, run once.

## Method

- 5 fixed synthetic descriptions (4 in English, 1 in Portuguese). None mentions an SLA, a platform, a channel, a number or an analytics tool, so any of those in the output came from the model.
- Each description generated once with v1 and once with v2: 10 calls, no retries.
- For each output I checked:
  1. **Inventions in criteria** — details not in the description stated as a closed requirement in `acceptance_criteria` (or as a hard rule in the DoD).
  2. **Assumptions marked** — invented details that appear with `[confirm]` instead.
  3. **Testable criteria** — whether each `then` can be checked by a tester without guessing.

## Cost and size

| | v1 | v2 |
|---|---|---|
| Input tokens (avg) | 1,552 | 2,888 |
| Output tokens (avg / max) | 1,299 / 2,079 | 2,335 / 2,578 |
| Latency (avg) | 15.2 s | 25.1 s |
| Cost (5 calls) | US$0.080 | US$0.146 |
| `stop_reason` | 5 × `end_turn` | 5 × `end_turn` |

Total spent: **US$0.23** (10 calls).

v2 costs about 1.8× v1 per story and takes ~10 s longer. No output was cut, but the largest v2 output (2,578 tokens) is at 86% of the 3,000-token ceiling from ADR-007: little headroom.

## Per description

### d1 — sales report rebuilt by hand

| | Inventions in criteria | Marked as `[confirm]` | Testability |
|---|---|---|---|
| v1 | "downloadable or viewable format"; partial-report confirmation dialog for the current month; versioning of regenerated reports | Only one, buried in `edge_cases` (fiscal calendar) | Specific, but specifics are invented |
| v2 | "logged into the system" (minor) | 6: data source, delivery channel, on-demand, permissions, calendar month, history | "ready to share with finance" is vague |

### d2 — abandoned cart

| | Inventions in criteria | Marked as `[confirm]` | Testability |
|---|---|---|---|
| v1 | **Email**, **24 hours**, images/names/prices in the email, logged-in customer, opt-out of marketing emails; DoD requires open-rate / CTR analytics | None (7 "confirm whether…" in `edge_cases`) | Very specific — on invented requirements |
| v2 | Opt-out scenario is a criterion while the opt-out itself is only an assumption | 6: email, 24 h, identified customers, opt-out, one reminder, stock | "defined inactivity period" is testable once the open question is answered |

This is exactly the case ADR-008 describes: v1 wrote "email after 24 hours" as an agreed requirement; v2 moved both to `[confirm]` and asks the period in `open_questions`.

### d3 — support agents can't see previous tickets

| | Inventions in criteria | Marked as `[confirm]` | Testability |
|---|---|---|---|
| v1 | Subject/status/date columns; threshold "more than 20 previous tickets" | One, in `edge_cases` (customer matching) | Good |
| v2 | None found | 5: same tool, full history, permissions, content shown, identity matching | Good; "alongside the new ticket" is the only placement detail |

### d4 — nurses' paper handover notebook

| | Inventions in criteria | Marked as `[confirm]` | Testability |
|---|---|---|---|
| v1 | **System blocks shift completion** without a note for every patient; edit history; offline local save; nurse assumed female ("her") | None (9 "confirm…" in `edge_cases`) | Specific, but the blocking rule is a large invented policy |
| v2 | "logged in"; notes tied to a shift (also listed as an assumption) | 6: shared device, access, patient+shift link, last-shift scope, network, retention | "replaces or supplements the earlier version" is ambiguous |

### d5 — overdue payments (Portuguese input)

| | Inventions in criteria | Marked as `[confirm]` | Testability |
|---|---|---|---|
| v1 | Warning shows **overdue amount and number of invoices**; warn-not-block decided in the criteria | Three, inline in `edge_cases` | Good |
| v2 | "Proceeds despite warning" scenario closes warn-not-block, which is also an assumption and an open question; "warning stays visible on the created order" is new | 6: ERP source, screen, definition of overdue, warn-only, daily refresh, permissions | Good |

Both versions answered in English, as both prompts instruct. Not a regression.

## Summary

| Check | v1 | v2 |
|---|---|---|
| Outputs with a dedicated, `[confirm]`-marked assumptions list | 0 / 5 | 5 / 5 |
| Invented channel, time limit, number, format or policy stated as a closed criterion | 5 / 5 | 0 / 5 (only "logged in", d1 and d4) |
| Criteria that depend on something listed only as an assumption | — | 2 / 5 (d2 opt-out, d5 warn-not-block) |
| Open questions, out of scope and success metric present | 0 / 5 | 5 / 5 |
| `size_warning` raised | — | 0 / 5 (none of these stories is large) |
| Vague `then` steps | 0 | 3 ("ready to share", "replaces or supplements", "clearly displays") |

**Verdict: v2 is better for the goal of US-039.** It removes the invented channel, SLA and numeric thresholds from the criteria and lists them as `[confirm]` assumptions, with matching open questions. The cost is ~1.8× tokens and ~10 s more latency per story.

## Found problems (input for later phases)

1. **Assumption leaking into a criterion (2/5).** v2 still writes a scenario that only makes sense if an assumption is true (opt-out in d2, warn-not-block in d5). The prompt rule is followed for channel/SLA/numbers but not for behavioural decisions. Candidate check for F6 (evals): a criterion must not restate an assumption.
2. **Slightly vaguer criteria.** With specifics moved out, a few `then` steps lost precision. Worth a prompt nudge in F2 ("keep each `then` observable").
3. **Token headroom.** Max output 2,578 of 3,000. If F2 adds evidence fields, the ceiling must be revisited (ADR-007), or outputs will be cut.
4. **Latency.** 21–28 s per story on top of a possible cold start. The F0 Session 4 "friendly API state" should account for it.
