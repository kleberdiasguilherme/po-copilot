// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  applyDraft,
  criteriaToText,
  EDITABLE_SECTIONS,
  editedSections,
  isEdited,
  linesToItems,
  parseCriteria,
  protectEdits,
  saveEdit,
  sectionDraft,
  type EditableSection,
} from "./edits.ts";
import type { SavedGeneration } from "./saved.ts";
import type { UserStory } from "./types";

const STORY: UserStory = {
  title: "Guest checkout",
  as_a: "first-time shopper",
  i_want: "to pay without creating an account",
  so_that: "I finish the purchase quickly",
  problem_and_evidence: [
    {
      claim: "Shoppers stop at the account step",
      kind: "evidence",
      citation: { source_id: "S1", quote: "7 of 12 participants stopped" },
    },
  ],
  assumptions: ["[confirm] Card payments only"],
  acceptance_criteria: [
    {
      scenario: "Pay as guest",
      given: ["a cart with one item", "I am not logged in"],
      when: ["I choose guest checkout"],
      then: ["I can pay with only an e-mail"],
    },
    {
      scenario: "Offer an account after paying",
      given: ["a finished guest order"],
      when: ["the confirmation page opens"],
      then: ["it offers to save the details"],
    },
  ],
  definition_of_done: ["Tested on mobile", "Analytics event added"],
  edge_cases: ["E-mail already has an account"],
  open_questions: ["Do we keep guest orders for returns?"],
  out_of_scope: ["Social login"],
  success_metric: {
    metric: "Checkout completion rises to ≥ [confirm] 70% within [confirm] 4 weeks",
    how_to_measure: "Funnel in analytics",
    baseline: null,
  },
  size_warning: { too_big: false, reason: "", split_suggestion: [] },
};

function saved(overrides: Partial<SavedGeneration> = {}): SavedGeneration {
  return {
    generationId: "a".repeat(32),
    promptVersion: "user_story_v3",
    createdAt: "2026-12-17T10:00:00.000Z",
    input: "Shoppers abandon checkout at the account step.",
    story: STORY,
    ...overrides,
  };
}

function edit(
  base: SavedGeneration,
  section: EditableSection,
  change: (draft: Record<string, string>) => Record<string, string>,
): SavedGeneration {
  const result = applyDraft(base.story, section, change(sectionDraft(base.story, section)));
  assert.ok("story" in result, "error" in result ? result.error : "");
  return saveEdit(base, section, result.story, new Date("2026-12-17T11:00:00.000Z"));
}

// Gherkin US-056, "Editar uma secao": so o DoD muda, e fica marcado.
test("editing the definition of done changes only it and marks it edited by you", () => {
  const before = saved();
  const after = edit(before, "definition_of_done", () => ({
    items: "- Reviewed by the PO\n\n* Deployed behind a flag\n",
  }));
  assert.deepEqual(after.story.definition_of_done, ["Reviewed by the PO", "Deployed behind a flag"]);
  assert.deepEqual(after.edited, ["definition_of_done"]);
  assert.equal(after.updatedAt, "2026-12-17T11:00:00.000Z");
  for (const key of Object.keys(STORY) as (keyof UserStory)[]) {
    if (key !== "definition_of_done") assert.deepEqual(after.story[key], before.story[key], key);
  }
  assert.ok(isEdited(after, "definition_of_done"));
  assert.ok(!isEdited(after, "acceptance_criteria"));
});

test("saving without a change does not mark the section", () => {
  const before = saved();
  for (const section of EDITABLE_SECTIONS) {
    const after = edit(before, section, (draft) => draft);
    assert.equal(after, before, section);
  }
});

test("every section round-trips through its draft unchanged", () => {
  for (const section of EDITABLE_SECTIONS) {
    const result = applyDraft(STORY, section, sectionDraft(STORY, section));
    assert.ok("story" in result, section);
    assert.deepEqual(result.story, STORY, section);
  }
});

test("edits accumulate, in screen order, without repeats", () => {
  let current = edit(saved(), "success_metric", (d) => ({ ...d, baseline: "52%" }));
  current = edit(current, "story", (d) => ({ ...d, title: "Guest checkout v2" }));
  current = edit(current, "success_metric", (d) => ({ ...d, baseline: "55%" }));
  assert.deepEqual(current.edited, ["story", "success_metric"]);
  assert.equal(current.story.success_metric.baseline, "55%");
});

// Gherkin US-056, "IA nao sobrescreve edicao".
test("an AI refinement keeps the edited criteria unless the user confirms replacing them", () => {
  const current = edit(saved(), "acceptance_criteria", (d) => ({
    text: d.text.replace("Pay as guest", "Pay as guest (PO wording)"),
  }));
  const shortened: UserStory = {
    ...STORY,
    title: "Guest checkout (short)",
    acceptance_criteria: [STORY.acceptance_criteria[0]],
    definition_of_done: ["Tested"],
  };
  const kept = protectEdits(current, shortened);
  assert.deepEqual(kept.kept, ["acceptance_criteria"]);
  assert.equal(kept.story.acceptance_criteria[0].scenario, "Pay as guest (PO wording)");
  assert.equal(kept.story.acceptance_criteria.length, 2);
  assert.equal(kept.story.title, "Guest checkout (short)");
  assert.deepEqual(kept.story.definition_of_done, ["Tested"]);

  const replaced = protectEdits(current, shortened, ["acceptance_criteria"]);
  assert.deepEqual(replaced.kept, []);
  assert.deepEqual(replaced.story.acceptance_criteria, shortened.acceptance_criteria);
});

