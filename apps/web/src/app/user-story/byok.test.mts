// Roda com `npm test`. "Use your own Anthropic key" (US-046) e a cota visivel
// (US-047), direto na logica, sem renderizar nada.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  BYOK_KEY,
  byokHeaders,
  demoExhausted,
  EMPTY_BYOK,
  isKeyFormat,
  keyModelMismatch,
  keyProvider,
  modeText,
  modelCost,
  modelLabel,
  modelProvider,
  notEvaluatedModels,
  parseQuota,
  readByok,
  writeByok,
  type Quota,
} from "./byok.ts";
import type { StorageLike } from "./saved.ts";

function memory(): StorageLike & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
    removeItem: (key) => void data.delete(key),
  };
}

const KEY = "sk-ant-api03-abc_DEF-123";

const QUOTA: Quota = {
  demo_available: true,
  demo_model: "claude-sonnet-5",
  remaining: 3,
  remaining_for_you: 3,
  per_ip_limit: 3,
  per_ip_window_minutes: 60,
  remaining_today: 10,
  daily_limit: 10,
  retry_after_seconds: null,
  byok_models: ["claude-haiku-5-5", "claude-sonnet-5"],
  byok_default_model: "claude-haiku-5-5",
};

test("by default the key goes to sessionStorage only, so closing the tab forgets it", () => {
  const session = memory();
  const local = memory();
  writeByok(session, local, { apiKey: KEY, model: "claude-haiku-5-5", remember: false });

  assert.ok(session.data.has(BYOK_KEY));
  assert.equal(local.data.has(BYOK_KEY), false);
  // "Fechar a aba": a sessionStorage some, e a pagina reaberta le um campo vazio.
  assert.deepEqual(readByok(memory(), local), EMPTY_BYOK);
});

test("'Remember on this browser' keeps the key in localStorage across tabs", () => {
  const session = memory();
  const local = memory();
  writeByok(session, local, { apiKey: KEY, model: "claude-sonnet-5", remember: true });

  assert.equal(session.data.has(BYOK_KEY), false);
  assert.deepEqual(readByok(memory(), local), {
    apiKey: KEY,
    model: "claude-sonnet-5",
    remember: true,
  });
});

test("unticking 'Remember' removes the key from localStorage at once", () => {
  const session = memory();
  const local = memory();
  writeByok(session, local, { apiKey: KEY, model: "", remember: true });
  writeByok(session, local, { apiKey: KEY, model: "", remember: false });

  assert.equal(local.data.has(BYOK_KEY), false);
  assert.equal(readByok(session, local).apiKey, KEY);
});

test("clearing the key removes it from both storages", () => {
  const session = memory();
  const local = memory();
  writeByok(session, local, { apiKey: KEY, model: "", remember: true });
  writeByok(session, local, { apiKey: "  ", model: "", remember: true });

  assert.equal(local.data.size + session.data.size, 0);
});

test("blocked or broken storage never throws and reads as no key", () => {
  const broken: StorageLike = {
    getItem: () => {
      throw new Error("blocked");
    },
    setItem: () => {
      throw new Error("blocked");
    },
    removeItem: () => {
      throw new Error("blocked");
    },
  };
  writeByok(broken, broken, { apiKey: KEY, model: "", remember: false });
  assert.deepEqual(readByok(broken, null), EMPTY_BYOK);

  const garbage = memory();
  garbage.setItem(BYOK_KEY, "{not json");
  assert.deepEqual(readByok(garbage, null), EMPTY_BYOK);
});

test("key format matches what the API accepts", () => {
  assert.ok(isKeyFormat(KEY));
  assert.ok(isKeyFormat(`  ${KEY}  `));
  assert.equal(isKeyFormat("sk-proj-123"), false);
  assert.equal(isKeyFormat("sk-ant-"), false);
  assert.equal(isKeyFormat("sk-ant-has space"), false);
});

test("headers carry the key and model only when the key looks valid", () => {
  assert.deepEqual(byokHeaders({ apiKey: KEY, model: "claude-sonnet-5", remember: false }), {
    "X-User-Api-Key": KEY,
    "X-User-Model": "claude-sonnet-5",
  });
  assert.deepEqual(byokHeaders({ apiKey: KEY, model: "", remember: false }), {
    "X-User-Api-Key": KEY,
  });
  assert.deepEqual(byokHeaders({ apiKey: "oops", model: "claude-sonnet-5", remember: false }), {});
  assert.deepEqual(byokHeaders(EMPTY_BYOK), {});
});

