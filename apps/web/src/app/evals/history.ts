// A pagina /evals (F6-S4, US-078): le `evals/history.csv` no build e mostra o
// score de cada modulo e a tendencia. Logica pura aqui, para o node --test; a
// pagina so le o arquivo e desenha.
//
// O formato e o de evals/history.py (COLUMNS): uma linha por run aceito, os
// scores em "criterio=nota;criterio=nota", os criterios principais em
// "a;b;c". Um score vazio e "nao julgado", nunca zero.

export const EVAL_MODULES = [
  { key: "story", label: "User stories" },
  { key: "rag", label: "RAG context" },
  { key: "feedback", label: "Feedback" },
  { key: "backlog", label: "Backlog" },
  { key: "roadmap", label: "Roadmap" },
] as const;

export type HistoryEntry = {
  date: string;
  run: string;
  module: string;
  prompt: string;
  model: string;
  cases: number;
  errors: number;
  schemaFailures: number;
  costUsd: number;
  judge: string;
  mainCriteria: string[];
  scores: Record<string, number | null>;
  override: string;
};

export type CriterionTrend = {
  name: string;
  main: boolean;
  /** Uma nota por run, do mais velho para o mais novo (null = nao julgado). */
  series: (number | null)[];
  latest: number | null;
  /** Diferenca para o run anterior; null com um run so ou sem nota. */
  delta: number | null;
};

export type ModuleSummary = {
  key: string;
  label: string;
  runs: HistoryEntry[]; // do mais velho para o mais novo
  latest: HistoryEntry | null;
  criteria: CriterionTrend[];
};

/** CSV com aspas (RFC 4180): o mesmo que o modulo csv do Python escreve. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (ch === '"') {
        quoted = false;
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (cell !== "" || row.length > 0) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c.trim() !== ""));
}

function scoresFromText(text: string): Record<string, number | null> {
  const scores: Record<string, number | null> = {};
  for (const part of text.split(";").map((p) => p.trim()).filter(Boolean)) {
    const [key, value = ""] = part.split("=");
    const n = Number.parseFloat(value);
    scores[key.trim()] = value.trim() === "" || Number.isNaN(n) ? null : n;
  }
  return scores;
}

/** As linhas do history.csv. Coluna faltando no cabecalho e erro, nao zero. */
export function parseHistory(text: string): HistoryEntry[] {
  const [header, ...rows] = parseCsv(text);
  if (!header) return [];
  const required = ["date", "run", "module", "prompt", "model", "scores"];
  const missing = required.filter((name) => !header.includes(name));
  if (missing.length) throw new Error(`history.csv is missing columns: ${missing.join(", ")}`);
  const col = (row: string[], name: string) => row[header.indexOf(name)] ?? "";
  const int = (value: string) => Number.parseInt(value, 10) || 0;
  return rows.map((row) => ({
    date: col(row, "date"),
    run: col(row, "run"),
    module: col(row, "module"),
    prompt: col(row, "prompt"),
    model: col(row, "model"),
    cases: int(col(row, "cases")),
    errors: int(col(row, "errors")),
    schemaFailures: int(col(row, "schema_failures")),
    costUsd: Number.parseFloat(col(row, "cost_usd")) || 0,
    judge: col(row, "judge"),
    mainCriteria: col(row, "main_criteria")
      .split(";")
      .map((c) => c.trim())
      .filter(Boolean),
    scores: scoresFromText(col(row, "scores")),
    override: col(row, "override"),
  }));
}

/** Um resumo por modulo, na ordem dos modulos, com ou sem run aceito. */
export function summarize(entries: HistoryEntry[]): ModuleSummary[] {
  return EVAL_MODULES.map(({ key, label }) => {
    // A ordem do arquivo e a ordem de aceite; a data desempata so se vier fora de ordem.
    const runs = entries
      .map((entry, index) => ({ entry, index }))
      .filter(({ entry }) => entry.module === key)
      .sort((a, b) => a.entry.date.localeCompare(b.entry.date) || a.index - b.index)
      .map(({ entry }) => entry);
    const latest = runs.at(-1) ?? null;
    const names: string[] = [];
    for (const run of runs) {
      for (const name of Object.keys(run.scores)) if (!names.includes(name)) names.push(name);
    }
    const main = new Set(latest?.mainCriteria ?? []);
    // Principais primeiro, na ordem em que aparecem.
    names.sort((a, b) => Number(main.has(b)) - Number(main.has(a)));
    const criteria = names.map((name) => {
      const series = runs.map((run) => run.scores[name] ?? null);
      const last = series.at(-1) ?? null;
      const previous = series.length > 1 ? (series.at(-2) ?? null) : null;
      return {
        name,
        main: main.has(name),
        series,
        latest: last,
        delta: last !== null && previous !== null ? round2(last - previous) : null,
      };
    });
    return { key, label, runs, latest, criteria };
  });
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

/** "assumptions_marked" -> "Assumptions marked". */
export function criterionLabel(name: string): string {
  const words = name.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** "+0.12", "−0.40", "no change"; null quando nao ha run anterior. */
export function deltaText(delta: number | null): string | null {
  if (delta === null) return null;
  if (delta === 0) return "no change";
  return `${delta > 0 ? "+" : "−"}${Math.abs(delta).toFixed(2)}`;
}

/** A mesma regra do gate (ADR-013): queda maior que 0,3 num principal. */
export const REGRESSION_THRESHOLD = 0.3;

export function isRegression(trend: CriterionTrend): boolean {
  return trend.main && trend.delta !== null && trend.delta < -REGRESSION_THRESHOLD;
}
