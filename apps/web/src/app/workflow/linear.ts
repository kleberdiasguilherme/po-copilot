// "Connect Linear" e a exportacao com confirmacao (F7-S3, US-081). Logica pura,
// sem React: recebe os storages como parametro, e o node --test passa falsos.
//
// A API key pessoal do Linear tem as regras da chave da Anthropic (byok.ts):
// fica so no navegador (sessionStorage por padrao; localStorage so com
// "Remember"), vai ao servidor apenas no cabecalho de cada chamada ao Linear, e
// o servidor nao a grava nem a loga.

import type { StorageLike } from "../user-story/saved";

export const LINEAR_KEY = "po-copilot:linear:v1";

// O mesmo formato que a API aceita (app/linear.py, KEY_FORMAT).
const KEY_FORMAT = /^lin_api_[A-Za-z0-9_-]{4,200}$/;

export const REVOKE_HINT =
  "Disconnecting only forgets the key in this browser. To revoke it, open Linear → Settings → Security & access → Personal API keys.";

export type LinearSettings = { apiKey: string; remember: boolean };

export const EMPTY_LINEAR: LinearSettings = { apiKey: "", remember: false };

export type Team = { id: string; key: string; name: string };

export type LinearExport = { identifier: string; url: string; team_key: string; created_at: string };

export type LinearPreview = {
  team: Team;
  title: string;
  description: string;
  labels: string[];
  draft_hash: string;
  previous_exports: LinearExport[];
};

export type LinearCreated = {
  identifier: string;
  url: string;
  title: string;
  team: Team;
  labels: string[];
  created_labels: string[];
};

export function isLinearKeyFormat(apiKey: string): boolean {
  return KEY_FORMAT.test(apiKey.trim());
}

/** A chave salva: a lembrada (localStorage) ou a da aba. Estragada conta como nenhuma. */
export function readLinear(session: StorageLike | null, local: StorageLike | null): LinearSettings {
  const remembered = parse(read(local));
  if (remembered) return { apiKey: remembered, remember: true };
  const tab = parse(read(session));
  return tab ? { apiKey: tab, remember: false } : EMPTY_LINEAR;
}

/** Grava num storage so e apaga do outro. Sem chave (Disconnect), apaga dos dois. */
export function writeLinear(
  session: StorageLike | null,
  local: StorageLike | null,
  settings: LinearSettings,
): void {
  const apiKey = settings.apiKey.trim();
  const [target, other] = settings.remember ? [local, session] : [session, local];
  remove(other);
  if (!apiKey) {
    remove(target);
    return;
  }
  try {
    target?.setItem(LINEAR_KEY, JSON.stringify({ apiKey }));
  } catch {
    // Bloqueado ou cheio: a chave vale so ate o reload.
  }
}

/** O cabecalho das chamadas ao Linear. Chave fora do formato nao vai. */
export function linearHeaders(settings: LinearSettings): Record<string, string> {
  return isLinearKeyFormat(settings.apiKey) ? { "X-Linear-Api-Key": settings.apiKey.trim() } : {};
}

/** O corpo da criacao: a confirmacao explicita e o hash do que foi mostrado. */
export function createBody(
  preview: LinearPreview,
  approver: string,
): { team_id: string; draft_hash: string; confirmed: true; approved_by?: string } {
  const clean = approver.split(/\s+/).filter(Boolean).join(" ").slice(0, 80);
  const body = { team_id: preview.team.id, draft_hash: preview.draft_hash, confirmed: true as const };
  return clean ? { ...body, approved_by: clean } : body;
}

export function teamLabel(team: Pick<Team, "key" | "name">): string {
  return team.key ? `${team.name} (${team.key})` : team.name;
}

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function isTeam(v: unknown): v is Team {
  return isObject(v) && typeof v.id === "string" && typeof v.key === "string" && typeof v.name === "string";
}

function isStrings(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((s) => typeof s === "string");
}

export function parseTeams(v: unknown): Team[] | null {
  if (!isObject(v) || !Array.isArray(v.teams) || !v.teams.every(isTeam)) return null;
  return v.teams;
}

export function parsePreview(v: unknown): LinearPreview | null {
  if (!isObject(v) || !isTeam(v.team)) return null;
  if (typeof v.title !== "string" || typeof v.description !== "string" || typeof v.draft_hash !== "string") {
    return null;
  }
  if (!isStrings(v.labels) || !Array.isArray(v.previous_exports)) return null;
  const previous = v.previous_exports.every(
    (p) => isObject(p) && typeof p.identifier === "string" && typeof p.url === "string",
  );
  return previous ? (v as unknown as LinearPreview) : null;
}

export function parseCreated(v: unknown): LinearCreated | null {
  if (!isObject(v) || !isTeam(v.team)) return null;
  if (typeof v.identifier !== "string" || typeof v.url !== "string" || typeof v.title !== "string") return null;
  if (!isStrings(v.labels) || !isStrings(v.created_labels)) return null;
  return v as unknown as LinearCreated;
}

/** So links https do Linear viram link na tela. */
export function safeLinearUrl(url: string): string | null {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && (parsed.hostname === "linear.app" || parsed.hostname.endsWith(".linear.app"))
      ? parsed.toString()
      : null;
  } catch {
    return null;
  }
}

function read(storage: StorageLike | null): string | null {
  try {
    return storage?.getItem(LINEAR_KEY) ?? null;
  } catch {
    return null;
  }
}

function remove(storage: StorageLike | null): void {
  try {
    storage?.removeItem(LINEAR_KEY);
  } catch {
    // Bloqueado: nao havia o que apagar.
  }
}

function parse(raw: string | null): string | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as unknown;
    if (!isObject(value) || typeof value.apiKey !== "string" || !value.apiKey) return null;
    return value.apiKey;
  } catch {
    return null;
  }
}
