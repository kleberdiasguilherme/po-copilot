// Story v3 com evidencia (F2-S2, US-055): rotulos das fontes, resumo, Markdown
// e os recortes clicaveis com titulo e motivo.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  citationLabel,
  claimMarkdown,
  evidenceSummary,
  evidenceSummaryText,
  sourceIndex,
} from "./evidence.ts";
import { sectionMarkdown, toJson, toMarkdown } from "./format.ts";
import { reviewStage, splitOptions, splitSuggestions } from "./next-steps.ts";
import type { ProblemClaim, UserStory } from "./types.ts";

const CLAIMS: ProblemClaim[] = [
  {
    claim: "Password reset is the biggest reason for tickets",
    kind: "evidence",
    citation: { source_id: "S1", quote: "30% of tickets are about password reset" },
  },
  {
    claim: "Customers open tickets to reset their password",
    kind: "evidence",
    citation: { source_id: "description", quote: "open support tickets" },
  },
  { claim: "[confirm] Customers churn while waiting", kind: "assumption", citation: null },
];

const STORY: UserStory = {
  title: "Self-service password reset",
  as_a: "customer",
  i_want: "to reset my password myself",
  so_that: "I get back in without a ticket",
  problem_and_evidence: CLAIMS,
  assumptions: ["[confirm] Customers churn while waiting"],
  acceptance_criteria: [
    { scenario: "Reset", given: ["a locked-out customer"], when: ["they reset"], then: ["they log in"] },
  ],
  definition_of_done: ["Tests cover the reset"],
  edge_cases: [],
  open_questions: [],
  out_of_scope: [],
  success_metric: {
    metric: "Reset tickets drop to ≤ [confirm] 10% within [confirm] 8 weeks",
    how_to_measure: "Share of tickets tagged as password reset",
    baseline: "30% of tickets (S1)",
  },
  size_warning: { too_big: false, reason: "", split_suggestion: [] },
};

const SOURCES = [{ document_title: "Ticket analysis" }];

test("source ids map to the passages of the done event", () => {
  assert.equal(sourceIndex("S1"), 0);
  assert.equal(sourceIndex(" s12 "), 11);
  assert.equal(sourceIndex("S0"), null);
  assert.equal(sourceIndex("description"), null);
});

test("the label names the document when the passages are on screen", () => {
  const s1 = CLAIMS[0].citation!;
  assert.equal(citationLabel(s1, SOURCES), "[S1] Ticket analysis");
  assert.equal(citationLabel(s1, null), "[S1]");
  assert.equal(citationLabel({ source_id: "S4", quote: "x" }, SOURCES), "[S4]");
  assert.equal(citationLabel(CLAIMS[1].citation!, SOURCES), "Your description");
});

test("the summary counts documents, description and claims to confirm", () => {
  const summary = evidenceSummary(STORY);
  assert.deepEqual(summary, { evidence: 2, fromSources: 1, assumptions: 1 });
  assert.equal(
    evidenceSummaryText(summary),
    "1 backed by your documents, 1 by your description, 1 to confirm",
  );
  assert.deepEqual(evidenceSummary({}), { evidence: 0, fromSources: 0, assumptions: 0 });
});

test("evidence without a citation is never counted as evidence", () => {
  const odd = { problem_and_evidence: [{ claim: "x", kind: "evidence", citation: null }] };
  assert.deepEqual(evidenceSummary(odd as Pick<UserStory, "problem_and_evidence">), {
    evidence: 0,
    fromSources: 0,
    assumptions: 1,
  });
});

test("claim markdown keeps the quote and the [confirm] marker", () => {
  assert.equal(
    claimMarkdown(CLAIMS[0], SOURCES),
    '- Password reset is the biggest reason for tickets — [S1] Ticket analysis: "30% of tickets are about password reset"',
  );
  assert.equal(claimMarkdown(CLAIMS[2]), "- [confirm] Customers churn while waiting");
});

test("the markdown opens with the problem and shows the baseline", () => {
  const markdown = toMarkdown(STORY);
  assert.ok(markdown.indexOf("## Problem and evidence") < markdown.indexOf("## Assumptions"));
  assert.ok(markdown.includes('[S1]: "30% of tickets are about password reset"'));
  assert.ok(sectionMarkdown(STORY, "success_metric").includes("- **Baseline:** 30% of tickets (S1)"));
});

test("a story saved before v3 has no problem section in the markdown", () => {
  const older: UserStory = { ...STORY, problem_and_evidence: undefined };
  assert.equal(sectionMarkdown(older, "problem_and_evidence"), "");
  assert.ok(!toMarkdown(older).includes("Problem and evidence"));
});

test("json keeps the v3 fields in schema order", () => {
  const json = JSON.parse(toJson(STORY));
  assert.deepEqual(Object.keys(json).slice(0, 6), [
    "title",
    "as_a",
    "i_want",
    "so_that",
    "problem_and_evidence",
    "assumptions",
  ]);
  assert.equal(json.problem_and_evidence[2].citation, null);
  assert.equal(json.success_metric.baseline, "30% of tickets (S1)");
  assert.deepEqual(json.size_warning.split_suggestion, []);
});

test("v3 split suggestions are clickable with title and reason", () => {
  const big: UserStory = {
    ...STORY,
    size_warning: {
      too_big: true,
      reason: "It bundles stock, orders and payments.",
      split_suggestion: [
        { title: "Stock sync", reason: "Most cited pain.", description: "Keep stock in sync." },
        { title: "Empty", reason: "", description: "  " },
        { title: "Card payments", reason: "", description: "Take card payments online." },
      ],
    },
  };
  assert.deepEqual(splitOptions(big), [
    { text: "Keep stock in sync.", title: "Stock sync", reason: "Most cited pain." },
    { text: "Take card payments online.", title: "Card payments", reason: undefined },
  ]);
  assert.deepEqual(splitSuggestions(big), ["Keep stock in sync.", "Take card payments online."]);
  assert.deepEqual(splitOptions(STORY), []);
});

test("downgraded claims count in the assumptions to confirm", () => {
  assert.match(reviewStage(STORY).nextStep, /^Confirm the 1 assumption/);
});
