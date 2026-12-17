// Roda com `npm test`. Tela /feedback (F3-S2, US-061): leitura do CSV no
// navegador, palpite de mapeamento, conferencia antes de enviar e leitura das
// respostas da API.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  buildImportBody,
  detectDelimiter,
  guessMapping,
  importNote,
  importProblem,
  itemBadges,
  listUrl,
  parseCsv,
  parseFeedbackList,
  parseImportResult,
  pastedLineCount,
  previewCsv,
  rowName,
  type FeedbackItem,
  type ImportResult,
} from "./feedback-import.ts";

const DATASET = new URL(
  "../../../../../evals/fixtures/feedback/saas_feedback_synthetic.csv",
  import.meta.url,
);

test("parseCsv handles quotes, escaped quotes, newlines in quotes and CRLF", () => {
  const rows = parseCsv('id,text\r\n1,"Slow, very slow"\r\n2,"He said ""hi""\nthen left"\r\n3,plain');

  assert.deepEqual(rows, [
    ["id", "text"],
    ["1", "Slow, very slow"],
    ["2", 'He said "hi"\nthen left'],
    ["3", "plain"],
  ]);
});

test("parseCsv drops the BOM and supports semicolons", () => {
  assert.deepEqual(parseCsv("﻿a;b\n1;2\n", ";"), [
    ["a", "b"],
    ["1", "2"],
  ]);
});

test("detectDelimiter picks the separator of the header line", () => {
  assert.equal(detectDelimiter("id,text,date\n"), ",");
  assert.equal(detectDelimiter("id;texto;data\n1;a,b;c"), ";");
  assert.equal(detectDelimiter("id\ttext\n"), "\t");
  assert.equal(detectDelimiter("just one column\n"), ",");
});

test("the synthetic dataset previews with 300 rows and a full mapping", () => {
  const preview = previewCsv(readFileSync(DATASET, "utf8"));

  assert.ok(preview);
  assert.equal(preview.rowCount, 300);
  assert.deepEqual(preview.header, ["id", "date", "source", "segment", "nps_score", "text"]);
  assert.equal(preview.sample.length, 3);
  assert.deepEqual(guessMapping(preview.header, preview.sample), {
    text: "text",
    id: "id",
    date: "date",
    source: "source",
    segment: "segment",
  });
});

test("guessMapping knows Portuguese names and falls back to the longest column", () => {
  assert.deepEqual(guessMapping(["Comentário", "Origem", "Data"]), {
    text: "Comentário",
    source: "Origem",
    date: "Data",
  });
  assert.deepEqual(
    guessMapping(["col_a", "col_b"], [
      ["x", "a much longer free text answer"],
      ["y", "another long answer here"],
    ]),
    { text: "col_b" },
  );
  assert.equal(guessMapping([]), null);
});

test("importProblem checks content, size and the 2,000-row limit before sending", () => {
  assert.match(importProblem("", 0) ?? "", /Paste some feedback/);
  assert.match(importProblem("x", 2001) ?? "", /limited to 2000 rows \(this one has 2001\)/);
  assert.match(importProblem("x".repeat(1024 * 1024 + 1), 1) ?? "", /1024 KB/);
  assert.equal(importProblem("text\nabc", 1), null);
});

test("pastedLineCount ignores blank lines", () => {
  assert.equal(pastedLineCount("a\n\n  \nb\r\nc"), 3);
});

test("buildImportBody drops empty optional columns and needs a text column for CSV", () => {
  assert.deepEqual(buildImportBody("csv", "c", { text: "text", id: "", date: "date" }, ";"), {
    format: "csv",
    content: "c",
    mapping: { text: "text", date: "date" },
    delimiter: ";",
  });
  assert.equal(buildImportBody("csv", "c", null, ","), null);
  assert.deepEqual(buildImportBody("paste", "a\nb", null, ","), { format: "paste", content: "a\nb" });
});

const RESULT: ImportResult = {
  imported: 300,
  noise: 30,
  skipped_empty: 0,
  invalid_dates: 0,
  truncated: 0,
  summary: { total: 300, noise: 30, duplicate_groups: 13, rows_in_duplicate_groups: 26, imports: 1 },
  personal_data_warning: null,
};

test("importNote says what was grouped and flagged, and that nothing was deleted", () => {
  assert.equal(
    importNote(RESULT),
    "Imported 300 rows. 13 duplicate groups (26 rows) — grouped and counted, not deleted. 30 rows flagged as noise (too short or placeholder text).",
  );
  const second = importNote({
    ...RESULT,
    imported: 1,
    noise: 0,
    skipped_empty: 2,
    invalid_dates: 1,
    summary: { ...RESULT.summary, duplicate_groups: 0, total: 301, imports: 2 },
  });
  assert.match(second, /^Imported 1 row\. No duplicates found\. No noise flagged\./);
  assert.match(second, /2 rows without text skipped\./);
  assert.match(second, /1 date not in ISO format/);
  assert.match(second, /now has 301 rows from 2 imports/);
});

const ITEM: FeedbackItem = {
  item_id: "i2",
  row_number: 18,
  original_id: "FB-0018",
  text: "Push notifications never arrive on Android.",
  date: "2026-10-05",
  source: "ticket",
  segment: "smb",
  noise_reason: null,
  duplicate_of: "i1",
  duplicate_kind: "exact",
  duplicate_count: 1,
  duplicate_of_original_id: "FB-0014",
  duplicate_of_row_number: 14,
};

test("itemBadges names the first row of the group and the noise reason", () => {
  assert.deepEqual(itemBadges(ITEM), [{ label: "Duplicate of FB-0014", tone: "duplicate" }]);
  assert.deepEqual(
    itemBadges({ ...ITEM, duplicate_of: null, duplicate_kind: null, duplicate_count: 2 }),
    [{ label: "Duplicate group ×2", tone: "duplicate" }],
  );
  assert.deepEqual(
    itemBadges({ ...ITEM, duplicate_kind: "near", duplicate_of_original_id: null }),
    [{ label: "Near-duplicate of line 14", tone: "duplicate" }],
  );
  assert.deepEqual(
    itemBadges({ ...ITEM, duplicate_of: null, duplicate_kind: null, noise_reason: "placeholder" }),
    [{ label: "Noise: placeholder", tone: "noise" }],
  );
});

test("rowName prefers the original id", () => {
  assert.equal(rowName(ITEM), "FB-0018");
  assert.equal(rowName({ original_id: null, row_number: 7 }), "line 7");
});

test("parsers accept the API shapes and refuse anything else", () => {
  assert.deepEqual(parseImportResult(RESULT), RESULT);
  assert.equal(parseImportResult({ ...RESULT, summary: null }), null);
  const list = { summary: RESULT.summary, items: [ITEM], filter: "all", filtered_total: 1, limit: 100, offset: 0 };
  assert.deepEqual(parseFeedbackList(list), list);
  assert.equal(parseFeedbackList({ ...list, items: [{ text: "x" }] }), null);
  assert.equal(parseFeedbackList(null), null);
});

test("listUrl carries the filter and the page", () => {
  assert.equal(listUrl("w1", "noise", 100), "/api/workspaces/w1/feedback?filter=noise&limit=100&offset=100");
});
