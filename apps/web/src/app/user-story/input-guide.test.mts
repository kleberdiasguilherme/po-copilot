// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  descriptionError,
  INPUT_EXAMPLES,
  historyStorageLabel,
  inputNotes,
  PLACEHOLDER,
} from "./input-guide.ts";
import { DESCRIPTION_MAX, DESCRIPTION_MIN } from "./types.ts";

test("there are three examples with distinct labels", () => {
  assert.equal(INPUT_EXAMPLES.length, 3);
  assert.equal(new Set(INPUT_EXAMPLES.map((e) => e.label)).size, 3);
});

test("every example is a valid description on its own", () => {
  for (const example of INPUT_EXAMPLES) {
    assert.equal(descriptionError(example.text), null, example.label);
    assert.ok(example.text.length <= DESCRIPTION_MAX);
  }
});

test("the examples cover platform context and a constraint", () => {
  assert.match(INPUT_EXAMPLES[1].text, /iOS|Android|web|mobile/i);
  assert.match(INPUT_EXAMPLES[2].text, /constraint/i);
});

test("the placeholder teaches problem, who, when and constraint", () => {
  for (const part of ["Problem:", "Who:", "When:", "Constraint:"]) {
    assert.ok(PLACEHOLDER.includes(part), part);
  }
});

test("five characters explain the 10-character minimum", () => {
  const message = descriptionError("short");
  assert.ok(message);
  assert.match(message, new RegExp(`${DESCRIPTION_MIN} characters`));
  assert.match(message, /You have 5/);
});

test("surrounding whitespace does not count towards the minimum", () => {
  assert.ok(descriptionError("   abc      "));
  assert.equal(descriptionError("  ".repeat(3) + "a".repeat(DESCRIPTION_MIN)), null);
});

test("empty input is explained too", () => {
  assert.match(descriptionError("") ?? "", /You have 0/);
});

test("over the maximum is explained", () => {
  assert.match(descriptionError("a".repeat(DESCRIPTION_MAX + 1)) ?? "", /4,000/);
  assert.equal(descriptionError("a".repeat(DESCRIPTION_MAX)), null);
});

test("the microcopy states the privacy facts and the AI caveat", () => {
  for (const hasWorkspace of [false, true]) {
    const notes = inputNotes(hasWorkspace);
    assert.equal(notes[0], "Don't paste confidential data.");
    assert.equal(notes[2], "AI output — review before using.");
    assert.match(notes[1], /sent to Anthropic/);
  }
});

test("without a workspace nothing claims to be stored by PO Copilot (review 20/12)", () => {
  assert.match(inputNotes(false)[1], /only in this browser/);
  assert.match(inputNotes(false)[1], /does not store/);
  assert.match(historyStorageLabel(false), /only in this browser/);
});

test("with a workspace the notes say it is stored there, and for how long (review 20/12)", () => {
  const note = inputNotes(true)[1];
  assert.doesNotMatch(note, /not stored|does not store|only in this browser/);
  assert.match(note, /your workspace/);
  assert.match(note, /7 days without use/);
  assert.doesNotMatch(historyStorageLabel(true), /only/);
  assert.match(historyStorageLabel(true), /workspace/);
});
