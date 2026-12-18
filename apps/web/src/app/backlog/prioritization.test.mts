// Roda com `npm test` (node --test). F4-S3 (US-067): recalculo no navegador e
// sensibilidade, sem modelo.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  applyOverrides,
  configKey,
  displayRows,
  explainRow,
  formatNumber,
  overrideNotes,
  rankItems,
  sensitivity,
  sensitivitySummary,
  stepNote,
  stepRisk,
  stepValue,
  type InputField,
  type RankInput,
} from "./prioritization.ts";
import { DEFAULT_CONFIG, type RankingConfig } from "./ranking.ts";

// Os mesmos casos que apps/api/tests/test_ranking_parity.py confere no Python.
const CASES = JSON.parse(
  readFileSync(new URL("../../../../../evals/fixtures/backlog/ranking_cases.json", import.meta.url), "utf8"),
) as {
  format_number: [number, string][];
  cases: { name: string; config: RankingConfig; items: Record<string, unknown>[]; expected: unknown[] }[];
};

const FIELDS: InputField[] = ["reach", "impact", "confidence", "effort", "business_value", "time_criticality", "risk_reduction"];

function toInput(raw: Record<string, unknown>): RankInput {
  const out: Record<string, unknown> = { ...raw };
  for (const f of FIELDS) out[f] = typeof raw[f] === "number" ? raw[f] : null;
  out.risk = raw.risk ?? null;
  out.dependencies = raw.dependencies ?? [];
  return out as RankInput;
}

const round6 = (x: number | null) => (x === null ? null : Math.round(x * 1e6) / 1e6);

test("formatNumber matches the shared cases (Python format_number)", () => {
  for (const [value, text] of CASES.format_number) assert.equal(formatNumber(value), text, String(value));
});

for (const c of CASES.cases) {
  test(`same ranking as the API: ${c.name}`, () => {
    const items = c.items.map(toInput);
    const titles = new Map(items.map((i) => [i.item_id, i.title]));
    const got = rankItems(items, c.config).map((row) => ({
      item_id: row.item_id,
      position: row.position,
      score: round6(row.score),
      held_back: row.held_back,
      waits_for: row.waits_for,
      missing: row.missing,
      excluded: row.excluded,
      explanation: explainRow(row, c.config, titles),
    }));
    assert.deepEqual(got, c.expected);
  });
}

const SYNTHETIC = CASES.cases[0].items.map(toInput);

test("Gherkin US-067: lowering Effort one step recalculates and the panel shows the new position", () => {
  // Given item A is ranked #2 ("Exports that finish", Effort 0.5)
  const before = rankItems(SYNTHETIC, DEFAULT_CONFIG);
  const a = before.find((r) => r.position === 2)!;
  assert.equal(a.item_id, "B-4");
  // When the user lowers its Effort by one step (pure function: no fetch, no model)
  const lowered = stepValue("effort", 0.5, "down");
  assert.equal(lowered, 0.25);
  const after = rankItems(applyOverrides(SYNTHETIC, { "B-4": { effort: lowered! } }), DEFAULT_CONFIG);
  // Then the ranking recalculates immediately
  assert.equal(after.find((r) => r.item_id === "B-4")!.position, 1);
  assert.equal(after.find((r) => r.item_id === "B-1")!.position, 2);
  // And the sensitivity panel shows A's new position
  const s = sensitivity(SYNTHETIC, DEFAULT_CONFIG, "B-4")!;
  const effort = s.lines.find((l) => l.field === "effort")!;
  assert.deepEqual(effort.down, { direction: "down", value: 0.25, position: 1, change: 1 });
  assert.equal(stepNote(2, effort.down!), "#2 → #1 (up 1)");
});

test("sensitivity: every model input, one step each way, and the most sensitive one", () => {
  const s = sensitivity(SYNTHETIC, DEFAULT_CONFIG, "B-3")!; // #4, score 192, medium risk
  assert.equal(s.position, 4);
  assert.deepEqual(
    s.lines.map((l) => l.field),
    ["reach", "impact", "confidence", "effort", "risk"],
  );
  const impact = s.lines.find((l) => l.field === "impact")!;
  // Impact 2 -> 3: 600 x 3 x 0.6 / 3 x 0.8 = 288 (still under 315) -> stays #4.
  assert.deepEqual(impact.up, { direction: "up", value: 3, position: 4, change: 0 });
  // Impact 2 -> 1: 96 -> still above B-8 (64) -> stays #4.
  assert.equal(impact.down?.position, 4);
  const effort = s.lines.find((l) => l.field === "effort")!;
  // Effort 3 -> 2: 600 x 2 x 0.6 / 2 x 0.8 = 288 -> #4; 3 -> 5: 115.2 -> #4.
  assert.equal(effort.down?.position, 4);
  const risk = s.lines.find((l) => l.field === "risk")!;
  // medium -> low: 240 -> #4; medium -> high: 144 -> #4.
  assert.equal(risk.down?.value, "low");
  assert.equal(risk.up?.value, "high");
  // Reach 600 -> 750: 750 x 2 x 0.6 / 3 x 0.8 = 240 -> #4. Nothing moves it.
  assert.deepEqual(s.most_sensitive, []);
  assert.equal(sensitivitySummary(s), "One step in any input keeps this item where it is.");
});

