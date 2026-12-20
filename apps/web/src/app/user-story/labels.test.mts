// Rotulos no idioma da story (revisao de 20/12).
import assert from "node:assert/strict";
import { test } from "node:test";

import { criteriaToText, editorFields, parseCriteria } from "./edits.ts";
import { azureAcceptanceCriteria, azureDescription, toJiraWiki, toLinearMarkdown } from "./exports.ts";
import { gherkinText, storyMarkdown, toJson, toMarkdown, withoutConfirm } from "./format.ts";
import { LABELS, storyLanguage } from "./labels.ts";
import { LANGUAGE_OPTIONS } from "./story-options.ts";
import { sectionLines } from "./versions.ts";
import type { UserStory } from "./types";
import { criterionToText, textToCriterion } from "../workflow/workflow.ts";

// A saida da revisao: descricao em portugues, story em portugues.
const PT_STORY: UserStory = {
  title: "Importar extrato bancário em CSV",
  as_a: "usuário que controla as finanças pessoais",
  i_want: "importar o extrato do banco em CSV",
  so_that: "consigo ver os gastos do mês sem digitar cada lançamento",
  assumptions: ["[confirm] O usuário tem acesso ao extrato em CSV"],
  acceptance_criteria: [
    {
      scenario: "Importação de um arquivo válido",
      given: ["o usuário tem um arquivo CSV do banco"],
      when: ["ele envia o arquivo"],
      then: ["os lançamentos aparecem na lista", "o total do mês é atualizado"],
    },
  ],
  definition_of_done: ["Testes de importação passam"],
  edge_cases: ["Arquivo vazio"],
  open_questions: ["Quais bancos e formatos de CSV são suportados?"],
  out_of_scope: ["Conexão direta com o banco"],
  success_metric: { metric: "Tempo para registrar o mês cai 50%", how_to_measure: "Pesquisa" },
  size_warning: { too_big: false, reason: "" },
};

const EN_STORY: UserStory = {
  ...PT_STORY,
  title: "Import a bank statement as CSV",
  as_a: "person who tracks their own budget",
  i_want: "to import the statement from my bank as a CSV file",
  so_that: "I can see the month's spending without typing every entry",
  acceptance_criteria: [
    {
      scenario: "A valid file is imported",
      given: ["the user has a CSV file from the bank"],
      when: ["they upload the file"],
      then: ["the entries appear in the list", "the month total is updated"],
    },
  ],
};

test("the language comes from the story text", () => {
  assert.equal(storyLanguage(PT_STORY), "pt");
  assert.equal(storyLanguage(EN_STORY), "en");
  assert.equal(storyLanguage({}), "en");
});

test("a Portuguese story uses Como / quero / para que and Dado / Quando / Então / E everywhere", () => {
  const outputs = {
    markdown: toMarkdown(PT_STORY),
    storyCopy: storyMarkdown(PT_STORY),
    jira: toJiraWiki(PT_STORY),
    azure: azureDescription(PT_STORY) + azureAcceptanceCriteria(PT_STORY),
    linear: toLinearMarkdown(PT_STORY),
    edit: criteriaToText(PT_STORY.acceptance_criteria),
    versions: [...sectionLines(PT_STORY, "story"), ...sectionLines(PT_STORY, "acceptance_criteria")].join("\n"),
  };
  for (const [name, text] of Object.entries(outputs)) {
    assert.doesNotMatch(text, /\bAs a\b|\bI want\b|\bso that\b/i, name);
    assert.doesNotMatch(text, /\b(Given|When|Then|And|Scenario)\b/, name);
  }
  for (const name of ["markdown", "storyCopy", "jira", "azure", "linear"] as const) {
    // Sem a marcacao de negrito de cada formato (**, *, <b>).
    const plain = outputs[name].replace(/<[^>]+>|\*/g, "");
    assert.match(plain, /Como usuário/, name);
    assert.match(plain, /quero importar/, name);
    assert.match(plain, /para que consigo/, name);
  }
  for (const name of ["markdown", "jira", "azure", "linear", "edit", "versions"] as const) {
    assert.match(outputs[name], /Cenário: Importação/, name);
    assert.match(outputs[name], /Dado o usuário/, name);
    assert.match(outputs[name], /Quando ele envia/, name);
    assert.match(outputs[name], /Então os lançamentos/, name);
    assert.match(outputs[name], /\bE o total/, name);
  }
});

