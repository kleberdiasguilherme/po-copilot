// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).
// F4-S1 (US-065): itens de backlog com proveniencia por campo.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  EMPTY_FORM,
  backlogFromOpportunityHref,
  backlogFromStoryHref,
  canSuggest,
  createBody,
  suggestionNote,
  unconfirmedSuggestions,
  evidenceSummary,
  fieldNote,
  formFromItem,
  formToFields,
  importErrors,
  importNote,
  incomingFromSearch,
  incomingNote,
  incomingUrl,
  missingRice,
  parseBacklogList,
  parseItemResponse,
  parseNumber,
  patchBody,
  type BacklogItem,
} from "./backlog.ts";

const ITEM: BacklogItem = {
  item_id: "11111111-1111-4111-8111-111111111111",
  external_id: "B-1",
  title: "Faster dashboard",
  description: "",
  reach: 800,
  impact: 2,
  confidence: null,
  effort: 2,
  business_value: null,
  time_criticality: null,
  risk_reduction: null,
  risk: null,
  dependencies: [],
  estimated_cost: null,
  evidence: [
    { kind: "opportunity", ref: "o1", label: "Opportunity: x" },
    { kind: "feedback", ref: "f1", label: "Feedback FB-1" },
    { kind: "feedback", ref: "f2", label: "Feedback FB-2" },
    { kind: "url", ref: "https://example.com/a", label: "https://example.com/a" },
  ],
  status: "new",
  provenance: { title: "imported", reach: "imported", impact: "imported", effort: "human", evidence: "imported" },
  suggestions: {},
  horizon: null,
  objective_id: null,
  metric_id: null,
  objective_title: null,
  metric_name: null,
  story: null,
  story_linked: false,
  opportunity: null,
  opportunity_linked: false,
};

test("parses the list and the item response from the API", () => {
  const list = parseBacklogList({ items: [ITEM], scales: {} });
  assert.equal(list?.length, 1);
  assert.equal(list?.[0].title, "Faster dashboard");
  assert.equal(parseBacklogList({ items: [{ title: 1 }] }), null);
  assert.equal(parseItemResponse({ item: ITEM, created: false })?.created, false);
  assert.equal(parseItemResponse({ item: ITEM })?.created, true);
});

test("numbers accept a decimal comma and a percent sign", () => {
  assert.equal(parseNumber("1,5"), 1.5);
  assert.equal(parseNumber("80%"), 80);
  assert.equal(parseNumber("  "), null);
  assert.equal(parseNumber("abc"), "invalid");
});

test("the form is checked against the same scales as the API", () => {
  assert.equal(formToFields(EMPTY_FORM), "Give the item a title.");
  assert.match(String(formToFields({ ...EMPTY_FORM, title: "x", confidence: "120" })), /0 to 100/);
  assert.match(String(formToFields({ ...EMPTY_FORM, title: "x", effort: "0" })), /greater than 0/);
  assert.match(String(formToFields({ ...EMPTY_FORM, title: "x", urls: "ftp://a" })), /http/);
});

test("a new item sends only the filled fields", () => {
  const fields = formToFields({ ...EMPTY_FORM, title: " Dark mode ", reach: "300", impact: "0.5", urls: "https://e.com/1" });
  assert.ok(typeof fields !== "string");
  assert.deepEqual(createBody(fields), {
    title: "Dark mode",
    status: "new",
    impact: 0.5,
    reach: 300,
    evidence: [{ kind: "url", ref: "https://e.com/1", label: "https://e.com/1" }],
  });
});

test("an edit sends only what changed, so imported values keep their provenance", () => {
  const form = { ...formFromItem(ITEM), effort: "3" };
  const fields = formToFields(form);
  assert.ok(typeof fields !== "string");
  assert.deepEqual(patchBody(ITEM, fields), { effort: 3 });
});

test("an edit replaces the URL links and keeps the other evidence", () => {
  const fields = formToFields({ ...formFromItem(ITEM), urls: "https://example.com/b" });
  assert.ok(typeof fields !== "string");
  const body = patchBody(ITEM, fields);
  assert.deepEqual(body.evidence, [
    ITEM.evidence[0],
    ITEM.evidence[1],
    ITEM.evidence[2],
    { kind: "url", ref: "https://example.com/b", label: "https://example.com/b" },
  ]);
});

test("each field says where its value came from", () => {
  assert.equal(fieldNote(ITEM, "reach"), "imported");
  assert.equal(fieldNote(ITEM, "effort"), "you");
  assert.equal(fieldNote(ITEM, "confidence"), null);
  assert.equal(fieldNote({ ...ITEM, provenance: { impact: "ai_suggested" } }, "impact"), "AI suggested");
});

test("missing RICE inputs and evidence summary", () => {
  assert.deepEqual(missingRice(ITEM), ["Confidence"]);
  const summary = evidenceSummary(ITEM);
  assert.equal(summary.feedbackRows, 2);
  assert.deepEqual(summary.links.map((l) => l.kind), ["opportunity", "url"]);
});

