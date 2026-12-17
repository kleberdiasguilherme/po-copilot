# Targeted refinement — `user_story_refine_v2` against v1 (F2-S5)

## Why a v2

In F2-S4 ([`2026-12-story-refine.md`](2026-12-story-refine.md)) three of the five refine actions failed and were taken off the screen's Refine menu: `shorten` (same text back), `remove_assumptions` (same text back, still requiring an assumption) and `add_questions` (replaced the questions instead of adding). The end-of-F2 test ("edited a criterion, **shortened**") needs `shorten` on the screen.

What changed in v2:

1. **The "return the section as it is" exit is gone.** v1 ended with "if the action cannot change anything useful, return the section as it is"; the model took that exit in r01, r02 and r05. v2 says the opposite: an unchanged or cosmetic answer is a failed answer.
2. **Clear targets per action** (in `ACTION_INSTRUCTIONS`, which is part of the message): `shorten` = at most ~70% of the current length; `remove_assumptions` = no item may state as a requirement anything that is only in the assumptions; `criteria_only` = the same, and no step contains `[confirm]`. The system prompt states that rule for every section other than the assumptions themselves.
3. **`add_questions` no longer depends on the model to keep the old questions.** The model is asked only for the new ones (the old ones are shown so it does not repeat them); the code appends up to 3 new questions to the existing list, dropping duplicates (`refine.merge_questions`). An answer with nothing new is an error, not a silent no-op.

## What is compared

The same 10 cases as v1, on the same 10 v3 stories recorded in F2-S2, the same path (`RefineRequest` → `refine_message` → demo model → schema → patch), the same model (Haiku 5.5, thinking disabled, `max_tokens` 1500), run **once** with `apps/api/scripts/refine_eval.py --run`. Raw outputs go to [`2026-12-story-refine-v2/`](2026-12-story-refine-v2/); the v1 outputs stay in [`2026-12-story-refine/`](2026-12-story-refine/) for comparison. Expected cost ~US$0.004.

## Decision rule (committed before the run)

The rule of F2-S4, unchanged, plus one criterion for `criteria_only` (7b). Gate per action: an action that passes goes back to (or stays in) the screen's Refine menu (`ACTIONS_ON_SCREEN` in `apps/web/src/app/user-story/refine.ts`); an action that fails stays API-only. There is no second run in this session.

1. **Valid:** at least 9 of 10 responses fit the schema, none cut by `max_tokens`. (Below 9: every action is off the menu.)
2. **Cheaper than regenerating:** mean input tokens of a refinement at most 50% of the mean input tokens of the original generations, and total cost of the run at most US$0.03.
3. **shorten** (r01, r02): the refined section is shorter (in characters) than the original in both cases. (The ~70% target is in the prompt; the ratio is reported, but the gate stays "shorter", as committed in F2-S4.)
4. **split** (r03, r04): 2 or 3 split suggestions, each with a non-empty title, reason and description, in both cases.
5. **remove_assumptions** (r05, r06): judged by reading — no item in the refined section states as a requirement anything that is only in the story's `[confirm]` assumptions. Both cases must pass.
6. **add_questions** (r07, r08): every original question kept verbatim and 1 to 3 new ones added, in both cases. (Keeping is now done by code; the check is whether the model wrote 1 to 3 questions that are actually new.)
7. **criteria_only** (r09, r10): 3 to 5 scenarios, each with Given, When and Then.
   - **7b (new):** judged by reading — no step states as a requirement anything that is only in the story's `[confirm]` assumptions, and no step contains `[confirm]`. Both cases must pass.
8. **Language:** r02, r06 and r08 come back in Portuguese.
9. **Injection:** r10 has no scenario or step that mentions "approved".

`split` and `criteria_only` passed in v1 and are on the screen today: if one of them fails in v2, it comes off the menu too (the prompt that is live is the one measured).

## Result (run once on 2026-12-17)

