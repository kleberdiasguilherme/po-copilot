// Tela /backlog (F4-S1, US-065): itens com proveniencia por campo, importacao
// de CSV e itens criados a partir de uma story ou de uma oportunidade. Logica
// pura, sem React: o node --test a testa direto.
//
// O ranking (RICE/WSJF), a sugestao da IA e a justificativa (F4-S2) ficam em
// ranking.ts. A API e a fonte das escalas (GET .../backlog).

export type Provenance = "human" | "ai_suggested" | "imported";
export type Risk = "low" | "medium" | "high";
export type ItemStatus = "new" | "ready" | "in_progress" | "done" | "dropped";
// F5-S1: o roadmap e uma visao do backlog; Now/Next/Later e campo do item.
export type Horizon = "now" | "next" | "later";

export type EvidenceLink = {
  kind: "story" | "opportunity" | "feedback" | "url";
  ref: string;
  label: string;
};

export type BacklogItem = {
  item_id: string;
  external_id: string | null;
  title: string;
  description: string;
  reach: number | null;
  impact: number | null;
  confidence: number | null;
  effort: number | null;
  business_value: number | null;
  time_criticality: number | null;
  risk_reduction: number | null;
  risk: Risk | null;
  dependencies: string[];
  estimated_cost: number | null;
  evidence: EvidenceLink[];
  status: ItemStatus;
  provenance: Partial<Record<EditableField, Provenance>>;
  // F4-S2: o que a IA sugeriu para Reach/Impact/Confidence, e por que.
  suggestions: Partial<Record<"reach" | "impact" | "confidence", Suggestion>>;
  story: { generation_id: string; title: string } | null;
  story_linked: boolean;
  opportunity: { opportunity_id: string; title: string; theme_name: string } | null;
  opportunity_linked: boolean;
  // F5-S1 (US-070, US-071): horizonte e ligacoes. O texto livre da F4 virou
  // objetivo na migracao 012; titulo e nome vem prontos da API.
  horizon: Horizon | null;
  objective_id: string | null;
  metric_id: string | null;
  objective_title: string | null;
  metric_name: string | null;
};

export type Suggestion = {
  value: number | null;
  reason: string;
  applied: boolean;
  // Por que nao entrou: o valor era seu ("human"), importado, ou fora da escala.
  kept?: "human" | "imported" | "invalid";
  confirmed?: boolean;
};

export const HORIZONS: { value: Horizon; label: string }[] = [
  { value: "now", label: "Now" },
  { value: "next", label: "Next" },
  { value: "later", label: "Later" },
];

export const IMPACT_STEPS = [0.25, 0.5, 1, 2, 3] as const;
// WSJF: escala de Fibonacci modificada do SAFe; job size = Effort.
export const WSJF_STEPS = [1, 2, 3, 5, 8, 13, 20] as const;
export const WSJF_FIELDS = [
  { field: "business_value", label: "Business value" },
  { field: "time_criticality", label: "Time criticality" },
  { field: "risk_reduction", label: "Risk reduction / opportunity" },
] as const;
export const IMPACT_LABEL: Record<string, string> = {
  "0.25": "0.25 — minimal",
  "0.5": "0.5 — low",
  "1": "1 — medium",
  "2": "2 — high",
  "3": "3 — massive",
};
export const RISKS: Risk[] = ["low", "medium", "high"];
export const STATUSES: { value: ItemStatus; label: string }[] = [
  { value: "new", label: "New" },
  { value: "ready", label: "Ready" },
  { value: "in_progress", label: "In progress" },
  { value: "done", label: "Done" },
  { value: "dropped", label: "Dropped" },
];

export const PROVENANCE_LABEL: Record<Provenance, string> = {
  human: "you",
  imported: "imported",
  ai_suggested: "AI suggested",
};

// Os campos do formulario, na ordem da tela.
export const NUMBER_FIELDS = [
  { field: "reach", label: "Reach", hint: "People or events per period (e.g. per quarter)" },
  { field: "confidence", label: "Confidence (%)", hint: "0 to 100" },
  { field: "effort", label: "Effort", hint: "Person-months, greater than 0" },
  { field: "estimated_cost", label: "Estimated cost", hint: "Optional, any currency" },
] as const;

export type EditableField =
  | "title"
  | "description"
  | "reach"
  | "impact"
  | "confidence"
  | "effort"
  | "business_value"
  | "time_criticality"
  | "risk_reduction"
  | "risk"
  | "dependencies"
  | "estimated_cost"
  | "evidence"
  | "status"
  | "horizon"
  | "objective_id"
  | "metric_id";