test("protecting the story section keeps the title and the whole statement", () => {
  const current = edit(saved(), "story", (d) => ({ ...d, as_a: "returning shopper" }));
  const incoming = { ...STORY, title: "New", as_a: "anyone", so_that: "new benefit" };
  const { story } = protectEdits(current, incoming);
  assert.equal(story.title, STORY.title);
  assert.equal(story.as_a, "returning shopper");
  assert.equal(story.so_that, STORY.so_that);
});

test("the story section needs every part", () => {
  const result = applyDraft(STORY, "story", { ...sectionDraft(STORY, "story"), i_want: "  " });
  assert.deepEqual(result, { error: "I want cannot be empty." });
});

test("assumptions keep the [confirm] mark, added once", () => {
  const result = applyDraft(STORY, "assumptions", {
    items: "[confirm] Card payments only\nShipping to Brazil only\n[CONFIRM] VAT included",
  });
  assert.ok("story" in result);
  assert.deepEqual(result.story.assumptions, [
    "[confirm] Card payments only",
    "[confirm] Shipping to Brazil only",
    "[confirm] VAT included",
  ]);
});

test("an emptied list is allowed, except the definition of done", () => {
  const questions = applyDraft(STORY, "open_questions", { items: "\n \n" });
  assert.ok("story" in questions);
  assert.deepEqual(questions.story.open_questions, []);
  const done = applyDraft(STORY, "definition_of_done", { items: "" });
  assert.ok("error" in done);
});

test("an empty baseline is null on a v3 story and absent on an older one", () => {
  const v3 = applyDraft(STORY, "success_metric", { metric: "M", how_to_measure: "H", baseline: "" });
  assert.ok("story" in v3);
  assert.equal(v3.story.success_metric.baseline, null);
  const old: UserStory = { ...STORY, success_metric: { metric: "M", how_to_measure: "H" } };
  const older = applyDraft(old, "success_metric", { metric: "M2", how_to_measure: "H", baseline: "" });
  assert.ok("story" in older);
  assert.equal("baseline" in older.story.success_metric, false);
  assert.ok("error" in applyDraft(STORY, "success_metric", { metric: " ", how_to_measure: "", baseline: "" }));
});

test("criteria text round-trips, with And for repeated steps", () => {
  const text = criteriaToText(STORY.acceptance_criteria);
  assert.match(text, /^Scenario: Pay as guest\nGiven a cart with one item\nAnd I am not logged in\n/);
  assert.deepEqual(parseCriteria(text), { criteria: STORY.acceptance_criteria });
});

test("criteria parsing accepts lower case, But and extra blank lines", () => {
  const parsed = parseCriteria(
    "scenario: Refund\n\ngiven an order\nbut it shipped\nwhen I ask\nthen I see the rules\n",
  );
  assert.deepEqual(parsed, {
    criteria: [
      { scenario: "Refund", given: ["an order", "it shipped"], when: ["I ask"], then: ["I see the rules"] },
    ],
  });
});

test("criteria parsing explains what is missing", () => {
  assert.deepEqual(parseCriteria(""), { error: "Keep at least one scenario." });
  assert.deepEqual(parseCriteria("Given x"), { error: 'Start with a line "Scenario: <name>".' });
  assert.deepEqual(parseCriteria("Scenario: A\nGiven x\nThen y"), {
    error: 'Scenario "A" needs at least one When line.',
  });
  assert.deepEqual(parseCriteria("Scenario: A\nAnd x"), {
    error: '"And" needs a Given, When or Then before it, in "A".',
  });
  const stray = parseCriteria("Scenario: A\nGiven x\nWhen y\nThen z\nsomething else");
  assert.ok("error" in stray && stray.error.includes("something else"));
  assert.deepEqual(parseCriteria("Scenario:\nGiven x\nWhen y\nThen z"), {
    error: 'Every scenario needs a name after "Scenario:".',
  });
});

test("list lines drop bullets and numbering", () => {
  assert.deepEqual(linesToItems("1. one\n2) two\n• three\n-not a bullet"), [
    "one",
    "two",
    "three",
    "-not a bullet",
  ]);
});

test("edited sections from storage are filtered to known ones", () => {
  const raw = { edited: ["success_metric", "nope", "story"] as unknown as EditableSection[] };
  assert.deepEqual(editedSections(raw), ["story", "success_metric"]);
  assert.deepEqual(editedSections({}), []);
});
