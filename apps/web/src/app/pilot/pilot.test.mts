import assert from "node:assert/strict";
import test from "node:test";

import {
  entryProblem,
  EXIT_FORM_WHEN,
  exitBody,
  exitProblem,
  INVITE_HEADER,
  normalizeCode,
  parsePilotStatus,
  PILOT_KEY,
  pilotExhausted,
  pilotHeaders,
  pilotModeText,
  RATED_MODULES,
  readInviteCode,
  writeInviteCode,
  type ExitForm,
  type PilotStatus,
} from "./pilot.ts";

function memory(): Storage {
  const data = new Map<string, string>();
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
    clear: () => data.clear(),
    key: () => null,
    get length() {
      return data.size;
    },
  };
}

const STATUS: PilotStatus = {
  mode: "pilot",
  label: "pilot-1",
  model: "claude-haiku-5-5",
  daily_quota: 30,
  remaining_today: 28,
  budget_available: true,
  expires_at: "2027-01-08T12:00:00Z",
  entry_form_done: false,
  exit_form_done: false,
};

test("codes are normalized like the API does", () => {
  assert.equal(normalizeCode("  pc-abcd-efgh "), "PC-ABCD-EFGH");
  assert.equal(normalizeCode("PC-ABCD"), null);
  assert.equal(normalizeCode(""), null);
});

test("the code is saved, read back and removed", () => {
  const storage = memory();
  writeInviteCode(storage, "pc-abcd-efgh");
  assert.equal(storage.getItem(PILOT_KEY), "PC-ABCD-EFGH");
  assert.equal(readInviteCode(storage), "PC-ABCD-EFGH");
  assert.deepEqual(pilotHeaders(storage), { [INVITE_HEADER]: "PC-ABCD-EFGH" });

  writeInviteCode(storage, "garbage");
  assert.equal(readInviteCode(storage), null);
  assert.deepEqual(pilotHeaders(storage), {});
});

test("no header outside the browser", () => {
  assert.deepEqual(pilotHeaders(), {});
});

test("the status is parsed strictly", () => {
  assert.deepEqual(parsePilotStatus(STATUS), STATUS);
  assert.equal(parsePilotStatus({ ...STATUS, mode: "demo" }), null);
  assert.equal(parsePilotStatus({ ...STATUS, remaining_today: "2" }), null);
  assert.equal(parsePilotStatus(null), null);
});

test("the mode line says Pilot, and the budget wins over the quota", () => {
  assert.equal(pilotModeText(STATUS, "Haiku 5.5"), "Pilot — 28 generations left today (Haiku 5.5)");
  assert.equal(
    pilotModeText({ ...STATUS, remaining_today: 1 }, "Haiku 5.5"),
    "Pilot — 1 generation left today (Haiku 5.5)",
  );
  const empty = { ...STATUS, remaining_today: 0 };
  assert.match(pilotModeText(empty, "Haiku 5.5"), /no generations left/);
  assert.ok(pilotExhausted(empty));
  const broke = { ...STATUS, budget_available: false, remaining_today: 0 };
  assert.equal(pilotModeText(broke, "Haiku 5.5"), "Pilot — budget used up, use your own key");
  assert.ok(!pilotExhausted(STATUS));
  assert.ok(!pilotExhausted(null));
});

test("the entry form asks for every answer", () => {
  const full = { role: "product_owner", team_size: "4-8", minutes_per_story_before: 45, tool: "jira" };
  assert.equal(entryProblem(full), null);
  assert.match(entryProblem({ ...full, role: "" }) ?? "", /role/);
  assert.match(entryProblem({ ...full, minutes_per_story_before: Number.NaN }) ?? "", /minutes/);
  assert.match(entryProblem({ ...full, minutes_per_story_before: 0 }) ?? "", /minutes/);
});

test("the exit body sends the name only with permission, and only the ratings given", () => {
  const form: ExitForm = {
    ratings: { story: 5, rag: null, backlog: 3 },
    would_use_again: "yes",
    missing: "  export to our tool  ",
    quote_permission: "anonymous",
    quote_name: "Pat Example",
  };
  assert.equal(exitProblem(form), null);
  assert.deepEqual(exitBody(form), {
    would_use_again: "yes",
    missing: "export to our tool",
    quote_permission: "anonymous",
    rating_story: 5,
    rating_backlog: 3,
  });
  const named = { ...form, quote_permission: "with_name" as const };
  assert.equal(exitBody(named).quote_name, "Pat Example");
  assert.match(exitProblem({ ...named, quote_name: " " }) ?? "", /name/);
  assert.match(exitProblem({ ...form, would_use_again: "" }) ?? "", /again/);
});

test("the exit form rates Metrics & costs and Evals, and says it is sent once, at the end", () => {
  const modules = RATED_MODULES.map(([m]) => m);
  assert.deepEqual(modules, ["story", "rag", "feedback", "backlog", "roadmap", "workflow", "metrics", "evals"]);
  const form: ExitForm = {
    ratings: { metrics: 4, evals: 2 },
    would_use_again: "maybe",
    missing: "",
    quote_permission: "no",
    quote_name: "",
  };
  const body = exitBody(form);
  assert.equal(body.rating_metrics, 4);
  assert.equal(body.rating_evals, 2);
  assert.match(EXIT_FORM_WHEN, /once, at the end of the pilot/);
  assert.match(EXIT_FORM_WHEN, /not on the first day/);
});
