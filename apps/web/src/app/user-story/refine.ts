// Refinamento dirigido de uma secao (US-057). Logica pura, sem React e sem
// fetch: roda no `node --test` (refine.test.mts).
//
// A tela manda a acao, a secao e a story; o servidor manda ao modelo so o
// resumo e a secao, e devolve um `patch` com os campos que mudam. Aqui o patch
// entra na story — sem sobrescrever uma secao editada pelo usuario sem ele
// confirmar (protectEdits, US-056) — e vira uma versao nova (US-058).

import { editedSections, protectEdits, type EditableSection } from "./edits.ts";
import type { SavedGeneration } from "./saved";
import type { UserStory } from "./types";
import { withVersion, type RefineAction } from "./versions.ts";

export type { RefineAction } from "./versions.ts";

export type RefineActionInfo = {
  label: string;
  /** O que a acao faz, para o title do item no menu. */
  hint: string;
  sections: EditableSection[];
};

/** As mesmas regras do backend (refine.ACTION_SECTIONS). */
export const REFINE_ACTIONS: Record<RefineAction, RefineActionInfo> = {
  shorten: {
    label: "Shorten",
    hint: "Fewer words, same meaning",
    sections: [
      "story",
      "assumptions",
      "acceptance_criteria",
      "definition_of_done",
      "edge_cases",
      "open_questions",
      "out_of_scope",
      "success_metric",
    ],
  },
  split: {
    label: "Suggest a split",
    hint: "2 or 3 smaller stories, one per capability",
    sections: ["story"],
  },
  remove_assumptions: {
    label: "Remove assumptions",
    hint: "Drop details that depend on unconfirmed assumptions",
    sections: ["story", "acceptance_criteria", "definition_of_done", "edge_cases", "success_metric"],
  },
  add_questions: {
    label: "Add questions",
    hint: "1 to 3 more questions to answer before the sprint",
    sections: ["open_questions"],
  },
  criteria_only: {
    label: "Regenerate criteria",
    hint: "Write the acceptance criteria again from the story",
    sections: ["acceptance_criteria"],
  },
};

/**
 * As acoes que a tela oferece. Com o prompt v2 (F2-S5,
 * docs/evals/2026-12-story-refine-v2.md, regra commitada antes da rodada)
 * passaram shorten, split, add_questions e criteria_only. remove_assumptions
 * reprovou de novo (r05: tirou o requisito do passo Then, mas o deixou no nome
 * do cenario): continua so na API, testada, ate ser corrigida e medida.
 */
export const ACTIONS_ON_SCREEN: RefineAction[] = [
  "shorten",
  "split",
  "add_questions",
  "criteria_only",
];

/** As acoes que a tela oferece para a secao, na ordem do menu. */
export function actionsFor(section: EditableSection): RefineAction[] {
  return (Object.keys(REFINE_ACTIONS) as RefineAction[]).filter(
    (action) =>
      ACTIONS_ON_SCREEN.includes(action) && REFINE_ACTIONS[action].sections.includes(section),
  );
}

/** O corpo do POST /api/user-story/refine. */
export function refinePayload(story: UserStory, action: RefineAction, section: EditableSection) {
  return { action, section, story };
}

export type Refinement = {
  action: RefineAction;
  section: EditableSection;
  patch: Partial<UserStory>;
};

// Os campos que o patch de cada secao pode trazer. "split" traz o aviso de
// tamanho, que nao e uma secao editavel.
const PATCH_FIELDS: Record<EditableSection, (keyof UserStory)[]> = {
  story: ["title", "as_a", "i_want", "so_that"],
  assumptions: ["assumptions"],
  acceptance_criteria: ["acceptance_criteria"],
  definition_of_done: ["definition_of_done"],
  edge_cases: ["edge_cases"],
  open_questions: ["open_questions"],
  out_of_scope: ["out_of_scope"],
  success_metric: ["success_metric"],
};

