import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { loadSample, SAMPLE_BUTTON, SAMPLE_DOCUMENT, SAMPLE_FEEDBACK, sampleLoadedNote } from "./samples.ts";

const APP = fileURLToPath(new URL(".", import.meta.url));
const WEB = join(APP, "..", "..");
const REPO = join(WEB, "..", "..");

const read = (path: string) => readFileSync(path, "utf8").replace(/\r\n/g, "\n");

test("the samples served by the site are the synthetic fixtures of the repo, unchanged", () => {
  for (const sample of [SAMPLE_DOCUMENT, SAMPLE_FEEDBACK]) {
    const served = read(join(WEB, "public", sample.href));
    assert.equal(served, read(join(REPO, sample.fixture)), `${sample.href} differs from ${sample.fixture}`);
    assert.ok(sample.fixture.includes("synthetic") || served.toLowerCase().includes("synthetic"), sample.fixture);
  }
});

test("the feedback sample fits one import (300 rows, under the size limit)", () => {
  const csv = read(join(WEB, "public", SAMPLE_FEEDBACK.href)).trim();
  assert.equal(csv.split("\n").length - 1, 300);
  assert.ok(new TextEncoder().encode(csv).length < 200 * 1024);
});

test("loading a sample only reads the site's own file — no API, no model", async () => {
  const asked: string[] = [];
  const fake = (async (url: string) => {
    asked.push(url);
    return new Response("hello", { status: 200 });
  }) as typeof fetch;
  assert.equal(await loadSample(SAMPLE_DOCUMENT, fake), "hello");
  assert.deepEqual(asked, ["/samples/subscription-policy.md"]);

  const missing = (async () => new Response("", { status: 404 })) as typeof fetch;
  await assert.rejects(loadSample(SAMPLE_FEEDBACK, missing));
});

test("the note says the data is synthetic and that nothing was sent", () => {
  const note = sampleLoadedNote(SAMPLE_FEEDBACK, "Import");
  assert.match(note, /synthetic/);
  assert.match(note, /Nothing was sent: click Import/);
});

test("both pages offer the sample button", () => {
  for (const page of ["context/context-workspace.tsx", "feedback/feedback-workspace.tsx"]) {
    const text = read(join(APP, page));
    assert.match(text, /\{SAMPLE_BUTTON\}/, page);
    assert.match(text, /fillWithSample\(\)/, page);
  }
  assert.equal(SAMPLE_BUTTON, "Use sample data");
});
