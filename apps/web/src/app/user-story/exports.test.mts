// Exportacao da story (F2-S5, US-059). Roda com `npm test`.
//
// Snapshot por formato: o arquivo exportado inteiro fica em __snapshots__/,
// byte a byte. Se o snapshot nao existe, o teste o grava e falha ("revise e
// rode de novo"); para mudar um formato de proposito, apague o arquivo dele.
// Os snapshots tambem servem de exemplo para importar (docs/exports.md).

import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { test } from "node:test";

import {
  azureAcceptanceCriteria,
  azureDescription,
  csvCell,
  EXPORT_FORMATS,
  exportFilename,
  toAzureCsv,
  toJiraCsv,
  toJiraWiki,
  toLinearMarkdown,
  type ExportFormat,
} from "./exports.ts";
import { citedSources, toJson, toMarkdown } from "./format.ts";
import type { UserStory } from "./types.ts";

const STORY: UserStory = {
  title: "Self-service password reset after a failed login",
  as_a: "customer locked out after failed login attempts",
  i_want: "to reset my password myself",
  so_that: "I get back in without waiting for a support agent.",
  problem_and_evidence: [
    {
      claim: "Password reset is the biggest single reason for support tickets",
      kind: "evidence",
      citation: { source_id: "S1", quote: "30% of tickets are about password reset" },
    },
    {
      claim: "Customers wait hours for an agent to verify their identity",
      kind: "evidence",
      citation: { source_id: "description", quote: "wait hours for an agent" },
    },
    {
      claim: "Most locked-out customers try again within a day",
      kind: "evidence",
      citation: { source_id: "S2", quote: "62% retry within 24 hours" },
    },
    {
      claim: "[confirm] Customers churn while they wait",
      kind: "assumption",
      citation: null,
    },
  ],
  assumptions: [
    "[confirm] The reset link is sent to the email on the account",
    "[confirm] Identity can be verified without an agent",
  ],
  acceptance_criteria: [
    {
      scenario: "Locked-out customer resets the password",
      given: ["a customer account is locked after failed login attempts"],
      when: ["the customer asks for a reset", "completes the identity check"],
      then: ["a reset link is sent", "the customer can set a new password and log in"],
    },
    {
      scenario: "Expired reset link",
      given: ["a customer has a reset link older than the time limit"],
      when: ["the customer opens it"],
      then: ["the link is rejected and a new one can be requested"],
    },
  ],
  definition_of_done: ["Unit and end-to-end tests cover both scenarios", "Reviewed by the PO"],
  edge_cases: ["Two reset requests in a row: only the newest link works"],
  open_questions: ["How long should a reset link stay valid?"],
  out_of_scope: ["Two-factor authentication"],
  success_metric: {
    metric: "Reset tickets drop to ≤ [confirm] 10% of all tickets within [confirm] 8 weeks",
    how_to_measure: "Weekly share of tickets tagged as password reset",
    baseline: "30% of tickets",
  },
  size_warning: {
    too_big: true,
    reason: "Reset and identity verification can ship on their own",
    split_suggestion: [
      {
        title: "Reset by link",
        reason: "Works with the current identity check",
        description: "Customers reset the password from a link.",
      },
      {
        title: "Self-service identity check",
        reason: "A separate verification flow",
        description: "Customers verify their identity without an agent.",
      },
    ],
  },
};

// Os trechos do evento `done`, na ordem: S1, S2.
const SOURCES = [
  { document_title: "Ticket analysis Q3" },
  { document_title: "Login funnel study" },
];

const SNAPSHOT_DIR = new URL("./__snapshots__/", import.meta.url);

function matchSnapshot(name: string, actual: string) {
  const file = new URL(name, SNAPSHOT_DIR);
  if (!existsSync(file)) {
    mkdirSync(SNAPSHOT_DIR, { recursive: true });
    writeFileSync(file, actual, "utf8");
    assert.fail(`snapshot ${name} was written — review it and run the tests again`);
  }
  assert.equal(actual, readFileSync(file, "utf8"));
}

// --- Snapshots: um por formato ------------------------------------------------------

