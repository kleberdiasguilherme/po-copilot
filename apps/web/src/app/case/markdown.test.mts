// Roda com `npm test`. O leitor de Markdown da pagina /case (F9-S2, US-092).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { anchor, parseBlocks, parseInline, safeHref, splitRow, splitTitle } from "./markdown.ts";

test("blocks: heading, quote, paragraph, list and a table without its separator row", () => {
  const md = [
    "<!-- a note to the reviewer -->",
    "# Case",
    "",
    "> Draft · built from the records",
    "> Every number has a source.",
    "",
    "## 1. Problem",
    "",
    "A first line",
    "and its continuation.",
    "",
    "- one",
    "- two",
    "",
    "| Metric | Value | Source |",
    "|---|---|---|",
    "| Cost | US$0.01 | snapshot |",
  ].join("\n");
  assert.deepEqual(parseBlocks(md), [
    { kind: "heading", level: 1, text: "Case" },
    { kind: "quote", lines: ["Draft · built from the records", "Every number has a source."] },
    { kind: "heading", level: 2, text: "1. Problem" },
    { kind: "paragraph", text: "A first line and its continuation." },
    { kind: "list", items: ["one", "two"] },
    { kind: "table", header: ["Metric", "Value", "Source"], rows: [["Cost", "US$0.01", "snapshot"]] },
  ]);
});

test("a table cell keeps an escaped pipe", () => {
  assert.deepEqual(splitRow("| a | b \\| c |"), ["a", "b | c"]);
});

test("inline: code, bold, italic and a link with code inside", () => {
  assert.deepEqual(parseInline("Run `case.build` **now** _(source: [`evals/history.csv`](https://github.com/x/evals/history.csv))_."), [
    { kind: "text", text: "Run " },
    { kind: "code", text: "case.build" },
    { kind: "text", text: " " },
    { kind: "strong", children: [{ kind: "text", text: "now" }] },
    { kind: "text", text: " " },
    {
      kind: "em",
      children: [
        { kind: "text", text: "(source: " },
        { kind: "link", href: "https://github.com/x/evals/history.csv", children: [{ kind: "code", text: "evals/history.csv" }] },
        { kind: "text", text: ")" },
      ],
    },
    { kind: "text", text: "." },
  ]);
});

test("underscores inside words, code and URLs are not italics", () => {
  const tokens = parseInline("prompt user_story_v3 and [`2026-12-17_story_v3.md`](https://x/2026-12-17_story_v3.md)");
  assert.ok(!tokens.some((t) => t.kind === "em"));
  assert.equal(tokens[0].kind, "text");
  assert.equal(tokens.at(-1)?.kind, "link");
});

test("only https links and site paths become links", () => {
  assert.equal(safeHref("https://github.com/x"), "https://github.com/x");
  assert.equal(safeHref("/metrics"), "/metrics");
  assert.equal(safeHref("javascript:alert(1)"), null);
  assert.equal(safeHref("//evil.example"), null);
  assert.deepEqual(parseInline("[x](javascript:alert(1))")[0], { kind: "text", text: "[x](javascript:alert(1))" });
});

test("the title comes out of the body, and section anchors drop the number", () => {
  const { title, body } = splitTitle(parseBlocks("# Case\n\n## 8. Limitations\n"));
  assert.equal(title, "Case");
  assert.deepEqual(body, [{ kind: "heading", level: 2, text: "8. Limitations" }]);
  assert.equal(anchor("10. Next steps, derived from the data"), "next-steps-derived-from-the-data");
});

test("the committed case study parses into its ten sections and has no pilot row", () => {
  const text = readFileSync(new URL("../../../../../docs/case-study.md", import.meta.url), "utf8");
  const { title, body } = splitTitle(parseBlocks(text));
  assert.match(title ?? "", /case study/i);
  const sections = body.filter((b) => b.kind === "heading" && b.level === 2);
  assert.equal(sections.length, 10);
  assert.ok(body.some((b) => b.kind === "table"));
  // Nada de dado de piloto identificavel na pagina publica.
  assert.doesNotMatch(text, /pilot-\d/);
});
