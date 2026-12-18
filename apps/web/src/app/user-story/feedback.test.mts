// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import { FEEDBACK_REASONS, feedbackPayload } from "./feedback.ts";

const GENERATION = { generationId: "0123456789abcdef0123456789abcdef", promptVersion: "user_story_v2" };

test("a not-useful vote carries the reason, version and generation id", () => {
  assert.deepEqual(feedbackPayload(GENERATION, "not_useful", ["invented_requirement"]), {
    generation_id: GENERATION.generationId,
    prompt_version: "user_story_v2",
    vote: "not_useful",
    reasons: ["invented_requirement"],
  });
});

test("the payload has only metadata keys, never text", () => {
  const generation = {
    ...GENERATION,
    input: "secret description",
    story: { title: "secret story" },
  };

  const payload = feedbackPayload(generation, "not_useful", ["other"]);

  assert.deepEqual(Object.keys(payload).sort(), [
    "generation_id",
    "prompt_version",
    "reasons",
    "vote",
  ]);
  assert.ok(!JSON.stringify(payload).includes("secret"));
});

test("the description goes only with consent, and only on a not-useful vote", () => {
  const generation = { ...GENERATION, input: "  Customers forget their cart.  " };

  assert.equal(feedbackPayload(generation, "not_useful", [], false).example_text, undefined);
  assert.equal(feedbackPayload(generation, "useful", [], true).example_text, undefined);
  assert.equal(feedbackPayload(generation, "useful", [], true).allow_example_use, undefined);

  const consented = feedbackPayload(generation, "not_useful", ["other"], true);
  assert.equal(consented.allow_example_use, true);
  assert.equal(consented.example_text, "Customers forget their cart.");
});

test("the consented description is capped at the API limit", () => {
  const generation = { ...GENERATION, input: "x".repeat(5000) };
  assert.equal(feedbackPayload(generation, "not_useful", [], true).example_text?.length, 4000);
});

test("a useful vote sends no reasons", () => {
  assert.deepEqual(feedbackPayload(GENERATION, "useful", ["too_big"]).reasons, []);
});

test("reasons go in list order, without repeats", () => {
  const payload = feedbackPayload(GENERATION, "not_useful", ["other", "too_big", "other"]);

  assert.deepEqual(payload.reasons, ["too_big", "other"]);
});

test("the five quick reasons are offered", () => {
  assert.deepEqual(
    FEEDBACK_REASONS.map((r) => r.value),
    ["invented_requirement", "vague_criteria", "too_big", "wrong_language", "other"],
  );
});
