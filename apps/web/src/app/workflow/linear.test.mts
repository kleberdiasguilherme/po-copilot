// Roda com `npm test`. "Connect Linear" (US-081): onde a chave fica, o que vai
// no cabecalho, o corpo da confirmacao e a leitura das respostas.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  LINEAR_KEY,
  createBody,
  isLinearKeyFormat,
  linearHeaders,
  parseCreated,
  parsePreview,
  parseTeams,
  readLinear,
  safeLinearUrl,
  teamLabel,
  writeLinear,
  type LinearPreview,
} from "./linear.ts";

const KEY = "lin_api_test123";

function fakeStorage() {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
  };
}

test("the key stays in sessionStorage by default and leaves on disconnect", () => {
  const session = fakeStorage();
  const local = fakeStorage();
  writeLinear(session, local, { apiKey: ` ${KEY} `, remember: false });
  assert.equal(local.data.size, 0);
  assert.deepEqual(readLinear(session, local), { apiKey: KEY, remember: false });

  writeLinear(session, local, { apiKey: KEY, remember: true });
  assert.equal(session.data.has(LINEAR_KEY), false);
  assert.deepEqual(readLinear(session, local), { apiKey: KEY, remember: true });

  writeLinear(session, local, { apiKey: "", remember: true });
  assert.equal(session.data.size + local.data.size, 0);
  assert.deepEqual(readLinear(session, local), { apiKey: "", remember: false });
});

test("a broken stored value counts as no key", () => {
  const session = fakeStorage();
  session.setItem(LINEAR_KEY, "{not json");
  assert.equal(readLinear(session, null).apiKey, "");
});

test("only a key in the Linear format goes in the header", () => {
  assert.ok(isLinearKeyFormat(KEY));
  assert.ok(!isLinearKeyFormat("sk-ant-test-123"));
  assert.deepEqual(linearHeaders({ apiKey: KEY, remember: false }), { "X-Linear-Api-Key": KEY });
  assert.deepEqual(linearHeaders({ apiKey: "nope", remember: false }), {});
});

const PREVIEW: LinearPreview = {
  team: { id: "team-1", key: "ENG", name: "Engineering" },
  title: "Reset password",
  description: "**As a** customer…",
  labels: ["po-copilot", "user-story"],
  draft_hash: "a".repeat(64),
  previous_exports: [],
};

test("the create body carries the explicit confirmation and the hash shown", () => {
  assert.deepEqual(createBody(PREVIEW, "  Kleber   Dias "), {
    team_id: "team-1",
    draft_hash: "a".repeat(64),
    confirmed: true,
    approved_by: "Kleber Dias",
  });
  assert.equal("approved_by" in createBody(PREVIEW, "  "), false);
});

test("parsers accept the API shapes and reject the rest", () => {
  assert.deepEqual(parseTeams({ teams: [PREVIEW.team] }), [PREVIEW.team]);
  assert.equal(parseTeams({ teams: [{ id: 1 }] }), null);
  assert.deepEqual(parsePreview(PREVIEW), PREVIEW);
  assert.equal(parsePreview({ ...PREVIEW, labels: [1] }), null);
  const created = {
    identifier: "ENG-42",
    url: "https://linear.app/t/issue/ENG-42",
    title: "Reset password",
    team: PREVIEW.team,
    labels: PREVIEW.labels,
    created_labels: [],
  };
  assert.deepEqual(parseCreated(created), created);
  assert.equal(parseCreated({ ...created, url: 3 }), null);
});

test("only https Linear links become links", () => {
  assert.equal(safeLinearUrl("https://linear.app/t/issue/ENG-42"), "https://linear.app/t/issue/ENG-42");
  assert.equal(safeLinearUrl("javascript:alert(1)"), null);
  assert.equal(safeLinearUrl("https://evil.example/linear.app"), null);
  assert.equal(teamLabel(PREVIEW.team), "Engineering (ENG)");
});