test("sensitivity names the inputs that move the item most (ties listed)", () => {
  const s = sensitivity(SYNTHETIC, DEFAULT_CONFIG, "B-4")!;
  // Effort 0.5 -> 0.25 doubles the score (#1); 0.5 -> 1 halves it (270 -> #3).
  // Impact 1 -> 2 doubles it, 1 -> 0.5 halves it: the same moves.
  // Reach 300 -> 375 gives #1, but 300 -> 225 (405) keeps #2: moves less.
  const effort = s.lines.find((l) => l.field === "effort")!;
  assert.equal(effort.up?.position, 3);
  assert.deepEqual(s.most_sensitive, ["impact", "effort"]);
  assert.equal(
    sensitivitySummary(s),
    "Most sensitive: Impact and Effort. Impact 1 → 0.5 moves it to #3; Impact 1 → 2 moves it to #1; Effort 0.5 → 0.25 moves it to #1; Effort 0.5 → 1 moves it to #3.",
  );
});

test("sensitivity: no risk line when risk does not weigh, null for unranked items", () => {
  const plain = { ...DEFAULT_CONFIG, risk_penalty: false };
  assert.ok(!sensitivity(SYNTHETIC, plain, "B-3")!.lines.some((l) => l.field === "risk"));
  const wsjf = CASES.cases[1];
  const items = wsjf.items.map(toInput);
  assert.equal(sensitivity(items, wsjf.config, "W4"), null); // missing an input
  assert.equal(sensitivity(items, wsjf.config, "W5"), null); // done
  assert.deepEqual(
    sensitivity(items, wsjf.config, "W1")!.lines.map((l) => l.field),
    ["business_value", "time_criticality", "risk_reduction", "effort"],
  );
});

test("sensitivity respects blocking dependencies", () => {
  // B-6 (score 50) waits for B-7: even a big jump keeps it after B-7.
  const s = sensitivity(SYNTHETIC, DEFAULT_CONFIG, "B-6")!;
  assert.equal(s.position, 8);
  const impact = s.lines.find((l) => l.field === "impact")!;
  // 0.5 -> 1: score 100 -> would be #5 by score, but B-7 is #7 -> stays #8.
  assert.equal(impact.up?.position, 8);
});

test("stepValue: scales, ends of the scale and off-scale values", () => {
  const table: [InputField, number, "down" | "up", number | null][] = [
    ["impact", 2, "up", 3],
    ["impact", 3, "up", null],
    ["impact", 0.25, "down", null],
    ["impact", 0.5, "down", 0.25],
    ["business_value", 8, "up", 13],
    ["business_value", 1, "down", null],
    ["time_criticality", 20, "up", null],
    ["effort", 2, "down", 1],
    ["effort", 2.5, "down", 2],
    ["effort", 2.5, "up", 3],
    ["effort", 0.25, "down", null],
    ["effort", 40, "up", null],
    ["confidence", 80, "up", 90],
    ["confidence", 95, "up", 100],
    ["confidence", 100, "up", null],
    ["confidence", 5, "down", 0],
    ["confidence", 0, "down", null],
    ["reach", 800, "up", 1000],
    ["reach", 800, "down", 600],
    ["reach", 2, "down", 1],
    ["reach", 0, "up", 1],
    ["reach", 0, "down", null],
  ];
  for (const [field, value, dir, expected] of table) {
    assert.equal(stepValue(field, value, dir), expected, `${field} ${value} ${dir}`);
  }
  assert.equal(stepRisk("low", "down"), null);
  assert.equal(stepRisk("low", "up"), "medium");
  assert.equal(stepRisk("high", "up"), null);
});

test("overrides change only the ranking input, and are described for the banner", () => {
  const changed = applyOverrides(SYNTHETIC, { "B-4": { effort: 0.25 }, "B-3": { risk: "low" } });
  assert.equal(changed.find((i) => i.item_id === "B-4")!.effort, 0.25);
  assert.equal(SYNTHETIC.find((i) => i.item_id === "B-4")!.effort, 0.5); // original untouched
  assert.deepEqual(overrideNotes(SYNTHETIC, { "B-4": { effort: 0.25 }, "B-3": { confidence: 70 } }), [
    "Exports that finish: Effort 0.5 → 0.25",
    "Stable mobile app: Confidence 60% → 70%",
  ]);
});

test("the screen shows the saved AI rationale only for the exact table it describes", () => {
  const rationale = { text: "Reach 300 …", verified: true, problems: [] };
  const server = {
    configKey: configKey(DEFAULT_CONFIG),
    result: {
      rows: [{ item_id: "B-4", rationale } as never],
      rationale: null,
      max_rationale_items: 12,
    },
  };
  const same = displayRows(SYNTHETIC, DEFAULT_CONFIG, {}, server);
  assert.deepEqual(same.find((r) => r.item_id === "B-4")!.rationale, rationale);
  assert.equal(same[0].explanation, "RICE = Reach 800 × Impact 2 × Confidence 80% ÷ Effort 2 = 640.");
  // Another option: recomputed here at once, without the old rationale.
  const riskOff = displayRows(SYNTHETIC, { ...DEFAULT_CONFIG, risk_penalty: false }, {}, server);
  assert.equal(riskOff.find((r) => r.item_id === "B-4")!.rationale, null);
  assert.equal(riskOff.find((r) => r.item_id === "B-3")!.score, 240);
  // A what-if value: new positions, no rationale.
  const whatIf = displayRows(SYNTHETIC, DEFAULT_CONFIG, { "B-4": { effort: 0.25 } }, server);
  assert.equal(whatIf[0].item_id, "B-4");
  assert.equal(whatIf[0].rationale, null);
  assert.equal(whatIf[0].explanation, "RICE = Reach 300 × Impact 1 × Confidence 90% ÷ Effort 0.25 = 1080.");
});
