// Edicao no lugar, com proveniencia (US-056). Logica pura, sem React: roda no
// `node --test` (edits.test.mts).
//
// Cada secao vira um rascunho de texto (um campo por parte), o usuario edita, e
// o rascunho volta a ser a secao. A secao que mudou ganha o selo "edited by
// you" — e um refinamento da IA nao a sobrescreve sem o usuario confirmar
// (protectEdits; a mesma regra do backend, stories.protect_edits).

import { LABELS, storyLabels, type StoryLabels } from "./labels.ts";
import type { SavedGeneration } from "./saved";
import type { AcceptanceCriterion, UserStory } from "./types";

/**
 * As secoes editaveis, na ordem da tela. "story" e o titulo com o "As a / I
 * want / so that". O problema com evidencia fica de fora: as citacoes dele sao
 * conferidas pelo codigo contra a fonte, e editar livremente quebraria isso.
 */
export const EDITABLE_SECTIONS = [
  "story",
  "assumptions",
  "acceptance_criteria",
  "definition_of_done",
  "edge_cases",
  "open_questions",
  "out_of_scope",
  "success_metric",
] as const;

export type EditableSection = (typeof EDITABLE_SECTIONS)[number];

export const EDITABLE_TITLES: Record<EditableSection, string> = {
  story: "Story",
  assumptions: "Assumptions to confirm",
  acceptance_criteria: "Acceptance criteria",
  definition_of_done: "Definition of done",
  edge_cases: "Edge cases",
  open_questions: "Open questions",
  out_of_scope: "Out of scope",
  success_metric: "Success metric",
};

/** Os campos da story que cada secao cobre. */
const SECTION_FIELDS: Record<EditableSection, (keyof UserStory)[]> = {
  story: ["title", "as_a", "i_want", "so_that"],
  assumptions: ["assumptions"],
  acceptance_criteria: ["acceptance_criteria"],
  definition_of_done: ["definition_of_done"],
  edge_cases: ["edge_cases"],
  open_questions: ["open_questions"],
  out_of_scope: ["out_of_scope"],
  success_metric: ["success_metric"],
};

export function isEditableSection(value: unknown): value is EditableSection {
  return typeof value === "string" && (EDITABLE_SECTIONS as readonly string[]).includes(value);
}

/** As secoes editadas pelo usuario, validas e na ordem da tela. */
export function editedSections(saved: Pick<SavedGeneration, "edited">): EditableSection[] {
  const edited = Array.isArray(saved.edited) ? saved.edited : [];
  return EDITABLE_SECTIONS.filter((section) => edited.includes(section));
}

export function isEdited(saved: Pick<SavedGeneration, "edited">, section: EditableSection): boolean {
  return editedSections(saved).includes(section);
}

// --- O rascunho de cada secao ------------------------------------------------

/** Um campo do formulario de edicao. */
export type EditorField = {
  key: string;
  label: string;
  multiline: boolean;
  rows?: number;
  hint?: string;
};

const LIST_HINT = "One item per line. Empty lines are ignored.";

export const EDITOR_FIELDS: Record<EditableSection, EditorField[]> = {
  story: [
    { key: "title", label: "Title", multiline: false },
    { key: "as_a", label: "As a", multiline: false },
    { key: "i_want", label: "I want", multiline: true, rows: 2 },
    { key: "so_that", label: "So that", multiline: true, rows: 2 },
  ],
  assumptions: [
    {
      key: "items",
      label: "Assumptions",
      multiline: true,
      rows: 5,
      hint: `${LIST_HINT} Each keeps the [confirm] mark — once one is confirmed, delete its line.`,
    },
  ],
  acceptance_criteria: [
    {
      key: "text",
      label: "Scenarios",
      multiline: true,
      rows: 14,
      hint: 'Gherkin: start each scenario with "Scenario:", then Given / When / Then lines ("And" repeats the step above). Leave a blank line between scenarios.',
    },
  ],
  definition_of_done: [
    { key: "items", label: "Definition of done", multiline: true, rows: 5, hint: LIST_HINT },
  ],
  edge_cases: [{ key: "items", label: "Edge cases", multiline: true, rows: 5, hint: LIST_HINT }],
  open_questions: [
    { key: "items", label: "Open questions", multiline: true, rows: 5, hint: LIST_HINT },
  ],
  out_of_scope: [
    { key: "items", label: "Out of scope", multiline: true, rows: 4, hint: LIST_HINT },
  ],
  success_metric: [
    { key: "metric", label: "Metric", multiline: true, rows: 2 },
    { key: "how_to_measure", label: "How to measure", multiline: true, rows: 2 },
    {
      key: "baseline",
      label: "Baseline",
      multiline: false,
      hint: "Today's value, if you know it. Leave empty if not.",
    },
  ],
};