function allowedFields(action: RefineAction, section: EditableSection): (keyof UserStory)[] {
  return action === "split" ? ["size_warning"] : PATCH_FIELDS[section];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * A resposta da API, conferida: a acao e a secao pedidas, e um patch so com os
 * campos que elas podem trocar. Qualquer outra coisa: null (a tela mostra erro).
 */
export function parseRefinement(
  body: unknown,
  action: RefineAction,
  section: EditableSection,
): Refinement | null {
  if (!isRecord(body) || body.action !== action || body.section !== section) return null;
  const patch = body.patch;
  if (!isRecord(patch)) return null;
  const allowed = allowedFields(action, section);
  const keys = Object.keys(patch);
  if (keys.length === 0 || !keys.every((key) => (allowed as string[]).includes(key))) return null;
  return { action, section, patch: patch as Partial<UserStory> };
}

/** What a refine request ended with. Nothing here touches the saved story. */
export type RefineRequestResult =
  | { kind: "refined"; refinement: Refinement }
  | { kind: "failed"; status: number; body: unknown }
  | { kind: "unexpected" };

/**
 * POST /api/user-story/refine with an injectable fetch (F8-S3, US-086), so the
 * failure path runs in `node --test` without a browser. It only reads: the
 * story on screen changes only when the caller applies a "refined" result.
 * Network errors and aborts are thrown, as with fetch.
 */
export async function requestRefinement(
  fetchImpl: typeof fetch,
  url: string,
  headers: Record<string, string>,
  story: UserStory,
  action: RefineAction,
  section: EditableSection,
  signal?: AbortSignal,
): Promise<RefineRequestResult> {
  const response = await fetchImpl(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(refinePayload(story, action, section)),
    signal,
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) return { kind: "failed", status: response.status, body };
  const refinement = parseRefinement(body, action, section);
  return refinement ? { kind: "refined", refinement } : { kind: "unexpected" };
}

/** Said after every failed refinement: the work on screen is still there. */
export const REFINE_KEPT_NOTE = "Your story, its versions and your edits are unchanged.";

/** The error line of a failed refinement, always with REFINE_KEPT_NOTE. */
export function refineFailureMessage(status: number | null, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  const reason =
    typeof detail === "string"
      ? detail
      : status === null
        ? "Could not reach the API. Try again."
        : `The API returned an error (HTTP ${status}). Try again.`;
  return `${reason} ${REFINE_KEPT_NOTE}`;
}

/** As secoes editaveis que o patch troca. */
export function touchedSections(refinement: Refinement): EditableSection[] {
  return refinement.action === "split" ? [] : [refinement.section];
}

/**
 * As secoes editadas pelo usuario que o refinamento trocaria: e o que a tela
 * pergunta antes ("replace your edits?").
 */
export function editsAtRisk(saved: SavedGeneration, refinement: Refinement): EditableSection[] {
  const edited = editedSections(saved);
  return touchedSections(refinement).filter((section) => edited.includes(section));
}

export type RefineOutcome = {
  saved: SavedGeneration;
  /** Secoes editadas pelo usuario que ficaram como estavam. */
  kept: EditableSection[];
  /** False se nada mudou (o usuario manteve a propria edicao). */
  changed: boolean;
};

/**
 * O patch na story. Uma secao editada fica, a menos que esteja em
 * `replaceEdits` (o usuario confirmou); trocada, ela volta a ser da IA (perde o
 * selo "edited by you"). Com mudanca, vira a versao nova, autor IA.
 */
export function applyRefinement(
  saved: SavedGeneration,
  refinement: Refinement,
  replaceEdits: EditableSection[] = [],
  now: Date = new Date(),
): RefineOutcome {
  const incoming: UserStory = { ...saved.story, ...refinement.patch };
  const { story, kept: protectedSections } = protectEdits(saved, incoming, replaceEdits);
  // protectEdits devolve toda secao editada; o que importa aqui e a que o
  // patch trocaria.
  const touched = touchedSections(refinement);
  const kept = protectedSections.filter((section) => touched.includes(section));
  if (JSON.stringify(story) === JSON.stringify(saved.story)) {
    return { saved, kept, changed: false };
  }
  const replaced = touched.filter((section) => replaceEdits.includes(section));
  const next: SavedGeneration = {
    ...saved,
    story,
    edited: editedSections(saved).filter((section) => !replaced.includes(section)),
    updatedAt: now.toISOString(),
  };
  return {
    saved: withVersion(next, "ai", refinement.action, refinement.section, now),
    kept,
    changed: true,
  };
}
