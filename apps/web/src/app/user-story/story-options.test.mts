// Roda com `npm test`. Contexto e campos opcionais do gerador (F2-S1, US-054).

import assert from "node:assert/strict";
import { test } from "node:test";

import type { StorageLike } from "./saved.ts";
import {
  contextPayload,
  EMPTY_OPTIONS,
  filledCount,
  keepExisting,
  NO_SOURCES,
  OPTIONS_KEY,
  parseStorySources,
  readOptions,
  requestBody,
  sourcesError,
  sourcesNote,
  sourcesPayload,
  toggleDocument,
  writeOptions,
  type StorySource,
} from "./story-options.ts";

const WORKSPACE = { id: "11111111-2222-4333-8444-555555555555", token: "tok" };
const DESCRIPTION = "Customers keep asking how refunds work.";

function memory(): StorageLike & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
    removeItem: (key) => void data.delete(key),
  };
}

test("no field and no source: the body is exactly the description", () => {
  assert.deepEqual(requestBody(DESCRIPTION, EMPTY_OPTIONS, WORKSPACE, NO_SOURCES), {
    description: DESCRIPTION,
  });
  const blanks = { ...EMPTY_OPTIONS, persona: "  ", knownFacts: "\n" };
  assert.deepEqual(requestBody(DESCRIPTION, blanks, null, NO_SOURCES), { description: DESCRIPTION });
});

test("only filled fields go, trimmed and with the API names", () => {
  const options = {
    ...EMPTY_OPTIONS,
    persona: " Support agent ",
    knownFacts: "30% of tickets are refunds",
    targetMetric: "",
  };
  assert.deepEqual(contextPayload(options), {
    persona: "Support agent",
    known_facts: "30% of tickets are refunds",
  });
});

test("the output language alone is a context", () => {
  assert.deepEqual(contextPayload({ ...EMPTY_OPTIONS, outputLanguage: "pt-BR" }), {
    output_language: "pt-BR",
  });
  assert.equal(filledCount({ ...EMPTY_OPTIONS, outputLanguage: "pt-BR", platform: "Web" }), 2);
  assert.equal(filledCount(EMPTY_OPTIONS), 0);
});

test("sources: all documents, some, or none", () => {
  const all = { use: true, all: true, documentIds: [] };
  assert.deepEqual(sourcesPayload(WORKSPACE, all), { workspace_id: WORKSPACE.id });

  const some = toggleDocument(all, "doc-a");
  assert.equal(some.all, false);
  assert.deepEqual(sourcesPayload(WORKSPACE, some), {
    workspace_id: WORKSPACE.id,
    document_ids: ["doc-a"],
  });

  assert.equal(sourcesPayload(WORKSPACE, NO_SOURCES), undefined);
  assert.equal(sourcesPayload(null, all), undefined);
});

test("using sources with every document unticked is an error, not a silent demo", () => {
  const none = toggleDocument(toggleDocument(NO_SOURCES, "a"), "a");
  const choice = { ...none, use: true };
  assert.match(sourcesError(choice) ?? "", /at least one document/);
  assert.equal(sourcesPayload(WORKSPACE, choice), undefined);
  assert.equal(sourcesError({ ...choice, use: false }), null);
});

test("a removed document leaves the selection", () => {
  const choice = { use: true, all: false, documentIds: ["a", "b"] };
  assert.deepEqual(keepExisting(choice, ["b", "c"]).documentIds, ["b"]);
});

test("the request carries context and sources together", () => {
  const body = requestBody(
    DESCRIPTION,
    { ...EMPTY_OPTIONS, platform: "Web" },
    WORKSPACE,
    { use: true, all: true, documentIds: [] },
  );
  assert.deepEqual(body, {
    description: DESCRIPTION,
    context: { platform: "Web" },
    sources: { workspace_id: WORKSPACE.id },
  });
  // O token nunca vai no corpo: so no cabecalho.
  assert.ok(!JSON.stringify(body).includes("tok"));
});

const SOURCE: StorySource = {
  chunk_id: "c1",
  document_id: "d1",
  document_title: "Refund policy",
  position: 0,
  text: "Refunds within 30 days.",
  similarity: 0.6,
};

test("sources from the done event", () => {
  assert.equal(parseStorySources(null), null);
  assert.equal(parseStorySources(undefined), null);
  assert.deepEqual(parseStorySources([]), []);
  assert.deepEqual(parseStorySources([SOURCE]), [SOURCE]);
  assert.equal(parseStorySources([{ chunk_id: 1 }]), null);
});

test("the note says what the story was written from", () => {
  assert.equal(sourcesNote(null), null);
  assert.match(sourcesNote([]) ?? "", /description alone/);
  assert.equal(
    sourcesNote([SOURCE, { ...SOURCE, chunk_id: "c2" }]),
    "Written with 2 passages from: Refund policy.",
  );
});

test("options survive a reload, and empty options leave nothing behind", () => {
  const storage = memory();
  const options = { ...EMPTY_OPTIONS, persona: "Agent", outputLanguage: "pt-BR" as const };
  writeOptions(storage, options);
  assert.deepEqual(readOptions(storage), options);

  writeOptions(storage, EMPTY_OPTIONS);
  assert.equal(storage.data.has(OPTIONS_KEY), false);
});

test("broken or hand-edited storage falls back to empty", () => {
  const storage = memory();
  storage.setItem(OPTIONS_KEY, "{not json");
  assert.deepEqual(readOptions(storage), EMPTY_OPTIONS);
  storage.setItem(OPTIONS_KEY, JSON.stringify({ persona: 3, outputLanguage: "fr" }));
  assert.deepEqual(readOptions(storage), EMPTY_OPTIONS);
  assert.deepEqual(readOptions(null), EMPTY_OPTIONS);
});
