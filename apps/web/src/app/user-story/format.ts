// As duas formas de copiar a story validada (US-007). Logica pura, sem React e
// sem navegador: roda direto no `node --test` (format.test.ts).
//
// So recebe UserStory, nunca PartialUserStory: copiar o parcial entregaria uma
// story que ainda pode falhar na validacao (ADR-006).

import { citationLabel, claimMarkdown, type SourceTitle } from "./evidence.ts";
import { storyLabels, type StoryLabels } from "./labels.ts";
import type { AcceptanceCriterion, EvidenceCitation, UserStory } from "./types";

/**
 * Markdown para colar num Jira, Azure DevOps ou Notion sem ajuste: titulo, a
 * frase da story, os cenarios num bloco Gherkin e as listas.
 *
 * `sources` (F2-S5): os trechos do evento `done`. Com eles, cada citacao leva
 * o nome do documento e a story termina num rodape "Sources" (US-059).
 */
export function toMarkdown(story: UserStory, sources?: SourceTitle[] | null): string {
  const sections = [`# ${oneLine(story.title)}`, statement(story)];
  if (story.size_warning.too_big) {
    sections.push(sizeWarningMarkdown(story));
  }
  // As listas podem vir vazias (o schema nao tem minimo): sem titulo solto.
  for (const section of SECTION_ORDER) {
    const markdown = sectionMarkdown(story, section, sources);
    if (markdown) sections.push(markdown);
  }
  const footer = citedSources(story, sources);
  if (footer.length > 0) {
    sections.push(`---\n\n**Sources**\n\n${footer.map((label) => `- ${label}`).join("\n")}`);
  }
  return sections.join("\n\n") + "\n";
}

/** O aviso de tamanho e, no v3, os recortes sugeridos, numa citacao. */
function sizeWarningMarkdown(story: UserStory): string {
  const lines = [`> **Size warning:** ${oneLine(story.size_warning.reason)}`];
  const splits = story.size_warning.split_suggestion ?? [];
  if (splits.length > 0) {
    lines.push(">", "> Suggested split:");
    splits.forEach((split, index) =>
      lines.push(`> ${index + 1}. **${oneLine(split.title)}** — ${oneLine(split.reason)}`),
    );
  }
  return lines.join("\n");
}

/**
 * O rodape de fontes (US-059): uma linha por fonte citada como evidencia, na
 * ordem da primeira citacao, sem repetir — "[S1] Ticket analysis" ou "Your
 * description". Vazio quando nada foi citado (stories antes do v3, ou so
 * premissas).
 */
export function citedSources(
  story: Pick<UserStory, "problem_and_evidence">,
  sources?: SourceTitle[] | null,
): string[] {
  return citedSourceIds(story).map((source_id) => footerLabel({ source_id, quote: "" }, sources));
}

function footerLabel(citation: EvidenceCitation, sources?: SourceTitle[] | null): string {
  const label = citationLabel(citation, sources);
  // Sem os trechos (story antiga do historico), so o id: diz o que falta.
  return /^\[[^\]]+\]$/.test(label) ? `${label} (document name not recorded)` : label;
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
export function sectionMarkdown(
  story: UserStory,
  section: StorySection,
  sources?: SourceTitle[] | null,
): string {
  const body = sectionBody(story, section, sources);
  return body ? `## ${SECTION_TITLES[section]}\n\n${body}` : "";
}

function sectionBody(
  story: UserStory,
  section: StorySection,
  sources?: SourceTitle[] | null,
): string {
  switch (section) {
    case "acceptance_criteria":
      return story.acceptance_criteria.length > 0
        ? gherkinBlock(story.acceptance_criteria, storyLabels(story))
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
      return (story.problem_and_evidence ?? [])
        .map((claim) => claimMarkdown(claim, sources))
        .join("\n");
    default:
      return bulletList(sectionItems(story, section));
  }
}

type ListSection = "assumptions" | "definition_of_done" | "edge_cases" | "open_questions" | "out_of_scope";

