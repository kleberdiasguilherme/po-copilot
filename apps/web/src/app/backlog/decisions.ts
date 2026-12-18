// Decisao humana sobre o ranking do /backlog (F4-S4, US-068). Logica pura, sem
// React: o node --test a testa direto.
//
// Aprovar, alterar ou rejeitar a posicao calculada, sempre com motivo. A
// decisao fixa o item: o recalculo (na tela e na API) nunca a sobrescreve, so
// mostra a posicao calculada ao lado ("Computed #3 — you decided #5
// because …"). A regra de fixar e applyDecisions (prioritization.ts), a mesma
// do Python.

// So tipos: o node --test nao resolve import de valor sem a extensao.
import type { DecidedOrder, PinDecision } from "./prioritization";
import type { RankedRow, RankingConfig } from "./ranking";

// F5-S2: "roadmap" = mudanca de horizonte/status/dependencias confirmada com
// motivo depois da previa de impacto. Fica no mesmo registro, nunca fixa posicao.
export type DecisionKind = "approve" | "change" | "reject" | "clear" | "roadmap";

export type DecisionRecord = {
  decision_id: string;
  // null: o item foi apagado depois (o registro fica, com o titulo).
  item_id: string | null;
  item_title: string;
  action: DecisionKind;
  position: number | null;
  reason: string;
  decided_by: string;
  model: string | null;
  before: {
    computed_position: number | null;
    position: number | null;
    decision: { action: DecisionKind; position: number | null } | null;
  };
  after: { position: number | null };
  // roadmap: o que mudou e o impacto confirmado, em frases (da API).
  summary: string[];
  created_at: string;
};

export type DecisionLog = {
  // Em vigor, da mais antiga para a mais nova.
  current: DecisionRecord[];
  // O registro, da mais nova para a mais antiga.
  log: DecisionRecord[];
};

export const MAX_REASON_CHARS = 500;
export const MAX_DECIDED_BY_CHARS = 80;
export const REASON_REQUIRED = "Write the reason for this decision. Nothing was saved.";

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === "number" ? v : null);
const ACTIONS = new Set<DecisionKind>(["approve", "change", "reject", "clear", "roadmap"]);

function parseRecord(v: unknown): DecisionRecord | null {
  if (!isRecord(v)) return null;
  if (typeof v.decision_id !== "string" || typeof v.item_title !== "string") return null;
  if (typeof v.action !== "string" || !ACTIONS.has(v.action as DecisionKind)) return null;
  if (typeof v.reason !== "string" || typeof v.decided_by !== "string" || typeof v.created_at !== "string") {
    return null;
  }
  const before = isRecord(v.before) ? v.before : {};
  const previous = isRecord(before.decision) ? before.decision : null;
  const after = isRecord(v.after) ? v.after : {};
  const config = isRecord(v.config) ? v.config : {};
  return {
    decision_id: v.decision_id,
    item_id: typeof v.item_id === "string" ? v.item_id : null,
    item_title: v.item_title,
    action: v.action as DecisionKind,
    position: num(v.position),
    reason: v.reason,
    decided_by: v.decided_by,
    model: typeof config.model === "string" ? config.model : null,
    before: {
      computed_position: num(before.computed_position),
      position: num(before.position),
      decision:
        previous && typeof previous.action === "string"
          ? { action: previous.action as DecisionKind, position: num(previous.position) }
          : null,
    },
    after: { position: num(after.position) },
    summary: Array.isArray(after.summary) ? after.summary.filter((s): s is string => typeof s === "string") : [],
    created_at: v.created_at,
  };
}

export function parseDecisionLog(value: unknown): DecisionLog | null {
  if (!isRecord(value) || !Array.isArray(value.current) || !Array.isArray(value.log)) return null;
  const current = value.current.map(parseRecord);
  const log = value.log.map(parseRecord);
  if (!current.every((d) => d !== null) || !log.every((d) => d !== null)) return null;
  return { current: current as DecisionRecord[], log: log as DecisionRecord[] };
}

/** As decisoes em vigor como entrada de applyDecisions (a ordem e a da API). */
export function toPins(current: DecisionRecord[]): PinDecision[] {
  return current
    .filter((d) => d.item_id !== null && d.action !== "clear" && d.action !== "roadmap")
    .map((d, n) => ({
      item_id: d.item_id as string,
      action: d.action as PinDecision["action"],
      position: d.position,
      order: n + 1,
    }));
}

// --- A tela do ranking com as decisoes ----------------------------------------

export type DecidedRow = {
  row: RankedRow;
  // A posicao na tela (depois das decisoes); null se rejeitado.
  final: number | null;
  decision: DecisionRecord | null;
  shifted: boolean;
};