for (const { format, extension, render } of EXPORT_FORMATS) {
  test(`${format} export matches its snapshot`, () => {
    matchSnapshot(`password-reset.${extension}`, render(STORY, SOURCES));
  });
}

test("every format is in the list once", () => {
  const formats: ExportFormat[] = EXPORT_FORMATS.map((item) => item.format);
  assert.deepEqual(
    [...formats].sort(),
    ["azure_csv", "jira_csv", "jira_wiki", "json", "linear", "markdown"],
  );
});

// --- O que todo formato preserva -------------------------------------------------

// Gherkin US-059: "Exportar para Jira preserva premissas".
test("Jira CSV keeps both assumptions with [confirm] in the description", () => {
  const rows = parseCsv(toJiraCsv(STORY, SOURCES));
  assert.deepEqual(rows[0], ["Summary", "Issue Type", "Labels", "Description"]);
  assert.equal(rows.length, 2);
  const description = rows[1][3];
  // No wiki markup o colchete leva escape (senao vira link); o Jira mostra "[confirm]".
  assert.ok(description.includes("\\[confirm\\] The reset link is sent to the email on the account"));
  assert.ok(description.includes("\\[confirm\\] Identity can be verified without an agent"));
});

test("every format keeps the [confirm] assumptions, the citations and the sources footer", () => {
  for (const { format, render } of EXPORT_FORMATS) {
    const out = unescapeWiki(render(STORY, SOURCES));
    for (const assumption of STORY.assumptions) {
      assert.ok(out.includes(assumption), `${format}: ${assumption}`);
    }
    assert.ok(out.includes("30% of tickets are about password reset"), `${format}: quote`);
    assert.ok(out.includes("[S1] Ticket analysis Q3"), `${format}: S1 name`);
    assert.ok(out.includes("[S2] Login funnel study"), `${format}: S2 name`);
    assert.ok(out.includes("Your description"), `${format}: description source`);
    // Todas as secoes.
    for (const text of [
      "Locked-out customer resets the password",
      "Unit and end-to-end tests cover both scenarios",
      "Two reset requests in a row",
      "How long should a reset link stay valid?",
      "Two-factor authentication",
      "Weekly share of tickets tagged as password reset",
      "Self-service identity check",
    ]) {
      assert.ok(out.includes(text), `${format}: ${text}`);
    }
  }
});

test("the sources footer lists each cited source once, in order of first citation", () => {
  const story: UserStory = {
    ...STORY,
    problem_and_evidence: [
      ...STORY.problem_and_evidence!,
      { claim: "Again", kind: "evidence", citation: { source_id: "s1", quote: "30%" } },
    ],
  };
  assert.deepEqual(citedSources(story, SOURCES), [
    "[S1] Ticket analysis Q3",
    "Your description",
    "[S2] Login funnel study",
  ]);
});

test("a story without the passages still names what is missing", () => {
  assert.deepEqual(citedSources(STORY, null), [
    "[S1] (document name not recorded)",
    "Your description",
    "[S2] (document name not recorded)",
  ]);
});

test("a story without citations has no sources footer", () => {
  const older: UserStory = { ...STORY, problem_and_evidence: undefined };
  for (const { format, render } of EXPORT_FORMATS) {
    assert.ok(!render(older, SOURCES).includes("Sources"), format);
  }
});

test("JSON gets the sources only with the passages; Markdown always names its sources", () => {
  // Sem trechos, o JSON fica como o "Copy as JSON" sempre foi (o source_id ja
  // esta em cada citacao); o Markdown ganha o rodape mesmo sem os nomes.
  const json = JSON.parse(toJson(STORY));
  assert.equal(json.sources, undefined);
  const withSources = JSON.parse(toJson(STORY, SOURCES));
  assert.deepEqual(withSources.sources, [
    { source_id: "S1", label: "[S1] Ticket analysis Q3" },
    { source_id: "description", label: "Your description" },
    { source_id: "S2", label: "[S2] Login funnel study" },
  ]);
  assert.ok(toMarkdown(STORY).includes("**Sources**"));
});

// --- CSV seguro ------------------------------------------------------------------------

