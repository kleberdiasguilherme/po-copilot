// Tela /roadmap (F5-S1, US-070, US-071): Now / Next / Later como visao do
// backlog, objetivos e metricas. Logica pura, sem React: o node --test a testa
// direto.
//
// Regra do plano F5: o roadmap NAO e uma tabela a parte. Os alertas vem da API
// (app/roadmap.py) e sao recalculados aqui so para a mudanca otimista das
// ligacoes. F5-S2: mover um cartao (ou mudar as dependencias) passa pela
// previa de impacto (impact.ts) e so grava depois de confirmado com motivo.

import type { Horizon, ItemStatus } from "../backlog/backlog";

export const ALERT_NO_OBJECTIVE = "not linked to an objective";
export const ALERT_NO_METRIC = "no metric";

export const HORIZON_ORDER: Horizon[] = ["now", "next", "later"];
export const HORIZON_LABEL: Record<Horizon, string> = { now: "Now", next: "Next", later: "Later" };
export const HORIZON_HINT: Record<Horizon, string> = {
  now: "Being built or about to start",
  next: "Shaped, starts after Now",
  later: "Direction, not a commitment",
};

export const MAX_TITLE_CHARS = 200;
export const MAX_DESCRIPTION_CHARS = 1000;
export const MAX_PERIOD_CHARS = 40;
export const MAX_VALUE_CHARS = 60;
export const MAX_HOW_CHARS = 500;

export type Card = {
  item_id: string;
  title: string;
  status: ItemStatus;
  horizon: Horizon | null;
  objective: { objective_id: string; title: string } | null;
  metric: { metric_id: string; name: string } | null;
  alerts: string[];
  // F5-S2: de quem depende e o que o bloqueia ("blocked by “A” (Later)").
  depends_on: { item_id: string; title: string }[];
  blocked_by: { item_id: string; title: string; text: string }[];
  // F5-S3: a evidencia ligada, aberta na visao do time.
  evidence: Evidence;
};

export type Evidence = {
  story: string | null;
  opportunity: { title: string | null; theme_name: string | null; row_count: number | null; strength: string | null } | null;
  feedback_rows: number;
  other_links: number;
};

export const NO_EVIDENCE: Evidence = { story: null, opportunity: null, feedback_rows: 0, other_links: 0 };

// F5-S3 (US-073): riscos, bloqueios e decisoes pendentes.
export type RiskKind = "risk" | "blocker" | "decision";
export type RiskStatus = "open" | "closed";

export type Risk = {
  risk_id: string;
  kind: RiskKind;
  title: string;
  owner: string | null;
  status: RiskStatus;
  item_id: string | null;
  item_title: string | null;
  note: string;
};

export type RecentDecision = {
  decision_id: string;
  item_title: string;
  action: string;
  text: string;
  reason: string;
  decided_by: string;
  created_at: string;
};

export type Column = { horizon: Horizon; label: string; cards: Card[] };

export type Objective = {
  objective_id: string;
  title: string;
  description: string;
  period: string | null;
};

export type Metric = {
  metric_id: string;
  objective_id: string | null;
  name: string;
  baseline: string | null;
  target: string | null;
  how_to_measure: string;
};

export type RoadmapView = {
  columns: Column[];
  unplanned: Card[];
  dropped: number;
  objectives: Objective[];
  metrics: Metric[];
  risks: Risk[];
  recent_decisions: RecentDecision[];
  limits: { max_objectives: number; max_metrics: number; max_risks: number };
};

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" ? v : null);
const isHorizon = (v: unknown): v is Horizon => v === "now" || v === "next" || v === "later";
const num = (v: unknown): number | null => (typeof v === "number" ? v : null);

function parseEvidence(v: unknown): Evidence {
  if (!isRecord(v)) return NO_EVIDENCE;
  const o = isRecord(v.opportunity) ? v.opportunity : null;
  return {
    story: str(v.story),
    opportunity: o
      ? { title: str(o.title), theme_name: str(o.theme_name), row_count: num(o.row_count), strength: str(o.strength) }
      : null,
    feedback_rows: num(v.feedback_rows) ?? 0,
    other_links: num(v.other_links) ?? 0,
  };
}

const RISK_KINDS: RiskKind[] = ["risk", "blocker", "decision"];

