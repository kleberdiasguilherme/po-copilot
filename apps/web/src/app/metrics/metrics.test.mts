import assert from "node:assert/strict";
import test from "node:test";

import { parseHistory, summarize } from "../evals/history.ts";
import {
  formatMs,
  formatRate,
  formatUsd,
  projectionText,
  qualityScores,
  slowestModule,
  type DemoCredit,
  type ModuleMetrics,
} from "./metrics.ts";

function row(module: string, mode: "demo" | "byok", p95: number | null): ModuleMetrics {
  return {
    module,
    mode,
    generations: p95 === null ? 0 : 3,
    cost_usd: 0,
    cost_per_generation_usd: null,
    latency_p50_ms: p95,
    latency_p95_ms: p95,
    first_token_p50_ms: null,
    first_token_p95_ms: null,
    error_rate: 0,
  };
}

const credit: DemoCredit = {
  today_usd: 0,
  month_usd: 0.3,
  balance_usd: 4,
  balance_as_of: "2026-12-18",
  spent_since_balance_usd: 0.5,
  remaining_usd: 3.5,
  per_day_usd: 0.01,
  pace_days: 7,
  days_left: 350,
};

test("money keeps fractions of a cent visible", () => {
  assert.equal(formatUsd(0), "US$0.00");
  assert.equal(formatUsd(0.0003), "US$0.0003");
  assert.equal(formatUsd(1.234), "US$1.23");
  assert.equal(formatUsd(null), "—");
});

test("latency and rates read like a person would say them", () => {
  assert.equal(formatMs(450), "450 ms");
  assert.equal(formatMs(8960), "9.0 s");
  assert.equal(formatRate(0.2), "20%");
  assert.equal(formatRate(null), "—");
});

test("the slowest module is the highest p95, ignoring modules without generations", () => {
  const slowest = slowestModule([
    row("story", "demo", 4000),
    row("feedback", "demo", 12000),
    row("roadmap", "demo", null),
    row("story", "byok", 9000),
  ]);
  assert.equal(slowest?.module, "feedback");
  assert.equal(slowestModule([row("story", "demo", null)]), null);
});

test("the projection says how many days the demo credit lasts", () => {
  assert.match(projectionText(credit), /the demo credit lasts 350 days/);
  assert.match(projectionText({ ...credit, days_left: 1.5 }), /lasts 1 day\./);
  assert.match(projectionText({ ...credit, days_left: 900 }), /more than a year/);
  assert.match(projectionText({ ...credit, days_left: null }), /no pace to project: US\$3\.50 left/);
  assert.match(projectionText({ ...credit, remaining_usd: 0 }), /used up/);
});

test("the quality score is the mean of the latest run's main criteria", () => {
  const csv =
    "date,run,module,prompt,model,cases,errors,schema_failures,cost_usd,judge,main_criteria,scores,override\n" +
    "2026-12-17,r1,story,user_story_v3,claude-haiku-5-5,22,1,1,0.02,judge,a;b;c,a=4.76;b=4.57;c=4.76;d=4.62,\n";
  const scores = qualityScores(summarize(parseHistory(csv)));
  const story = scores.find((s) => s.key === "story");
  assert.ok(story?.score);
  assert.equal(story.score.toFixed(2), "4.70");
  assert.equal(story.prompt, "user_story_v3");
  assert.equal(scores.find((s) => s.key === "rag")?.score, null);
});