/**
 * Os itens de uma secao em lista. Pergunta aberta nao e premissa: um
 * "[confirm]" no comeco sai (revisao de 20/12; a API ja tira das stories
 * novas, isto cobre as gravadas antes).
 */
export function sectionItems(story: Pick<UserStory, ListSection>, section: ListSection): string[] {
  const items = story[section] ?? [];
  return section === "open_questions" ? items.map(withoutConfirm) : items;
}

export function withoutConfirm(text: string): string {
  return text.replace(/^\s*(?:\[confirm\]\s*)+/i, "");
}

/**
 * A story validada, identada. Os campos sao escolhidos um a um, na ordem do
 * schema: qualquer chave a mais que chegue junto no `done` fica de fora.
 */
export function toJson(story: UserStory, sources?: SourceTitle[] | null): string {
  const clean: UserStory & { sources?: { source_id: string; label: string }[] } = {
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
  // US-059: com os trechos, o rodape de fontes vai junto — o `source_id` das
  // citacoes ("S1") sozinho nao diz qual documento era.
  if (sources) {
    const labels = citedSources(story, sources);
    const footer = citedSourceIds(story).map((source_id, index) => ({
      source_id,
      label: labels[index],
    }));
    if (footer.length > 0) clean.sources = footer;
  }
  return JSON.stringify(clean, null, 2) + "\n";
}

function citedSourceIds(story: Pick<UserStory, "problem_and_evidence">): string[] {
  const ids = new Map<string, string>();
  for (const claim of story.problem_and_evidence ?? []) {
    if (claim.kind !== "evidence" || !claim.citation) continue;
    const id = claim.citation.source_id.trim();
    if (!ids.has(id.toLowerCase())) ids.set(id.toLowerCase(), id);
  }
  return [...ids.values()];
}

// Os rotulos seguem o idioma da story (revisao de 20/12, labels.ts).
function statement(story: UserStory): string {
  const soThat = oneLine(story.so_that).replace(/\.$/, "");
  const l = storyLabels(story);
  return `**${l.asA}** ${oneLine(story.as_a)}, **${l.iWant}** ${oneLine(story.i_want)}, **${l.soThat}** ${soThat}.`;
}

// Um bloco so, cenarios separados por linha em branco: e como um .feature se
// le, e da para colar num arquivo de teste do jeito que esta.
function gherkinBlock(criteria: AcceptanceCriterion[], labels: StoryLabels): string {
  const body = gherkinText(criteria, labels);
  const fence = fenceFor(body);
  return `${fence}gherkin\n${body}\n${fence}`;
}

/**
 * Os cenarios em texto Gherkin, sem cerca: cada exportacao poe a sua. Sem
 * `labels`, o idioma sai dos proprios cenarios.
 */
export function gherkinText(
  criteria: AcceptanceCriterion[],
  labels: StoryLabels = storyLabels({ acceptance_criteria: criteria }),
): string {
  return criteria
    .map((criterion) =>
      [
        `${labels.scenario}: ${oneLine(criterion.scenario)}`,
        ...steps(labels.given, criterion.given, labels.and),
        ...steps(labels.when, criterion.when, labels.and),
        ...steps(labels.then, criterion.then, labels.and),
      ].join("\n"),
    )
    .join("\n\n");
}

// O primeiro passo leva a palavra-chave, os seguintes viram "And" (ou "E") — a
// mesma regra da tela.
function steps(keyword: string, items: string[], and: string): string[] {
  return items.map((text, index) => `  ${index === 0 ? keyword : and} ${oneLine(text)}`);
}

function bulletList(items: string[]): string {
  return items.map((item) => `- ${oneLine(item)}`).join("\n");
}

// Uma quebra de linha dentro de um campo quebraria o passo Gherkin ou o item da
// lista em dois.
export function oneLine(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

// Uma sequencia de crases no texto fecharia o bloco antes da hora; a cerca
// sempre tem uma crase a mais que a maior sequencia do conteudo.
export function fenceFor(body: string): string {
  const longest = Math.max(0, ...(body.match(/`+/g) ?? []).map((run) => run.length));
  return "`".repeat(Math.max(3, longest + 1));
}
