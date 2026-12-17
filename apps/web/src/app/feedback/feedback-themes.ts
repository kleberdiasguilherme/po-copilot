// Temas e oportunidades na tela /feedback (F3-S3, US-062, US-063). Logica
// pura, sem React: o node --test a testa direto.
//
// A API devolve os temas ja ordenados por volume, com as citacoes conferidas e
// a forca da evidencia calculada no codigo. Aqui so se valida a resposta, se
// filtra por segmento e fonte e se escrevem os rotulos.

import type { OpportunityHandoff } from "../user-story/opportunity";

export type ThemeRow = {
  item_id: string;
  original_id: string | null;
  row_number: number;
  text: string;
  date: string | null;
  source: string | null;
  segment: string | null;
  duplicate_of: string | null;
};

export type ThemeQuote = { quote: string; origin: "model" | "central"; row: ThemeRow };

export type Strength = "strong" | "medium" | "weak";

export type LinkedStory = { generation_id: string; title: string; created_at: string };

export type Opportunity = {
  opportunity_id: string;
  title: string;
  hypothesis: string;
  strength: Strength;
  strength_reason: string;
  // F3-S4 (US-064): a descricao que o gerador recebe e as stories ja criadas.
  // Ausentes numa API anterior: o botao nao aparece.
  story_description?: string;
  stories?: LinkedStory[];
};

export type Trend = {
  current_period: string;
  previous_period: string;
  current: number;
  previous: number;
  direction: "rising" | "falling" | "stable" | "new";
};

export type Theme = {
  theme_id: string;
  position: number;
  name: string;
  summary: string;
  sentiment: string | null;
  named: boolean;
  coherent: boolean;
  row_count: number;
  unique_count: number;
  segments: Record<string, number>;
  sources: Record<string, number>;
  trend: Trend | null;
  strength: Strength;
  strength_reason: string;
  quotes: ThemeQuote[];
  quotes_removed: number;
  opportunities: Opportunity[];
};

export type ThemeRun = {
  run_id: string;
  created_at: string;
  model: string | null;
  mode: "demo" | "byok" | null;
  total_rows: number;
  clustered_rows: number;
  unclustered_items: number;
  current_period: string | null;
  previous_period: string | null;
  estimated_cost_usd: number | null;
  themes: Theme[];
};

export type ThemesState = { run: ThemeRun | null; current_total_rows: number; stale: boolean };

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const isCounts = (v: unknown): v is Record<string, number> =>
  isObject(v) && Object.values(v).every((n) => typeof n === "number");
const nullableString = (v: unknown) => v === null || typeof v === "string";

function isRow(v: unknown): v is ThemeRow {
  return (
    isObject(v) &&
    typeof v.item_id === "string" &&
    nullableString(v.original_id) &&
    typeof v.row_number === "number" &&
    typeof v.text === "string" &&
    nullableString(v.date) &&
    nullableString(v.source) &&
    nullableString(v.segment)
  );
}

function isTheme(v: unknown): v is Theme {
  if (!isObject(v)) return false;
  return (
    typeof v.theme_id === "string" &&
    typeof v.name === "string" &&
    typeof v.summary === "string" &&
    typeof v.row_count === "number" &&
    typeof v.unique_count === "number" &&
    typeof v.coherent === "boolean" &&
    isCounts(v.segments) &&
    isCounts(v.sources) &&
    (v.trend === null || isObject(v.trend)) &&
    (v.strength === "strong" || v.strength === "medium" || v.strength === "weak") &&
    typeof v.strength_reason === "string" &&
    Array.isArray(v.quotes) &&
    v.quotes.every((q) => isObject(q) && typeof q.quote === "string" && isRow(q.row)) &&
    Array.isArray(v.opportunities) &&
    v.opportunities.every(
      (o) => isObject(o) && typeof o.title === "string" && typeof o.hypothesis === "string",
    )
  );
}

/** A resposta de GET/POST /feedback/themes, ou null se nao tem o formato. */
export function parseThemes(value: unknown): ThemesState | null {
  if (!isObject(value) || typeof value.current_total_rows !== "number") return null;
  if (typeof value.stale !== "boolean") return null;
  const run = value.run;
  if (run === null) return { run: null, current_total_rows: value.current_total_rows, stale: false };
  if (!isObject(run) || !Array.isArray(run.themes) || !run.themes.every(isTheme)) return null;
  return value as ThemesState;
}

