// Previa de impacto antes de confirmar (F5-S2, US-072). Logica pura, sem
// React: o node --test a testa direto.
//
// Regra do plano F5: nada muda sem o usuario confirmar a previa. Mudar o
// horizonte, o status ou as dependencias de um item chama POST .../roadmap/
// preview (calculado no codigo da API, nada e gravado); a tela mostra o
// impacto e so grava com "Confirm", com motivo, em POST .../roadmap/changes,
// mandando a impressao digital (`digest`) da previa que o usuario viu.

import type { Horizon, ItemStatus } from "../backlog/backlog";

export type RoadmapChange = {
  horizon?: Horizon | null;
  status?: ItemStatus;
  dependencies?: string[];
};

export type ItemState = {
  item_id: string;
  title: string;
  horizon: Horizon | null;
  status: string;
  blocked_before: string[];
  blocked_after: string[];
};

export type FieldChange = { field: "horizon" | "status" | "dependencies"; before_label: string; after_label: string };

export type Impact = {
  item_id: string;
  title: string;
  changes: FieldChange[];
  no_change: boolean;
  dependents: ItemState[];
  newly_blocked: ItemState[];
  unblocked: ItemState[];
  objectives_without_now: { objective_id: string; title: string }[];
  metrics_without_initiative: { metric_id: string; name: string }[];
  digest: string;
};

export const MAX_REASON_CHARS = 500;
export const MAX_DECIDED_BY_CHARS = 80;
export const REASON_REQUIRED = "Write the reason for this change. Nothing was saved.";

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((s): s is string => typeof s === "string") : []);
const isHorizon = (v: unknown): v is Horizon => v === "now" || v === "next" || v === "later";

function parseState(v: unknown): ItemState | null {
  if (!isRecord(v) || typeof v.item_id !== "string" || typeof v.title !== "string") return null;
  return {
    item_id: v.item_id,
    title: v.title,
    horizon: isHorizon(v.horizon) ? v.horizon : null,
    status: typeof v.status === "string" ? v.status : "new",
    blocked_before: strings(v.blocked_before),
    blocked_after: strings(v.blocked_after),
  };
}

function parseStates(v: unknown): ItemState[] | null {
  if (!Array.isArray(v)) return null;
  const states = v.map(parseState);
  return states.every((s) => s !== null) ? (states as ItemState[]) : null;
}

/** A resposta de /roadmap/preview (ou o `impact` de /roadmap/changes). */
export function parseImpact(value: unknown): Impact | null {
  const v = isRecord(value) && isRecord(value.impact) ? value.impact : null;
  if (!v || typeof v.item_id !== "string" || typeof v.title !== "string" || typeof v.digest !== "string") return null;
  const dependents = parseStates(v.dependents);
  const newly = parseStates(v.newly_blocked);
  const unblocked = parseStates(v.unblocked);
  if (!dependents || !newly || !unblocked || !Array.isArray(v.changes)) return null;
  const changes = v.changes.filter(isRecord).flatMap((c): FieldChange[] =>
    (c.field === "horizon" || c.field === "status" || c.field === "dependencies") &&
    typeof c.before_label === "string" &&
    typeof c.after_label === "string"
      ? [{ field: c.field, before_label: c.before_label, after_label: c.after_label }]
      : [],
  );
  const objectives = Array.isArray(v.objectives_without_now)
    ? v.objectives_without_now.filter(isRecord).flatMap((o) =>
        typeof o.objective_id === "string" && typeof o.title === "string"
          ? [{ objective_id: o.objective_id, title: o.title }]
          : [],
      )
    : [];
  const metrics = Array.isArray(v.metrics_without_initiative)
    ? v.metrics_without_initiative.filter(isRecord).flatMap((m) =>
        typeof m.metric_id === "string" && typeof m.name === "string" ? [{ metric_id: m.metric_id, name: m.name }] : [],
      )
    : [];
  return {
    item_id: v.item_id,
    title: v.title,
    changes,
    no_change: v.no_change === true,
    dependents,
    newly_blocked: newly,
    unblocked,
    objectives_without_now: objectives,
    metrics_without_initiative: metrics,
    digest: v.digest,
  };
}