export function parseRisks(v: unknown): Risk[] {
  if (!Array.isArray(v)) return [];
  return v.filter(isRecord).flatMap((r): Risk[] =>
    typeof r.risk_id === "string" && typeof r.title === "string"
      ? [
          {
            risk_id: r.risk_id,
            kind: RISK_KINDS.includes(r.kind as RiskKind) ? (r.kind as RiskKind) : "risk",
            title: r.title,
            owner: str(r.owner),
            status: r.status === "closed" ? "closed" : "open",
            item_id: str(r.item_id),
            item_title: str(r.item_title),
            note: str(r.note) ?? "",
          },
        ]
      : [],
  );
}

function parseDecisions(v: unknown): RecentDecision[] {
  if (!Array.isArray(v)) return [];
  return v.filter(isRecord).flatMap((d): RecentDecision[] =>
    typeof d.decision_id === "string" && typeof d.item_title === "string" && typeof d.text === "string"
      ? [
          {
            decision_id: d.decision_id,
            item_title: d.item_title,
            action: str(d.action) ?? "",
            text: d.text,
            reason: str(d.reason) ?? "",
            decided_by: str(d.decided_by) ?? "",
            created_at: str(d.created_at) ?? "",
          },
        ]
      : [],
  );
}

function parseCard(v: unknown): Card | null {
  if (!isRecord(v) || typeof v.item_id !== "string" || typeof v.title !== "string") return null;
  const objective =
    isRecord(v.objective) && typeof v.objective.objective_id === "string" && typeof v.objective.title === "string"
      ? { objective_id: v.objective.objective_id, title: v.objective.title }
      : null;
  const metric =
    isRecord(v.metric) && typeof v.metric.metric_id === "string" && typeof v.metric.name === "string"
      ? { metric_id: v.metric.metric_id, name: v.metric.name }
      : null;
  return {
    item_id: v.item_id,
    title: v.title,
    status: (typeof v.status === "string" ? v.status : "new") as ItemStatus,
    horizon: isHorizon(v.horizon) ? v.horizon : null,
    objective,
    metric,
    alerts: Array.isArray(v.alerts) ? v.alerts.filter((a): a is string => typeof a === "string") : [],
    depends_on: Array.isArray(v.depends_on)
      ? v.depends_on.filter(isRecord).flatMap((d) =>
          typeof d.item_id === "string" && typeof d.title === "string" ? [{ item_id: d.item_id, title: d.title }] : [],
        )
      : [],
    blocked_by: Array.isArray(v.blocked_by)
      ? v.blocked_by.filter(isRecord).flatMap((b) =>
          typeof b.item_id === "string" && typeof b.title === "string" && typeof b.text === "string"
            ? [{ item_id: b.item_id, title: b.title, text: b.text }]
            : [],
        )
      : [],
    evidence: parseEvidence(v.evidence),
  };
}

/** Todos os cartoes (colunas e "fora do roadmap"), na ordem da tela. */
export function allCards(view: RoadmapView): Card[] {
  return [...view.columns.flatMap((c) => c.cards), ...view.unplanned];
}

function parseCards(v: unknown): Card[] | null {
  if (!Array.isArray(v)) return null;
  const cards = v.map(parseCard);
  return cards.every((c) => c !== null) ? (cards as Card[]) : null;
}

/** GET .../roadmap, ou null se a resposta nao tem a forma esperada. */
export function parseRoadmap(value: unknown): RoadmapView | null {
  if (!isRecord(value) || !Array.isArray(value.columns)) return null;
  const columns: Column[] = [];
  for (const horizon of HORIZON_ORDER) {
    const raw = value.columns.find((c) => isRecord(c) && c.horizon === horizon);
    const cards = isRecord(raw) ? parseCards(raw.cards) : null;
    if (!cards) return null;
    columns.push({ horizon, label: HORIZON_LABEL[horizon], cards });
  }
  const unplanned = parseCards(value.unplanned);
  if (!unplanned || !Array.isArray(value.objectives) || !Array.isArray(value.metrics)) return null;
  const objectives = value.objectives.filter(isRecord).flatMap((o): Objective[] =>
    typeof o.objective_id === "string" && typeof o.title === "string"
      ? [{ objective_id: o.objective_id, title: o.title, description: str(o.description) ?? "", period: str(o.period) }]
      : [],
  );
  const metrics = value.metrics.filter(isRecord).flatMap((m): Metric[] =>
    typeof m.metric_id === "string" && typeof m.name === "string"
      ? [
          {
            metric_id: m.metric_id,
            objective_id: str(m.objective_id),
            name: m.name,
            baseline: str(m.baseline),
            target: str(m.target),
            how_to_measure: str(m.how_to_measure) ?? "",
          },
        ]
      : [],
  );
  const limits = isRecord(value.limits) ? value.limits : {};
  return {
    columns,
    unplanned,
    dropped: typeof value.dropped === "number" ? value.dropped : 0,
    objectives,
    metrics,
    risks: parseRisks(value.risks),
    recent_decisions: parseDecisions(value.recent_decisions),
    limits: {
      max_objectives: typeof limits.max_objectives === "number" ? limits.max_objectives : 50,
      max_metrics: typeof limits.max_metrics === "number" ? limits.max_metrics : 100,
      max_risks: typeof limits.max_risks === "number" ? limits.max_risks : 100,
    },
  };
}

