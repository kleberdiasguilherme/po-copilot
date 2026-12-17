// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import { YOU_ARE_HERE } from "../status.ts";
import {
  isTooBig,
  KNOWN_FACTS_HEADING,
  reviewStage,
  splitSuggestions,
  withKnownFacts,
} from "./next-steps.ts";
import type { UserStory } from "./types.ts";

const STORY: UserStory = {
  title: "Study for the English test",
  as_a: "student",
  i_want: "to practise for my English test",
  so_that: "I feel prepared",
  assumptions: ["[confirm] The test is a specific exam", "[confirm] Web app"],
  acceptance_criteria: [],
  definition_of_done: ["Tests pass"],
  edge_cases: [],
  open_questions: ["Which test?", "When is it?"],
  out_of_scope: [],
  success_metric: { metric: "m", how_to_measure: "h" },
  size_warning: { too_big: false, reason: "" },
};

const TOO_BIG: UserStory = {
  ...STORY,
  size_warning: {
    too_big: true,
    reason: "It bundles practice, progress tracking and reminders.",
    suggested_splits: [
      "Students practise grammar exercises and see a score.",
      "  ",
      "Students see their past scores.",
      "Students get study reminders.",
      "A fourth one that is dropped.",
    ],
  },
};

test("before a story exists the block shows step 1", () => {
  assert.equal(YOU_ARE_HERE.userStory.progress.current, 1);
  assert.match(YOU_ARE_HERE.userStory.progress.label, /^Step 1 of 2/);
});

test("with a story on screen the block moves to step 2: review", () => {
  const stage = reviewStage(STORY);

  assert.equal(stage.progress.current, 2);
  assert.equal(stage.progress.label, "Step 2 of 2: review");
  assert.equal(
    stage.nextStep,
    "Confirm the 2 assumptions and answer the open questions, then copy the story.",
  );
  assert.equal(stage.why, "Unconfirmed assumptions become wrong requirements.");
  assert.match(stage.doneWhen, /every \[confirm\] is confirmed or corrected/i);
});

test("the next step counts assumptions in the singular and drops what is empty", () => {
  const one = reviewStage({ ...STORY, assumptions: ["[confirm] x"], open_questions: [] });
  assert.equal(one.nextStep, "Confirm the 1 assumption, then copy the story.");

  const questionsOnly = reviewStage({ ...STORY, assumptions: [] });
  assert.equal(questionsOnly.nextStep, "Answer the open questions, then copy the story.");

  const nothing = reviewStage({ ...STORY, assumptions: [], open_questions: [] });
  assert.equal(nothing.nextStep, "Review the acceptance criteria, then copy the story.");
});

test("the split item appears only with a size warning", () => {
  assert.equal(isTooBig(STORY), false);
  assert.deepEqual(splitSuggestions(STORY), []);
  assert.equal(isTooBig(TOO_BIG), true);
});

test("a flag without a reason is not treated as a warning", () => {
  assert.equal(isTooBig({ ...STORY, size_warning: { too_big: true, reason: " " } }), false);
});

test("split suggestions are trimmed, non-empty and at most 3", () => {
  assert.deepEqual(splitSuggestions(TOO_BIG), [
    "Students practise grammar exercises and see a score.",
    "Students see their past scores.",
    "Students get study reminders.",
  ]);
});

test("a v2 story (no suggested_splits) warns without suggestions", () => {
  const v2 = { ...STORY, size_warning: { too_big: true, reason: "Two stories." } };
  assert.equal(isTooBig(v2), true);
  assert.deepEqual(splitSuggestions(v2), []);
});

test("answering open questions appends one Known facts line per question", () => {
  assert.equal(
    withKnownFacts("estudar para teste de ingles  ", STORY.open_questions),
    `estudar para teste de ingles\n\n${KNOWN_FACTS_HEADING}\n- Which test? → \n- When is it? → `,
  );
});

test("the Known facts block is added once and not without questions", () => {
  const once = withKnownFacts("A problem description", STORY.open_questions);
  assert.equal(withKnownFacts(once, STORY.open_questions), once);
  assert.equal(withKnownFacts("A problem description", []), "A problem description");
});
