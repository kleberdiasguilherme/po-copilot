// Roda com `npm test`. A trilha de auditoria do fluxo (US-082): a leitura da
// resposta, a frase de cada evento, as edicoes e o nome de quem aprova.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  auditUrl,
  eventSummary,
  fieldEditLines,
  isApproval,
  parseAudit,
  parseRuns,
  runFromSearch,
  sourceLabel,
  withApprover,
  type AuditEntry,
} from "./workflow.ts";

function entry(partial: Partial<AuditEntry>): AuditEntry {
  return {
    seq: 1,
    step: "context",
    action: "found",
    created_at: "2026-12-18T10:00:00Z",
    inputs: {},
    outputs: {},
    sources: [],
    model: null,
    input_tokens: null,
    output_tokens: null,
    estimated_cost_usd: null,
    approver: null,
    approved_at: null,
    edits: {},
    ...partial,
  };
}

const SOURCE = {
  chunk_id: "c1",
  document_id: "d1",
  document_title: "Refund policy",
  position: 0,
  text: "Refund questions are 30% of all tickets.",
  similarity: 0.71,
};

test("Gherkin: each step of the trail shows sources, model, cost, approver and edits", () => {
  const trail = parseAudit({
    run: { run_id: "r1", description: "Refunds take weeks", stage: "done", mode: "demo" },
    entries: [
      entry({ seq: 1, sources: [SOURCE], inputs: { searched: true, retrieved: 2 } }),
      entry({
        seq: 2,
        step: "story",
        action: "generated",
        sources: [SOURCE],
        model: "claude-haiku-5-5",
        input_tokens: 1000,
        output_tokens: 500,
        estimated_cost_usd: 0.0035,
        inputs: { prompt_version: "user_story_v3" },
      }),
      entry({
        seq: 3,
        step: "story",
        action: "edited",
        approver: "Ana",
        approved_at: "2026-12-18T10:01:00Z",
        edits: { sections: ["acceptance_criteria"] },
      }),
    ],
    story_changes: [{ section: "acceptance_criteria", before: "Then old", after: "Then new" }],
  });
  assert.ok(trail);
  const [found, generated, edited] = trail.entries;
  assert.equal(sourceLabel(found.sources[0], 0), "[1] Refund policy · passage 1");
  assert.match(eventSummary(found), /1 passage above the similarity threshold \(2 retrieved\)/);
  assert.equal(generated.model, "claude-haiku-5-5");
  assert.match(eventSummary(generated), /from 1 passage \(prompt user_story_v3\)/);
  assert.equal(isApproval(edited), true);
  assert.equal(edited.approver, "Ana");
  assert.equal(eventSummary(edited), "Story edited before approving: Acceptance criteria.");
  assert.deepEqual(trail.story_changes[0], { section: "acceptance_criteria", before: "Then old", after: "Then new" });
});

test("priority edits read as suggested → approved, field by field", () => {
  const e = entry({
    step: "priority",
    action: "edited",
    approver: "Anonymous (this workspace)",
    outputs: { values: { reach: 500, impact: 2, confidence: 80, effort: 3 } },
    edits: { fields: { reach: { suggested: 800, approved: 500 }, effort: { suggested: null, approved: 3 } } },
  });
  assert.deepEqual(fieldEditLines(e), ["Reach: 800 → 500", "Effort: not suggested → 3"]);
  assert.equal(eventSummary(e), "Values edited and approved: Reach 500, Impact 2, Confidence 80, Effort 3.");
  assert.deepEqual(fieldEditLines(entry({})), []);
});

test("horizon and context decisions say what changed", () => {
  assert.equal(
    eventSummary(entry({ step: "horizon", action: "edited", edits: { from: "now", to: "later" } })),
    "Horizon changed from Now to Later.",
  );
  assert.match(
    eventSummary(entry({ step: "horizon", action: "discarded", edits: { from: "next", to: null } })),
    /suggested Next\): the item stays off the roadmap/,
  );
  assert.equal(
    eventSummary(entry({ action: "edited", sources: [SOURCE], edits: { removed_passage_ids: ["c2", "c3"] } })),
    "Context edited: 1 passage kept, 2 removed.",
  );
  assert.match(eventSummary(entry({ inputs: { searched: false } })), /No document search/);
  assert.equal(isApproval(entry({ step: "package", action: "saved" })), false);
});

test("a source no longer in the run is labelled, not hidden", () => {
  const gone = { ...SOURCE, document_title: null, text: null, position: null, similarity: null };
  assert.equal(sourceLabel(gone, 2), "[3] passage no longer available");
});

test("malformed responses are rejected", () => {
  assert.equal(parseAudit(null), null);
  assert.equal(parseAudit({ run: { run_id: "r1", description: "x" }, entries: [{ step: "context" }] }), null);
  assert.equal(parseRuns({ runs: [{ run_id: 1 }] }), null);
  assert.deepEqual(parseRuns({ runs: [] }), []);
});

test("the run id comes from ?run= only when it is a uuid", () => {
  const id = "0b9e3c1a-1234-4abc-8def-0123456789ab";
  assert.equal(runFromSearch(`?run=${id}`), id);
  assert.equal(runFromSearch("?run=../../etc"), null);
  assert.equal(runFromSearch(""), null);
  assert.equal(auditUrl(id), `/workflow/audit?run=${id}`);
});

test("the approver name goes with the approval only when given, normalized and capped", () => {
  assert.deepEqual(withApprover({ horizon: "now" }, "  "), { horizon: "now" });
  assert.deepEqual(withApprover({ horizon: "now" }, "  Ana   Lima "), { horizon: "now", approved_by: "Ana Lima" });
  assert.equal(withApprover({}, "x".repeat(200)).approved_by?.length, 80);
});

test("the Linear export shows who confirmed and the issue created (US-081)", () => {
  const approved = entry({
    step: "export",
    action: "approved",
    outputs: { team_key: "ENG", labels: ["po-copilot", "user-story"] },
    approver: "Kleber",
    approved_at: "2026-12-18T10:05:00Z",
  });
  assert.ok(isApproval(approved));
  assert.equal(
    eventSummary(approved),
    "Export to Linear confirmed after reviewing the issue: team ENG, labels po-copilot, user-story.",
  );
  const exported = entry({ step: "export", action: "exported", outputs: { identifier: "ENG-42" } });
  assert.ok(!isApproval(exported));
  assert.equal(eventSummary(exported), "Issue ENG-42 created in Linear.");
});