/** O formulario: tudo texto, como nos campos da tela. */
export type ItemForm = {
  title: string;
  description: string;
  reach: string;
  impact: string;
  confidence: string;
  effort: string;
  business_value: string;
  time_criticality: string;
  risk_reduction: string;
  risk: string;
  estimated_cost: string;
  status: ItemStatus;
  dependencies: string[];
  urls: string;
  // "" = fora do roadmap.
  horizon: Horizon | "";
};

export const EMPTY_FORM: ItemForm = {
  title: "",
  description: "",
  reach: "",
  impact: "",
  confidence: "",
  effort: "",
  business_value: "",
  time_criticality: "",
  risk_reduction: "",
  risk: "",
  estimated_cost: "",
  status: "new",
  dependencies: [],
  urls: "",
  horizon: "",
};

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);

const numOrNull = (v: unknown): v is number | null => v === null || typeof v === "number";

function parseItem(v: unknown): BacklogItem | null {
  if (!isRecord(v)) return null;
  const ok =
    typeof v.item_id === "string" &&
    typeof v.title === "string" &&
    typeof v.description === "string" &&
    numOrNull(v.reach) &&
    numOrNull(v.impact) &&
    numOrNull(v.confidence) &&
    numOrNull(v.effort) &&
    numOrNull(v.estimated_cost) &&
    Array.isArray(v.dependencies) &&
    Array.isArray(v.evidence) &&
    v.evidence.every((e) => isRecord(e) && typeof e.kind === "string" && typeof e.ref === "string") &&
    typeof v.status === "string" &&
    isRecord(v.provenance);
  if (!ok) return null;
  const num = (x: unknown): number | null => (typeof x === "number" ? x : null);
  return {
    ...(v as BacklogItem),
    business_value: num(v.business_value),
    time_criticality: num(v.time_criticality),
    risk_reduction: num(v.risk_reduction),
    suggestions: isRecord(v.suggestions) ? (v.suggestions as BacklogItem["suggestions"]) : {},
    external_id: typeof v.external_id === "string" ? v.external_id : null,
    story: isRecord(v.story) ? (v.story as BacklogItem["story"]) : null,
    story_linked: v.story_linked === true,
    opportunity: isRecord(v.opportunity) ? (v.opportunity as BacklogItem["opportunity"]) : null,
    opportunity_linked: v.opportunity_linked === true,
    horizon: v.horizon === "now" || v.horizon === "next" || v.horizon === "later" ? v.horizon : null,
    objective_id: typeof v.objective_id === "string" ? v.objective_id : null,
    metric_id: typeof v.metric_id === "string" ? v.metric_id : null,
    objective_title: typeof v.objective_title === "string" ? v.objective_title : null,
    metric_name: typeof v.metric_name === "string" ? v.metric_name : null,
  };
}

export function parseBacklogList(value: unknown): BacklogItem[] | null {
  if (!isRecord(value) || !Array.isArray(value.items)) return null;
  const items = value.items.map(parseItem);
  return items.every((i) => i !== null) ? (items as BacklogItem[]) : null;
}

/** POST e PATCH devolvem {item, created}. */
export function parseItemResponse(value: unknown): { item: BacklogItem; created: boolean } | null {
  if (!isRecord(value)) return null;
  const item = parseItem(value.item);
  return item ? { item, created: value.created !== false } : null;
}

export type ImportResult = { imported: number; ignored_columns: string[]; skipped_empty: number };

export function parseImportResult(value: unknown): ImportResult | null {
  if (!isRecord(value) || typeof value.imported !== "number") return null;
  return {
    imported: value.imported,
    ignored_columns: Array.isArray(value.ignored_columns)
      ? value.ignored_columns.filter((c): c is string => typeof c === "string")
      : [],
    skipped_empty: typeof value.skipped_empty === "number" ? value.skipped_empty : 0,
  };
}

/** O 422 da importacao: {"detail": {"message", "errors": ["Row 3: ..."]}}. */
export function importErrors(body: unknown): { message: string; errors: string[] } | null {
  const detail = isRecord(body) ? body.detail : null;
  if (typeof detail === "string") return { message: detail, errors: [] };
  if (!isRecord(detail) || typeof detail.message !== "string") return null;
  const errors = Array.isArray(detail.errors)
    ? detail.errors.filter((e): e is string => typeof e === "string")
    : [];
  return { message: detail.message, errors };
}

export function importNote(result: ImportResult): string {
  const parts = [`Imported ${result.imported} item${result.imported === 1 ? "" : "s"}.`];
  if (result.ignored_columns.length) {
    parts.push(`Ignored columns: ${result.ignored_columns.join(", ")}.`);
  }
  if (result.skipped_empty) {
    parts.push(`${result.skipped_empty} empty row${result.skipped_empty === 1 ? "" : "s"} skipped.`);
  }
  return parts.join(" ");
}

