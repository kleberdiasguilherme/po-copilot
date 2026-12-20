// Versoes da story e a comparacao lado a lado (US-058). Logica pura, sem React:
// roda no `node --test` (versions.test.mts).
//
// Cada geracao, edicao ou refinamento vira uma versao: a story como a tela a
// mostrou, quem fez (IA ou usuario), a acao e a secao. Sem workspace, as
// versoes vivem so no navegador, junto da story; com workspace, a gravacao
// tambem as manda para a tabela story_versions.

import { claimMarkdown } from "./evidence.ts";
import { EDITABLE_TITLES, isEditableSection, type EditableSection } from "./edits.ts";
import { storyLabels, type StoryLabels } from "./labels.ts";
import type { SavedGeneration } from "./saved";
import type { AcceptanceCriterion, UserStory } from "./types";

/** As mesmas acoes do backend (stories.VersionAction). */
export const REFINE_ACTION_NAMES = [
  "shorten",
  "split",
  "remove_assumptions",
  "add_questions",
  "criteria_only",
] as const;
export type RefineAction = (typeof REFINE_ACTION_NAMES)[number];
export type VersionAction = "generate" | "edit" | RefineAction;
export type VersionAuthor = "ai" | "user";

export type StoryVersion = {
  number: number;
  author: VersionAuthor;
  action: VersionAction;
  /** A secao que a acao tocou; null numa geracao. */
  section: EditableSection | null;
  story: UserStory;
  createdAt: string; // ISO 8601
};

/** Quantas versoes cada story guarda no navegador (as mais novas). */
export const MAX_LOCAL_VERSIONS = 10;

const ACTION_LABELS: Record<VersionAction, string> = {
  generate: "Generated",
  edit: "Edited",
  shorten: "Shortened",
  split: "Split suggested",
  remove_assumptions: "Assumptions removed",
  add_questions: "Questions added",
  criteria_only: "Criteria regenerated",
};

export function isVersionAction(value: unknown): value is VersionAction {
  return (
    value === "generate" ||
    value === "edit" ||
    (REFINE_ACTION_NAMES as readonly unknown[]).includes(value)
  );
}

/** As versoes da story, da mais antiga para a mais nova. */
export function versionsOf(saved: Pick<SavedGeneration, "versions">): StoryVersion[] {
  return Array.isArray(saved.versions) ? saved.versions : [];
}

export function latestVersion(saved: Pick<SavedGeneration, "versions">): StoryVersion | null {
  const versions = versionsOf(saved);
  return versions.length > 0 ? versions[versions.length - 1] : null;
}

/**
 * A story atual vira uma versao nova, no fim da lista. So as mais novas
 * ficam: a mais antiga sai quando passa do limite.
 */
export function withVersion(
  saved: SavedGeneration,
  author: VersionAuthor,
  action: VersionAction,
  section: EditableSection | null,
  now: Date = new Date(),
): SavedGeneration {
  const versions = versionsOf(saved);
  const number = (versions[versions.length - 1]?.number ?? 0) + 1;
  const version: StoryVersion = {
    number,
    author,
    action,
    section,
    story: saved.story,
    createdAt: now.toISOString(),
  };
  return { ...saved, versions: [...versions, version].slice(-MAX_LOCAL_VERSIONS) };
}

/** "v3 · AI · Criteria regenerated (acceptance criteria)". */
export function versionLabel(version: StoryVersion): string {
  const who = version.author === "ai" ? "AI" : "You";
  const where = version.section ? ` (${EDITABLE_TITLES[version.section].toLowerCase()})` : "";
  return `v${version.number} · ${who} · ${ACTION_LABELS[version.action]}${where}`;
}

/** O que a gravacao manda junto: a versao que ela acrescenta. */
export function versionPayload(version: StoryVersion) {
  return { author: version.author, action: version.action, section: version.section };
}

/** As versoes que vieram do workspace (GET .../stories), conferidas. */
export function parseVersions(
  value: unknown,
  isStory: (story: unknown) => story is UserStory,
): StoryVersion[] {
  if (!Array.isArray(value)) return [];
  const parsed: StoryVersion[] = [];
  for (const item of value) {
    if (typeof item !== "object" || item === null) continue;
    const v = item as Record<string, unknown>;
    const section = v.section ?? null;
    if (
      typeof v.number === "number" &&
      (v.author === "ai" || v.author === "user") &&
      isVersionAction(v.action) &&
      (section === null || isEditableSection(section)) &&
      isStory(v.story)
    ) {
      parsed.push({
        number: v.number,
        author: v.author,
        action: v.action,
        section: section as EditableSection | null,
        story: v.story,
        createdAt: String(v.created_at ?? v.createdAt ?? ""),
      });
    }
  }
  return parsed.sort((a, b) => a.number - b.number);
}