const FIELD_LABEL: Record<FieldChange["field"], string> = {
  horizon: "Horizon",
  status: "Status",
  dependencies: "Depends on",
};

/** "Horizon: Now → Later" */
export function changeLine(c: FieldChange): string {
  return `${FIELD_LABEL[c.field]}: ${c.before_label} → ${c.after_label}`;
}

export type ImpactSection = { tone: "warning" | "good" | "info"; title: string; lines: string[] };

/**
 * O que a previa mostra, na ordem: quem passa a ficar bloqueado, objetivos
 * sem Now, metricas sem iniciativa, quem deixa de ficar bloqueado e os
 * dependentes. Sem impacto, uma linha dizendo isso.
 */
export function impactSections(impact: Impact): ImpactSection[] {
  const sections: ImpactSection[] = [];
  if (impact.newly_blocked.length) {
    sections.push({
      tone: "warning",
      title: `${impact.newly_blocked.length} item${impact.newly_blocked.length === 1 ? " becomes" : "s become"} blocked`,
      lines: impact.newly_blocked.map((s) => `“${s.title}” — ${s.blocked_after.join("; ")}`),
    });
  }
  if (impact.objectives_without_now.length) {
    sections.push({
      tone: "warning",
      title: "Objectives left with no Now item",
      lines: impact.objectives_without_now.map((o) => `“${o.title}”`),
    });
  }
  if (impact.metrics_without_initiative.length) {
    sections.push({
      tone: "warning",
      title: "Metrics left with no initiative on the roadmap",
      lines: impact.metrics_without_initiative.map((m) => `“${m.name}”`),
    });
  }
  if (impact.unblocked.length) {
    sections.push({
      tone: "good",
      title: "No longer blocked",
      lines: impact.unblocked.map((s) => `“${s.title}”`),
    });
  }
  const others = impact.dependents.filter(
    (d) => !impact.newly_blocked.some((n) => n.item_id === d.item_id) && !impact.unblocked.some((u) => u.item_id === d.item_id),
  );
  if (others.length) {
    sections.push({
      tone: "info",
      title: "Other items that depend on it",
      lines: others.map((d) =>
        d.blocked_after.length ? `“${d.title}” — still ${d.blocked_after.join("; ")}` : `“${d.title}” — not affected`,
      ),
    });
  }
  if (sections.length === 0) {
    sections.push({ tone: "good", title: "No impact found", lines: ["No item becomes blocked, and every objective and metric keeps its items."] });
  }
  return sections;
}

/** O que impede confirmar, antes de enviar (a API confere de novo). */
export function checkReason(reason: string): string | null {
  const text = reason.trim();
  if (!text) return REASON_REQUIRED;
  if (text.length > MAX_REASON_CHARS) return `Keep the reason under ${MAX_REASON_CHARS} characters.`;
  return null;
}

export function confirmBody(
  itemId: string,
  change: RoadmapChange,
  impact: Impact,
  reason: string,
  decidedBy: string,
): Record<string, unknown> {
  const body: Record<string, unknown> = { item_id: itemId, change, digest: impact.digest, reason: reason.trim() };
  const name = decidedBy.trim();
  if (name) body.decided_by = name.slice(0, MAX_DECIDED_BY_CHARS);
  return body;
}

const ROADMAP_FIELDS = ["horizon", "status", "dependencies"] as const;

/**
 * Separa um PATCH do formulario do backlog: horizonte, status e dependencias
 * passam pela previa; o resto vai direto pelo PATCH.
 */
export function splitPatch(body: Record<string, unknown>): { change: RoadmapChange | null; rest: Record<string, unknown> } {
  const change: Record<string, unknown> = {};
  const rest: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(body)) {
    if ((ROADMAP_FIELDS as readonly string[]).includes(key)) change[key] = value;
    else rest[key] = value;
  }
  return { change: Object.keys(change).length ? (change as RoadmapChange) : null, rest };
}
