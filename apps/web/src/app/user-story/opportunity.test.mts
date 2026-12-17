// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).
// F3-S4 (US-064): da oportunidade de feedback a story.

import assert from "node:assert/strict";
import { test } from "node:test";

import { linkedStories, storyHandoff, type Opportunity } from "../feedback/feedback-themes.ts";
import {
  HANDOFF_KEY,
  feedbackHref,
  parseStoryOpportunity,
  storyFromSearch,
  storyHref,
  takeHandoff,
  writeHandoff,
} from "./opportunity.ts";
import type { StorageLike } from "./saved.ts";
import { opportunitySourcesPayload, requestBody, sourcesNote, NO_SOURCES, EMPTY_OPTIONS } from "./story-options.ts";
import { parseStoredStories, storyRecordPayload } from "./story-store.ts";
import type { UserStory } from "./types";

function memoryStorage(): StorageLike & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => void data.set(k, v),
    removeItem: (k) => void data.delete(k),
  };
}

const WORKSPACE = { id: "ws-1", token: "tok" };
const LINK = {
  opportunity_id: "op-1",
  title: "Speed up dashboard load",
  theme_id: "th-1",
  theme_name: "Slow dashboard loading",
};
const OPPORTUNITY: Opportunity = {
  opportunity_id: "op-1",
  title: "Speed up dashboard load",
  hypothesis: "If we load charts in parallel, then it opens faster, because rows say so.",
  strength: "strong",
  strength_reason: "44 rows, 3 sources",
  story_description: "Opportunity from customer feedback: Speed up dashboard load.",
  stories: [{ generation_id: "a".repeat(32), title: "Faster dashboard", created_at: "2026-12-17" }],
};
const THEME = { theme_id: "th-1", name: "Slow dashboard loading", row_count: 44 };

test("the button hands the description and the opportunity to the generator once", () => {
  const storage = memoryStorage();
  const handoff = storyHandoff("ws-1", THEME, OPPORTUNITY);
  assert.ok(handoff);
  assert.equal(handoff.strengthLabel, "strong evidence");
  assert.ok(writeHandoff(storage, handoff));
  const taken = takeHandoff(storage);
  assert.deepEqual(taken, handoff);
  // Lido uma vez: um reload nao repete.
  assert.equal(takeHandoff(storage), null);
  assert.ok(!storage.data.has(HANDOFF_KEY));
});

test("no button without the description from the API, and junk is ignored", () => {
  assert.equal(storyHandoff("ws-1", THEME, { ...OPPORTUNITY, story_description: undefined }), null);
  const storage = memoryStorage();
  storage.setItem(HANDOFF_KEY, "{not json");
  assert.equal(takeHandoff(storage), null);
  storage.setItem(HANDOFF_KEY, JSON.stringify({ workspaceId: "ws-1", description: "x" }));
  assert.equal(takeHandoff(storage), null);
  assert.equal(takeHandoff(null), null);
});

test("linked stories and links back and forth", () => {
  assert.deepEqual(
    linkedStories(OPPORTUNITY).map((s) => s.title),
    ["Faster dashboard"],
  );
  assert.deepEqual(linkedStories({ ...OPPORTUNITY, stories: undefined }), []);
  assert.equal(feedbackHref(LINK), "/feedback#opportunity-op-1");
  assert.equal(storyHref("a".repeat(32)), `/user-story?story=${"a".repeat(32)}`);
  assert.equal(storyFromSearch(`?story=${"a".repeat(32)}`), "a".repeat(32));
  assert.equal(storyFromSearch("?story=../etc"), null);
  assert.equal(storyFromSearch(""), null);
});

test("the request sends the opportunity, and documents only when some are picked", () => {
  const body = requestBody("Speed up the dashboard.", EMPTY_OPTIONS, WORKSPACE, NO_SOURCES, "op-1");
  assert.deepEqual(body.sources, { workspace_id: "ws-1", opportunity_id: "op-1" });
  const allDocs = opportunitySourcesPayload(WORKSPACE, "op-1", { use: true, all: true, documentIds: [] });
  assert.ok(!("document_ids" in allDocs));
  const some = opportunitySourcesPayload(WORKSPACE, "op-1", {
    use: true,
    all: false,
    documentIds: ["d-1"],
  });
  assert.deepEqual(some.document_ids, ["d-1"]);
  // Sem workspace, nada de fonte.
  assert.ok(!("sources" in requestBody("Speed up the dashboard.", EMPTY_OPTIONS, null, NO_SOURCES, "op-1")));
});

test("the sources note counts feedback rows apart from document passages", () => {
  const row = (n: number, kind?: "feedback" | "document") => ({
    chunk_id: `c${n}`,
    document_id: "d",
    document_title: kind === "feedback" ? `Feedback FB-${n}` : "Policy",
    position: n,
    text: "t",
    similarity: 1,
    ...(kind ? { kind } : {}),
  });
  assert.equal(
    sourcesNote([row(1, "feedback"), row(2, "feedback")]),
    "Written with 2 customer feedback rows.",
  );
  assert.equal(
    sourcesNote([row(1, "feedback"), row(2)]),
    "Written with 1 customer feedback row and 1 passage from: Policy.",
  );
  assert.equal(sourcesNote([row(2)]), "Written with 1 passage from: Policy.");
});

const STORY: UserStory = {
  title: "Faster dashboard",
  as_a: "manager",
  i_want: "a fast dashboard",
  so_that: "I can present",
  assumptions: [],
  acceptance_criteria: [],
  definition_of_done: [],
  edge_cases: [],
  open_questions: [],
  out_of_scope: [],
  success_metric: { metric: "m", how_to_measure: "h" },
  size_warning: { too_big: false, reason: "" },
};

test("the opportunity is saved with the story and comes back from the workspace", () => {
  const saved = {
    generationId: "b".repeat(32),
    promptVersion: "user_story_v3",
    createdAt: "2026-12-17T10:00:00Z",
    input: "Opportunity from customer feedback: Speed up dashboard load.",
    story: STORY,
    opportunity: LINK,
  };
  assert.deepEqual(storyRecordPayload(saved).opportunity, LINK);
  assert.ok(!("opportunity" in storyRecordPayload({ ...saved, opportunity: null })));
  const [parsed] = parseStoredStories({
    stories: [
      {
        generation_id: saved.generationId,
        prompt_version: saved.promptVersion,
        created_at: saved.createdAt,
        input: saved.input,
        story: STORY,
        sources: null,
        edited_sections: [],
        versions: [],
        opportunity: LINK,
        opportunity_linked: false,
      },
    ],
  });
  assert.deepEqual(parsed.opportunity, LINK);
  assert.equal(parseStoryOpportunity({ ...LINK, title: 3 }), null);
});