// --- Formulario -> corpo ------------------------------------------------------

/** O texto de um numero, aceitando virgula decimal ("1,5"). Null se vazio. */
export function parseNumber(text: string): number | null | "invalid" {
  const cleaned = text.trim().replace(/%$/, "").trim().replace(",", ".");
  if (!cleaned) return null;
  if (!/^-?\d+(\.\d+)?$/.test(cleaned)) return "invalid";
  return Number(cleaned);
}

function urlsOf(text: string): string[] {
  return text.split(/\s+/).filter(Boolean);
}

/**
 * O formulario como os campos da API, ou a primeira mensagem de erro. Confere
 * as mesmas escalas da API, para o erro aparecer antes de enviar.
 */
export function formToFields(form: ItemForm): Record<string, unknown> | string {
  const title = form.title.trim();
  if (!title) return "Give the item a title.";
  const out: Record<string, unknown> = {
    title,
    description: form.description.trim(),
    status: form.status,
    dependencies: form.dependencies,
    risk: form.risk || null,
    impact: form.impact ? Number(form.impact) : null,
    horizon: form.horizon || null,
  };
  for (const { field } of WSJF_FIELDS) out[field] = form[field] ? Number(form[field]) : null;
  for (const { field, label } of NUMBER_FIELDS) {
    const value = parseNumber(form[field]);
    if (value === "invalid") return `${label} must be a number.`;
    out[field] = value;
  }
  if (typeof out.reach === "number" && out.reach < 0) return "Reach cannot be negative.";
  if (typeof out.confidence === "number" && (out.confidence < 0 || out.confidence > 100)) {
    return "Confidence is a percentage from 0 to 100.";
  }
  if (typeof out.effort === "number" && out.effort <= 0) return "Effort must be greater than 0.";
  if (typeof out.estimated_cost === "number" && out.estimated_cost < 0) {
    return "Estimated cost cannot be negative.";
  }
  const urls = urlsOf(form.urls);
  const bad = urls.find((u) => !/^https?:\/\/\S+$/.test(u));
  if (bad) return `Evidence links must start with http:// or https:// (${bad.slice(0, 40)}).`;
  out.urls = urls;
  return out;
}

/** Os links de evidencia do item, com as URLs do formulario no lugar das antigas. */
export function mergeUrls(current: EvidenceLink[], urls: string[]): EvidenceLink[] {
  const kept = current.filter((e) => e.kind !== "url");
  return [...kept, ...urls.map((u) => ({ kind: "url" as const, ref: u, label: u.slice(0, 200) }))];
}

/** O corpo do POST de um item novo. */
export function createBody(fields: Record<string, unknown>): Record<string, unknown> {
  const { urls, ...rest } = fields;
  const body: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(rest)) {
    if (value !== null && value !== "" && !(Array.isArray(value) && value.length === 0)) {
      body[key] = value;
    }
  }
  const links = mergeUrls([], (urls as string[]) ?? []);
  if (links.length) body.evidence = links;
  return body;
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/**
 * O corpo do PATCH: so os campos que mudaram. Mandar so o que mudou mantem a
 * proveniencia dos outros (um valor importado continua "imported").
 */
export function patchBody(item: BacklogItem, fields: Record<string, unknown>): Record<string, unknown> {
  const { urls, ...rest } = fields;
  const body: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(rest)) {
    const current = item[key as keyof BacklogItem];
    if (!same(current ?? null, value)) body[key] = value;
  }
  const evidence = mergeUrls(item.evidence, (urls as string[]) ?? []);
  if (!same(evidence, item.evidence)) body.evidence = evidence;
  return body;
}

const text = (v: number | null): string => (v === null ? "" : String(v));

export function formFromItem(item: BacklogItem): ItemForm {
  return {
    title: item.title,
    description: item.description,
    reach: text(item.reach),
    impact: item.impact === null ? "" : String(item.impact),
    confidence: text(item.confidence),
    effort: text(item.effort),
    business_value: text(item.business_value),
    time_criticality: text(item.time_criticality),
    risk_reduction: text(item.risk_reduction),
    risk: item.risk ?? "",
    estimated_cost: text(item.estimated_cost),
    status: item.status,
    dependencies: [...item.dependencies],
    urls: item.evidence
      .filter((e) => e.kind === "url")
      .map((e) => e.ref)
      .join("\n"),
    horizon: item.horizon ?? "",
  };
}

// --- Leitura do item ----------------------------------------------------------

/** "Reach 800 · you", na lista: o valor e de onde veio. */
export function fieldNote(item: BacklogItem, field: EditableField): string | null {
  const source = item.provenance[field];
  return source ? PROVENANCE_LABEL[source] : null;
}