/**
 * Os campos do formulario com os rotulos no idioma da story (revisao de
 * 20/12): "Como / Quero / Para que" quando ela saiu em portugues.
 */
export function editorFields(section: EditableSection, story: UserStory): EditorField[] {
  const labels = storyLabels(story);
  if (section === "story") {
    const names: Record<string, string> = {
      as_a: labels.asAField,
      i_want: labels.iWantField,
      so_that: labels.soThatField,
    };
    return EDITOR_FIELDS.story.map((field) => ({ ...field, label: names[field.key] ?? field.label }));
  }
  if (section === "acceptance_criteria" && labels !== LABELS.en) {
    return EDITOR_FIELDS.acceptance_criteria.map((field) => ({
      ...field,
      hint: `Gherkin: start each scenario with "${labels.scenario}:", then ${labels.given} / ${labels.when} / ${labels.then} lines ("${labels.and}" repeats the step above). Leave a blank line between scenarios.`,
    }));
  }
  return EDITOR_FIELDS[section];
}

export type SectionDraft = Record<string, string>;

const CONFIRM_MARKER = "[confirm]";

/** O texto atual da secao, como o formulario o mostra. */
export function sectionDraft(story: UserStory, section: EditableSection): SectionDraft {
  switch (section) {
    case "story":
      return {
        title: story.title,
        as_a: story.as_a,
        i_want: story.i_want,
        so_that: story.so_that,
      };
    case "acceptance_criteria":
      return { text: criteriaToText(story.acceptance_criteria, storyLabels(story)) };
    case "success_metric":
      return {
        metric: story.success_metric.metric,
        how_to_measure: story.success_metric.how_to_measure,
        baseline: story.success_metric.baseline ?? "",
      };
    default:
      return { items: itemsToLines(story[section]) };
  }
}

export type DraftResult = { story: UserStory } | { error: string };

/**
 * O rascunho de volta na story. So a secao editada muda; as outras saem
 * identicas. Erro (com a frase para a tela) se o rascunho nao forma a secao.
 */
export function applyDraft(
  story: UserStory,
  section: EditableSection,
  draft: SectionDraft,
): DraftResult {
  const text = (key: string) => (draft[key] ?? "").trim();
  switch (section) {
    case "story": {
      const missing = EDITOR_FIELDS.story.find((field) => !text(field.key));
      if (missing) return { error: `${missing.label} cannot be empty.` };
      return {
        story: {
          ...story,
          title: oneLine(text("title")),
          as_a: oneLine(text("as_a")),
          i_want: oneLine(text("i_want")),
          so_that: oneLine(text("so_that")),
        },
      };
    }
    case "acceptance_criteria": {
      const parsed = parseCriteria(draft.text ?? "");
      if ("error" in parsed) return parsed;
      return { story: { ...story, acceptance_criteria: parsed.criteria } };
    }
    case "success_metric": {
      if (!text("metric")) return { error: "Metric cannot be empty." };
      const baseline = text("baseline");
      const metric: UserStory["success_metric"] = {
        ...story.success_metric,
        metric: oneLine(text("metric")),
        how_to_measure: oneLine(text("how_to_measure")),
      };
      // Story do v3 tem a chave (null sem valor); a de antes so ganha se o
      // usuario preencheu.
      if (baseline) metric.baseline = oneLine(baseline);
      else if ("baseline" in story.success_metric) metric.baseline = null;
      return { story: { ...story, success_metric: metric } };
    }
    case "definition_of_done": {
      const items = linesToItems(draft.items ?? "");
      if (items.length === 0) return { error: "Keep at least one item in the definition of done." };
      return { story: { ...story, definition_of_done: items } };
    }
    case "assumptions":
      return { story: { ...story, assumptions: linesToItems(draft.items ?? "").map(withConfirm) } };
    default:
      return { story: { ...story, [section]: linesToItems(draft.items ?? "") } };
  }
}

/**
 * Grava a edicao na geracao salva. A secao so ganha o selo se mudou de fato:
 * "Save" sem mudar nada nao marca. Devolve a mesma geracao nesse caso.
 */
export function saveEdit(
  saved: SavedGeneration,
  section: EditableSection,
  story: UserStory,
  now: Date = new Date(),
): SavedGeneration {
  if (!sectionChanged(saved.story, story, section)) return saved;
  const edited = new Set<EditableSection>([...editedSections(saved), section]);
  return {
    ...saved,
    story,
    edited: EDITABLE_SECTIONS.filter((s) => edited.has(s)),
    updatedAt: now.toISOString(),
  };
}

export function sectionChanged(
  before: UserStory,
  after: UserStory,
  section: EditableSection,
): boolean {
  return SECTION_FIELDS[section].some(
    (field) => JSON.stringify(before[field]) !== JSON.stringify(after[field]),
  );
}