/** Os alertas de um cartao: a mesma regra de app/roadmap.py (alerts_for). */
export function alertsFor(card: Pick<Card, "objective" | "metric">): string[] {
  const alerts: string[] = [];
  if (!card.objective) alerts.push(ALERT_NO_OBJECTIVE);
  if (!card.metric) alerts.push(ALERT_NO_METRIC);
  return alerts;
}

export function findCard(view: RoadmapView, itemId: string): Card | undefined {
  return allCards(view).find((c) => c.item_id === itemId);
}

/**
 * A visao com o cartao no horizonte novo (null = fora do roadmap), no fim da
 * coluna. Usado para a tela responder na hora; a API confirma (ou a tela
 * volta ao que era, se o PATCH falhar).
 */
export function moveCard(view: RoadmapView, itemId: string, horizon: Horizon | null): RoadmapView {
  const card = findCard(view, itemId);
  if (!card || card.horizon === horizon) return view;
  const moved = { ...card, horizon };
  const without = (cards: Card[]) => cards.filter((c) => c.item_id !== itemId);
  return {
    ...view,
    columns: view.columns.map((col) => ({
      ...col,
      cards: col.horizon === horizon ? [...without(col.cards), moved] : without(col.cards),
    })),
    unplanned: horizon === null ? [...without(view.unplanned), moved] : without(view.unplanned),
  };
}

/** A visao com as ligacoes novas do cartao, e os alertas recalculados. */
export function relinkCard(
  view: RoadmapView,
  itemId: string,
  objectiveId: string | null,
  metricId: string | null,
): RoadmapView {
  const objective = view.objectives.find((o) => o.objective_id === objectiveId);
  const metric = view.metrics.find((m) => m.metric_id === metricId);
  const update = (c: Card): Card => {
    if (c.item_id !== itemId) return c;
    const next = {
      ...c,
      objective: objective ? { objective_id: objective.objective_id, title: objective.title } : null,
      metric: metric ? { metric_id: metric.metric_id, name: metric.name } : null,
    };
    return { ...next, alerts: alertsFor(next) };
  };
  return {
    ...view,
    columns: view.columns.map((col) => ({ ...col, cards: col.cards.map(update) })),
    unplanned: view.unplanned.map(update),
  };
}

/** O corpo do PATCH do item: so as ligacoes que mudaram. */
export function linkBody(card: Card, objectiveId: string | null, metricId: string | null): Record<string, string | null> {
  const body: Record<string, string | null> = {};
  if ((card.objective?.objective_id ?? null) !== objectiveId) body.objective_id = objectiveId;
  if ((card.metric?.metric_id ?? null) !== metricId) body.metric_id = metricId;
  return body;
}

/** "3 Now items are not linked to an objective", por coluna; vazio se tudo ligado. */
export function alertSummary(view: RoadmapView): string[] {
  const lines: string[] = [];
  for (const col of view.columns) {
    const noObjective = col.cards.filter((c) => c.alerts.includes(ALERT_NO_OBJECTIVE)).length;
    const noMetric = col.cards.filter((c) => c.alerts.includes(ALERT_NO_METRIC)).length;
    const items = (n: number) => `${n} ${col.label} item${n === 1 ? " is" : "s are"}`;
    if (noObjective) lines.push(`${items(noObjective)} ${ALERT_NO_OBJECTIVE}.`);
    if (noMetric) lines.push(`${items(noMetric)} without a metric.`);
    const blocked = col.cards.filter((c) => c.blocked_by.length > 0).length;
    if (blocked) lines.push(`${items(blocked)} blocked by a dependency planned later (or dropped).`);
  }
  return lines;
}

