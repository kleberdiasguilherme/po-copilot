// Roda com `npm test`. Garante as regras da navegacao (US-043) e da home
// honesta (US-037) direto nos dados, sem renderizar nada.

import assert from "node:assert/strict";
import { test } from "node:test";

import { EXAMPLE_INPUT, EXAMPLE_OUTPUT } from "./example.ts";
import { HERO_BADGE, HERO_TEXT, OG_TEXT } from "./hero.ts";
import {
  DEMO_PER_HOUR,
  MODULES,
  STATUS_LABEL,
  YOU_ARE_HERE,
  findPlannedModule,
  plannedModules,
} from "./status.ts";

test("navigation has the ten modules of the plan, in order", () => {
  assert.deepEqual(
    MODULES.map((item) => item.label),
    [
      "Home",
      "RAG context",
      "User stories",
      "Feedback",
      "Backlog",
      "Roadmap",
      "Evals",
      "Workflow",
      "Metrics & costs",
      "Case",
    ],
  );
});

test("slugs and hrefs are unique", () => {
  assert.equal(new Set(MODULES.map((item) => item.slug)).size, MODULES.length);
  assert.equal(new Set(MODULES.map((item) => item.href)).size, MODULES.length);
});

test("every status has a label and every module a done criterion", () => {
  for (const item of MODULES) {
    assert.ok(STATUS_LABEL[item.status], item.slug);
    assert.ok(item.doneWhen.length > 0, item.slug);
  }
});

test("every module without its own page resolves to a planned page (no 404)", () => {
  const planned = plannedModules();
  // Desde a F9-S2 todo modulo tem pagina propria; a rota /[module] fica para
  // um modulo novo que entre como planned.
  assert.equal(planned.length, 0);
  for (const item of planned) {
    assert.notEqual(item.status, "live", `${item.slug} is live but has no page`);
    assert.equal(findPlannedModule(item.href.slice(1)), item);
  }
  assert.equal(findPlannedModule("does-not-exist"), undefined);
  assert.equal(findPlannedModule("user-story"), undefined);
});

test("only the home, RAG context, the User Story Generator, Feedback, Backlog, Roadmap, Evals, Workflow and Metrics are live", () => {
  assert.deepEqual(
    MODULES.filter((item) => item.status === "live").map((item) => item.slug),
    [
      "home",
      "rag-context",
      "user-stories",
      "feedback",
      "backlog",
      "roadmap",
      "evals",
      "workflow",
      "metrics",
    ],
  );
});

test("Case has its own page and is a draft (building) until the pilot, since F9 Session 2", () => {
  const item = MODULES.find((m) => m.slug === "case");
  assert.equal(item?.href, "/case");
  assert.equal(item?.status, "building");
  assert.equal(findPlannedModule("case"), undefined);
  assert.match(item?.summary ?? "", /every number with its source/);
  assert.match(item?.summary ?? "", /pilot results are not yet in it/);
});

test("Metrics has its own page and is live since F8 Session 1", () => {
  const metrics = MODULES.find((item) => item.slug === "metrics");
  assert.equal(metrics?.href, "/metrics");
  assert.equal(metrics?.status, "live");
  assert.equal(findPlannedModule("metrics"), undefined);
});

test("Workflow has its own page and is live since F7 Session 1", () => {
  const workflow = MODULES.find((item) => item.slug === "workflow");
  assert.equal(workflow?.href, "/workflow");
  assert.equal(workflow?.status, "live");
  assert.equal(findPlannedModule("workflow"), undefined);
  assert.match(workflow?.summary ?? "", /approve, edit or discard/);
});

test("Evals has its own page and is live since F6 Session 4", () => {
  const evals = MODULES.find((item) => item.slug === "evals");
  assert.equal(evals?.href, "/evals");
  assert.equal(evals?.status, "live");
  assert.equal(findPlannedModule("evals"), undefined);
});

test("RAG context has its own page and is live since F1 Session 5", () => {
  const rag = MODULES.find((item) => item.slug === "rag-context");
  assert.equal(rag?.href, "/context");
  assert.equal(rag?.status, "live");
  assert.doesNotMatch(rag?.summary ?? "", /^Will /);
  assert.equal(findPlannedModule("context"), undefined);
});

test("planned modules are described in the future tense", () => {
  for (const item of MODULES.filter((m) => m.status === "planned" || m.status === "blocked")) {
    assert.match(item.summary, /^Will /, item.slug);
  }
});