/**
 * A story que um refinamento da IA deixa, sem perder edicao do usuario (Gherkin
 * US-056): cada secao editada e NAO listada em `replace` (o que o usuario
 * confirmou trocar) fica como esta. Devolve a story e as secoes mantidas, para
 * a tela perguntar "replace your edits in ...?". A Sessao 4 (refine) usa isto.
 */
export function protectEdits(
  current: SavedGeneration,
  incoming: UserStory,
  replace: EditableSection[] = [],
): { story: UserStory; kept: EditableSection[] } {
  const story: UserStory = { ...incoming };
  const kept: EditableSection[] = [];
  for (const section of editedSections(current)) {
    if (replace.includes(section)) continue;
    for (const field of SECTION_FIELDS[section]) {
      (story as Record<string, unknown>)[field] = current.story[field];
    }
    kept.push(section);
  }
  return { story, kept };
}

// --- Listas e cenarios em texto ----------------------------------------------

/** Uma linha por item; tira marcador de lista ("- ", "* ", "• ") e vazias. */
export function linesToItems(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, "").trim())
    .filter((line) => line.length > 0);
}

export function itemsToLines(items: string[]): string {
  return items.join("\n");
}

function withConfirm(item: string): string {
  const rest = item.toLowerCase().startsWith(CONFIRM_MARKER)
    ? item.slice(CONFIRM_MARKER.length).trim()
    : item;
  return `${CONFIRM_MARKER} ${rest}`;
}

function oneLine(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

type Step = "given" | "when" | "then";

/**
 * Os cenarios em Gherkin, como o usuario os edita — no idioma da story
 * (revisao de 20/12): "Cenário / Dado / Quando / Então / E" em portugues.
 */
export function criteriaToText(
  criteria: AcceptanceCriterion[],
  labels: StoryLabels = storyLabels({ acceptance_criteria: criteria }),
): string {
  return criteria
    .map((criterion) =>
      [
        `${labels.scenario}: ${criterion.scenario}`,
        ...stepLines(labels.given, criterion.given, labels.and),
        ...stepLines(labels.when, criterion.when, labels.and),
        ...stepLines(labels.then, criterion.then, labels.and),
      ].join("\n"),
    )
    .join("\n\n");
}

function stepLines(keyword: string, items: string[], and: string): string[] {
  return items.map((item, index) => `${index === 0 ? keyword : and} ${item}`);
}

// As palavras-chave do Gherkin em ingles e em portugues (`# language: pt`).
const STEP_KEYWORDS: Record<string, Step | "and"> = {
  given: "given",
  when: "when",
  then: "then",
  and: "and",
  but: "and",
  dado: "given",
  dada: "given",
  dados: "given",
  dadas: "given",
  quando: "when",
  "então": "then",
  entao: "then",
  e: "and",
  mas: "and",
};
const SCENARIO_LINE = /^(?:scenario|cen[aá]rio)\s*:\s*(.*)$/i;
const STEP_LINE = /^(given|when|then|and|but|dados|dadas|dado|dada|quando|ent[aã]o|e|mas)(?=\s|$)\s*(.*)$/i;

/**
 * Gherkin de volta em cenarios. Cada cenario precisa de nome e de pelo menos um
 * Given, um When e um Then — o mesmo minimo do schema da story.
 */
export function parseCriteria(
  text: string,
): { criteria: AcceptanceCriterion[] } | { error: string } {
  const criteria: AcceptanceCriterion[] = [];
  let current: AcceptanceCriterion | null = null;
  let last: Step | null = null;

  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const scenario = SCENARIO_LINE.exec(line);
    if (scenario) {
      current = { scenario: scenario[1].trim(), given: [], when: [], then: [] };
      criteria.push(current);
      last = null;
      continue;
    }
    const step = STEP_LINE.exec(line);
    if (!current) {
      return { error: 'Start with a line "Scenario: <name>".' };
    }
    if (!step) {
      return {
        error: `Each line must start with Scenario, Given, When, Then or And (or Cenário, Dado, Quando, Então or E): "${line.slice(0, 60)}".`,
      };
    }
    const keyword = STEP_KEYWORDS[step[1].toLowerCase()];
    const target: Step | null = keyword === "and" ? last : keyword;
    if (!target) {
      return { error: `"${step[1]}" needs a Given, When or Then before it, in "${current.scenario}".` };
    }
    if (step[2].trim()) current[target].push(step[2].trim());
    last = target;
  }

  if (criteria.length === 0) return { error: "Keep at least one scenario." };
  for (const criterion of criteria) {
    const name = criterion.scenario || "(unnamed)";
    if (!criterion.scenario) return { error: "Every scenario needs a name after \"Scenario:\"." };
    const missing = (["given", "when", "then"] as const).find((s) => criterion[s].length === 0);
    if (missing) {
      const keyword = missing[0].toUpperCase() + missing.slice(1);
      return { error: `Scenario "${name}" needs at least one ${keyword} line.` };
    }
  }
  return { criteria };
}
