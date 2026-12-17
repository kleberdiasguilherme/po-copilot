// Ranking explicavel do /backlog (F4-S2, US-066). Logica pura, sem React.
//
// O ranking e calculado na API, no codigo (app/prioritization.py), sem modelo.
// A tela so escolhe o modelo e os pesos e mostra: a conta escrita pelo codigo
// (vale sempre) e, se gerada, a justificativa do modelo, que a API conferiu
// contra a tabela. Recalculo instantaneo no navegador e a sensibilidade sao da
// F4-S3.

export type PriorityModel = "rice" | "wsjf";

export type RankingConfig = {
  model: PriorityModel;
  risk_penalty: boolean;
  risk_multipliers: { low: number; medium: number; high: number };
  dependencies_block: boolean;
};

export const DEFAULT_CONFIG: RankingConfig = {
  model: "rice",
  risk_penalty: true,
  risk_multipliers: { low: 1, medium: 0.8, high: 0.6 },
  dependencies_block: true,
};

export type Rationale = { text: string | null; verified: boolean; problems: string[] };

export type RankedRow = {
  item_id: string;
  title: string;
  position: number | null;
  score: number | null;
  base_score: number | null;
  risk_multiplier: number;
  inputs: Record<string, number | null>;
  missing: string[];
  waits_for: string[];
  held_back: boolean;
  excluded: string | null;
  explanation: string;
  rationale: Rationale | null;
};

export type RationaleMeta = {
  created_at: string;
  model: string | null;
  mode: string | null;
  estimated_cost_usd: number | null;
  discarded: number;
  retried: boolean;
  stale: boolean;
};

export type RankingResult = {
  rows: RankedRow[];
  rationale: RationaleMeta | null;
  max_rationale_items: number;
};

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);

function parseRationale(v: unknown): Rationale | null {
  if (!isRecord(v) || typeof v.verified !== "boolean") return null;
  return {
    text: typeof v.text === "string" ? v.text : null,
    verified: v.verified,
    problems: Array.isArray(v.problems) ? v.problems.filter((p): p is string => typeof p === "string") : [],
  };
}

function parseRow(v: unknown): RankedRow | null {
  if (!isRecord(v) || typeof v.item_id !== "string" || typeof v.title !== "string") return null;
  if (typeof v.explanation !== "string" || !isRecord(v.inputs)) return null;
  const num = (x: unknown): number | null => (typeof x === "number" ? x : null);
  return {
    item_id: v.item_id,
    title: v.title,
    position: num(v.position),
    score: num(v.score),
    base_score: num(v.base_score),
    risk_multiplier: num(v.risk_multiplier) ?? 1,
    inputs: v.inputs as Record<string, number | null>,
    missing: Array.isArray(v.missing) ? v.missing.filter((m): m is string => typeof m === "string") : [],
    waits_for: Array.isArray(v.waits_for) ? v.waits_for.filter((m): m is string => typeof m === "string") : [],
    held_back: v.held_back === true,
    excluded: typeof v.excluded === "string" ? v.excluded : null,
    explanation: v.explanation,
    rationale: parseRationale(v.rationale),
  };
}

export function parseRanking(value: unknown): RankingResult | null {
  if (!isRecord(value) || !Array.isArray(value.rows)) return null;
  const rows = value.rows.map(parseRow);
  if (!rows.every((r) => r !== null)) return null;
  const meta = isRecord(value.rationale) ? value.rationale : null;
  return {
    rows: rows as RankedRow[],
    rationale:
      meta && typeof meta.created_at === "string"
        ? {
            created_at: meta.created_at,
            model: typeof meta.model === "string" ? meta.model : null,
            mode: typeof meta.mode === "string" ? meta.mode : null,
            estimated_cost_usd: typeof meta.estimated_cost_usd === "number" ? meta.estimated_cost_usd : null,
            discarded: typeof meta.discarded === "number" ? meta.discarded : 0,
            retried: meta.retried === true,
            stale: meta.stale === true,
          }
        : null,
    max_rationale_items: typeof value.max_rationale_items === "number" ? value.max_rationale_items : 12,
  };
}

/** A query do GET .../backlog/ranking com o modelo e os pesos. */
export function rankingQuery(config: RankingConfig): string {
  const params = new URLSearchParams({
    model: config.model,
    risk_penalty: String(config.risk_penalty),
    dependencies_block: String(config.dependencies_block),
    risk_low: String(config.risk_multipliers.low),
    risk_medium: String(config.risk_multipliers.medium),
    risk_high: String(config.risk_multipliers.high),
  });
  return `?${params.toString()}`;
}

/** Um fator de risco digitado: numero de 0 a 1, ou null se invalido. */
export function parseMultiplier(text: string): number | null {
  const cleaned = text.trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return null;
  const value = Number(cleaned);
  return value >= 0 && value <= 1 ? value : null;
}

export function formatScore(value: number | null): string {
  if (value === null) return "—";
  const rounded = Math.round(value * 100) / 100;
  return Number.isInteger(rounded) ? rounded.toLocaleString("en-US") : String(rounded);
}

/** O que a tela diz da justificativa de uma linha. */
export function rationaleStatus(row: RankedRow, meta: RationaleMeta | null): string | null {
  if (!meta || row.position === null) return null;
  if (!row.rationale) return "No AI rationale for this row (only the top items are explained).";
  if (row.rationale.verified) {
    return meta.stale
      ? "AI rationale — written before the latest changes; the numbers may be out of date."
      : "AI rationale — every number checked against the table.";
  }
  return "AI rationale discarded: its numbers did not match the table, even after one retry. The arithmetic above is the explanation.";
}

export function rationaleSummary(meta: RationaleMeta): string {
  const parts = [`Rationale written by ${meta.model ?? "the model"}${meta.mode === "byok" ? " (your key)" : meta.mode === "demo" ? " (free demo)" : ""}.`];
  if (meta.discarded) {
    parts.push(`${meta.discarded} paragraph${meta.discarded === 1 ? "" : "s"} discarded because the numbers did not match.`);
  } else if (meta.retried) {
    parts.push("One paragraph needed a second try; all now match the table.");
  }
  if (meta.stale) parts.push("The table changed since then — generate it again to match.");
  return parts.join(" ");
}
