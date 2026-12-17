// Nao perder trabalho (US-040): a entrada e a ultima saida sobrevivem a um
// reload, e as ultimas geracoes ficam num historico local. Logica pura, sem
// React: recebe o storage como parametro, e o node --test passa um falso.
//
// Tudo fica no navegador de quem usa. Nada daqui vai para o servidor.

import type { EditableSection } from "./edits";
import type { StoryOpportunity } from "./opportunity";
import type { StorySource } from "./story-options";
import type { UserStory } from "./types";
import type { StoryVersion } from "./versions";

export const HISTORY_LIMIT = 10;

// Versao no nome da chave: se o formato mudar, a chave muda, e um dado antigo
// e ignorado em vez de quebrar a tela.
export const DRAFT_KEY = "po-copilot:user-story:draft:v1";
export const HISTORY_KEY = "po-copilot:user-story:history:v1";

/** Uma geracao concluida, como a tela precisa para reabrir e votar. */
export type SavedGeneration = {
  generationId: string;
  promptVersion: string;
  createdAt: string; // ISO 8601
  input: string; // a descricao exatamente como foi enviada (sem espacos nas pontas)
  story: UserStory;
  // F2-S1: os trechos que foram ao modelo; null/ausente sem fontes pedidas.
  // Opcional: o historico gravado antes da F2 continua valendo.
  sources?: StorySource[] | null;
  // F2-S3 (US-056): as secoes que o usuario editou a mao (proveniencia) e
  // quando a story mudou por ultimo. `story` ja traz o texto editado.
  edited?: EditableSection[];
  updatedAt?: string; // ISO 8601
  // F2-S4 (US-058): cada geracao, edicao e refinamento, da mais antiga para a
  // mais nova (versions.ts). Ausente nas stories gravadas antes.
  versions?: StoryVersion[];
  // F3-S4 (US-064): a oportunidade de feedback de que a story saiu.
  opportunity?: StoryOpportunity | null;
};

export type Draft = {
  description: string;
  result: SavedGeneration | null;
};

/** O pedaco do Storage que este modulo usa. */
export type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/**
 * O localStorage, ou null se o navegador o bloqueia. Na navegacao privada de
 * alguns navegadores, ou com cookies bloqueados, so tocar na propriedade ja
 * levanta erro.
 */
export function browserStorage(): StorageLike | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function readDraft(storage: StorageLike | null): Draft | null {
  const value = readJson(storage, DRAFT_KEY);
  if (!isRecord(value) || typeof value.description !== "string") return null;
  return {
    description: value.description,
    result: isSavedGeneration(value.result) ? value.result : null,
  };
}

/** Devolve false se nao deu para gravar (storage bloqueado ou cheio). */
export function writeDraft(storage: StorageLike | null, draft: Draft): boolean {
  return writeJson(storage, DRAFT_KEY, draft);
}

export function readHistory(storage: StorageLike | null): SavedGeneration[] {
  const value = readJson(storage, HISTORY_KEY);
  if (!Array.isArray(value)) return [];
  // Um item estragado nao leva o historico inteiro junto.
  return value.filter(isSavedGeneration).slice(0, HISTORY_LIMIT);
}

export function writeHistory(storage: StorageLike | null, history: SavedGeneration[]): boolean {
  return writeJson(storage, HISTORY_KEY, history);
}

/** A geracao nova no topo; a mesma geracao nao aparece duas vezes. */
export function addToHistory(
  history: SavedGeneration[],
  generation: SavedGeneration,
): SavedGeneration[] {
  return [
    generation,
    ...history.filter((item) => item.generationId !== generation.generationId),
  ].slice(0, HISTORY_LIMIT);
}

/**
 * Troca a geracao no lugar dela (uma edicao): a ordem do historico nao muda.
 * Se ela nao esta no historico, entra no topo.
 */
export function updateInHistory(
  history: SavedGeneration[],
  generation: SavedGeneration,
): SavedGeneration[] {
  if (!history.some((item) => item.generationId === generation.generationId)) {
    return addToHistory(history, generation);
  }
  return history.map((item) => (item.generationId === generation.generationId ? generation : item));
}

export function removeFromHistory(
  history: SavedGeneration[],
  generationId: string,
): SavedGeneration[] {
  return history.filter((item) => item.generationId !== generationId);
}

/**
 * A entrada mudou depois de gerar: a story pode nao corresponder mais a ela.
 * Espacos nas pontas nao contam — o envio tambem os tira.
 */
export function isOutOfDate(result: SavedGeneration, description: string): boolean {
  return result.input !== description.trim();
}

function readJson(storage: StorageLike | null, key: string): unknown {
  if (!storage) return null;
  try {
    const raw = storage.getItem(key);
    return raw === null ? null : JSON.parse(raw);
  } catch {
    return null;
  }
}

function writeJson(storage: StorageLike | null, key: string, value: unknown): boolean {
  if (!storage) return false;
  try {
    storage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    // Bloqueado, ou cota cheia: a tela continua funcionando sem salvar.
    return false;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isStringList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

// O que veio do storage pode ter sido editado a mao ou gravado por uma versao
// antiga: so passa o que a tela consegue renderizar sem quebrar.
export function isUserStory(value: unknown): value is UserStory {
  if (!isRecord(value)) return false;
  const texts = ["title", "as_a", "i_want", "so_that"].every(
    (key) => typeof value[key] === "string",
  );
  const lists = [
    "assumptions",
    "definition_of_done",
    "edge_cases",
    "open_questions",
    "out_of_scope",
  ].every((key) => isStringList(value[key]));
  const criteria =
    Array.isArray(value.acceptance_criteria) &&
    value.acceptance_criteria.every(
      (criterion) =>
        isRecord(criterion) &&
        typeof criterion.scenario === "string" &&
        isStringList(criterion.given) &&
        isStringList(criterion.when) &&
        isStringList(criterion.then),
    );
  const metric =
    isRecord(value.success_metric) &&
    typeof value.success_metric.metric === "string" &&
    typeof value.success_metric.how_to_measure === "string";
  const size =
    isRecord(value.size_warning) &&
    typeof value.size_warning.too_big === "boolean" &&
    typeof value.size_warning.reason === "string";
  return texts && lists && criteria && metric && size;
}

export function isSavedGeneration(value: unknown): value is SavedGeneration {
  return (
    isRecord(value) &&
    typeof value.generationId === "string" &&
    typeof value.promptVersion === "string" &&
    typeof value.createdAt === "string" &&
    typeof value.input === "string" &&
    isUserStory(value.story) &&
    // Como qualquer campo estragado: uma versao sem story valida quebraria a
    // comparacao, entao o item inteiro fica de fora.
    (value.versions === undefined ||
      (Array.isArray(value.versions) &&
        value.versions.every((version) => isRecord(version) && isUserStory(version.story))))
  );
}
