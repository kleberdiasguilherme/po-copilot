// A pagina /metrics (F8-S1, US-084): custo, latencia, erros, adocao e
// qualidade numa pagina so. Os numeros de uso vem do GET /api/metrics (so
// agregados); a nota dos evals vem do evals/history.csv lido no build, como no
// /evals. Logica pura aqui, para o node --test; os componentes so desenham.

import type { ModuleSummary } from "../evals/history";

export type ModuleMetrics = {
  module: string;
  mode: "demo" | "byok";
  generations: number;
  cost_usd: number;
  cost_per_generation_usd: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  first_token_p50_ms: number | null;
  first_token_p95_ms: number | null;
  error_rate: number;
};

export type DemoCredit = {
  today_usd: number;
  month_usd: number;
  balance_usd: number;
  balance_as_of: string;
  spent_since_balance_usd: number;
  remaining_usd: number;
  per_day_usd: number;
  pace_days: number;
  days_left: number | null;
};

export type MetricsSnapshot = {
  generated_at: string;
  window_days: number;
  modules: ModuleMetrics[];
  errors: { module: string; kind: string; calls: number }[];
  demo_credit: DemoCredit;
  adoption: {
    generations_per_day: { day: string; generations: number }[];
    active_workspaces_7d: number;
    new_workspaces_7d: number;
    returning_workspaces_7d: number;
    returning_rate: number | null;
  };
  rag: {
    questions: number;
    not_found_rate: number | null;
    citations_removed: number;
    answered_by_model: number;
  };
  votes: { module: string; votes: number; useful_rate: number | null }[];
  demo_model: string;
  daily_generation_quota: number;
  prices: {
    model: string;
    input_per_million_usd: number;
    output_per_million_usd: number;
    as_of: string;
  }[];
};

export const MODULE_LABEL: Record<string, string> = {
  story: "User stories",
  rag: "RAG context",
  feedback: "Feedback themes",
  backlog: "Backlog",
  roadmap: "Roadmap",
  workflow: "Workflow",
};

export const MODE_LABEL = { demo: "Free demo", byok: "Your own key" } as const;

export const ERROR_LABEL: Record<string, string> = {
  auth: "Key rejected",
  credit: "Credit exhausted",
  rate_limit: "Provider rate limit",
  timeout: "Timeout",
  connection: "Connection failed",
  provider_unavailable: "Provider unavailable",
  bad_request: "Bad request",
  invalid_output: "Invalid output (schema)",
  truncated: "Cut at max tokens",
  other: "Other",
};

export function moduleLabel(key: string): string {
  return MODULE_LABEL[key] ?? key;
}

/** Dolares com casas suficientes para centavos de centavo nao virarem zero. */
export function formatUsd(value: number | null): string {
  if (value === null) return "—";
  if (value === 0) return "US$0.00";
  if (Math.abs(value) < 0.01) return `US$${value.toFixed(4)}`;
  return `US$${value.toFixed(2)}`;
}

export function formatMs(value: number | null): string {
  if (value === null) return "—";
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(1)} s`;
}

export function formatRate(value: number | null): string {
  if (value === null) return "—";
  return `${Math.round(value * 100)}%`;
}

/** O modulo mais lento pela p95, somando os dois modos de quem tem geracao. */
export function slowestModule(modules: ModuleMetrics[]): ModuleMetrics | null {
  let slowest: ModuleMetrics | null = null;
  for (const m of modules) {
    if (m.latency_p95_ms === null) continue;
    if (slowest === null || m.latency_p95_ms > (slowest.latency_p95_ms ?? 0)) slowest = m;
  }
  return slowest;
}

/** "No ritmo atual, o credito do demo dura N dias." */
export function projectionText(credit: DemoCredit): string {
  if (credit.remaining_usd <= 0) {
    return "The demo credit is used up by this estimate. Check the balance on the Anthropic console.";
  }
  if (credit.days_left === null) {
    return `No demo spend in the last ${credit.pace_days} days, so there is no pace to project: ${formatUsd(credit.remaining_usd)} left.`;
  }
  const days = Math.floor(credit.days_left);
  const span = days >= 365 ? "more than a year" : `${days} day${days === 1 ? "" : "s"}`;
  return `At the current pace (${formatUsd(credit.per_day_usd)} a day over the last ${credit.pace_days} days), the demo credit lasts ${span}.`;
}

export type QualityScore = {
  key: string;
  label: string;
  /** Media dos criterios principais do ultimo run aceito (1 a 5). */
  score: number | null;
  date: string | null;
  prompt: string | null;
  model: string | null;
};

/** A nota de cada modulo: a media dos criterios principais do ultimo run. */
export function qualityScores(modules: ModuleSummary[]): QualityScore[] {
  return modules.map((m) => {
    const main = m.criteria.filter((c) => c.main && c.latest !== null);
    const used = main.length ? main : m.criteria.filter((c) => c.latest !== null);
    const score = used.length
      ? used.reduce((sum, c) => sum + (c.latest ?? 0), 0) / used.length
      : null;
    return {
      key: m.key,
      label: m.label,
      score,
      date: m.latest?.date ?? null,
      prompt: m.latest?.prompt ?? null,
      model: m.latest?.model ?? null,
    };
  });
}

/** A taxa de votos uteis de um modulo, ou null sem voto. */
export function usefulRate(snapshot: MetricsSnapshot, module: string) {
  return snapshot.votes.find((v) => v.module === module) ?? null;
}
