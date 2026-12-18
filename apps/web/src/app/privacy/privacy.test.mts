import assert from "node:assert/strict";
import test from "node:test";

import { WORKSPACE_KEY } from "../context/workspace.ts";
import { PILOT_KEY } from "../pilot/pilot.ts";
import { BYOK_KEY } from "../user-story/byok.ts";
import { HANDOFF_KEY } from "../user-story/opportunity.ts";
import { DRAFT_KEY, HISTORY_KEY, HISTORY_LIMIT } from "../user-story/saved.ts";
import { OPTIONS_KEY } from "../user-story/story-options.ts";
import { LINEAR_KEY } from "../workflow/linear.ts";
import {
  HOW_TO_DELETE,
  NEVER_STORED,
  SENT_TO,
  STORED_IN_BROWSER,
  STORED_ON_SERVER,
  WORKSPACE_RETENTION_DAYS,
} from "./privacy.ts";

test("every key the app writes in the browser is on the privacy page", () => {
  const listed = STORED_IN_BROWSER.map((item) => item.key);
  for (const key of [
    WORKSPACE_KEY,
    BYOK_KEY,
    HANDOFF_KEY,
    DRAFT_KEY,
    HISTORY_KEY,
    OPTIONS_KEY,
    LINEAR_KEY,
    PILOT_KEY,
  ]) {
    assert.ok(listed.includes(key), `${key} is not documented on /privacy`);
  }
  assert.equal(new Set(listed).size, listed.length);
});

test("the history size on the page is the one the code keeps", () => {
  const history = STORED_IN_BROWSER.find((item) => item.key === HISTORY_KEY);
  assert.match(history?.what ?? "", new RegExp(`last ${HISTORY_LIMIT} stories`));
});

test("the page answers the five questions of US-086", () => {
  assert.ok(SENT_TO.some((r) => r.name.startsWith("Anthropic")));
  assert.ok(SENT_TO.some((r) => r.name.startsWith("Voyage")));
  assert.match(STORED_ON_SERVER[0].howLong, new RegExp(`${WORKSPACE_RETENTION_DAYS} days`));
  assert.ok(HOW_TO_DELETE.some((step) => /Delete this workspace now/.test(step.text)));
  assert.ok(HOW_TO_DELETE.some((step) => /Download my data/.test(step.text)));
  assert.ok(NEVER_STORED.some((line) => /key/.test(line)));
  assert.ok(NEVER_STORED.some((line) => /token/.test(line)));
});