test("JSON keeps the schema keys, with no labels to translate", () => {
  const json = JSON.parse(toJson(PT_STORY));
  assert.equal(json.as_a, PT_STORY.as_a);
  assert.deepEqual(json.acceptance_criteria[0].given, PT_STORY.acceptance_criteria[0].given);
});

test("an English story keeps the English labels", () => {
  assert.match(toMarkdown(EN_STORY), /\*\*As a\*\* person/);
  assert.match(gherkinText(EN_STORY.acceptance_criteria), /^Scenario: .*\n {2}Given .*\n {2}When .*\n {2}Then .*\n {2}And /);
});

test("the Portuguese Gherkin edits back into the same criteria", () => {
  const text = criteriaToText(PT_STORY.acceptance_criteria, LABELS.pt);
  const parsed = parseCriteria(text);
  assert.ok("criteria" in parsed);
  assert.deepEqual(parsed.criteria, PT_STORY.acceptance_criteria);
  // Ingles continua aceito, mesmo numa story em portugues.
  const english = parseCriteria("Scenario: X\nGiven a\nWhen b\nThen c\nAnd d");
  assert.ok("criteria" in english);
  assert.deepEqual(english.criteria[0].then, ["c", "d"]);
});

test("the workflow criterion editor uses and reads back the Portuguese keywords", () => {
  const criterion = PT_STORY.acceptance_criteria[0];
  const text = criterionToText(criterion);
  assert.match(text, /^Cenário: .*\nDado .*\nQuando .*\nEntão .*\nE o total/);
  assert.deepEqual(textToCriterion(text), criterion);
  assert.deepEqual(
    textToCriterion("Scenario: X\nGiven a\nWhen b\nThen c\nAnd d"),
    { scenario: "X", given: ["a"], when: ["b"], then: ["c", "d"] },
  );
  assert.equal(textToCriterion("Cenário: X\nEspera algo"), null);
});

test("the story editor labels follow the story language", () => {
  const labels = editorFields("story", PT_STORY).map((f) => f.label);
  assert.deepEqual(labels, ["Title", "Como", "Quero", "Para que"]);
  assert.deepEqual(
    editorFields("story", EN_STORY).map((f) => f.label),
    ["Title", "As a", "I want", "So that"],
  );
  assert.match(editorFields("acceptance_criteria", PT_STORY)[0].hint ?? "", /Cenário:.*Dado/);
});

test("open questions never show the [confirm] marker, on screen or exported (review 20/12)", () => {
  const story: UserStory = {
    ...PT_STORY,
    open_questions: ["[confirm] Quais bancos e formatos de CSV são suportados?"],
  };
  assert.equal(withoutConfirm(story.open_questions[0]), "Quais bancos e formatos de CSV são suportados?");
  assert.equal(withoutConfirm("[CONFIRM] [confirm]  Why?"), "Why?");
  assert.equal(withoutConfirm("Is [confirm] mid-text kept?"), "Is [confirm] mid-text kept?");
  for (const text of [
    toMarkdown(story),
    toJiraWiki(story),
    azureDescription(story),
    toLinearMarkdown(story),
  ]) {
    assert.match(text, /Quais bancos/);
    // Logo antes da pergunta, so o marcador de lista do formato (nunca o [confirm]).
    assert.doesNotMatch(text, /confirm\\?\]\s*Quais bancos/i);
  }
  // As premissas continuam com o marcador.
  assert.match(toMarkdown(story), /\[confirm\] O usuário tem acesso/);
});

test("the default output language says it follows the description", () => {
  assert.equal(LANGUAGE_OPTIONS[0].value, "");
  assert.equal(LANGUAGE_OPTIONS[0].label, "Default (same as the description)");
});
