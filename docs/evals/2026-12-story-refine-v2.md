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

## Result

_(filled in after the run)_
