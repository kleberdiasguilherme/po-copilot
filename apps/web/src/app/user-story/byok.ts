// "Use your own Anthropic key" (US-046) e a cota visivel (US-047). Logica pura,
// sem React: recebe os storages como parametro, e o node --test passa falsos.
//
// A chave fica so no navegador de quem usa. Vai ao servidor apenas no
// cabecalho de cada geracao, e o servidor nao a grava nem a loga (ADR-009).

import type { StorageLike } from "./saved";

export const BYOK_KEY = "po-copilot:byok:v1";

// O mesmo formato que a API aceita (app/log_redaction.py, KEY_PATTERN).
const KEY_FORMAT = /^sk-ant-[A-Za-z0-9_-]+$/;

export type ByokSettings = {
  apiKey: string;
  model: string;
  // true: localStorage (fica no navegador); false: sessionStorage (some ao
  // fechar a aba), o padrao.
  remember: boolean;
};

export const EMPTY_BYOK: ByokSettings = { apiKey: "", model: "", remember: false };

/** O que se sabe de cada modelo permitido. Custo medido na mini-eval da F0B. */
export const MODEL_INFO: Record<string, { label: string; costPerStory: string }> = {
  // docs/evals/2026-12-thinking-disabled.md (raciocinio desligado, ADR-010):
  // US$0,0009 por geracao (Haiku) e US$0,021 (Sonnet), max_tokens de 3000.
  "claude-haiku-5-5": { label: "Haiku 5.5", costPerStory: "about $0.001 per story" },
  "claude-sonnet-5": { label: "Sonnet 5", costPerStory: "about $0.02 per story" },
};

/** O sessionStorage, ou null se o navegador o bloqueia (veja browserStorage). */
export function browserSessionStorage(): StorageLike | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

export function modelLabel(model: string): string {
  return MODEL_INFO[model]?.label ?? model;
}

export function modelCost(model: string): string {
  return MODEL_INFO[model]?.costPerStory ?? "cost not measured yet";
}

export function isKeyFormat(apiKey: string): boolean {
  return KEY_FORMAT.test(apiKey.trim());
}

/**
 * A chave salva. O localStorage so tem algo se a pessoa marcou "Remember";
 * senao vale a da aba. Um valor estragado conta como nenhum.
 */
export function readByok(
  session: StorageLike | null,
  local: StorageLike | null,
): ByokSettings {
  const remembered = parse(read(local));
  if (remembered) return { ...remembered, remember: true };
  const tab = parse(read(session));
  return tab ? { ...tab, remember: false } : EMPTY_BYOK;
}

/**
 * Grava num storage so e apaga do outro: desmarcar "Remember" tira a chave do
 * localStorage na hora. Sem chave, apaga dos dois.
 */
export function writeByok(
  session: StorageLike | null,
  local: StorageLike | null,
  settings: ByokSettings,
): void {
  const apiKey = settings.apiKey.trim();
  const [target, other] = settings.remember ? [local, session] : [session, local];
  remove(other);
  if (!apiKey) {
    remove(target);
    return;
  }
  try {
    target?.setItem(BYOK_KEY, JSON.stringify({ apiKey, model: settings.model }));
  } catch {
    // Bloqueado ou cheio: a chave vale so ate o reload.
  }
}

/**
 * Os cabecalhos da geracao. Uma chave fora do formato nao vai: a tela avisa
 * antes, e o demo continua valendo.
 */
export function byokHeaders(settings: ByokSettings): Record<string, string> {
  if (!isKeyFormat(settings.apiKey)) return {};
  const headers: Record<string, string> = { "X-User-Api-Key": settings.apiKey.trim() };
  if (settings.model) headers["X-User-Model"] = settings.model;
  return headers;
}

export function usingOwnKey(settings: ByokSettings): boolean {
  return isKeyFormat(settings.apiKey);
}

/** A resposta de GET /api/quota. */
export type Quota = {
  demo_available: boolean;
  demo_model: string;
  remaining: number;
  remaining_for_you: number;
  per_ip_limit: number;
  per_ip_window_minutes: number;
  remaining_today: number;
  daily_limit: number;
  retry_after_seconds: number | null;
  byok_models: string[];
  byok_default_model: string;
};

export function parseQuota(value: unknown): Quota | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  const numbers = [
    "remaining",
    "remaining_for_you",
    "per_ip_limit",
    "per_ip_window_minutes",
    "remaining_today",
    "daily_limit",
  ].every((key) => typeof v[key] === "number");
  const ok =
    numbers &&
    typeof v.demo_available === "boolean" &&
    typeof v.demo_model === "string" &&
    (v.retry_after_seconds === null || typeof v.retry_after_seconds === "number") &&
    Array.isArray(v.byok_models) &&
    v.byok_models.every((m) => typeof m === "string") &&
    typeof v.byok_default_model === "string";
  return ok ? (v as Quota) : null;
}

/**
 * O indicador de modo, sempre visivel (US-046): demo ou a chave do visitante.
 * Sem a cota (API dormindo, erro), diz so o modo, sem inventar numero.
 */
export function modeText(settings: ByokSettings, quota: Quota | null): string {
  if (usingOwnKey(settings)) {
    const model = settings.model || quota?.byok_default_model || "";
    return model ? `Using your key — ${modelLabel(model)}` : "Using your key";
  }
  if (!quota) return "Free demo";
  const model = modelLabel(quota.demo_model);
  if (!quota.demo_available) return "Free demo unavailable — use your own key";
  if (quota.remaining === 0) {
    return quota.remaining_today === 0
      ? `Free demo — no generations left today (${model})`
      : `Free demo — no generations left this hour (${model})`;
  }
  const n = quota.remaining;
  const plural = n === 1 ? "generation" : "generations";
  // O limite que barra primeiro e o que a frase conta: o do IP e por hora.
  return quota.remaining_for_you < quota.remaining_today
    ? `Free demo — ${n} ${plural} left this hour (${model})`
    : `Free demo — ${n} ${plural} left today (${model})`;
}

/** O demo acabou para esta pessoa: a tela oferece a propria chave. */
export function demoExhausted(quota: Quota | null): boolean {
  return quota !== null && (quota.remaining === 0 || !quota.demo_available);
}

function read(storage: StorageLike | null): string | null {
  try {
    return storage?.getItem(BYOK_KEY) ?? null;
  } catch {
    return null;
  }
}

function remove(storage: StorageLike | null): void {
  try {
    storage?.removeItem(BYOK_KEY);
  } catch {
    // Bloqueado: nao havia o que apagar.
  }
}

function parse(raw: string | null): { apiKey: string; model: string } | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as unknown;
    if (typeof value !== "object" || value === null) return null;
    const { apiKey, model } = value as Record<string, unknown>;
    if (typeof apiKey !== "string" || !apiKey) return null;
    return { apiKey, model: typeof model === "string" ? model : "" };
  } catch {
    return null;
  }
}
