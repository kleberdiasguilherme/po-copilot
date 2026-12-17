// Stories no workspace (US-056). Sem workspace, a story fica so no navegador
// (saved.ts). Com workspace, a tela tambem a grava no banco a cada geracao e a
// cada edicao salva, e ao abrir junta o que esta la com o historico local.
// Logica pura, sem React e sem fetch: roda no `node --test`.

import { HISTORY_LIMIT, isSavedGeneration, isUserStory, type SavedGeneration } from "./saved.ts";
import { editedSections } from "./edits.ts";
import { parseStoryOpportunity } from "./opportunity.ts";
import { parseVersions, versionPayload, type StoryVersion } from "./versions.ts";

// O formato do generation_id da API: so uma story com ele vai para o banco. A
// de id local (API antiga) fica so no navegador.
const GENERATION_ID = /^[0-9a-f]{32}$/;

export function canStoreInWorkspace(saved: SavedGeneration): boolean {
  return GENERATION_ID.test(saved.generationId) && saved.promptVersion.length > 0;
}

/**
 * O corpo do PUT /api/workspaces/{id}/stories/{generation_id}. Com `version`
 * (a versao que esta gravacao cria, US-058), o servidor a acrescenta a
 * story_versions; sem ela, so troca a story gravada.
 */
export function storyRecordPayload(saved: SavedGeneration, version?: StoryVersion | null) {
  return {
    prompt_version: saved.promptVersion,
    input: saved.input,
    story: saved.story,
    sources: saved.sources ?? null,
    edited_sections: editedSections(saved),
    ...(version ? { version: versionPayload(version) } : {}),
    // F3-S4: a ligacao com a oportunidade de origem (o servidor guarda o retrato).
    ...(saved.opportunity ? { opportunity: saved.opportunity } : {}),
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * A lista do GET /api/workspaces/{id}/stories como geracoes salvas. O que nao
 * forma uma story que a tela renderiza fica de fora, sem levar a lista junto.
 */
export function parseStoredStories(body: unknown): SavedGeneration[] {
  if (!isRecord(body) || !Array.isArray(body.stories)) return [];
  const parsed: SavedGeneration[] = [];
  for (const item of body.stories) {
    if (!isRecord(item)) continue;
    const candidate: SavedGeneration = {
      generationId: String(item.generation_id ?? ""),
      promptVersion: String(item.prompt_version ?? ""),
      createdAt: String(item.created_at ?? ""),
      input: String(item.input ?? ""),
      story: item.story as SavedGeneration["story"],
      sources: Array.isArray(item.sources) ? (item.sources as SavedGeneration["sources"]) : null,
      edited: editedSections({ edited: item.edited_sections as SavedGeneration["edited"] }),
      updatedAt: typeof item.updated_at === "string" ? item.updated_at : undefined,
      versions: parseVersions(item.versions, isUserStory),
      ...(parseStoryOpportunity(item.opportunity)
        ? { opportunity: parseStoryOpportunity(item.opportunity) }
        : {}),
    };
    if (GENERATION_ID.test(candidate.generationId) && isSavedGeneration(candidate)) {
      parsed.push(candidate);
    }
  }
  return parsed;
}

function lastChange(saved: SavedGeneration): number {
  const time = Date.parse(saved.updatedAt ?? saved.createdAt);
  return Number.isNaN(time) ? 0 : time;
}

/**
 * Junta o historico local com o do workspace. A mesma geracao nos dois: fica a
 * que mudou por ultimo (uma edicao feita noutra aba ou antes de limpar o
 * navegador). Da mais nova para a mais antiga, no limite do historico.
 */
export function mergeHistories(
  local: SavedGeneration[],
  remote: SavedGeneration[],
): SavedGeneration[] {
  const byId = new Map<string, SavedGeneration>();
  for (const item of [...local, ...remote]) {
    const known = byId.get(item.generationId);
    if (!known || lastChange(item) > lastChange(known)) byId.set(item.generationId, item);
  }
  return [...byId.values()]
    .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt))
    .slice(0, HISTORY_LIMIT);
}