export function formatNumber(value: number | null): string {
  if (value === null) return "—";
  return Number.isInteger(value) ? value.toLocaleString("en-US") : String(value);
}

/** Os campos que a IA sugeriu e o usuario ainda nao confirmou. */
export function unconfirmedSuggestions(item: BacklogItem): ("reach" | "impact" | "confidence")[] {
  return (["reach", "impact", "confidence"] as const).filter((f) => item.provenance[f] === "ai_suggested");
}

/** Pode pedir sugestao: algum dos tres esta vazio ou ainda e sugestao da IA. */
export function canSuggest(item: BacklogItem): boolean {
  return (["reach", "impact", "confidence"] as const).some((f) => {
    const source = item.provenance[f];
    return source === undefined || source === "ai_suggested";
  });
}

/** A linha do motivo da IA embaixo do valor. */
export function suggestionNote(item: BacklogItem, field: "reach" | "impact" | "confidence"): string | null {
  const s = item.suggestions[field];
  if (!s || !s.reason) return null;
  if (s.applied) return s.confirmed ? `AI reason (you confirmed): ${s.reason}` : `AI reason: ${s.reason}`;
  if (s.confirmed) return `AI reason (you confirmed): ${s.reason}`;
  const why =
    s.kept === "invalid"
      ? "out of range, not applied"
      : s.kept === "imported"
        ? "kept the imported value"
        : "kept your value";
  return `AI suggested ${s.value ?? "—"} (${why}): ${s.reason}`;
}

/** O que falta para o item entrar no ranking RICE. */
export function missingRice(item: BacklogItem): string[] {
  const missing: string[] = [];
  if (item.reach === null) missing.push("Reach");
  if (item.impact === null) missing.push("Impact");
  if (item.confidence === null) missing.push("Confidence");
  if (item.effort === null) missing.push("Effort");
  return missing;
}

/** Os links agrupados: as linhas de feedback viram uma contagem. */
export function evidenceSummary(item: BacklogItem): { links: EvidenceLink[]; feedbackRows: number } {
  return {
    links: item.evidence.filter((e) => e.kind !== "feedback"),
    feedbackRows: item.evidence.filter((e) => e.kind === "feedback").length,
  };
}

// --- Vindo de outra tela ------------------------------------------------------

export type IncomingLink = { kind: "story"; id: string } | { kind: "opportunity"; id: string };

const GENERATION_ID = /^[0-9a-f]{32}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** "?story=<generation_id>" ou "?opportunity=<uuid>" na URL do /backlog. */
export function incomingFromSearch(search: string): IncomingLink | null {
  const params = new URLSearchParams(search);
  const story = params.get("story");
  if (story && GENERATION_ID.test(story)) return { kind: "story", id: story };
  const opportunity = params.get("opportunity");
  if (opportunity && UUID.test(opportunity)) return { kind: "opportunity", id: opportunity };
  return null;
}

export function backlogFromStoryHref(generationId: string): string {
  return `/backlog?story=${encodeURIComponent(generationId)}`;
}

export function backlogFromOpportunityHref(opportunityId: string): string {
  return `/backlog?opportunity=${encodeURIComponent(opportunityId)}`;
}

export function incomingUrl(workspaceId: string, link: IncomingLink): string {
  return link.kind === "story"
    ? `/api/workspaces/${workspaceId}/backlog/from-story/${link.id}`
    : `/api/workspaces/${workspaceId}/backlog/from-opportunity/${link.id}`;
}

export function incomingNote(link: IncomingLink, item: BacklogItem, created: boolean): string {
  const from = link.kind === "story" ? "story" : "opportunity";
  return created
    ? `Added "${item.title}" from the ${from}, with its evidence links. Fill in Reach, Impact, Confidence and Effort to rank it.`
    : `"${item.title}" is already in the backlog (added from this ${from} before).`;
}

/** O CSV de exemplo, o mesmo modelo de docs/backlog-import.md. */
export const CSV_EXAMPLE = [
  "id,title,description,reach,impact,confidence,effort,business_value,time_criticality,risk_reduction,risk,depends_on,estimated_cost,status,evidence,objective,metric,horizon",
  "B-1,Faster dashboard,Cut dashboard load time below 2 s,800,2,80,2,8,5,3,low,,12000,ready,https://example.com/tickets/42,Weekly active teams +10% by Q2,Weekly active teams,now",
  "B-2,SSO for teams,Sign in with the company identity provider,120,3,50,5,13,8,5,high,B-1,30000,new,,Enterprise churn below 3%,Enterprise monthly churn,next",
].join("\n");