// --- Comparacao ----------------------------------------------------------------

/** As partes comparadas, na ordem da tela. "size_warning" mostra o fatiamento. */
export const COMPARE_SECTIONS = [
  "story",
  "problem_and_evidence",
  "assumptions",
  "acceptance_criteria",
  "definition_of_done",
  "edge_cases",
  "open_questions",
  "out_of_scope",
  "success_metric",
  "size_warning",
] as const;
export type CompareSection = (typeof COMPARE_SECTIONS)[number];

const COMPARE_TITLES: Record<CompareSection, string> = {
  ...EDITABLE_TITLES,
  problem_and_evidence: "Problem and evidence",
  size_warning: "Size and split",
};

export type DiffLine = { text: string; kind: "same" | "removed" | "added" };

export type SectionDiff = {
  section: CompareSection;
  title: string;
  changed: boolean;
  /** A versao da esquerda: linhas que sairam ficam "removed". */
  before: DiffLine[];
  /** A da direita: linhas que entraram ficam "added". */
  after: DiffLine[];
};

function scenarioLines(criterion: AcceptanceCriterion, l: StoryLabels): string[] {
  const steps = (keyword: string, items: string[]) =>
    items.map((item, index) => `${index === 0 ? keyword : l.and} ${item}`);
  return [
    `${l.scenario}: ${criterion.scenario}`,
    ...steps(l.given, criterion.given),
    ...steps(l.when, criterion.when),
    ...steps(l.then, criterion.then),
  ];
}

/** A secao como linhas de texto, do jeito que a comparacao as mostra. */
export function sectionLines(story: UserStory, section: CompareSection): string[] {
  // Rotulos no idioma da story (revisao de 20/12).
  const l = storyLabels(story);
  switch (section) {
    case "story":
      return [
        story.title,
        `${l.asAField} ${story.as_a}`,
        `${l.iWantField} ${story.i_want}`,
        `${l.soThat} ${story.so_that}`,
      ];
    case "problem_and_evidence":
      return (story.problem_and_evidence ?? []).map((claim) => claimMarkdown(claim));
    case "acceptance_criteria":
      return story.acceptance_criteria.flatMap((criterion) => scenarioLines(criterion, l));
    case "success_metric":
      return [
        `Metric: ${story.success_metric.metric}`,
        `How to measure: ${story.success_metric.how_to_measure}`,
        ...(story.success_metric.baseline ? [`Baseline: ${story.success_metric.baseline}`] : []),
      ];
    case "size_warning": {
      const size = story.size_warning;
      if (!size.too_big) return [];
      return [
        `Too big: ${size.reason}`,
        ...(size.split_suggestion ?? []).map((split) => `Split: ${split.title} — ${split.reason}`),
        ...(size.suggested_splits ?? []).map((split) => `Split: ${split}`),
      ];
    }
    default:
      return story[section];
  }
}

/**
 * Diferenca por linha (maior subsequencia comum): na esquerda, o que saiu; na
 * direita, o que entrou. As secoes sao curtas, entao O(n*m) basta.
 */
export function diffLines(
  before: string[],
  after: string[],
): { before: DiffLine[]; after: DiffLine[] } {
  const n = before.length;
  const m = after.length;
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i][j] =
        before[i] === after[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const left: DiffLine[] = [];
  const right: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (before[i] === after[j]) {
      left.push({ text: before[i], kind: "same" });
      right.push({ text: after[j], kind: "same" });
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      left.push({ text: before[i++], kind: "removed" });
    } else {
      right.push({ text: after[j++], kind: "added" });
    }
  }
  while (i < n) left.push({ text: before[i++], kind: "removed" });
  while (j < m) right.push({ text: after[j++], kind: "added" });
  return { before: left, after: right };
}

/** As duas versoes secao por secao, marcando so o que mudou. */
export function compareStories(before: UserStory, after: UserStory): SectionDiff[] {
  return COMPARE_SECTIONS.map((section) => {
    const a = sectionLines(before, section);
    const b = sectionLines(after, section);
    const diff = diffLines(a, b);
    return {
      section,
      title: COMPARE_TITLES[section],
      changed: JSON.stringify(a) !== JSON.stringify(b),
      before: diff.before,
      after: diff.after,
    };
  }).filter((diff) => diff.before.length > 0 || diff.after.length > 0);
}

/** O par que a comparacao abre: a penultima e a ultima versao. */
export function defaultPair(versions: StoryVersion[]): [number, number] | null {
  if (versions.length < 2) return null;
  return [versions[versions.length - 2].number, versions[versions.length - 1].number];
}
