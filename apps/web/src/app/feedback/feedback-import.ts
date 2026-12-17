// Tela /feedback (F3-S2, US-061): importar feedback bruto, mapear as colunas
// e ver as duplicatas e o ruido marcados. Logica pura, sem React: o
// node --test a testa direto.
//
// O CSV e lido aqui so para mostrar o cabecalho e uma previa e para o
// mapeamento; quem decide e a API, que le o arquivo de novo com o mesmo
// mapeamento e confere os limites.

export const MAX_ROWS_PER_IMPORT = 2000;
export const MAX_CONTENT_BYTES = 1024 * 1024;

export type Delimiter = "," | ";" | "\t";
export type MappedField = "text" | "id" | "date" | "source" | "segment";
export type ColumnMapping = { text: string } & Partial<Record<Exclude<MappedField, "text">, string>>;

export const FIELDS: { field: MappedField; label: string; required: boolean; hint: string }[] = [
  { field: "text", label: "Feedback text", required: true, hint: "The comment itself." },
  { field: "id", label: "Row id", required: false, hint: "Keeps each row traceable to your file." },
  { field: "date", label: "Date", required: false, hint: "ISO format, like 2026-11-03." },
  { field: "source", label: "Source", required: false, hint: "Ticket, NPS, review…" },
  { field: "segment", label: "Segment", required: false, hint: "Customer segment or plan." },
];

/** RFC 4180: aspas duplas, aspas escapadas ("") e quebras dentro de aspas. */
export function parseCsv(content: string, delimiter: Delimiter = ","): string[][] {
  const text = content.replace(/^﻿/, "");
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i++;
        } else {
          quoted = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"' && cell === "") {
      quoted = true;
    } else if (ch === delimiter) {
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
  return rows;
}

/** O separador mais provavel, pela primeira linha (Excel em pt-BR usa ";"). */
export function detectDelimiter(content: string): Delimiter {
  const firstLine = content.replace(/^﻿/, "").split(/\r?\n/, 1)[0] ?? "";
  const counts: [Delimiter, number][] = [",", ";", "\t"].map((d) => [
    d as Delimiter,
    firstLine.split(d).length - 1,
  ]);
  counts.sort((a, b) => b[1] - a[1]);
  return counts[0][1] > 0 ? counts[0][0] : ",";
}

const GUESSES: Record<MappedField, string[]> = {
  text: ["text", "feedback", "comment", "comments", "comentario", "comentário", "message", "body", "review", "description", "texto", "mensagem"],
  id: ["id", "row_id", "ticket_id", "ticket", "uuid", "key"],
  date: ["date", "data", "created_at", "created", "timestamp", "submitted_at"],
  source: ["source", "fonte", "origem", "channel", "canal", "origin"],
  segment: ["segment", "segmento", "plan", "plano", "tier"],
};

/** O mapeamento sugerido pelos nomes das colunas. Sem coluna de texto
 *  reconhecida, sugere a coluna com o texto mais longo na previa. */
export function guessMapping(header: string[], sample: string[][] = []): ColumnMapping | null {
  const names = header.map((h) => h.trim());
  const lower = names.map((h) => h.toLowerCase());
  const used = new Set<number>();
  const pick = (field: MappedField): string | undefined => {
    for (const candidate of GUESSES[field]) {
      const index = lower.indexOf(candidate);
      if (index >= 0 && !used.has(index)) {
        used.add(index);
        return names[index];
      }
    }
    return undefined;
  };
  let text = pick("text");
  if (!text && names.length > 0) {
    const lengths = names.map((_, col) => sample.reduce((sum, r) => sum + (r[col]?.length ?? 0), 0));
    const best = lengths.indexOf(Math.max(...lengths));
    if (best >= 0 && !used.has(best)) {
      used.add(best);
      text = names[best];
    }
  }
  if (!text) return null;
  const mapping: ColumnMapping = { text };
  for (const field of ["id", "date", "source", "segment"] as const) {
    const found = pick(field);
    if (found) mapping[field] = found;
  }
  return mapping;
}

export type CsvPreview = {
  delimiter: Delimiter;
  header: string[];
  sample: string[][];
  /** Linhas de dados (sem o cabecalho e sem linhas vazias). */
  rowCount: number;
};

export function previewCsv(content: string, delimiter?: Delimiter): CsvPreview | null {
  const d = delimiter ?? detectDelimiter(content);
  const rows = parseCsv(content, d).filter((r) => r.some((c) => c.trim() !== ""));
  if (rows.length === 0) return null;
  const [header, ...data] = rows;
  return { delimiter: d, header: header.map((h) => h.trim()), sample: data.slice(0, 3), rowCount: data.length };
}

export function pastedLineCount(content: string): number {
  return content.split(/\r?\n/).filter((l) => l.trim() !== "").length;
}

/** O que impede de importar, conferido antes de enviar (sem custo). */
export function importProblem(content: string, rowCount: number): string | null {
  if (!content.trim()) return "Paste some feedback or choose a .csv or .txt file.";
  if (new TextEncoder().encode(content).length > MAX_CONTENT_BYTES) {
    return `Feedback imports are limited to ${MAX_CONTENT_BYTES / 1024} KB of text.`;
  }
  if (rowCount > MAX_ROWS_PER_IMPORT) {
    return `An import is limited to ${MAX_ROWS_PER_IMPORT} rows (this one has ${rowCount}). Split the file and import it in parts.`;
  }
  if (rowCount === 0) return "No feedback rows found.";
  return null;
}

