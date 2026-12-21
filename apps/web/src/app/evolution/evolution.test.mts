// Roda com `npm test`. A pagina /evolution so mostra o que o repo sustenta:
// toda US citada tem PR, todo chip leva a uma fase, a barra bate com as sessoes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  dateRange,
  phaseAnchor,
  progress,
  progressLabel,
  storiesWithoutPr,
  TABS,
  trackChips,
  UI,
  type EvolutionData,
} from "./evolution.ts";

const DATA: EvolutionData = JSON.parse(
  readFileSync(new URL("./data.json", import.meta.url), "utf8"),
);

test("every user story the page cites has a merged PR", () => {
  assert.ok(DATA.stories.length > 0);
  assert.deepEqual(storiesWithoutPr(DATA), []);
  for (const story of DATA.stories) {
    assert.match(story.id, /^US-\d{3}$/);
    assert.ok(Number.isInteger(story.pr) && (story.pr as number) > 0, story.id);
  }
});

test("a story without a PR is caught", () => {
  const broken = { stories: [{ ...DATA.stories[0], pr: null }] };
  assert.deepEqual(storiesWithoutPr(broken), [DATA.stories[0].id]);
});

test("every chip of the track is a phase with its real status", () => {
  const chips = trackChips(DATA);
  assert.equal(chips.length, DATA.track.length);
  for (const chip of chips) {
    const phase = DATA.phases.find((p) => p.id === chip.id);
    assert.ok(phase, chip.id);
    assert.equal(chip.status, phase.status);
  }
  // The pilot and the case are not done: the track must not say they are.
  assert.equal(chips.find((c) => c.id === "F9")?.status, "in_progress");
});

test("the progress bar matches the sessions of the phases", () => {
  const done = DATA.phases.reduce((n, p) => n + p.sessions_done, 0);
  const total = DATA.phases.reduce((n, p) => n + p.sessions, 0);
  assert.deepEqual(DATA.sessions, { done, total });
  const { percent } = progress(DATA);
  assert.equal(percent, Math.round((done / total) * 100));
  assert.equal(progressLabel(DATA, "en"), `${done} of ${total} sessions done · ${percent}%`);
  assert.equal(progressLabel(DATA, "pt"), `${done} de ${total} sessões feitas · ${percent}%`);
});

test("both languages have every label and every text", () => {
  assert.deepEqual(Object.keys(UI.pt).sort(), Object.keys(UI.en).sort());
  for (const tab of TABS) assert.ok(UI.en[tab] && UI.pt[tab], tab);
  for (const phase of DATA.phases) {
    for (const text of [phase.title, phase.proves, phase.result]) {
      assert.ok(text.en && text.pt, phase.id);
    }
  }
});

test("the pilot is described as it is: one person, the author", () => {
  assert.match(DATA.state.you_are_here.en, /the author/);
  assert.ok(DATA.state.you_are_here.en.includes(DATA.pilot_end));
  assert.ok(!JSON.stringify(DATA).includes("three pilots"));
});

test("helpers", () => {
  assert.equal(phaseAnchor("F0B"), "phase-f0b");
  assert.equal(dateRange({ first_merge: "2026-12-17", last_merge: "2026-12-17" }), "2026-12-17");
  assert.equal(
    dateRange({ first_merge: "2026-12-17", last_merge: "2026-12-18" }),
    "2026-12-17 → 2026-12-18",
  );
  assert.equal(dateRange({ first_merge: null, last_merge: null }), "—");
});
