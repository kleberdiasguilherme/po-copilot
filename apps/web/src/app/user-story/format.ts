// As duas formas de copiar a story validada (US-007). Logica pura, sem React e
// sem navegador: roda direto no `node --test` (format.test.ts).
//
// So recebe UserStory, nunca PartialUserStory: copiar o parcial entregaria uma
// story que ainda pode falhar na validacao (ADR-006).

import { claimMarkdown } from "./evidence.ts";
import type { AcceptanceCriterion, UserStory } from "./types";

/**
 * Markdown para colar num Jira, Azure DevOps ou Notion sem ajuste: titulo, a
 * frase da story, os cenarios num bloco Gherkin e as listas.
 */
export function toMarkdown(story: UserStory): string {
  const sections = [`# ${oneLine(story.title)}`, statement(story)];
  if (story.size_warning.too_big) {
    sections.push(`> **Size warning:** ${oneLine(story.size_warning.reason)}`);
  }
  // As listas podem vir vazias (o schema nao tem minimo): sem titulo solto.
  for (const section of SECTION_ORDER) {
    const markdown = sectionMarkdown(story, section);
    if (markdown) sections.push(markdown);
  }
  return sections.join("\n\n") + "\n";
}

/** As partes da story que a tela deixa copiar uma a uma (US-041). */
export type StorySection =
  | "problem_and_evidence"
  | "assumptions"
  | "acceptance_criteria"
  | "definition_of_done"
  | "edge_cases"
  | "open_questions"
  | "out_of_scope"
  | "success_metric";

export const SECTION_TITLES: Record<StorySection, string> = {
  problem_and_evidence: "Problem and evidence",
  assumptions: "Assumptions to confirm",
  acceptance_criteria: "Acceptance criteria",
  definition_of_done: "Definition of done",
  edge_cases: "Edge cases",
  open_questions: "Open questions",
  out_of_scope: "Out of scope",
  success_metric: "Success metric",
};

// A ordem da tela e do Markdown. O problema com evidencia (v3) abre; as
// premissas vem antes dos criterios: e o que precisa de confirmacao antes de
// qualquer criterio valer (ADR-008).
export const SECTION_ORDER: StorySection[] = [
  "problem_and_evidence",
  "assumptions",
  "acceptance_criteria",
  "definition_of_done",
  "edge_cases",
  "open_questions",
  "out_of_scope",
  "success_metric",
];

/** A frase da story com o titulo: o "Copy" do topo da saida. */
export function storyMarkdown(story: UserStory): string {
  return `# ${oneLine(story.title)}\n\n${statement(story)}\n`;
}

/**
 * Uma secao com o proprio titulo, no mesmo Markdown do `toMarkdown`. String
 * vazia para uma lista vazia: nao ha o que copiar.
 */
export function sectionMarkdown(story: UserStory, section: StorySection): string {
  const body = sectionBody(story, section);
  return body ? `## ${SECTION_TITLES[section]}\n\n${body}` : "";
}

function sectionBody(story: UserStory, section: StorySection): string {
  switch (section) {
    case "acceptance_criteria":
      return story.acceptance_criteria.length > 0
        ? gherkinBlock(story.acceptance_criteria)
        : "";
    case "success_metric": {
      const baseline = story.success_metric.baseline?.trim();
      return (
        `- **Metric:** ${oneLine(story.success_metric.metric)}\n` +
        `- **How to measure:** ${oneLine(story.success_metric.how_to_measure)}` +
        (baseline ? `\n- **Baseline:** ${oneLine(baseline)}` : "")
      );
    }
    case "problem_and_evidence":
      // Stories salvas antes do v3 nao tem a secao.
      return (story.problem_and_evidence ?? []).map((claim) => claimMarkdown(claim)).join("\n");
    default:
      return bulletList(story[section]);
  }
}

/**
 * A story validada, identada. Os campos sao escolhidos um a um, na ordem do
 * schema: qualquer chave a mais que chegue junto no `done` fica de fora.
 */
export function toJson(story: UserStory): string {
  const clean: UserStory = {
    title: story.title,
    as_a: story.as_a,
    i_want: story.i_want,
    so_that: story.so_that,
    // v3: so quando a story tem (as salvas antes dele nao tem).
    ...(story.problem_and_evidence && {
      problem_and_evidence: story.problem_and_evidence.map((claim) => ({
        claim: claim.claim,
        kind: claim.kind,
        citation: claim.citation
          ? { source_id: claim.citation.source_id, quote: claim.citation.quote }
          : null,
      })),
    }),
    assumptions: story.assumptions,
    acceptance_criteria: story.acceptance_criteria.map((criterion) => ({
      scenario: criterion.scenario,
      given: criterion.given,
      when: criterion.when,
      then: criterion.then,
    })),
    definition_of_done: story.definition_of_done,
    edge_cases: story.edge_cases,
    open_questions: story.open_questions,
    out_of_scope: story.out_of_scope,
    success_metric: {
      metric: story.success_metric.metric,
      how_to_measure: story.success_metric.how_to_measure,
      ...(story.success_metric.baseline !== undefined
        ? { baseline: story.success_metric.baseline }
        : {}),
    },
    size_warning: {
      too_big: story.size_warning.too_big,
      reason: story.size_warning.reason,
      ...(story.size_warning.split_suggestion && {
        split_suggestion: story.size_warning.split_suggestion.map((split) => ({
          title: split.title,
          reason: split.reason,
          description: split.description,
        })),
      }),
    },
  };
  return JSON.stringify(clean, null, 2) + "\n";
}

function statement(story: UserStory): string {
  const soThat = oneLine(story.so_that).replace(/\.$/, "");
  return `**As a** ${oneLine(story.as_a)}, **I want** ${oneLine(story.i_want)}, **so that** ${soThat}.`;
}

// Um bloco so, cenarios separados por linha em branco: e como um .feature se
// le, e da para colar num arquivo de teste do jeito que esta.
function gherkinBlock(criteria: AcceptanceCriterion[]): string {
  const body = criteria
    .map((criterion) =>
      [
        `Scenario: ${oneLine(criterion.scenario)}`,
        ...steps("Given", criterion.given),
        ...steps("When", criterion.when),
        ...steps("Then", criterion.then),
      ].join("\n"),
    )
    .join("\n\n");
  const fence = fenceFor(body);
  return `${fence}gherkin\n${body}\n${fence}`;
}

// O primeiro passo leva a palavra-chave, os seguintes viram "And" — a mesma
// regra da tela.
function steps(keyword: string, items: string[]): string[] {
  return items.map((text, index) => `  ${index === 0 ? keyword : "And"} ${oneLine(text)}`);
}

function bulletList(items: string[]): string {
  return items.map((item) => `- ${oneLine(item)}`).join("\n");
}

// Uma quebra de linha dentro de um campo quebraria o passo Gherkin ou o item da
// lista em dois.
function oneLine(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

// Uma sequencia de crases no texto fecharia o bloco antes da hora; a cerca
// sempre tem uma crase a mais que a maior sequencia do conteudo.
function fenceFor(body: string): string {
  const longest = Math.max(0, ...(body.match(/`+/g) ?? []).map((run) => run.length));
  return "`".repeat(Math.max(3, longest + 1));
}
