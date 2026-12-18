// Roda com `npm test` (node --test, sem dependencia: o Node tira os tipos).

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  ACTIONS_ON_SCREEN,
  actionsFor,
  REFINE_ACTIONS,
  applyRefinement,
  editsAtRisk,
  parseRefinement,
  refinePayload,
  REFINE_KEPT_NOTE,
  refineFailureMessage,
  requestRefinement,
  type Refinement,
} from "./refine.ts";
import { saveEdit } from "./edits.ts";
import type { SavedGeneration } from "./saved.ts";
import type { UserStory } from "./types";
import { versionsOf, withVersion } from "./versions.ts";

const STORY: UserStory = {
  title: "Export filtered report as CSV",
  as_a: "sales manager",
  i_want: "to export the filtered report",
  so_that: "finance gets the numbers",
  assumptions: ["[confirm] CSV is enough"],
  acceptance_criteria: [
    { scenario: "Export", given: ["a filter"], when: ["I export"], then: ["a file downloads"] },
    { scenario: "Empty", given: ["no rows"], when: ["I export"], then: ["an empty file"] },
  ],
  definition_of_done: ["Tested", "Reviewed"],
  edge_cases: ["Huge report"],
  open_questions: ["Which columns?"],
  out_of_scope: [],
  success_metric: { metric: "Exports", how_to_measure: "Count them" },
  size_warning: { too_big: false, reason: "" },
};

const NOW = new Date("2026-12-17T11:00:00.000Z");

const SAVED: SavedGeneration = withVersion(
  {
    generationId: "a".repeat(32),
    promptVersion: "user_story_v3",
    createdAt: "2026-12-17T10:00:00.000Z",
    input: "Sales managers re-type the report.",
    story: STORY,
  },
  "ai",
  "generate",
  null,
  NOW,
);

const NEW_CRITERIA = [
  { scenario: "Export CSV", given: ["a filter"], when: ["I export"], then: ["a CSV downloads"] },
];

function criteriaOnly(): Refinement {
  return {
    action: "criteria_only",
    section: "acceptance_criteria",
    patch: { acceptance_criteria: NEW_CRITERIA },
  };
}

test("the API rules: each action lists the sections it accepts", () => {
  assert.deepEqual(REFINE_ACTIONS.split.sections, ["story"]);
  assert.deepEqual(REFINE_ACTIONS.criteria_only.sections, ["acceptance_criteria"]);
  assert.deepEqual(REFINE_ACTIONS.add_questions.sections, ["open_questions"]);
  assert.ok(!REFINE_ACTIONS.remove_assumptions.sections.includes("assumptions"));
});

// docs/evals/2026-12-story-refine-v2.md: so as acoes aprovadas na rodada vao ao menu.
test("the screen offers only the actions that passed the run", () => {
  assert.deepEqual(ACTIONS_ON_SCREEN, ["shorten", "split", "add_questions", "criteria_only"]);
  assert.ok(!ACTIONS_ON_SCREEN.includes("remove_assumptions"));
  assert.deepEqual(actionsFor("story"), ["shorten", "split"]);
  assert.deepEqual(actionsFor("acceptance_criteria"), ["shorten", "criteria_only"]);
  assert.deepEqual(actionsFor("open_questions"), ["shorten", "add_questions"]);
  assert.deepEqual(actionsFor("definition_of_done"), ["shorten"]);
});

test("refinePayload is the API body", () => {
  assert.deepEqual(refinePayload(STORY, "shorten", "edge_cases"), {
    action: "shorten",
    section: "edge_cases",
    story: STORY,
  });
});

test("parseRefinement accepts only the fields the action may change", () => {
  const ok = parseRefinement(
    { action: "criteria_only", section: "acceptance_criteria", patch: { acceptance_criteria: NEW_CRITERIA } },
    "criteria_only",
    "acceptance_criteria",
  );
  assert.deepEqual(ok, criteriaOnly());
  // Outra secao no patch, outra acao, patch vazio: recusado.
  for (const body of [
    { action: "criteria_only", section: "acceptance_criteria", patch: { title: "x" } },
    { action: "shorten", section: "acceptance_criteria", patch: { acceptance_criteria: [] } },
    { action: "criteria_only", section: "acceptance_criteria", patch: {} },
    null,
  ]) {
    assert.equal(parseRefinement(body, "criteria_only", "acceptance_criteria"), null);
  }
  const split = parseRefinement(
    { action: "split", section: "story", patch: { size_warning: { too_big: true, reason: "r" } } },
    "split",
    "story",
  );
  assert.ok(split);
});

