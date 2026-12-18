// F5-S2 (US-072): previa de impacto antes de confirmar, e o "blocked by".

import assert from "node:assert/strict";
import { test } from "node:test";

import { decidedRows, logLine, parseDecisionLog } from "../backlog/decisions.ts";
import { REASON_REQUIRED, changeLine, checkReason, confirmBody, impactSections, parseImpact, splitPatch } from "./impact.ts";
import { alertSummary, parseRoadmap } from "./roadmap.ts";

// A resposta de POST .../roadmap/preview para "mover A (Now) para Later",
// com C em Now dependendo de A (o Gherkin da US-072).
const PREVIEW = {
  impact: {
    item_id: "a",
    title: "A",
    changes: [{ field: "horizon", before: "now", after: "later", before_label: "Now", after_label: "Later" }],
    no_change: false,
    dependents: [
      { item_id: "c", title: "C", horizon: "now", status: "new", blocked_before: [], blocked_after: ["blocked by “A” (Later)"] },
      { item_id: "d", title: "D", horizon: "later", status: "new", blocked_before: [], blocked_after: [] },
    ],
    newly_blocked: [
      { item_id: "c", title: "C", horizon: "now", status: "new", blocked_before: [], blocked_after: ["blocked by “A” (Later)"] },
    ],
    unblocked: [],
    objectives_without_now: [{ objective_id: "o1", title: "Churn below 3%" }],
    metrics_without_initiative: [],
    digest: "abc123",
  },
};

test("Gherkin: moving an item with dependents shows that C becomes blocked", () => {
  const impact = parseImpact(PREVIEW);
  assert.ok(impact);
  assert.equal(changeLine(impact.changes[0]), "Horizon: Now → Later");
  const sections = impactSections(impact);
  assert.deepEqual(sections[0], {
    tone: "warning",
    title: "1 item becomes blocked",
    lines: ["“C” — blocked by “A” (Later)"],
  });
  assert.equal(sections[1].title, "Objectives left with no Now item");
  // D depende de A mas nao muda.
  assert.deepEqual(sections.at(-1)?.lines, ["“D” — not affected"]);
});

test("nothing is confirmed without a reason, and the body carries the digest", () => {
  const impact = parseImpact(PREVIEW)!;
  assert.equal(checkReason("   "), REASON_REQUIRED);
  assert.equal(checkReason("x".repeat(501)), "Keep the reason under 500 characters.");
  assert.equal(checkReason("Vendor contract"), null);
  assert.deepEqual(confirmBody("a", { horizon: "later" }, impact, "  Vendor contract ", " Ana "), {
    item_id: "a",
    change: { horizon: "later" },
    digest: "abc123",
    reason: "Vendor contract",
    decided_by: "Ana",
  });
  assert.equal("decided_by" in confirmBody("a", { horizon: null }, impact, "r", ""), false);
});

test("no impact and no change", () => {
  const impact = parseImpact({
    impact: { ...PREVIEW.impact, dependents: [], newly_blocked: [], objectives_without_now: [], changes: [], no_change: true },
  })!;
  assert.equal(impact.no_change, true);
  assert.equal(impactSections(impact)[0].title, "No impact found");
  assert.equal(parseImpact({ impact: { title: "x" } }), null);
  assert.equal(parseImpact(null), null);
});

test("the backlog form sends horizon, status and dependencies through the preview", () => {
  assert.deepEqual(splitPatch({ title: "New", horizon: null, dependencies: ["b"], reach: 3 }), {
    change: { horizon: null, dependencies: ["b"] },
    rest: { title: "New", reach: 3 },
  });
  assert.deepEqual(splitPatch({ title: "New" }), { change: null, rest: { title: "New" } });
});

test("cards show blocked by and the summary counts them", () => {
  const view = parseRoadmap({
    columns: [
      {
        horizon: "now",
        cards: [
          {
            item_id: "c",
            title: "C",
            status: "new",
            horizon: "now",
            objective: null,
            metric: null,
            alerts: [],
            depends_on: [{ item_id: "a", title: "A" }],
            blocked_by: [{ item_id: "a", title: "A", horizon: "later", reason: "later", text: "blocked by “A” (Later)" }],
          },
        ],
      },
      { horizon: "next", cards: [] },
      { horizon: "later", cards: [] },
    ],
    unplanned: [],
    objectives: [],
    metrics: [],
  });
  assert.ok(view);
  const card = view.columns[0].cards[0];
  assert.deepEqual(card.depends_on, [{ item_id: "a", title: "A" }]);
  assert.equal(card.blocked_by[0].text, "blocked by “A” (Later)");
  assert.deepEqual(alertSummary(view), ["1 Now item is blocked by a dependency planned later (or dropped)."]);
});

test("the decision log reads confirmed roadmap changes without breaking the ranking", () => {
  const log = parseDecisionLog({
    current: [],
    log: [
      {
        decision_id: "d1",
        item_id: "a",
        item_title: "A",
        action: "roadmap",
        position: null,
        reason: "Vendor contract",
        decided_by: "Anonymous (this workspace)",
        config: {},
        before: { horizon: "now" },
        after: { horizon: "later", summary: ["horizon: Now → Later", "“C” becomes blocked by “A” (Later)"] },
        created_at: "2026-12-17T10:00:00Z",
      },
    ],
  });
  assert.ok(log);
  assert.equal(
    logLine(log.log[0]),
    "Anonymous (this workspace) changed the roadmap for “A”: horizon: Now → Later; “C” becomes blocked by “A” (Later). Reason: “Vendor contract”",
  );
  // Uma mudanca de roadmap nunca fixa posicao.
  const rows = decidedRows([], log.log, () => ({ order: [], rejected: [], shifted: [] }));
  assert.deepEqual(rows, { ordered: [], rejected: [] });
});