test("links from the story and from the opportunity open the backlog with the id", () => {
  const story = "a".repeat(32);
  assert.deepEqual(incomingFromSearch(backlogFromStoryHref(story).split("?")[1]), { kind: "story", id: story });
  const opp = ITEM.item_id;
  const incoming = incomingFromSearch(backlogFromOpportunityHref(opp).split("?")[1]);
  assert.deepEqual(incoming, { kind: "opportunity", id: opp });
  assert.equal(incomingFromSearch("?story=nothex"), null);
  assert.equal(incomingUrl("w", { kind: "story", id: story }), `/api/workspaces/w/backlog/from-story/${story}`);
  assert.match(incomingNote({ kind: "opportunity", id: opp }, ITEM, false), /already in the backlog/);
});

test("WSJF inputs go in the body only when chosen", () => {
  const fields = formToFields({ ...EMPTY_FORM, title: "Audit log", business_value: "8", risk_reduction: "3" });
  assert.ok(typeof fields !== "string");
  assert.deepEqual(createBody(fields), { title: "Audit log", status: "new", business_value: 8, risk_reduction: 3 });
  const edit = formToFields({ ...formFromItem(ITEM), time_criticality: "13" });
  assert.ok(typeof edit !== "string");
  assert.deepEqual(patchBody(ITEM, edit), { time_criticality: 13 });
});

test("an old API response without WSJF fields still parses", () => {
  const old: Record<string, unknown> = { ...ITEM };
  delete old.business_value;
  delete old.suggestions;
  const parsed = parseBacklogList({ items: [old] });
  assert.equal(parsed?.[0].business_value, null);
  assert.deepEqual(parsed?.[0].suggestions, {});
});

test("AI suggestions stay marked until confirmed, and never sit on your values", () => {
  const item: BacklogItem = {
    ...ITEM,
    provenance: { reach: "human", impact: "ai_suggested", confidence: "ai_suggested" },
    suggestions: {
      reach: { value: 900, reason: "Theme has 44 rows.", applied: false, kept: "human" },
      impact: { value: 2, reason: "Customers are blocked.", applied: true },
    },
  };
  assert.deepEqual(unconfirmedSuggestions(item), ["impact", "confidence"]);
  assert.equal(canSuggest(item), true);
  assert.equal(suggestionNote(item, "impact"), "AI reason: Customers are blocked.");
  assert.equal(suggestionNote(item, "reach"), "AI suggested 900 (kept your value): Theme has 44 rows.");
  assert.equal(suggestionNote(item, "confidence"), null);
  const owned: BacklogItem = { ...ITEM, provenance: { reach: "human", impact: "imported", confidence: "human" } };
  assert.equal(canSuggest(owned), false);
  assert.deepEqual(unconfirmedSuggestions(owned), []);
});

test("import errors list the rows", () => {
  const body = { detail: { message: "2 problems in the file; nothing was imported.", errors: ["Row 1: title is empty"] } };
  assert.deepEqual(importErrors(body), {
    message: "2 problems in the file; nothing was imported.",
    errors: ["Row 1: title is empty"],
  });
  assert.deepEqual(importErrors({ detail: "Workspace not found." }), { message: "Workspace not found.", errors: [] });
  assert.equal(
    importNote({ imported: 2, ignored_columns: ["owner"], skipped_empty: 1 }),
    "Imported 2 items. Ignored columns: owner. 1 empty row skipped.",
  );
});

test("F5-S1: the horizon is sent only when it changes, and empty takes the item off the roadmap", () => {
  const moved = formToFields({ ...formFromItem(ITEM), horizon: "next" });
  assert.ok(typeof moved !== "string");
  assert.deepEqual(patchBody(ITEM, moved), { horizon: "next" });
  const planned = { ...ITEM, horizon: "next" as const, objective_id: "o1", objective_title: "Churn below 3%" };
  assert.equal(formFromItem(planned).horizon, "next");
  const off = formToFields({ ...formFromItem(planned), horizon: "" });
  assert.ok(typeof off !== "string");
  // The objective link is not in the form: editing the item never clears it.
  assert.deepEqual(patchBody(planned, off), { horizon: null });
});

test("F5-S1: the item parser reads horizon and links, and ignores an unknown horizon", () => {
  const parsed = parseBacklogList({
    items: [{ ...ITEM, horizon: "now", objective_id: "o1", objective_title: "Churn", metric_id: null }],
  });
  assert.equal(parsed?.[0].horizon, "now");
  assert.equal(parsed?.[0].objective_title, "Churn");
  assert.equal(parsed?.[0].metric_name, null);
  assert.equal(parseBacklogList({ items: [{ ...ITEM, horizon: "someday" }] })?.[0].horizon, null);
});