// Gherkin US-057, "Gerar so criterios": so os criterios mudam, versao nova com a acao.
test("criteria only changes only the criteria and records a version", () => {
  const outcome = applyRefinement(SAVED, criteriaOnly(), [], NOW);
  assert.equal(outcome.changed, true);
  assert.deepEqual(outcome.saved.story, { ...STORY, acceptance_criteria: NEW_CRITERIA });
  const versions = versionsOf(outcome.saved);
  assert.deepEqual(
    versions.map((v) => [v.number, v.author, v.action, v.section]),
    [
      [1, "ai", "generate", null],
      [2, "ai", "criteria_only", "acceptance_criteria"],
    ],
  );
  assert.equal(outcome.saved.updatedAt, NOW.toISOString());
});

// Gherkin US-056, "IA nao sobrescreve edicao".
test("an edited section is kept unless the user confirms replacing it", () => {
  const mine = [{ scenario: "Mine", given: ["g"], when: ["w"], then: ["t"] }];
  const edited: SavedGeneration = {
    ...SAVED,
    story: { ...STORY, acceptance_criteria: mine },
    edited: ["acceptance_criteria"],
  };
  const shorten: Refinement = { ...criteriaOnly(), action: "shorten" };
  assert.deepEqual(editsAtRisk(edited, shorten), ["acceptance_criteria"]);

  const kept = applyRefinement(edited, shorten, [], NOW);
  assert.equal(kept.changed, false);
  assert.deepEqual(kept.kept, ["acceptance_criteria"]);
  assert.equal(kept.saved, edited);

  const replaced = applyRefinement(edited, shorten, ["acceptance_criteria"], NOW);
  assert.equal(replaced.changed, true);
  assert.deepEqual(replaced.saved.story.acceptance_criteria, NEW_CRITERIA);
  // Trocada pela IA, a secao deixa de ser "edited by you".
  assert.deepEqual(replaced.saved.edited, []);
  assert.equal(versionsOf(replaced.saved).at(-1)?.action, "shorten");
});

test("a refinement leaves the other edited sections and their badges alone", () => {
  const edited: SavedGeneration = {
    ...SAVED,
    story: { ...STORY, definition_of_done: ["Mine"] },
    edited: ["definition_of_done"],
  };
  assert.deepEqual(editsAtRisk(edited, criteriaOnly()), []);
  const outcome = applyRefinement(edited, criteriaOnly(), [], NOW);
  assert.deepEqual(outcome.kept, []);
  assert.deepEqual(outcome.saved.story.definition_of_done, ["Mine"]);
  assert.deepEqual(outcome.saved.edited, ["definition_of_done"]);
});

test("split only touches the size warning, never an edited section", () => {
  const edited: SavedGeneration = { ...SAVED, edited: ["story"] };
  const split: Refinement = {
    action: "split",
    section: "story",
    patch: {
      size_warning: {
        too_big: true,
        reason: "Two capabilities",
        split_suggestion: [
          { title: "A", reason: "r", description: "d" },
          { title: "B", reason: "r", description: "d" },
        ],
      },
    },
  };
  assert.deepEqual(editsAtRisk(edited, split), []);
  const outcome = applyRefinement(edited, split, [], NOW);
  assert.equal(outcome.changed, true);
  assert.equal(outcome.saved.story.size_warning.too_big, true);
  assert.equal(outcome.saved.story.title, STORY.title);
  assert.deepEqual(outcome.saved.edited, ["story"]);
});

// --- F8-S3 (US-086): an AI error never erases work ---------------------------

function deepFreeze<T>(value: T): T {
  if (typeof value === "object" && value !== null) {
    for (const inner of Object.values(value)) deepFreeze(inner);
    Object.freeze(value);
  }
  return value;
}