/**
 * Os ranqueados na ordem final e os rejeitados a parte. `apply` e
 * applyDecisions (passado por quem chama: aqui so entram tipos).
 */
export function decidedRows(
  ranked: RankedRow[],
  current: DecisionRecord[],
  apply: (rankedIds: string[], pins: PinDecision[]) => DecidedOrder,
): { ordered: DecidedRow[]; rejected: DecidedRow[] } {
  const byItem = new Map(
    current.filter((d) => d.item_id && d.action !== "roadmap").map((d) => [d.item_id as string, d]),
  );
  const rows = new Map(ranked.map((r) => [r.item_id, r]));
  const decided = apply(
    ranked.map((r) => r.item_id),
    toPins(current),
  );
  const make = (id: string, final: number | null): DecidedRow => ({
    row: rows.get(id)!,
    final,
    decision: byItem.get(id) ?? null,
    shifted: decided.shifted.includes(id),
  });
  return {
    ordered: decided.order.map((id, n) => make(id, n + 1)),
    rejected: decided.rejected.map((id) => make(id, null)),
  };
}

/** "Computed #3 — you decided #5 because “…”." */
export function decisionNote(d: DecidedRow): string | null {
  const decision = d.decision;
  if (!decision) return null;
  const computed = d.row.position;
  const because = `because “${decision.reason}”`;
  if (decision.action === "reject") return `Computed #${computed} — you rejected it ${because}.`;
  if (decision.action === "approve") {
    return d.final === computed
      ? `You approved #${d.final} ${because}.`
      : `Computed #${computed} now — you approved #${decision.position} ${because}.`;
  }
  let text = `Computed #${computed} — you decided #${decision.position} ${because}.`;
  if (d.shifted) text += ` An earlier decision holds #${decision.position}, so it is at #${d.final}.`;
  return text;
}

/** Uma decisao que existe para um item que nao esta mais no ranking. */
export function dormantNote(decision: DecisionRecord): string {
  const what =
    decision.action === "reject"
      ? "rejected"
      : decision.action === "approve"
        ? `approved at #${decision.position}`
        : `placed at #${decision.position}`;
  return `Your decision (${what}) applies again when this item is ranked.`;
}

// --- Formulario -----------------------------------------------------------------

export type DecisionForm = {
  action: DecisionKind;
  position: string;
  reason: string;
  decided_by: string;
};

export const EMPTY_DECISION: DecisionForm = { action: "approve", position: "", reason: "", decided_by: "" };

export type FormProblem = { field: "reason" | "position"; message: string };

/**
 * O que impede salvar, antes de enviar: o motivo e obrigatorio em toda
 * decisao (a API confere de novo) e a posicao vai de 1 a `slots`.
 */
export function checkDecision(form: DecisionForm, slots: number): FormProblem | null {
  const reason = form.reason.trim();
  if (!reason) return { field: "reason", message: REASON_REQUIRED };
  if (reason.length > MAX_REASON_CHARS) {
    return { field: "reason", message: `Keep the reason under ${MAX_REASON_CHARS} characters.` };
  }
  if (form.action === "change") {
    const position = Number(form.position.trim());
    if (!Number.isInteger(position) || position < 1 || position > slots) {
      return { field: "position", message: `Pick a position from 1 to ${slots}.` };
    }
  }
  return null;
}

export function decisionBody(form: DecisionForm, config: RankingConfig): Record<string, unknown> {
  const body: Record<string, unknown> = { action: form.action, reason: form.reason.trim(), config };
  if (form.action === "change") body.position = Number(form.position.trim());
  const name = form.decided_by.trim();
  if (name) body.decided_by = name.slice(0, MAX_DECIDED_BY_CHARS);
  return body;
}

const VERB: Record<DecisionKind, string> = {
  approve: "approved",
  change: "moved",
  reject: "rejected",
  clear: "cleared the decision on",
  roadmap: "changed the roadmap for",
};

const at = (p: number | null): string => (p === null ? "out" : `#${p}`);

/** Uma linha do registro: quem, o que, antes → depois, e o motivo. */
export function logLine(d: DecisionRecord): string {
  if (d.action === "roadmap") {
    const what = d.summary.length ? d.summary.join("; ") : "changed";
    return `${d.decided_by} ${VERB.roadmap} “${d.item_title}”${d.item_id === null ? " (item deleted)" : ""}: ${what}. Reason: “${d.reason}”`;
  }
  const model = d.model ? ` (${d.model.toUpperCase()})` : "";
  const computed = d.before.computed_position === null ? "" : `, computed #${d.before.computed_position}`;
  return `${d.decided_by} ${VERB[d.action]} “${d.item_title}”${d.item_id === null ? " (item deleted)" : ""}: ${at(d.before.position)} → ${at(d.after.position)}${computed}${model}. Reason: “${d.reason}”`;
}