test("a module still being built says what is not there yet", () => {
  for (const item of MODULES.filter((m) => m.status === "building")) {
    assert.match(item.summary, /\bnext\b|\bnot yet\b|\bcoming\b/i, item.slug);
  }
});

test("Feedback has its own page and is live since F3 Session 4", () => {
  const feedback = MODULES.find((item) => item.slug === "feedback");
  assert.equal(feedback?.status, "live");
  assert.equal(findPlannedModule("feedback"), undefined);
  assert.doesNotMatch(feedback?.summary ?? "", /^Will |\bnext\b/);
  assert.match(feedback?.summary ?? "", /turns an opportunity into a user story/);
});

test("Backlog has its own page and is live since F4 Session 4", () => {
  const backlog = MODULES.find((item) => item.slug === "backlog");
  assert.equal(backlog?.href, "/backlog");
  assert.equal(backlog?.status, "live");
  assert.equal(findPlannedModule("backlog"), undefined);
  assert.match(backlog?.summary ?? "", /computed in code/);
  assert.match(backlog?.summary ?? "", /approve, change or reject it with a reason/);
  assert.doesNotMatch(backlog?.summary ?? "", /^Will |\bnext\b|coming/);
});

test("Roadmap has its own page and is live since F5 Session 3", () => {
  const roadmap = MODULES.find((item) => item.slug === "roadmap");
  assert.equal(roadmap?.href, "/roadmap");
  assert.equal(roadmap?.status, "live");
  assert.equal(findPlannedModule("roadmap"), undefined);
  assert.match(roadmap?.summary ?? "", /Now \/ Next \/ Later view of the backlog/);
  assert.match(roadmap?.summary ?? "", /executive view/);
  assert.doesNotMatch(roadmap?.summary ?? "", /^Will |\bnext\b|coming/);
});

test("the hero announces RAG only if RAG is live", () => {
  const rag = MODULES.find((item) => item.slug === "rag-context");
  if (rag?.status !== "live") assert.doesNotMatch(HERO_TEXT, /RAG|retrieval/i);
});

test("the home describes the product that is live, not only the generator (review 20/12)", () => {
  const live = MODULES.filter((item) => item.status === "live").length;
  assert.ok(live > 2);
  assert.doesNotMatch(YOU_ARE_HERE.home.why, /the module that is live today/);
  assert.match(YOU_ARE_HERE.home.why, new RegExp(`${live - 1} modules are live`));
  for (const text of [HERO_TEXT, HERO_BADGE, OG_TEXT]) {
    assert.doesNotMatch(text, /active development|only the User Story/i);
    // Case e rascunho (building) ate o piloto: a home nao o anuncia.
    assert.doesNotMatch(text, /\bcase\b/i);
  }
  assert.match(HERO_BADGE, /documents/);
  assert.match(HERO_BADGE, /feedback/);
  assert.match(HERO_BADGE, /backlog/);
  assert.match(HERO_BADGE, /roadmap/);
});

test("the static demo limit matches the API default of ADR-016", async () => {
  const { readFileSync } = await import("node:fs");
  const config = readFileSync(new URL("../../../api/app/config.py", import.meta.url), "utf8");
  const match = /^\s*rate_limit_requests: int = (\d+)$/m.exec(config);
  assert.equal(Number(match?.[1]), DEMO_PER_HOUR);
  assert.match(YOU_ARE_HERE.userStory.why, new RegExp(`up to ${DEMO_PER_HOUR} generations per hour`));
});

test("you-are-here blocks have every field and a coherent progress", () => {
  for (const [page, data] of Object.entries(YOU_ARE_HERE)) {
    for (const field of ["stage", "nextStep", "why", "doneWhen"] as const) {
      assert.ok(data[field].trim(), `${page}.${field}`);
    }
    const { current, total } = data.progress;
    assert.ok(current >= 0 && current <= total && total > 0, page);
  }
});

test("you-are-here says the demo is limited and real use is with your own key", () => {
  for (const data of [YOU_ARE_HERE.home, YOU_ARE_HERE.userStory]) {
    assert.match(data.why, /free demo/i);
    assert.match(data.why, /your own Anthropic key/);
  }
});

test("the static example is a complete, short pair", () => {
  assert.ok(EXAMPLE_INPUT.length >= 10 && EXAMPLE_INPUT.length <= 4000);
  assert.ok(EXAMPLE_OUTPUT.acceptance_criteria.length >= 1);
  for (const criterion of EXAMPLE_OUTPUT.acceptance_criteria) {
    assert.ok(criterion.given.length && criterion.when.length && criterion.then.length);
  }
});
