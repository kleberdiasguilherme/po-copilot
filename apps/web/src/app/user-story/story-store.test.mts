// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import type { SavedGeneration } from "./saved.ts";
import {
  canStoreInWorkspace,
  mergeHistories,
  parseStoredStories,
  storyRecordPayload,
} from "./story-store.ts";
import type { UserStory } from "./types";
import { latestVersion, withVersion } from "./versions.ts";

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

function generation(id: string, createdAt: string, extra: Partial<SavedGeneration> = {}) {
  return {
    generationId: id.repeat(32),
    promptVersion: "user_story_v3",
    createdAt,
    input: "Sales managers re-type the report.",
    story: STORY,
    ...extra,
  } satisfies SavedGeneration;
}

test("only stories with an API generation id go to the workspace", () => {
  assert.ok(canStoreInWorkspace(generation("a", "2026-12-17T10:00:00Z")));
  assert.ok(!canStoreInWorkspace({ ...generation("a", "2026-12-17T10:00:00Z"), generationId: "local-1" }));
  assert.ok(!canStoreInWorkspace({ ...generation("a", "2026-12-17T10:00:00Z"), promptVersion: "" }));
});

test("the payload carries the edited story and its provenance, nothing else", () => {
  const saved = generation("a", "2026-12-17T10:00:00Z", {
    edited: ["success_metric", "story"],
    updatedAt: "2026-12-17T11:00:00Z",
  });
  assert.deepEqual(storyRecordPayload(saved), {
    prompt_version: "user_story_v3",
    input: "Sales managers re-type the report.",
    story: STORY,
    sources: null,
    edited_sections: ["story", "success_metric"],
  });
});

test("a save that creates a version sends it along (US-058)", () => {
  const saved = withVersion(generation("a", "2026-12-17T10:00:00Z"), "user", "edit", "story");
  const payload = storyRecordPayload(saved, latestVersion(saved));
  assert.deepEqual(payload.version, { author: "user", action: "edit", section: "story" });
  // A lista de versoes nao vai no corpo: o servidor numera e guarda as dele.
  assert.ok(!("versions" in payload));
});

test("versions from the workspace come back with the story", () => {
  const [parsed] = parseStoredStories({
    stories: [
      {
        generation_id: "d".repeat(32),
        prompt_version: "user_story_v3",
        input: "x",
        story: STORY,
        sources: null,
        edited_sections: [],
        created_at: "2026-12-17T10:00:00Z",
        updated_at: "2026-12-17T10:00:00Z",
        versions: [
          { number: 1, author: "ai", action: "generate", section: null, story: STORY, created_at: "t" },
        ],
      },
    ],
  });
  assert.deepEqual(parsed.versions?.map((v) => v.action), ["generate"]);
});

test("the stored list becomes saved generations, skipping broken items", () => {
  const body = {
    stories: [
      {
        generation_id: "b".repeat(32),
        prompt_version: "user_story_v3",
        input: "Sales managers re-type the report.",
        story: STORY,
        sources: null,
        edited_sections: ["definition_of_done", "bogus"],
        created_at: "2026-12-17T10:00:00Z",
        updated_at: "2026-12-17T12:00:00Z",
      },
      { generation_id: "c".repeat(32), story: { title: "half" } },
      "garbage",
    ],
  };
  assert.deepEqual(parseStoredStories(body), [
    {
      generationId: "b".repeat(32),
      promptVersion: "user_story_v3",
      createdAt: "2026-12-17T10:00:00Z",
      input: "Sales managers re-type the report.",
      story: STORY,
      sources: null,
      edited: ["definition_of_done"],
      updatedAt: "2026-12-17T12:00:00Z",
      versions: [],
    },
  ]);
  assert.deepEqual(parseStoredStories(null), []);
  assert.deepEqual(parseStoredStories({ stories: "x" }), []);
});

test("merging keeps the latest change of each story, newest first", () => {
  const localOld = generation("a", "2026-12-17T09:00:00Z");
  const remoteEdited = {
    ...generation("a", "2026-12-17T09:00:00Z"),
    story: { ...STORY, title: "Edited elsewhere" },
    edited: ["story" as const],
    updatedAt: "2026-12-17T12:00:00Z",
  };
  const localOnly = generation("b", "2026-12-17T11:00:00Z");
  const remoteOnly = generation("c", "2026-12-17T10:00:00Z");

  const merged = mergeHistories([localOld, localOnly], [remoteEdited, remoteOnly]);
  assert.deepEqual(
    merged.map((g) => g.generationId[0]),
    ["b", "c", "a"],
  );
  assert.equal(merged[2].story.title, "Edited elsewhere");

  // A edicao local mais nova ganha da gravada.
  const localNewer = { ...remoteEdited, story: { ...STORY, title: "Edited here" }, updatedAt: "2026-12-17T13:00:00Z" };
  assert.equal(mergeHistories([localNewer], [remoteEdited])[0].story.title, "Edited here");
});

test("merging respects the history limit", () => {
  const many = Array.from({ length: 12 }, (_, i) =>
    generation(i.toString(16), `2026-12-17T${String(i + 10).padStart(2, "0")}:00:00Z`),
  );
  assert.equal(mergeHistories(many.slice(0, 6), many.slice(6)).length, 10);
});
