// Da oportunidade de feedback a story (F3-S4, US-064). Logica pura, sem React:
// o node --test a testa direto.
//
// O botao "Create story from opportunity" na tela /feedback grava aqui o que o
// gerador precisa (a descricao preenchida e a oportunidade) e abre /user-story.
// O gerador le uma vez e apaga: um reload depois nao repete a escolha.
//
// As linhas de feedback nao passam por aqui: a API as busca pelo id da
// oportunidade, no workspace, e as devolve como fontes no evento done.

import type { StorageLike } from "./saved";

export const HANDOFF_KEY = "po-copilot:user-story:from-opportunity:v1";

/** De qual oportunidade a story saiu: vai no done, na gravacao e no historico. */
export type StoryOpportunity = {
  opportunity_id: string;
  title: string;
  theme_id: string;
  theme_name: string;
};

export type OpportunityHandoff = {
  workspaceId: string;
  description: string;
  opportunity: StoryOpportunity;
  // Quantas linhas o tema tem e a forca, so para a tela dizer de onde vem.
  rowCount: number;
  strengthLabel: string;
};

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);

/** O objeto `opportunity` do done ou da story gravada, ou null. */
export function parseStoryOpportunity(value: unknown): StoryOpportunity | null {
  if (!isRecord(value)) return null;
  const { opportunity_id, title, theme_id, theme_name } = value;
  if (
    typeof opportunity_id !== "string" ||
    typeof title !== "string" ||
    typeof theme_id !== "string" ||
    typeof theme_name !== "string"
  ) {
    return null;
  }
  return { opportunity_id, title, theme_id, theme_name };
}

export function writeHandoff(storage: StorageLike | null, handoff: OpportunityHandoff): boolean {
  try {
    storage?.setItem(HANDOFF_KEY, JSON.stringify(handoff));
    return storage !== null;
  } catch {
    return false;
  }
}

/** Le e apaga. Null se nao ha, ou se o que ha nao tem o formato. */
export function takeHandoff(storage: StorageLike | null): OpportunityHandoff | null {
  if (!storage) return null;
  let raw: string | null = null;
  try {
    raw = storage.getItem(HANDOFF_KEY);
    storage.removeItem(HANDOFF_KEY);
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as unknown;
    if (!isRecord(value)) return null;
    const opportunity = parseStoryOpportunity(value.opportunity);
    if (
      !opportunity ||
      typeof value.workspaceId !== "string" ||
      typeof value.description !== "string" ||
      value.description.trim().length === 0
    ) {
      return null;
    }
    return {
      workspaceId: value.workspaceId,
      description: value.description,
      opportunity,
      rowCount: typeof value.rowCount === "number" ? value.rowCount : 0,
      strengthLabel: typeof value.strengthLabel === "string" ? value.strengthLabel : "",
    };
  } catch {
    return null;
  }
}

/** A ancora da oportunidade na tela /feedback. */
export function opportunityAnchor(opportunityId: string): string {
  return `opportunity-${opportunityId}`;
}

export function feedbackHref(opportunity: Pick<StoryOpportunity, "opportunity_id">): string {
  return `/feedback#${opportunityAnchor(opportunity.opportunity_id)}`;
}

/** A story criada a partir da oportunidade, aberta pelo link da /feedback. */
export function storyHref(generationId: string): string {
  return `/user-story?story=${encodeURIComponent(generationId)}`;
}

/** O id de ?story=... da URL, se tiver o formato do generation_id. */
export function storyFromSearch(search: string): string | null {
  const id = new URLSearchParams(search).get("story");
  return id && /^[0-9a-f]{32}$/.test(id) ? id : null;
}