export type ImportBody =
  | { format: "paste"; content: string }
  | { format: "csv"; content: string; mapping: ColumnMapping; delimiter: Delimiter };

export function buildImportBody(
  format: "csv" | "paste",
  content: string,
  mapping: ColumnMapping | null,
  delimiter: Delimiter,
): ImportBody | null {
  if (format === "paste") return { format, content };
  if (!mapping?.text) return null;
  const clean: ColumnMapping = { text: mapping.text };
  for (const field of ["id", "date", "source", "segment"] as const) {
    if (mapping[field]) clean[field] = mapping[field];
  }
  return { format, content, mapping: clean, delimiter };
}

// --- Respostas da API ----------------------------------------------------------

export type FeedbackSummary = {
  total: number;
  noise: number;
  duplicate_groups: number;
  rows_in_duplicate_groups: number;
  imports: number;
};

export type ImportResult = {
  imported: number;
  noise: number;
  skipped_empty: number;
  invalid_dates: number;
  truncated: number;
  summary: FeedbackSummary;
  personal_data_warning: string | null;
};

export type FeedbackItem = {
  item_id: string;
  row_number: number;
  original_id: string | null;
  text: string;
  date: string | null;
  source: string | null;
  segment: string | null;
  noise_reason: "too_short" | "placeholder" | null;
  duplicate_of: string | null;
  duplicate_kind: "exact" | "near" | null;
  duplicate_count: number;
  duplicate_of_original_id: string | null;
  duplicate_of_row_number: number | null;
};

export type FeedbackFilter = "all" | "duplicates" | "noise";

export type FeedbackList = {
  summary: FeedbackSummary;
  items: FeedbackItem[];
  filter: FeedbackFilter;
  filtered_total: number;
  limit: number;
  offset: number;
};

function isSummary(v: unknown): v is FeedbackSummary {
  if (typeof v !== "object" || v === null) return false;
  const s = v as Record<string, unknown>;
  return ["total", "noise", "duplicate_groups", "rows_in_duplicate_groups", "imports"].every(
    (k) => typeof s[k] === "number",
  );
}

export function parseImportResult(value: unknown): ImportResult | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  const numbers = ["imported", "noise", "skipped_empty", "invalid_dates", "truncated"];
  if (!numbers.every((k) => typeof v[k] === "number") || !isSummary(v.summary)) return null;
  if (v.personal_data_warning !== null && typeof v.personal_data_warning !== "string") return null;
  return v as unknown as ImportResult;
}

export function parseFeedbackList(value: unknown): FeedbackList | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  if (!isSummary(v.summary) || !Array.isArray(v.items) || typeof v.filtered_total !== "number") {
    return null;
  }
  const ok = v.items.every(
    (i) =>
      typeof i === "object" &&
      i !== null &&
      typeof i.item_id === "string" &&
      typeof i.text === "string" &&
      typeof i.row_number === "number" &&
      typeof i.duplicate_count === "number",
  );
  return ok ? (v as unknown as FeedbackList) : null;
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** A frase do resultado da importacao, com o que ficou de fora e por que. */
export function importNote(result: ImportResult): string {
  const parts = [`Imported ${plural(result.imported, "row")}.`];
  const s = result.summary;
  if (s.duplicate_groups > 0) {
    parts.push(
      `${plural(s.duplicate_groups, "duplicate group")} (${s.rows_in_duplicate_groups} rows) — grouped and counted, not deleted.`,
    );
  } else {
    parts.push("No duplicates found.");
  }
  parts.push(
    result.noise > 0
      ? `${plural(result.noise, "row")} flagged as noise (too short or placeholder text).`
      : "No noise flagged.",
  );
  if (result.skipped_empty > 0) parts.push(`${plural(result.skipped_empty, "row")} without text skipped.`);
  if (result.invalid_dates > 0) {
    parts.push(`${plural(result.invalid_dates, "date")} not in ISO format (YYYY-MM-DD) left empty.`);
  }
  if (result.truncated > 0) parts.push(`${plural(result.truncated, "text")} cut at 2,000 characters.`);
  if (s.imports > 1) parts.push(`The workspace now has ${plural(s.total, "row")} from ${s.imports} imports.`);
  return parts.join(" ");
}

export type Badge = { label: string; tone: "duplicate" | "noise" };

/** Os selos de uma linha na lista. */
export function itemBadges(item: FeedbackItem): Badge[] {
  const badges: Badge[] = [];
  if (item.duplicate_count > 1) {
    badges.push({ label: `Duplicate group ×${item.duplicate_count}`, tone: "duplicate" });
  }
  if (item.duplicate_of) {
    const first =
      item.duplicate_of_original_id ??
      (item.duplicate_of_row_number !== null ? `line ${item.duplicate_of_row_number}` : null);
    const kind = item.duplicate_kind === "near" ? "Near-duplicate" : "Duplicate";
    badges.push({ label: first ? `${kind} of ${first}` : kind, tone: "duplicate" });
  }
  if (item.noise_reason) {
    badges.push({
      label: item.noise_reason === "placeholder" ? "Noise: placeholder" : "Noise: too short",
      tone: "noise",
    });
  }
  return badges;
}

/** Como a tela nomeia a linha: o id original, ou o numero da linha. */
export function rowName(item: Pick<FeedbackItem, "original_id" | "row_number">): string {
  return item.original_id ?? `line ${item.row_number}`;
}

export function listUrl(workspaceId: string, filter: FeedbackFilter, offset: number, limit = 100): string {
  return `/api/workspaces/${workspaceId}/feedback?filter=${filter}&limit=${limit}&offset=${offset}`;
}
