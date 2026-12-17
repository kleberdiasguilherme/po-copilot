// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import { isSavedGeneration, isUserStory, type SavedGeneration } from "./saved.ts";
import type { UserStory } from "./types";
import {
  compareStories,
  defaultPair,
  diffLines,
  latestVersion,
  MAX_LOCAL_VERSIONS,
  parseVersions,
  versionLabel,
  versionsOf,
  withVersion,
} from "./versions.ts";

const STORY: UserStory = {
  title: "Export filtered report as CSV",
  as_a: "sales manager",
  i_want: "to export the filtered report",
  so_that: "finance gets the numbers",
  assumptions: ["[confirm] CSV is enough"],
  acceptance_criteria: [
    { scenario: "Export", given: ["a filter"], when: ["I export"], then: ["a file downloads"] },
  ],
  definition_of_done: ["Tested", "Reviewed"],
  edge_cases: [],
  open_questions: ["Which columns?"],
  out_of_scope: [],
  success_metric: { metric: "Exports", how_to_measure: "Count them" },
  size_warning: { too_big: false, reason: "" },
};

const SAVED: SavedGeneration = {
  generationId: "a".repeat(32),
  promptVersion: "user_story_v3",
  createdAt: "2026-12-17T10:00:00.000Z",
  input: "Sales managers re-type the report.",
  story: STORY,
};

const NOW = new Date("2026-12-17T11:00:00.000Z");

test("each change appends a numbered version with author, action and section", () => {
  const v1 = withVersion(SAVED, "ai", "generate", null, NOW);
  const edited = { ...v1, story: { ...STORY, definition_of_done: ["Tested"] } };
  const v2 = withVersion(edited, "user", "edit", "definition_of_done", NOW);
  const versions = versionsOf(v2);
  assert.deepEqual(
    versions.map((v) => [v.number, v.author, v.action, v.section]),
    [
      [1, "ai", "generate", null],
      [2, "user", "edit", "definition_of_done"],
    ],
  );
  assert.deepEqual(versions[0].story, STORY);
  assert.deepEqual(versions[1].story.definition_of_done, ["Tested"]);
  assert.equal(latestVersion(v2)?.number, 2);
  assert.equal(versionLabel(versions[1]), "v2 · You · Edited (definition of done)");
  assert.equal(versionLabel(versions[0]), "v1 · AI · Generated");
});

test("only the newest versions are kept, numbers keep counting", () => {
  let saved = SAVED;
  for (let i = 0; i < MAX_LOCAL_VERSIONS + 3; i++) {
    saved = withVersion(saved, "user", "edit", "story", NOW);
  }
  const numbers = versionsOf(saved).map((v) => v.number);
  assert.equal(numbers.length, MAX_LOCAL_VERSIONS);
  assert.equal(numbers[0], 4);
  assert.equal(numbers.at(-1), MAX_LOCAL_VERSIONS + 3);
});

test("a story saved before versions has none, and stays valid", () => {
  assert.deepEqual(versionsOf(SAVED), []);
  assert.equal(latestVersion(SAVED), null);
  assert.ok(isSavedGeneration(SAVED));
  assert.ok(isSavedGeneration(withVersion(SAVED, "ai", "generate", null, NOW)));
  assert.ok(!isSavedGeneration({ ...SAVED, versions: [{ number: 1, story: { title: 1 } }] }));
});

test("diffLines marks removed lines on the left and added lines on the right", () => {
  const { before, after } = diffLines(["a", "b", "c"], ["a", "c", "d"]);
  assert.deepEqual(before, [
    { text: "a", kind: "same" },
    { text: "b", kind: "removed" },
    { text: "c", kind: "same" },
  ]);
  assert.deepEqual(after, [
    { text: "a", kind: "same" },
    { text: "c", kind: "same" },
    { text: "d", kind: "added" },
  ]);
});

// Gherkin US-058, "Comparar duas versoes": so as secoes que mudaram.
test("compareStories highlights only the sections that changed", () => {
  const after: UserStory = {
    ...STORY,
    acceptance_criteria: [
      { scenario: "Export", given: ["a filter"], when: ["I export"], then: ["a CSV downloads"] },
    ],
  };
  const diffs = compareStories(STORY, after);
  const changed = diffs.filter((d) => d.changed).map((d) => d.section);
  assert.deepEqual(changed, ["acceptance_criteria"]);
  const criteria = diffs.find((d) => d.section === "acceptance_criteria");
  assert.ok(criteria);
  assert.deepEqual(
    criteria.before.filter((l) => l.kind === "removed").map((l) => l.text),
    ["Then a file downloads"],
  );
  assert.deepEqual(
    criteria.after.filter((l) => l.kind === "added").map((l) => l.text),
    ["Then a CSV downloads"],
  );
  // Secoes vazias nas duas versoes nem aparecem.
  assert.ok(!diffs.some((d) => d.section === "edge_cases"));
  assert.ok(!diffs.some((d) => d.section === "size_warning"));
});

test("a split shows up in the size section", () => {
  const split: UserStory = {
    ...STORY,
    size_warning: {
      too_big: true,
      reason: "Two capabilities",
      split_suggestion: [{ title: "Filter", reason: "Alone", description: "x" }],
    },
  };
  const size = compareStories(STORY, split).find((d) => d.section === "size_warning");
  assert.ok(size?.changed);
  assert.deepEqual(
    size.after.map((l) => l.text),
    ["Too big: Two capabilities", "Split: Filter — Alone"],
  );
});

test("defaultPair compares the last two versions", () => {
  let saved = withVersion(SAVED, "ai", "generate", null, NOW);
  assert.equal(defaultPair(versionsOf(saved)), null);
  saved = withVersion(saved, "user", "edit", "story", NOW);
  saved = withVersion(saved, "ai", "shorten", "story", NOW);
  assert.deepEqual(defaultPair(versionsOf(saved)), [2, 3]);
});

test("parseVersions keeps the valid ones from the workspace, in order", () => {
  const parsed = parseVersions(
    [
      { number: 2, author: "ai", action: "criteria_only", section: "acceptance_criteria", story: STORY, created_at: "t2" },
      { number: 1, author: "ai", action: "generate", section: null, story: STORY, created_at: "t1" },
      { number: 3, author: "robot", action: "edit", section: null, story: STORY },
      { number: 4, author: "user", action: "edit", section: "problem_and_evidence", story: STORY },
      { number: 5, author: "user", action: "edit", section: "story", story: { title: "x" } },
    ],
    isUserStory,
  );
  assert.deepEqual(
    parsed.map((v) => [v.number, v.action, v.createdAt]),
    [
      [1, "generate", "t1"],
      [2, "criteria_only", "t2"],
    ],
  );
  assert.deepEqual(parseVersions(null, isUserStory), []);
});
