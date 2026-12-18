// Roda com `npm test`. A pagina /evals (US-078) le evals/history.csv: aqui o
// parser, o resumo por modulo e a tendencia, mais o arquivo real do repo.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  EVAL_MODULES,
  criterionLabel,
  deltaText,
  isRegression,
  parseCsv,
  parseHistory,
  summarize,
} from "./history.ts";

const HEADER =
  "date,run,module,prompt,model,cases,errors,schema_failures,cost_usd,judge,main_criteria,scores,override";

const TWO_RUNS = [
  HEADER,
  "2026-12-17,r1,story,user_story_v3,claude-haiku-5-5,22,1,1,0.026123,claude-code-subscription (claude-opus-5-5),assumptions_marked;testable_criteria,assumptions_marked=4.76;testable_criteria=4.57;evidence_grounded=4.62,",
  '2026-12-20,r2,story,user_story_v4,claude-haiku-5-5,22,0,0,0.03,claude-code-subscription (claude-opus-5-5),assumptions_marked;testable_criteria,assumptions_marked=4.26;testable_criteria=4.70;evidence_grounded=,"Shorter, clearer — accepted"',
].join("\r\n");

test("the CSV parser handles quotes, escaped quotes and CRLF", () => {
  assert.deepEqual(parseCsv('a,b\r\n"x, y","say ""hi"""\n'), [
    ["a", "b"],
    ["x, y", 'say "hi"'],
  ]);
});

test("a history line becomes typed fields; an empty score is not judged, never zero", () => {
  const [first, second] = parseHistory(TWO_RUNS);
  assert.equal(first.module, "story");
  assert.equal(first.cases, 22);
  assert.equal(first.schemaFailures, 1);
  assert.equal(first.costUsd, 0.026123);
  assert.deepEqual(first.mainCriteria, ["assumptions_marked", "testable_criteria"]);
  assert.equal(first.scores.assumptions_marked, 4.76);
  assert.equal(second.scores.evidence_grounded, null);
  assert.equal(second.override, "Shorter, clearer — accepted");
});

test("a header without the needed columns is an error", () => {
  assert.throws(() => parseHistory("date,module\n2026-12-17,story"), /missing columns/);
});

test("every module is listed; one without runs has no score", () => {
  const summary = summarize(parseHistory(TWO_RUNS));
  assert.deepEqual(
    summary.map((m) => m.key),
    EVAL_MODULES.map((m) => m.key),
  );
  const rag = summary.find((m) => m.key === "rag");
  assert.equal(rag?.latest, null);
  assert.deepEqual(rag?.criteria, []);
});

test("the trend shows each criterion's change from the previous run, main criteria first", () => {
  const story = summarize(parseHistory(TWO_RUNS))[0];
  assert.equal(story.latest?.run, "r2");
  assert.deepEqual(
    story.criteria.map((c) => [c.name, c.main, c.series, c.delta]),
    [
      ["assumptions_marked", true, [4.76, 4.26], -0.5],
      ["testable_criteria", true, [4.57, 4.7], 0.13],
      ["evidence_grounded", false, [4.62, null], null],
    ],
  );
  assert.equal(isRegression(story.criteria[0]), true);
  assert.equal(isRegression(story.criteria[1]), false);
});

test("with one run there is no delta yet", () => {
  const oneRun = TWO_RUNS.split("\r\n").slice(0, 2).join("\n");
  const story = summarize(parseHistory(oneRun))[0];
  assert.ok(story.criteria.every((c) => c.delta === null));
});

test("labels and delta texts read in plain words", () => {
  assert.equal(criterionLabel("assumptions_marked"), "Assumptions marked");
  assert.equal(deltaText(null), null);
  assert.equal(deltaText(0), "no change");
  assert.equal(deltaText(0.13), "+0.13");
  assert.equal(deltaText(-0.5), "−0.50");
});

test("the repo's evals/history.csv parses and has the accepted story run", () => {
  const text = readFileSync(new URL("../../../../../evals/history.csv", import.meta.url), "utf-8");
  const entries = parseHistory(text);
  assert.ok(entries.length >= 1);
  for (const entry of entries) {
    assert.ok(EVAL_MODULES.some((m) => m.key === entry.module), entry.module);
    assert.match(entry.date, /^\d{4}-\d{2}-\d{2}$/);
  }
  const story = summarize(entries).find((m) => m.key === "story");
  assert.ok(story?.latest);
  assert.ok(story.criteria.length > 0);
});
