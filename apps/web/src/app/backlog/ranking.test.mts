// Roda com `npm test` (node --test). F4-S2 (US-066): ranking explicavel.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  DEFAULT_CONFIG,
  formatScore,
  parseMultiplier,
  parseRanking,
  rankingQuery,
  rationaleStatus,
  rationaleSummary,
} from "./ranking.ts";

const ROW = {
  item_id: "a",
  title: "Faster login",
  position: 1,
  score: 640,
  base_score: 640,
  risk_multiplier: 1,
  inputs: { reach: 800, impact: 2, confidence: 80, effort: 2 },
  missing: [],
  waits_for: [],
  held_back: false,
  excluded: null,
  explanation: "RICE = Reach 800 × Impact 2 × Confidence 80% ÷ Effort 2 = 640.",
  rationale: { text: "#1: Reach 800 …", verified: true, problems: [] },
};

const META = {
  created_at: "2026-12-17T10:00:00Z",
  prompt_version: "backlog_rationale_v1",
  model: "claude-haiku-5-5",
  mode: "demo",
  estimated_cost_usd: 0.0004,
  discarded: 0,
  retried: false,
  stale: false,
  config: {},
};

test("parses the ranking with its rationale", () => {
  const parsed = parseRanking({ config: {}, rows: [ROW], rationale: META, max_rationale_items: 12 });
  assert.equal(parsed?.rows[0].position, 1);
  assert.equal(parsed?.rows[0].rationale?.verified, true);
  assert.equal(parsed?.rationale?.stale, false);
  assert.equal(parseRanking({ rows: [{ title: 1 }] }), null);
  assert.equal(parseRanking({ rows: [], rationale: null })?.rationale, null);
});

test("the query carries the model and the weights", () => {
  const query = rankingQuery({ ...DEFAULT_CONFIG, model: "wsjf", risk_penalty: false });
  assert.equal(
    query,
    "?model=wsjf&risk_penalty=false&dependencies_block=true&risk_low=1&risk_medium=0.8&risk_high=0.6",
  );
});

test("risk factors are 0 to 1", () => {
  assert.equal(parseMultiplier("0,5"), 0.5);
  assert.equal(parseMultiplier("1"), 1);
  assert.equal(parseMultiplier("1.5"), null);
  assert.equal(parseMultiplier("-1"), null);
  assert.equal(parseMultiplier("x"), null);
});

test("scores are shown with at most two decimals", () => {
  assert.equal(formatScore(213.3333), "213.33");
  assert.equal(formatScore(1200), "1,200");
  assert.equal(formatScore(null), "—");
});

test("the screen says when the rationale was checked, discarded or is out of date", () => {
  const parsed = parseRanking({ rows: [ROW], rationale: META });
  assert.ok(parsed);
  const row = parsed.rows[0];
  assert.match(String(rationaleStatus(row, parsed.rationale)), /every number checked/);
  assert.match(String(rationaleStatus(row, { ...META, stale: true })), /before the latest changes/);
  const discarded = { ...row, rationale: { text: null, verified: false, problems: ["cited 999"] } };
  assert.match(String(rationaleStatus(discarded, META)), /discarded/);
  assert.equal(rationaleStatus(row, null), null);
  assert.match(rationaleSummary({ ...META, discarded: 1 }), /1 paragraph discarded/);
  assert.match(rationaleSummary({ ...META, mode: "byok" }), /\(your key\)/);
});