/** "Monthly churn — 4.1% → 3%", "Monthly churn — target 3%", ou so o nome. */
export function metricLabel(metric: Metric): string {
  if (metric.baseline && metric.target) return `${metric.name} — ${metric.baseline} → ${metric.target}`;
  if (metric.target) return `${metric.name} — target ${metric.target}`;
  if (metric.baseline) return `${metric.name} — baseline ${metric.baseline}`;
  return metric.name;
}

/** As metricas do objetivo escolhido primeiro, depois as outras. */
export function metricsFor(view: RoadmapView, objectiveId: string | null): Metric[] {
  const own = view.metrics.filter((m) => objectiveId !== null && m.objective_id === objectiveId);
  return [...own, ...view.metrics.filter((m) => !own.includes(m))];
}

// --- Formularios ---------------------------------------------------------------

export type ObjectiveForm = { title: string; description: string; period: string };
export type MetricForm = { name: string; baseline: string; target: string; how_to_measure: string; objective_id: string };

export const EMPTY_OBJECTIVE: ObjectiveForm = { title: "", description: "", period: "" };
export const EMPTY_METRIC: MetricForm = { name: "", baseline: "", target: "", how_to_measure: "", objective_id: "" };

const squash = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

/** O corpo do POST/PATCH do objetivo, ou a mensagem de erro. */
export function objectiveBody(form: ObjectiveForm): Record<string, string | null> | string {
  const title = squash(form.title);
  if (!title) return "Give the objective a title.";
  if (title.length > MAX_TITLE_CHARS) return `Keep the title under ${MAX_TITLE_CHARS} characters.`;
  if (form.description.trim().length > MAX_DESCRIPTION_CHARS) {
    return `Keep the description under ${MAX_DESCRIPTION_CHARS} characters.`;
  }
  const period = squash(form.period);
  if (period.length > MAX_PERIOD_CHARS) return `Keep the period under ${MAX_PERIOD_CHARS} characters.`;
  return { title, description: form.description.trim(), period: period || null };
}

/** O corpo do POST/PATCH da metrica, ou a mensagem de erro. */
export function metricBody(form: MetricForm): Record<string, string | null> | string {
  const name = squash(form.name);
  if (!name) return "Give the metric a name.";
  if (name.length > MAX_TITLE_CHARS) return `Keep the name under ${MAX_TITLE_CHARS} characters.`;
  const baseline = squash(form.baseline);
  const target = squash(form.target);
  if (baseline.length > MAX_VALUE_CHARS || target.length > MAX_VALUE_CHARS) {
    return `Keep the baseline and the target under ${MAX_VALUE_CHARS} characters.`;
  }
  if (form.how_to_measure.trim().length > MAX_HOW_CHARS) {
    return `Keep "how to measure" under ${MAX_HOW_CHARS} characters.`;
  }
  return {
    name,
    baseline: baseline || null,
    target: target || null,
    how_to_measure: form.how_to_measure.trim(),
    objective_id: form.objective_id || null,
  };
}

export function objectiveFormOf(o: Objective): ObjectiveForm {
  return { title: o.title, description: o.description, period: o.period ?? "" };
}

export function metricFormOf(m: Metric): MetricForm {
  return {
    name: m.name,
    baseline: m.baseline ?? "",
    target: m.target ?? "",
    how_to_measure: m.how_to_measure,
    objective_id: m.objective_id ?? "",
  };
}

/** Quantos itens nao descartados apontam para o objetivo (ou a metrica). */
export function usage(view: RoadmapView, kind: "objective" | "metric", id: string): number {
  const all = [...view.columns.flatMap((c) => c.cards), ...view.unplanned];
  return all.filter((c) => (kind === "objective" ? c.objective?.objective_id : c.metric?.metric_id) === id).length;
}

// --- Arrastar e soltar -----------------------------------------------------------

export const DRAG_TYPE = "application/x-po-copilot-item";

/** O destino de um drop: uma coluna ou "fora do roadmap". */
export function dropHorizon(target: string): Horizon | null | undefined {
  if (target === "unplanned") return null;
  return isHorizon(target) ? target : undefined;
}