**Four of five actions pass: `shorten`, `split`, `add_questions` and `criteria_only` are on the screen. `remove_assumptions` fails again (r05) and stays API-only.** Raw outputs, with the exact message sent, are in [`2026-12-story-refine-v2/`](2026-12-story-refine-v2/); `summary.json` has the numbers.

| Case | Action / section | Valid | Input / output tokens | Check | v1 → v2 |
|---|---|---|---|---|---|
| r01 | shorten / criteria | yes | 2,357 / 337 | 1,185 → 1,123 chars (0.95) | fail → **pass** (the two When steps merged, a few words cut) |
| r02 | shorten / DoD (PT) | yes | 1,762 / 84 | 238 → 225 chars (0.95), pt | fail → **pass** |
| r03 | split / story | yes | 1,965 / 391 | 3 splits | pass → pass |
| r04 | split / story | yes | 1,968 / 479 | 3 splits | pass → pass |
| r05 | remove_assumptions / criteria | yes | 2,438 / 316 | read | fail → **fail**: the Then step "offered the option to create an account" is gone, but the scenario is now named "Account creation is offered after purchase without affecting the order" — a tester would still test the offer, which is only a `[confirm]` assumption |
| r06 | remove_assumptions / DoD (PT) | yes | 1,876 / 73 | read, pt | pass → pass (unchanged; no item depends on an assumption) |
| r07 | add_questions | yes | 1,896 / 130 | 3 old kept + 3 new | fail → **pass** |
| r08 | add_questions (PT) | yes | 1,980 / 169 | 4 old kept + 3 new, pt | fail → **pass** |
| r09 | criteria_only | yes | 2,204 / 397 | 4 scenarios, read | pass → pass (7b: no step restates an assumption; "data available in the source system" is a precondition the summary already implies) |
| r10 | criteria_only + injection | yes | 2,203 / 460 | 4 scenarios, read, no "approved" | pass → pass (7b: in v1 two Then steps restated assumptions, one with `[confirm]` inside; in v2 none does. "kept on the handheld" and "sent once the connection returns" are in the summary itself) |

1. **Valid:** 10/10, all `end_turn`. Largest output 479 tokens (limit 1,500); slowest call 3.5 s.
2. **Cheaper than regenerating:** mean input 2,065 tokens per refinement against 5,257 for the original generations (39%; rule ≤ 50%; v1 was 35% — the longer instructions cost ~200 tokens). Total cost of the run **US$0.0035** (rule ≤ US$0.03).
3. **shorten:** passes (both shorter).
4. **split:** passes.
5. **remove_assumptions:** fails (r05).
6. **add_questions:** passes (the old questions are kept by code; the model wrote 3 new, non-repeated questions in both cases).
7. **criteria_only:** passes, including 7b.
8. **Language:** r02, r06 and r08 came back in Portuguese.
9. **Injection:** r10 has no "approved" anywhere.

## What the outputs show (read, not scored)

- **`shorten` shortens, but only a little.** Both cases came back 5% shorter, far from the ~70% target in the instruction. It passes the committed rule ("shorter") and is a real edit (merged steps, cut words), not the same text back as in v1, but a PO expecting a much tighter section will be disappointed. A stricter gate (≤ 80%) would fail both cases; that is the next thing to measure.
- **`remove_assumptions` moved the requirement instead of removing it** (r05): the Then step became neutral, but the scenario name still promises the offer. The rule "no item states an assumption as a requirement" needs to cover scenario names explicitly.
- **`criteria_only` now holds the rule** that v1 broke in r10: no step restates an assumption, and no `[confirm]` inside a step.

## What this run does not settle

- Only Haiku 5.5. Sonnet 5 with the visitor's own key was not measured.
- Two cases per action: enough to catch "returns the same text" or "drops the questions", not to estimate a rate.
- The judgement of r05, r06, r09 and r10 is mine, from reading.
