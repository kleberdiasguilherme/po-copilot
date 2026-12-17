// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addToHistory,
  DRAFT_KEY,
  HISTORY_KEY,
  HISTORY_LIMIT,
  isOutOfDate,
  readDraft,
  readHistory,
  removeFromHistory,
  updateInHistory,
  writeDraft,
  writeHistory,
  type SavedGeneration,
  type StorageLike,
} from "./saved.ts";
import type { UserStory } from "./types";

const STORY: UserStory = {
  title: "Export filtered report as CSV",
  as_a: "sales manager",
  i_want: "to export the filtered report",
  so_that: "finance gets the numbers",
  assumptions: ["[confirm] CSV is enough"],
  acceptance_criteria: [
    { scenario: "Export", given: ["a filter"], when: ["I export"], then: ["a file downloads"] },
  ],
  definition_of_done: ["Tested"],
  edge_cases: [],
  open_questions: [],
  out_of_scope: [],
  success_metric: { metric: "Exports", how_to_measure: "Count them" },
  size_warning: { too_big: false, reason: "" },
};

function generation(n: number): SavedGeneration {
  return {
    generationId: `id-${n}`,
    promptVersion: "user_story_v2",
    createdAt: `2026-12-16T10:${String(n).padStart(2, "0")}:00.000Z`,
    input: `Description number ${n}`,
    story: { ...STORY, title: `Story ${n}` },
  };
}

class MemoryStorage implements StorageLike {
  data = new Map<string, string>();
  getItem(key: string) {
    return this.data.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
}

// Como a navegacao privada de alguns navegadores: toda operacao levanta erro.
const BLOCKED: StorageLike = {
  getItem() {
    throw new Error("SecurityError");
  },
  setItem() {
    throw new Error("QuotaExceededError");
  },
  removeItem() {
    throw new Error("SecurityError");
  },
};

test("a draft with its result survives a round trip (reload)", () => {
  const storage = new MemoryStorage();
  const draft = { description: "Users cannot export.", result: generation(1) };

  assert.equal(writeDraft(storage, draft), true);

  assert.deepEqual(readDraft(storage), draft);
});

test("a draft without a result is restored too", () => {
  const storage = new MemoryStorage();
  writeDraft(storage, { description: "half typed", result: null });

  assert.deepEqual(readDraft(storage), { description: "half typed", result: null });
});

test("blocked storage neither throws nor saves", () => {
  assert.equal(writeDraft(BLOCKED, { description: "x", result: null }), false);
  assert.equal(writeHistory(BLOCKED, [generation(1)]), false);
  assert.equal(readDraft(BLOCKED), null);
  assert.deepEqual(readHistory(BLOCKED), []);
});

test("no storage at all behaves like an empty one", () => {
  assert.equal(writeDraft(null, { description: "x", result: null }), false);
  assert.equal(readDraft(null), null);
  assert.deepEqual(readHistory(null), []);
});

test("corrupt JSON is ignored", () => {
  const storage = new MemoryStorage();
  storage.setItem(DRAFT_KEY, "{not json");
  storage.setItem(HISTORY_KEY, "[1,");

  assert.equal(readDraft(storage), null);
  assert.deepEqual(readHistory(storage), []);
});

test("a result with a broken story is dropped, the description kept", () => {
  const storage = new MemoryStorage();
  const broken = { ...generation(1), story: { ...STORY, acceptance_criteria: "nope" } };
  storage.setItem(DRAFT_KEY, JSON.stringify({ description: "kept", result: broken }));

  assert.deepEqual(readDraft(storage), { description: "kept", result: null });
});

test("one broken history item does not take the others with it", () => {
  const storage = new MemoryStorage();
  storage.setItem(
    HISTORY_KEY,
    JSON.stringify([generation(1), { generationId: "x" }, generation(2)]),
  );

  assert.deepEqual(
    readHistory(storage).map((item) => item.generationId),
    ["id-1", "id-2"],
  );
});

test("history keeps only the 10 most recent, newest first", () => {
  let history: SavedGeneration[] = [];
  for (let n = 1; n <= 12; n++) history = addToHistory(history, generation(n));

  assert.equal(history.length, HISTORY_LIMIT);
  assert.equal(history[0].generationId, "id-12");
  assert.equal(history.at(-1)?.generationId, "id-3");
});

test("the same generation is not listed twice", () => {
  const history = addToHistory(addToHistory([], generation(1)), generation(1));

  assert.equal(history.length, 1);
});

test("a history item can be deleted", () => {
  const history = [generation(1), generation(2), generation(3)];

  assert.deepEqual(
    removeFromHistory(history, "id-2").map((item) => item.generationId),
    ["id-1", "id-3"],
  );
});

test("an edited story keeps its place in the history", () => {
  const history = [generation(3), generation(2), generation(1)];
  const edited = { ...generation(2), story: { ...STORY, title: "Edited" }, edited: ["story" as const] };

  const updated = updateInHistory(history, edited);
  assert.deepEqual(
    updated.map((item) => item.generationId),
    ["id-3", "id-2", "id-1"],
  );
  assert.equal(updated[1].story.title, "Edited");
  // Fora do historico, entra no topo.
  assert.equal(updateInHistory([generation(1)], generation(9))[0].generationId, "id-9");
});

test("an edited story with its provenance survives a reload", () => {
  const storage = new MemoryStorage();
  const edited = { ...generation(1), edited: ["definition_of_done" as const], updatedAt: "2026-12-17T11:00:00.000Z" };
  writeDraft(storage, { description: edited.input, result: edited });

  assert.deepEqual(readDraft(storage)?.result, edited);
});

test("history survives a round trip", () => {
  const storage = new MemoryStorage();
  const history = [generation(2), generation(1)];
  writeHistory(storage, history);

  assert.deepEqual(readHistory(storage), history);
});

test("the story is out of date once the input changes", () => {
  const result = generation(1);

  assert.equal(isOutOfDate(result, result.input), false);
  assert.equal(isOutOfDate(result, `  ${result.input}\n`), false);
  assert.equal(isOutOfDate(result, `${result.input} and more`), true);
});
