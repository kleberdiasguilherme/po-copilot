// F8-S3 (US-086): export and delete of the workspace.
import assert from "node:assert/strict";
import { test } from "node:test";

import { deletionMessage, exportFileName, exportUrl } from "./workspace.ts";

test("the export is one GET per workspace, saved with the day in the name", () => {
  assert.equal(exportUrl("abc"), "/api/workspaces/abc/export");
  assert.equal(
    exportFileName(new Date("2026-12-18T10:00:00Z")),
    "po-copilot-workspace-2026-12-18.json",
  );
});

test("the delete confirmation says what the server removed", () => {
  const message = deletionMessage(200, {
    workspace_id: "abc",
    deleted: {
      documents: 2,
      passages: 1,
      questions: 0,
      stories: 3,
      "other records": 1,
    },
    total: 7,
  });

  assert.match(message, /^Workspace deleted now: 2 documents, 1 passage, 3 stories, 1 other record\./);
  assert.doesNotMatch(message, /questions/);
  assert.match(message, /Stories kept in this browser stay/);
});

test("an empty workspace, an already deleted one and an odd body all get a clear line", () => {
  assert.match(deletionMessage(200, { deleted: { documents: 0 } }), /it was empty/);
  assert.match(deletionMessage(404, null), /already deleted/);
  assert.match(deletionMessage(200, null), /^Workspace deleted, with everything in it\./);
});
