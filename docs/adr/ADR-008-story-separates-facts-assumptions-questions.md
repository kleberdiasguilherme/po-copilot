# ADR-008: User story output separates facts, assumptions and open questions

## Status

Accepted — 2026-12-16, after the v1 x v2 comparison (`docs/evals/2026-12-user-story-v2-vs-v1.md`): v1 stated an invented channel, time limit, number, format or policy as a closed criterion in 5 of 5 stories, v2 in 0 of 5, with every invention moved to `[confirm]` assumptions. v2 costs ~1.8× the tokens of v1 and its largest output used 2,578 of the 3,000 output tokens.

Supersedes: none. Superseded by: none. Builds on ADR-005, which it does not change.

## Context

The v1 output (`prompts/user_story_v1.md`) mixed what the PO wrote with what the model filled in. A description that never mentions a platform, a channel or a time limit could come back with "an email is sent within 24 hours" as an acceptance criterion. A tester reads that as an agreed requirement. The v1 prompt asked the model to put unclear details in `edge_cases` "to confirm", but nothing in the schema made that separation visible, and nothing stopped the same detail from also appearing in a criterion.

For a PO tool, an invented requirement that looks agreed is worse than a missing one: it is copied into the backlog and built.

## Decision

The `UserStory` schema (v2, `prompts/user_story_v2.md`) gets dedicated fields for what is not a fact:

- `assumptions` — every statement the story relies on that the description did not give (SLA, platform, channel, analytics, history). Each starts with `[confirm]`. The prompt forbids stating an assumption as a closed requirement in the acceptance criteria.
- `open_questions` — what the PO must answer before the story is ready.
- `out_of_scope` — what the story deliberately does not cover.
- `success_metric` — `metric` and `how_to_measure`, without naming tools the description does not mention.
- `size_warning` — `too_big` and a one-sentence `reason`. Detailed slicing is F2.

Three implementation choices:

1. **`assumptions` comes right after the story statement, before `acceptance_criteria`.** With structured outputs (ADR-005) the model writes keys in schema order, so it commits to what is an assumption before it writes what is a requirement. The UI and the Markdown export show assumptions in the same place, above the criteria.
2. **The `[confirm]` marker is enforced by the parser, not only requested.** A Pydantic validator adds the marker when the model leaves it out (and normalises its case). Rejecting the whole story with a 502 for a missing prefix would punish the visitor for something that can be fixed without ambiguity.
3. **The prompt version is the file name (US-008).** `user_story_v1.md` stays in the repo and still loads; the app uses v2. The v1 schema is frozen in the comparison script, not in the app.

## Consequences

- Output grows by a few hundred tokens. The 3000-token ceiling from ADR-007 is kept; the comparison report records the actual output tokens and `stop_reason`, and is where a cut generation would show up.
- The rule "no assumption inside a criterion" is a prompt instruction, not a schema guarantee: structured outputs cannot check meaning. It is measured by the manual comparison now and becomes an automated check in F6 (evals). The comparison already found 2 of 5 stories where a criterion depends on a behavioural assumption (opt-out, warn-not-block).
- The web types, renderer and Markdown/JSON export change together with the Pydantic model; `toJson` still picks fields one by one, so extra keys never leak.
- Old v1 outputs are not readable by the v2 parser (new required fields). Nothing stores outputs today, so nothing breaks.

## Related

- ADR-005 — structured outputs; this decision adds fields to the schema it describes.
- ADR-007 — the `max_tokens` cost guard kept here.
- US-039 (#35).