test("the mode is always stated: demo with the count, or the visitor's key", () => {
  assert.equal(modeText(EMPTY_BYOK, QUOTA), "Free demo — 3 generations left this hour (Sonnet 5)");
  assert.equal(
    modeText(EMPTY_BYOK, { ...QUOTA, remaining: 2, remaining_today: 2 }),
    "Free demo — 2 generations left today (Sonnet 5)",
  );
  assert.equal(
    modeText(EMPTY_BYOK, { ...QUOTA, remaining: 1, remaining_for_you: 3, remaining_today: 1 }),
    "Free demo — 1 generation left today (Sonnet 5)",
  );
  assert.equal(
    modeText({ apiKey: KEY, model: "claude-sonnet-5", remember: false }, QUOTA),
    "Using your key — Sonnet 5",
  );
  // Sem modelo escolhido, vale o padrao do BYOK.
  assert.equal(modeText({ apiKey: KEY, model: "", remember: false }, QUOTA), "Using your key — Haiku 5.5");
  // Sem cota (API dormindo): o modo, sem numero inventado.
  assert.equal(modeText(EMPTY_BYOK, null), "Free demo");
  assert.equal(modeText({ apiKey: KEY, model: "", remember: false }, null), "Using your key");
});

test("an exhausted demo says so and is detected", () => {
  const hourGone = { ...QUOTA, remaining: 0, remaining_for_you: 0, retry_after_seconds: 1200 };
  assert.equal(modeText(EMPTY_BYOK, hourGone), "Free demo — no generations left this hour (Sonnet 5)");
  assert.ok(demoExhausted(hourGone));

  const dayGone = { ...QUOTA, remaining: 0, remaining_today: 0 };
  assert.equal(modeText(EMPTY_BYOK, dayGone), "Free demo — no generations left today (Sonnet 5)");

  const off = { ...QUOTA, demo_available: false, remaining: 0 };
  assert.equal(modeText(EMPTY_BYOK, off), "Free demo unavailable — use your own key");
  assert.ok(demoExhausted(off));

  assert.equal(demoExhausted(QUOTA), false);
  assert.equal(demoExhausted(null), false);
});

test("a typo in the key does not switch the mode", () => {
  assert.match(modeText({ apiKey: "sk-ant", model: "", remember: false }, QUOTA), /^Free demo/);
});

test("every allowed model has a label and a measured cost", () => {
  for (const model of QUOTA.byok_models) {
    assert.notEqual(modelLabel(model), model, model);
    assert.match(modelCost(model), /^about \$\d/, model);
  }
  assert.equal(modelLabel("claude-new"), "claude-new");
  assert.equal(modelCost("claude-new"), "cost not measured yet");
});

test("parseQuota accepts the API shape and rejects anything else", () => {
  assert.deepEqual(parseQuota(QUOTA), QUOTA);
  assert.equal(parseQuota(null), null);
  assert.equal(parseQuota({ ...QUOTA, remaining: "3" }), null);
  assert.equal(parseQuota({ detail: "Not Found" }), null);
});

// --- F8-S5 (US-088): OpenAI and Gemini keys ---------------------------------------

const OPENAI_KEY = "sk-proj-Test0penAIkey_1234567890abcdef";
const GEMINI_KEY = "AIzaSyTestGeminiKey_1234567890abcdef";

test("each provider's key format is recognised, Anthropic's first", () => {
  assert.equal(keyProvider(KEY), "anthropic");
  assert.equal(keyProvider(OPENAI_KEY), "openai");
  assert.equal(keyProvider(`  ${GEMINI_KEY} `), "gemini");
  assert.equal(keyProvider("sk-proj-123"), null);
  assert.equal(keyProvider("lin_api_abc"), null);
  assert.ok(isKeyFormat(OPENAI_KEY));
  assert.ok(isKeyFormat(GEMINI_KEY));
});

test("the model decides the provider, as in the API", () => {
  assert.equal(modelProvider("claude-haiku-5-5"), "anthropic");
  assert.equal(modelProvider("gpt-5.4-mini"), "openai");
  assert.equal(modelProvider("gemini-3.5-flash-lite"), "gemini");
});

test("a key of one provider with a model of another is flagged before sending", () => {
  assert.equal(keyModelMismatch(KEY, "claude-haiku-5-5"), null);
  assert.equal(keyModelMismatch(OPENAI_KEY, "gpt-5.4-mini"), null);
  assert.equal(
    keyModelMismatch(OPENAI_KEY, "claude-haiku-5-5"),
    "This looks like a key from OpenAI, but Haiku 5.5 is a model from Anthropic.",
  );
  assert.equal(keyModelMismatch("typo", "claude-haiku-5-5"), null);
});

test("not evaluated models come from the API and are labelled, never priced", () => {
  assert.deepEqual(notEvaluatedModels(QUOTA), []);
  assert.deepEqual(notEvaluatedModels(null), []);
  const quota = { ...QUOTA, byok_not_evaluated_models: ["gpt-5.4-mini", "gemini-3.5-flash-lite"] };
  assert.deepEqual(parseQuota(quota), quota);
  assert.deepEqual(notEvaluatedModels(quota), ["gpt-5.4-mini", "gemini-3.5-flash-lite"]);
  for (const model of notEvaluatedModels(quota)) {
    assert.notEqual(modelLabel(model), model);
    assert.equal(modelCost(model), "not evaluated yet");
  }
  assert.equal(parseQuota({ ...QUOTA, byok_not_evaluated_models: [1] }), null);
});
