// Roda com `npm test` (node --test). F4-S4 (US-068): decisao humana sobre o
// ranking, sem modelo.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  EMPTY_DECISION,
  REASON_REQUIRED,
  checkDecision,
  decidedRows,
  decisionBody,
  decisionNote,
  dormantNote,
  logLine,
  parseDecisionLog,
  toPins,
  type DecisionRecord,
} from "./decisions.ts";
import { applyDecisions, displayRows, type PinDecision, type RankInput } from "./prioritization.ts";
import { DEFAULT_CONFIG } from "./ranking.ts";

// Os mesmos casos que apps/api/tests/test_ranking_parity.py confere no Python.
const CASES = JSON.parse(
  readFileSync(new URL("../../../../../evals/fixtures/backlog/ranking_cases.json", import.meta.url), "utf8"),
) as {
  decision_cases: {
    name: string;
    ranked: string[];
    decisions: PinDecision[];
    expected: { order: string[]; rejected: string[]; shifted: string[] };
  }[];
};

for (const c of CASES.decision_cases) {
  test(`applyDecisions matches the shared case: ${c.name}`, () => {
    assert.deepEqual(applyDecisions(c.ranked, c.decisions), c.expected);
  });
}

const PLAIN = { ...DEFAULT_CONFIG, risk_penalty: false, dependencies_block: false };

// A 600, B 500, C 400, D 300, E 200, F 100 (RICE).
function six(reachOfB = 500): RankInput[] {
  return (["A", "B", "C", "D", "E", "F"] as const).map((name, n) => ({
    item_id: name,
    title: `Item ${name}`,
    status: "new",
    reach: name === "B" ? reachOfB : 600 - n * 100,
    impact: 1,
    confidence: 100,
    effort: 1,
    business_value: null,
    time_criticality: null,
    risk_reduction: null,
    risk: null,
    dependencies: [],
  }));
}

function record(over: Partial<DecisionRecord>): DecisionRecord {
  return {
    decision_id: "d1",
    item_id: "B",
    item_title: "Item B",
    action: "change",
    position: 5,
    reason: "Waiting for the legal review",
    decided_by: "Anonymous (this workspace)",
    model: "rice",
    before: { computed_position: 2, position: 2, decision: null },
    after: { position: 5 },
    summary: [],
    created_at: "2026-12-17T10:00:00Z",
    ...over,
  };
}

function screen(items: RankInput[], current: DecisionRecord[]) {
  const ranked = displayRows(items, PLAIN, {}, null).filter((r) => r.position !== null);
  return decidedRows(ranked, current, applyDecisions);
}

test("Gherkin: rejecting without a reason is not saved and highlights the reason", () => {
  // When the user rejects a recommendation without a reason
  for (const reason of ["", "   \n "]) {
    const problem = checkDecision({ ...EMPTY_DECISION, action: "reject", reason }, 6);
    // Then the decision is not saved and the reason field is highlighted
    assert.deepEqual(problem, { field: "reason", message: REASON_REQUIRED });
  }
  assert.equal(checkDecision({ ...EMPTY_DECISION, action: "reject", reason: "Out of scope" }, 6), null);
});

test("Gherkin: the recalculation does not overwrite the decision; the computed position is shown with the reason", () => {
  // Given the user placed item B at #5 with a reason
  const current = [record({})];
  // When the ranking is recalculated (B's reach makes it computed #1)
  const { ordered } = screen(six(5000), current);
  // Then B stays at #5
  const b = ordered.find((d) => d.row.item_id === "B")!;
  assert.equal(b.final, 5);
  assert.equal(b.row.position, 1);
  assert.deepEqual(
    ordered.map((d) => d.row.item_id),
    ["A", "C", "D", "E", "B", "F"],
  );
  // And the computed alternative is shown with the user's reason
  assert.equal(decisionNote(b), "Computed #1 — you decided #5 because “Waiting for the legal review”.");
  assert.equal(decisionNote(ordered[0]), null);
});