export function parseThemeRows(value: unknown): ThemeRow[] | null {
  if (!isObject(value) || !Array.isArray(value.rows) || !value.rows.every(isRow)) return null;
  return value.rows;
}

/** Os valores de um campo em todos os temas, do mais frequente ao menos. */
export function filterOptions(themes: Theme[], field: "segments" | "sources"): string[] {
  const totals = new Map<string, number>();
  for (const theme of themes) {
    for (const [name, count] of Object.entries(theme[field])) {
      totals.set(name, (totals.get(name) ?? 0) + count);
    }
  }
  return [...totals.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([name]) => name);
}

export type ThemeFilter = { segment: string; source: string };
export const NO_FILTER: ThemeFilter = { segment: "", source: "" };

/**
 * Os temas com pelo menos uma linha no segmento e na fonte escolhidos, com
 * quantas linhas tem ali. Com os dois filtros, a conta e a do menor dos dois
 * (a API nao cruza segmento com fonte), e a tela diz "up to".
 */
export function filterThemes(
  themes: Theme[],
  filter: ThemeFilter,
): { theme: Theme; matching: number }[] {
  return themes
    .map((theme) => {
      const bySegment = filter.segment ? (theme.segments[filter.segment] ?? 0) : theme.row_count;
      const bySource = filter.source ? (theme.sources[filter.source] ?? 0) : theme.row_count;
      return { theme, matching: Math.min(bySegment, bySource) };
    })
    .filter(({ matching }) => matching > 0);
}

export const STRENGTH_LABEL: Record<Strength, string> = {
  strong: "Strong evidence",
  medium: "Medium evidence",
  weak: "Weak hypothesis",
};

export const STRENGTH_RULE =
  "Strong: 15+ rows from 2+ sources. Weak hypothesis: fewer than 5 rows, or a single (or unknown) source. Medium: everything else. Computed from the rows, not by the AI.";

export function trendText(trend: Trend | null): string | null {
  if (!trend) return null;
  const counts = `${trend.previous_period}: ${trend.previous} → ${trend.current_period}: ${trend.current}`;
  const word = { rising: "Rising", falling: "Falling", stable: "Stable", new: "New" }[trend.direction];
  return `${word} (${counts})`;
}

export function countsText(counts: Record<string, number>): string {
  return Object.entries(counts)
    .map(([name, n]) => `${name} ${n}`)
    .join(" · ");
}

export function rowLabel(row: Pick<ThemeRow, "original_id" | "row_number">): string {
  return row.original_id ?? `Row ${row.row_number}`;
}

export function themeRowsText(theme: Pick<Theme, "row_count" | "unique_count">): string {
  const copies = theme.row_count - theme.unique_count;
  const base = `${theme.row_count} row${theme.row_count === 1 ? "" : "s"}`;
  return copies > 0 ? `${base} (${copies} duplicate${copies === 1 ? "" : "s"})` : base;
}

/**
 * O que o botao "Create story from opportunity" grava para o gerador (F3-S4).
 * Null quando a API nao mandou a descricao (versao anterior).
 */
export function storyHandoff(
  workspaceId: string,
  theme: Pick<Theme, "theme_id" | "name" | "row_count">,
  opportunity: Opportunity,
): OpportunityHandoff | null {
  const description = opportunity.story_description?.trim();
  if (!description) return null;
  return {
    workspaceId,
    description,
    opportunity: {
      opportunity_id: opportunity.opportunity_id,
      title: opportunity.title,
      theme_id: theme.theme_id,
      theme_name: theme.name,
    },
    rowCount: theme.row_count,
    strengthLabel: STRENGTH_LABEL[opportunity.strength].toLowerCase(),
  };
}

/** As stories ligadas a oportunidade, validadas (a lista pode faltar). */
export function linkedStories(opportunity: Opportunity): LinkedStory[] {
  return (opportunity.stories ?? []).filter(
    (s) => typeof s.generation_id === "string" && typeof s.title === "string",
  );
}

export function runNote(run: ThemeRun): string {
  const themes = run.themes.length;
  const parts = [
    `${themes} theme${themes === 1 ? "" : "s"} from ${run.clustered_rows} rows`,
    run.unclustered_items > 0
      ? `${run.unclustered_items} row${run.unclustered_items === 1 ? "" : "s"} did not fit any theme`
      : null,
    run.current_period && run.previous_period
      ? `trend compares ${run.current_period} with ${run.previous_period}`
      : null,
  ];
  return parts.filter(Boolean).join(" · ");
}