test("CSV cells are quoted, quotes doubled, line breaks kept inside the cell", () => {
  assert.equal(csvCell('say "hi", then\nleave'), '"say ""hi"", then\nleave"');
});

test("CSV cells that start like a formula are neutralised", () => {
  for (const start of ["=", "+", "-", "@", "\t", "\r"]) {
    assert.equal(csvCell(`${start}SUM(A1)`), `"'${start}SUM(A1)"`);
  }
  assert.equal(csvCell("plain"), '"plain"');
});

test("a hostile title stays one row with the text intact", () => {
  const story: UserStory = { ...STORY, title: '=HYPERLINK("x"), with "quotes",\nand a break' };
  for (const render of [toJiraCsv, toAzureCsv]) {
    const rows = parseCsv(render(story, SOURCES));
    assert.equal(rows.length, 2);
    assert.equal(rows[1][render === toJiraCsv ? 0 : 1], `'=HYPERLINK("x"), with "quotes", and a break`);
  }
});

test("Jira wiki escapes markup characters in the story text", () => {
  const story: UserStory = {
    ...STORY,
    edge_cases: ["A *bold* {code} [link] |pipe| with a \\ backslash"],
    acceptance_criteria: [
      { scenario: "{noformat} trick", given: ["a"], when: ["b"], then: ["c"] },
    ],
  };
  const out = toJiraWiki(story, SOURCES);
  assert.ok(out.includes("* A \\*bold\\* \\{code\\} \\[link\\] \\|pipe\\| with a &#92; backslash"));
  // O Gherkin vai num {noformat}: o marcador no texto nao fecha o bloco.
  assert.equal(out.match(/\{noformat\}/g)?.length, 2);
});

test("Azure DevOps fields are HTML-escaped and the criteria get their own field", () => {
  const story: UserStory = { ...STORY, edge_cases: ["<script>alert(1)</script> & more"] };
  const description = azureDescription(story, SOURCES);
  assert.ok(description.includes("&lt;script&gt;alert(1)&lt;/script&gt; &amp; more"));
  assert.ok(!description.includes("<script>"));
  assert.ok(!description.includes("Scenario:"));
  assert.ok(azureAcceptanceCriteria(story).startsWith("<pre>Scenario: Locked-out customer"));
  assert.equal(azureAcceptanceCriteria({ ...STORY, acceptance_criteria: [] }), "");
});

test("Linear: the title is the first line and the checklists have boxes", () => {
  const out = toLinearMarkdown(STORY, SOURCES);
  assert.equal(out.split("\n")[0], "Self-service password reset after a failed login");
  assert.ok(out.includes("- [ ] [confirm] The reset link is sent to the email on the account"));
  assert.ok(out.includes("- [ ] Reviewed by the PO"));
  assert.ok(out.includes("```gherkin\nScenario: Locked-out customer resets the password"));
});

test("file names come from the title, without accents or spaces", () => {
  assert.equal(
    exportFilename({ title: "Mostrar situação de pagamento!" }, "jira_csv"),
    "story-mostrar-situacao-de-pagamento.jira.csv",
  );
  assert.equal(exportFilename({ title: "???" }, "json"), "story-untitled.json");
  assert.equal(exportFilename({ title: "x".repeat(100) }, "linear").length, "story-".length + 60 + ".linear.md".length);
});

// --- Ajudantes ---------------------------------------------------------------------------

/** Um leitor de CSV RFC 4180 minimo: o bastante para conferir o que exportamos. */
function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (quoted) {
      if (char === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (char === '"') {
        quoted = false;
      } else {
        cell += char;
      }
    } else if (char === '"') {
      quoted = true;
    } else if (char === ",") {
      row.push(cell);
      cell = "";
    } else if (char === "\r" && text[i + 1] === "\n") {
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
      i++;
    } else {
      cell += char;
    }
  }
  if (cell || row.length > 0) rows.push([...row, cell]);
  return rows;
}

/** O que o Jira mostra: o wiki markup sem os escapes (e o CSV sem aspas dobradas). */
function unescapeWiki(text: string): string {
  return text.replace(/""/g, '"').replace(/\\([[\]{}|*_^~+!])/g, "$1");
}