/** A story with a user edit on the criteria: v1 (AI) and v2 (you). */
function editedStory(): SavedGeneration {
  const edited = saveEdit(
    SAVED,
    "acceptance_criteria",
    { ...STORY, acceptance_criteria: NEW_CRITERIA },
    NOW,
  );
  return deepFreeze(withVersion(edited, "user", "edit", "acceptance_criteria", NOW));
}

function fakeFetch(respond: () => Response): { fetch: typeof fetch; calls: RequestInit[] } {
  const calls: RequestInit[] = [];
  const impl = (async (_url: string | URL | Request, init?: RequestInit) => {
    calls.push(init ?? {});
    return respond();
  }) as typeof fetch;
  return { fetch: impl, calls };
}

/** What the generator does with a request (refineSection), without React. */
async function refineLikeTheScreen(
  saved: SavedGeneration,
  fetchImpl: typeof fetch,
): Promise<{ saved: SavedGeneration; message: string | null }> {
  try {
    const outcome = await requestRefinement(
      fetchImpl,
      "https://api.test/api/user-story/refine",
      {},
      saved.story,
      "shorten",
      "definition_of_done",
    );
    if (outcome.kind === "failed") {
      return { saved, message: refineFailureMessage(outcome.status, outcome.body) };
    }
    if (outcome.kind === "unexpected") return { saved, message: "unexpected" };
    return { saved: applyRefinement(saved, outcome.refinement, [], NOW).saved, message: null };
  } catch {
    return { saved, message: refineFailureMessage(null, null) };
  }
}

test("a 502 in the middle of a refinement keeps the story, its versions and the user edits", async () => {
  const saved = editedStory();
  const before = JSON.stringify(saved);
  const { fetch: failing, calls } = fakeFetch(
    () =>
      new Response(JSON.stringify({ detail: "The AI service failed. Try again." }), {
        status: 502,
        headers: { "Content-Type": "application/json" },
      }),
  );

  const after = await refineLikeTheScreen(saved, failing);

  assert.equal(calls.length, 1);
  assert.equal(JSON.stringify(after.saved), before);
  assert.deepEqual(after.saved.edited, ["acceptance_criteria"]);
  assert.deepEqual(after.saved.story.acceptance_criteria, NEW_CRITERIA);
  assert.equal(versionsOf(after.saved).length, 2);
  assert.equal(after.saved.input, SAVED.input);
  assert.equal(after.message, `The AI service failed. Try again. ${REFINE_KEPT_NOTE}`);
});

test("a 502 without a JSON body, a dropped connection and a malformed answer keep the work too", async () => {
  const saved = editedStory();
  const before = JSON.stringify(saved);

  const gateway = await refineLikeTheScreen(
    saved,
    fakeFetch(() => new Response("<html>Bad gateway</html>", { status: 502 })).fetch,
  );
  const dropped = await refineLikeTheScreen(saved, (async () => {
    throw new TypeError("network");
  }) as typeof fetch);
  const malformed = await refineLikeTheScreen(
    saved,
    fakeFetch(() => Response.json({ action: "shorten", section: "story", patch: {} })).fetch,
  );

  assert.equal(gateway.message, `The API returned an error (HTTP 502). Try again. ${REFINE_KEPT_NOTE}`);
  assert.equal(dropped.message, `Could not reach the API. Try again. ${REFINE_KEPT_NOTE}`);
  assert.equal(malformed.message, "unexpected");
  for (const outcome of [gateway, dropped, malformed]) {
    assert.equal(JSON.stringify(outcome.saved), before);
  }
});

test("the same path applies a good answer as a new version (the test above is not vacuous)", async () => {
  const saved = editedStory();
  const { fetch: ok, calls } = fakeFetch(() =>
    Response.json({
      action: "shorten",
      section: "definition_of_done",
      patch: { definition_of_done: ["Tested"] },
    }),
  );

  const after = await refineLikeTheScreen(saved, ok);

  assert.equal(after.message, null);
  assert.deepEqual(after.saved.story.definition_of_done, ["Tested"]);
  assert.deepEqual(after.saved.story.acceptance_criteria, NEW_CRITERIA);
  assert.equal(versionsOf(after.saved).length, 3);
  assert.deepEqual(JSON.parse(String(calls[0].body)), {
    action: "shorten",
    section: "definition_of_done",
    story: saved.story,
  });
});
