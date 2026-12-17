// Roda com `npm test`. Temas na tela /feedback (F3-S3, US-062, US-063):
// leitura da resposta da API, filtros por segmento e fonte, e rotulos.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  NO_FILTER,
  STRENGTH_LABEL,
  countsText,
  filterOptions,
  filterThemes,
  parseThemeRows,
  parseThemes,
  rowLabel,
  runNote,
  themeRowsText,
  trendText,
  type Theme,
} from "./feedback-themes.ts";

const ROW = {
  item_id: "i-1",
  original_id: "FB-0014",
  row_number: 14,
  text: "Dashboard takes a minute to load.",
  date: "2026-11-03",
  source: "ticket",
  segment: "smb",
  duplicate_of: null,
};

function theme(overrides: Partial<Theme> = {}): Theme {
  return {
    theme_id: "t-1",
    position: 1,
    name: "Slow dashboard loading",
    summary: "Customers say dashboards are slow.",
    sentiment: "negative",
    named: true,
    coherent: true,
    row_count: 44,
    unique_count: 40,
    segments: { smb: 20, enterprise: 24 },
    sources: { ticket: 30, review: 14 },
    trend: {
      current_period: "2026-11",
      previous_period: "2026-10",
      current: 30,
      previous: 14,
      direction: "rising",
    },
    strength: "strong",
    strength_reason: "44 rows, 2 sources",
    quotes: [{ quote: "Dashboard takes a minute", origin: "model", row: ROW }],
    quotes_removed: 0,
    opportunities: [
      {
        opportunity_id: "o-1",
        title: "Faster dashboard",
        hypothesis: "If we cache, then it loads faster, because rows say so.",
        strength: "strong",
        strength_reason: "44 rows, 2 sources",
      },
    ],
    ...overrides,
  };
}

const RUN = {
  run_id: "r-1",
  created_at: "2026-12-17T20:00:00Z",
  model: "claude-haiku-5-5",
  mode: "demo",
  total_rows: 300,
  clustered_rows: 260,
  unclustered_items: 10,
  current_period: "2026-11",
  previous_period: "2026-10",
  estimated_cost_usd: 0.0046,
  themes: [theme()],
};

test("parseThemes accepts a run and an empty state, rejects broken bodies", () => {
  const parsed = parseThemes({ run: RUN, current_total_rows: 300, stale: false });
  assert.equal(parsed?.run?.themes[0].quotes[0].row.original_id, "FB-0014");
  assert.deepEqual(parseThemes({ run: null, current_total_rows: 0, stale: false }), {
    run: null,
    current_total_rows: 0,
    stale: false,
  });
  assert.equal(parseThemes(null), null);
  assert.equal(parseThemes({ run: RUN, current_total_rows: 300 }), null);
  const brokenQuote = { ...RUN, themes: [theme({ quotes: [{ quote: "x" } as never] })] };
  assert.equal(parseThemes({ run: brokenQuote, current_total_rows: 300, stale: false }), null);
  const badStrength = { ...RUN, themes: [theme({ strength: "huge" as never })] };
  assert.equal(parseThemes({ run: badStrength, current_total_rows: 300, stale: false }), null);
});

test("parseThemeRows reads the rows of a theme", () => {
  assert.deepEqual(parseThemeRows({ theme_id: "t", rows: [ROW] }), [ROW]);
  assert.equal(parseThemeRows({ rows: [{ text: "x" }] }), null);
});

test("filters list the values of all themes, most frequent first", () => {
  const themes = [
    theme(),
    theme({ theme_id: "t-2", segments: { "mid-market": 50 }, sources: { review: 50 } }),
  ];
  assert.deepEqual(filterOptions(themes, "segments"), ["mid-market", "enterprise", "smb"]);
  assert.deepEqual(filterOptions(themes, "sources"), ["review", "ticket"]);
});

test("filterThemes keeps themes with rows in the filter and counts them", () => {
  const dark = theme({
    theme_id: "t-8",
    row_count: 10,
    segments: { smb: 10 },
    sources: { review: 10 },
  });
  const themes = [theme(), dark];
  assert.equal(filterThemes(themes, NO_FILTER).length, 2);
  const tickets = filterThemes(themes, { segment: "", source: "ticket" });
  assert.deepEqual(
    tickets.map((t) => [t.theme.theme_id, t.matching]),
    [["t-1", 30]],
  );
  const both = filterThemes(themes, { segment: "smb", source: "review" });
  assert.deepEqual(
    both.map((t) => [t.theme.theme_id, t.matching]),
    [
      ["t-1", 14],
      ["t-8", 10],
    ],
  );
});

test("labels: strength, trend, counts and rows", () => {
  assert.equal(STRENGTH_LABEL.weak, "Weak hypothesis");
  assert.equal(trendText(theme().trend), "Rising (2026-10: 14 → 2026-11: 30)");
  assert.equal(trendText(null), null);
  assert.equal(countsText({ ticket: 30, review: 14 }), "ticket 30 · review 14");
  assert.equal(rowLabel(ROW), "FB-0014");
  assert.equal(rowLabel({ original_id: null, row_number: 7 }), "Row 7");
  assert.equal(themeRowsText(theme()), "44 rows (4 duplicates)");
  assert.equal(themeRowsText({ row_count: 3, unique_count: 3 }), "3 rows");
});

test("runNote says what was grouped and what was left out", () => {
  assert.equal(
    runNote(RUN as never),
    "1 theme from 260 rows · 10 rows did not fit any theme · trend compares 2026-11 with 2026-10",
  );
});
