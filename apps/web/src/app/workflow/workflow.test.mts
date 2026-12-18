// Roda com `npm test`. O fluxo "Pacote de refinamento" (US-080): a ordem dos
// passos, a versao aprovada no passo seguinte, a edicao dos criterios e o custo.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canStart,
  contextDecision,
  criterionToText,
  editedSections,
  horizonBody,
  parsePriority,
  parseStart,
  priorityBody,
  storyBody,
  textToCriterion,
  usageLine,
  valuesError,
  type Passage,
  type PriorityResult,
  type Story,
  type Usage,
} from "./workflow.ts";

const STORY: Story = {
  title: "Faster refunds",
  as_a: "customer",
  i_want: "my refund in a week",
  so_that: "I trust the store",
  assumptions: ["[confirm] Refunds go to the original card"],
  acceptance_criteria: [
    { scenario: "Refund issued", given: ["a cancelled order"], when: ["support approves"], then: ["the refund is sent", "the customer is notified"] },
    { scenario: "Refund late", given: ["a refund older than 7 days"], when: ["the job runs"], then: ["support is alerted"] },
  ],
  definition_of_done: ["Deployed"],
};

const USAGE: Usage = {
  mode: "demo",
  model: "claude-haiku-5-5",
  model_calls: 2,
  max_model_calls: 4,
  input_tokens: 2000,
  output_tokens: 1000,
  estimated_cost_usd: 0.0045,
  counted_in_demo_quota: true,
};

const P = (id: string): Passage => ({
  chunk_id: id,
  document_id: "d",
  document_title: "Doc",
  position: 0,
  text: "t",
  similarity: 0.8,
});

test("nothing advances without approval: each step waits for the previous decision", () => {
  assert.equal(canStart("context", {}), true);
  assert.equal(canStart("story", {}), false);
  assert.equal(canStart("story", { context: "discarded" }), true);
  assert.equal(canStart("priority", { context: "approved" }), false);
  assert.equal(canStart("priority", { context: "approved", story: "edited" }), true);
  assert.equal(canStart("horizon", { context: "approved", story: "approved" }), false);
});

test("the context decision follows what the user kept", () => {
  const found = [P("a"), P("b")];
  assert.equal(contextDecision(["a", "b"], found), "approved");
  assert.equal(contextDecision(["b"], found), "edited");
  assert.equal(contextDecision([], found), "discarded");
  assert.deepEqual(storyBody(["b", "a", "zzz"], found), { passage_ids: ["a", "b"] });
});

test("the prioritization step receives the edited story, not the generated one", () => {
  const edited = structuredClone(STORY);
  edited.acceptance_criteria[0].then = ["EDITED ONE"];
  edited.acceptance_criteria[1].when = ["EDITED TWO"];
  const body = priorityBody(STORY, edited);
  assert.equal(body.story, edited);
  assert.deepEqual(body.edited_sections, ["acceptance_criteria"]);
  assert.match(JSON.stringify(body), /EDITED ONE/);
  assert.doesNotMatch(JSON.stringify(body), /the refund is sent/);
  // Aprovado sem editar: a gerada, sem secoes editadas.
  assert.deepEqual(priorityBody(STORY, null), { story: STORY, edited_sections: [] });
});

test("edited sections list only what changed", () => {
  assert.deepEqual(editedSections(STORY, { ...STORY, title: "Other" }), ["story"]);
  assert.deepEqual(editedSections(STORY, structuredClone(STORY)), []);
});

test("a criterion round-trips through its editable text", () => {
  const c = STORY.acceptance_criteria[0];
  const text = criterionToText(c);
  assert.equal(
    text,
    "Scenario: Refund issued\nGiven a cancelled order\nWhen support approves\nThen the refund is sent\nAnd the customer is notified",
  );
  assert.deepEqual(textToCriterion(text), c);
  assert.equal(textToCriterion("Scenario: x\nGiven a\nThen b"), null, "a When is required");
  assert.equal(textToCriterion("Given a\nWhen b\nThen c"), null, "a scenario name is required");
  assert.equal(textToCriterion("Scenario: x\nGiven a\nWhen b\nThen c\nsomething else"), null);
});

const SUGGESTED: PriorityResult = {
  reach: { value: 800, reason: "r", valid: true },
  impact: { value: 2, reason: "i", valid: true },
  confidence: { value: 140, reason: "c", valid: false },
  usage: USAGE,
};

test("the approved values record what the user changed from the suggestion", () => {
  const values = { reach: 800, impact: 3, confidence: 70, effort: 2 };
  assert.deepEqual(horizonBody(SUGGESTED, values, false), {
    values,
    edited_fields: ["impact", "confidence", "effort"],
    discarded_suggestion: false,
  });
  assert.deepEqual(horizonBody(SUGGESTED, values, true).edited_fields, []);
  assert.equal(horizonBody(SUGGESTED, values, true).discarded_suggestion, true);
});

test("values follow the backlog scales", () => {
  assert.equal(valuesError({ reach: 10, impact: 2, confidence: 50, effort: 1 }), null);
  assert.match(valuesError({ reach: 10, impact: 1.5, confidence: 50, effort: 1 }) ?? "", /Impact/);
  assert.match(valuesError({ reach: 10, impact: 2, confidence: 50 }) ?? "", /Effort/);
  assert.match(valuesError({ reach: 10, impact: 2, confidence: 150, effort: 1 }) ?? "", /Confidence/);
});

test("the cost line shows calls, tokens, cost and the mode", () => {
  assert.equal(
    usageLine(USAGE),
    "2 of 4 model calls · 3,000 tokens · ~US$0.0045 · free demo — this workflow counts as 1 generation",
  );
  assert.match(usageLine({ ...USAGE, mode: "byok", counted_in_demo_quota: false }), /your own Anthropic key/);
  assert.match(usageLine({ ...USAGE, model_calls: 0, input_tokens: 0, output_tokens: 0, estimated_cost_usd: 0, counted_in_demo_quota: false }), /0 of 4 model calls · 0 tokens · US\$0 · free demo — counts as 1 generation at the first model call/);
});

test("responses are parsed defensively", () => {
  assert.equal(parseStart({ run_id: "r" }), null);
  const start = parseStart({ run_id: "r", passages: [P("a")], retrieved: 3, searched: true, usage: USAGE });
  assert.equal(start?.passages.length, 1);
  assert.equal(parsePriority({ reach: {}, usage: USAGE }), null);
  assert.equal(parsePriority({ ...SUGGESTED })?.confidence.valid, false);
});