test("rejected items leave the order; approve and shifted pins are explained", () => {
  const current = [
    record({ decision_id: "1", item_id: "A", action: "reject", position: null, reason: "Not now" }),
    record({ decision_id: "2", item_id: "C", action: "approve", position: 3, reason: "Plan" }),
    record({ decision_id: "3", item_id: "D", action: "change", position: 3, reason: "Sales ask" }),
  ];
  const { ordered, rejected } = screen(six(), current);
  assert.deepEqual(
    rejected.map((d) => [d.row.item_id, d.final]),
    [["A", null]],
  );
  assert.equal(decisionNote(rejected[0]), "Computed #1 — you rejected it because “Not now”.");
  assert.deepEqual(
    ordered.map((d) => d.row.item_id),
    ["B", "E", "C", "D", "F"],
  );
  const c = ordered.find((d) => d.row.item_id === "C")!;
  assert.equal(decisionNote(c), "You approved #3 because “Plan”.");
  const d = ordered.find((x) => x.row.item_id === "D")!;
  assert.equal(d.shifted, true);
  assert.equal(
    decisionNote(d),
    "Computed #4 — you decided #3 because “Sales ask”. An earlier decision holds #3, so it is at #4.",
  );
});

test("an approval made at #3 says so when the computed position moves", () => {
  const current = [record({ item_id: "C", action: "approve", position: 3, reason: "Plan" })];
  const items = six().map((i) => (i.item_id === "C" ? { ...i, reach: 50 } : i));
  const c = screen(items, current).ordered.find((x) => x.row.item_id === "C")!;
  assert.equal(c.final, 3);
  assert.equal(decisionNote(c), "Computed #6 now — you approved #3 because “Plan”.");
});

test("the position must be in range for a change; the body carries the options and the trimmed name", () => {
  assert.deepEqual(checkDecision({ ...EMPTY_DECISION, action: "change", position: "7", reason: "x" }, 6), {
    field: "position",
    message: "Pick a position from 1 to 6.",
  });
  assert.equal(checkDecision({ ...EMPTY_DECISION, action: "change", position: "2.5", reason: "x" }, 6)?.field, "position");
  assert.deepEqual(
    decisionBody({ action: "change", position: " 5 ", reason: "  Legal  ", decided_by: " Ana " }, PLAIN),
    { action: "change", reason: "Legal", config: PLAIN, position: 5, decided_by: "Ana" },
  );
  assert.deepEqual(decisionBody({ ...EMPTY_DECISION, reason: "ok" }, PLAIN), {
    action: "approve",
    reason: "ok",
    config: PLAIN,
  });
});

test("the API log is parsed; pins keep the API order; log lines say who, what and why", () => {
  const raw = {
    current: [
      { ...record({}), model: undefined, config: { model: "rice" } },
    ],
    log: [
      {
        ...record({ decision_id: "2", item_id: null, item_title: "Old item", action: "clear", position: null }),
        config: { model: "wsjf" },
        before: { computed_position: 4, position: 2, decision: { action: "change", position: 2 } },
        after: { position: 4 },
      },
    ],
  };
  const parsed = parseDecisionLog(raw)!;
  assert.equal(parsed.current[0].model, "rice");
  assert.deepEqual(toPins(parsed.current), [{ item_id: "B", action: "change", position: 5, order: 1 }]);
  assert.equal(
    logLine(parsed.current[0]),
    "Anonymous (this workspace) moved “Item B”: #2 → #5, computed #2 (RICE). Reason: “Waiting for the legal review”",
  );
  assert.equal(
    logLine(parsed.log[0]),
    "Anonymous (this workspace) cleared the decision on “Old item” (item deleted): #2 → #4, computed #4 (WSJF). Reason: “Waiting for the legal review”",
  );
  assert.equal(parseDecisionLog({ current: [{}], log: [] }), null);
  assert.equal(dormantNote(record({ action: "reject", position: null })), "Your decision (rejected) applies again when this item is ranked.");
});
