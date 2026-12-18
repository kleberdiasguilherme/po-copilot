// F5-S3 (US-074): o "You are here" calculado a partir do workspace.

import assert from "node:assert/strict";
import { test } from "node:test";

import { liveYouAreHere, nameList, nextWorkspaceStep, parseProgress, workspaceSteps, type Progress } from "./progress.ts";
import { YOU_ARE_HERE } from "./status.ts";

const EMPTY: Progress = {
  documents: 0,
  feedback_rows: 0,
  stories: 0,
  backlog_items: 0,
  decisions: 0,
  objectives: 0,
  metrics: 0,
  on_roadmap: 0,
  now_items: 0,
  now_without_metric: [],
  now_without_objective: [],
  now_blocked: [],
  open_risks: 0,
  open_risks_without_owner: 0,
};

const with_ = (p: Partial<Progress>): Progress => ({ ...EMPTY, ...p });

test("Gherkin US-074: three Now items without a metric → every module suggests linking metrics to them", () => {
  // Given three Now items without a metric
  const progress = with_({
    feedback_rows: 300,
    backlog_items: 5,
    objectives: 1,
    metrics: 1,
    on_roadmap: 4,
    now_items: 3,
    now_without_metric: ["SSO", "Audit log", "Dark mode"],
  });
  // When the user opens any module
  for (const [page, base] of Object.entries(YOU_ARE_HERE)) {
    const live = liveYouAreHere(base, progress);
    // Then the next step suggests linking metrics to those items
    assert.equal(
      live.nextStep,
      "3 Now items have no metric — link a metric to “SSO”, “Audit log” and “Dark mode”.",
      page,
    );
    assert.equal(live.nextHref, "/roadmap");
    // O texto fixo do modulo continua, como "On this page".
    assert.equal(live.onThisPage, base.nextStep);
  }
});

test("without any metric yet, the step says to add one first", () => {
  const step = nextWorkspaceStep(with_({ backlog_items: 1, on_roadmap: 1, now_items: 1, now_without_metric: ["A"] }));
  assert.equal(step.nextStep, "1 Now item has no metric — add a metric on the Roadmap, then link it to “A”.");
});

test("the next step follows the flow: evidence, backlog, roadmap, links, blocks, owners, share", () => {
  assert.equal(nextWorkspaceStep(EMPTY).nextHref, "/feedback");
  assert.equal(nextWorkspaceStep(with_({ stories: 1 })).nextHref, "/backlog");
  assert.match(nextWorkspaceStep(with_({ backlog_items: 2 })).nextStep, /Now, Next or Later/);
  assert.match(nextWorkspaceStep(with_({ backlog_items: 2, on_roadmap: 1 })).nextStep, /Nothing is in Now/);
  const linked = { backlog_items: 2, on_roadmap: 2, now_items: 2, objectives: 1, metrics: 1 };
  assert.match(
    nextWorkspaceStep(with_({ ...linked, now_without_objective: ["A", "B"] })).nextStep,
    /^2 Now items are not linked to an objective — link an objective to “A” and “B”\.$/,
  );
  assert.match(nextWorkspaceStep(with_({ ...linked, now_blocked: ["A"] })).nextStep, /^1 Now item is blocked by a dependency planned later: “A”/);
  assert.match(nextWorkspaceStep(with_({ ...linked, open_risks: 2, open_risks_without_owner: 2 })).nextStep, /^2 open risks, blockers or decisions have no owner/);
  assert.match(nextWorkspaceStep(with_(linked)).stage, /ready to share/);
});

test("progress counts the workspace steps done", () => {
  const steps = workspaceSteps(with_({ feedback_rows: 10, backlog_items: 3, on_roadmap: 3, now_items: 2, now_without_metric: ["A"] }));
  assert.deepEqual(
    steps.map((s) => s.done),
    [true, true, true, false, true],
  );
  const live = liveYouAreHere(YOU_ARE_HERE.backlog, with_({ backlog_items: 1 }));
  assert.deepEqual(live.progress, { current: 1, total: 5, label: "1 of 5 workspace steps done" });
});

test("nameList keeps it short", () => {
  assert.equal(nameList(["A"]), "“A”");
  assert.equal(nameList(["A", "B"]), "“A” and “B”");
  assert.equal(nameList(["A", "B", "C", "D", "E"]), "“A”, “B”, “C” and 2 more");
});

test("parseProgress refuses a response without the expected shape", () => {
  assert.deepEqual(parseProgress(EMPTY), EMPTY);
  assert.equal(parseProgress({ ...EMPTY, now_without_metric: [1] }), null);
  assert.equal(parseProgress({ documents: 1 }), null);
  assert.equal(parseProgress(null), null);
});
