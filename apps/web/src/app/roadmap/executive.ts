// Visao executiva, visao do time e riscos (F5-S3, US-073). Logica pura, sem
// React e so com imports de tipo: o node --test a testa direto.
//
// O resumo executivo vem da API (POST .../roadmap/summary): frases do modelo
// conferidas no codigo (so citam itens que existem) ou, se nenhuma passar, o
// resumo escrito pelo codigo. O Markdown e montado aqui, com os mesmos dados
// que a tela mostra.

import type { Card, Evidence, RecentDecision, Risk, RiskKind, RiskStatus, RoadmapView } from "./roadmap";

export type Summary = {
  bullets: { text: string; items: string[] }[];
  source: "model" | "code";
  discarded: number;
  retried: boolean;
  model: string | null;
  generated_at: string;
};

export function parseSummary(value: unknown): Summary | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  if (!Array.isArray(v.bullets) || (v.source !== "model" && v.source !== "code")) return null;
  const bullets = v.bullets.flatMap((b): Summary["bullets"] => {
    if (typeof b !== "object" || b === null) return [];
    const { text, items } = b as Record<string, unknown>;
    if (typeof text !== "string") return [];
    return [{ text, items: Array.isArray(items) ? items.filter((i): i is string => typeof i === "string") : [] }];
  });
  return {
    bullets,
    source: v.source,
    discarded: typeof v.discarded === "number" ? v.discarded : 0,
    retried: v.retried === true,
    model: typeof v.model === "string" ? v.model : null,
    generated_at: typeof v.generated_at === "string" ? v.generated_at : "",
  };
}

/** Os itens que o resumo nomeia e que NAO estao no roadmap (deve ser vazio:
 * a API ja conferiu; a tela confere de novo antes de mostrar). */
export function unknownItems(summary: Summary, view: RoadmapView): string[] {
  const titles = new Set(view.columns.flatMap((c) => c.cards.map((card) => card.title)));
  return [...new Set(summary.bullets.flatMap((b) => b.items))].filter((t) => !titles.has(t));
}

export const KIND_LABEL: Record<RiskKind, string> = {
  risk: "Risk",
  blocker: "Blocker",
  decision: "Pending decision",
};

export function statusLabel(kind: RiskKind, status: RiskStatus): string {
  if (status === "open") return kind === "decision" ? "Pending" : "Open";
  return kind === "decision" ? "Decided" : "Closed";
}

export const openRisks = (risks: Risk[]) => risks.filter((r) => r.status === "open");

// --- Formulario do risco -----------------------------------------------------

export const MAX_RISK_TITLE_CHARS = 200;
export const MAX_OWNER_CHARS = 80;
export const MAX_NOTE_CHARS = 500;

export type RiskForm = { kind: RiskKind; title: string; owner: string; item_id: string; note: string };
export const EMPTY_RISK: RiskForm = { kind: "risk", title: "", owner: "", item_id: "", note: "" };

const squash = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

/** O corpo do POST/PATCH do risco, ou a mensagem de erro. */
export function riskBody(form: RiskForm): Record<string, string | null> | string {
  const title = squash(form.title);
  if (!title) return "Describe the risk, blocker or decision.";
  if (title.length > MAX_RISK_TITLE_CHARS) return `Keep it under ${MAX_RISK_TITLE_CHARS} characters.`;
  const owner = squash(form.owner);
  if (owner.length > MAX_OWNER_CHARS) return `Keep the owner under ${MAX_OWNER_CHARS} characters.`;
  if (form.note.trim().length > MAX_NOTE_CHARS) return `Keep the note under ${MAX_NOTE_CHARS} characters.`;
  return { kind: form.kind, title, owner: owner || null, item_id: form.item_id || null, note: form.note.trim() };
}

export function riskFormOf(r: Risk): RiskForm {
  return { kind: r.kind, title: r.title, owner: r.owner ?? "", item_id: r.item_id ?? "", note: r.note };
}

// --- Visao do time ------------------------------------------------------------

/** A evidencia de um cartao em linhas curtas (vazio: nada ligado). */
export function evidenceLines(evidence: Evidence): string[] {
  const lines: string[] = [];
  const o = evidence.opportunity;
  if (o) {
    const theme = o.theme_name ? ` — theme “${o.theme_name}”` : "";
    const rows = o.row_count ? `, ${o.row_count} rows` : "";
    const strength = o.strength ? `, ${o.strength} evidence` : "";
    lines.push(`Opportunity “${o.title ?? "untitled"}”${theme}${rows}${strength}`);
  }
  if (evidence.story) lines.push(`Story “${evidence.story}”`);
  if (evidence.feedback_rows) {
    lines.push(`${evidence.feedback_rows} feedback row${evidence.feedback_rows === 1 ? "" : "s"}`);
  }
  if (evidence.other_links) lines.push(`${evidence.other_links} other link${evidence.other_links === 1 ? "" : "s"}`);
  return lines;
}

export const risksFor = (card: Card, risks: Risk[]) => openRisks(risks).filter((r) => r.item_id === card.item_id);

// --- Markdown -------------------------------------------------------------------

const md = (text: string) => text.replace(/([\\`*_[\]#|<>])/g, "\\$1");

function cardLine(card: Card): string {
  const parts = [`**${md(card.title)}**`];
  parts.push(card.objective ? `objective: ${md(card.objective.title)}` : "_not linked to an objective_");
  parts.push(card.metric ? `metric: ${md(card.metric.name)}` : "_no metric_");
  if (card.blocked_by.length) parts.push(card.blocked_by.map((b) => md(b.text)).join("; "));
  return `- ${parts.join(" · ")}`;
}

function decisionLine(d: RecentDecision): string {
  const date = d.created_at.slice(0, 10);
  const reason = d.reason ? ` — “${md(d.reason)}”` : "";
  return `- ${date ? `${date}: ` : ""}**${md(d.item_title)}** ${md(d.text)}${reason}`;
}

/** A visao executiva em Markdown: objetivos (com metricas), Now/Next/Later,
 * riscos abertos, decisoes recentes e, quando gerado, o resumo. */
export function executiveMarkdown(view: RoadmapView, summary: Summary | null, today: string): string {
  const out: string[] = ["# Roadmap — executive view", "", `_${today}_`, ""];
  if (summary && summary.bullets.length) {
    out.push("## Summary", "");
    for (const b of summary.bullets) out.push(`- ${md(b.text)}`);
    out.push(
      "",
      summary.source === "model"
        ? "_Written by AI from the roadmap data; every item it names was checked to exist._"
        : "_Written from the roadmap data (no AI)._",
      "",
    );
  }
  out.push("## Objectives", "");
  if (view.objectives.length === 0) out.push("_No objectives yet._");
  for (const o of view.objectives) {
    out.push(`- **${md(o.title)}**${o.period ? ` (${md(o.period)})` : ""}`);
    for (const m of view.metrics.filter((m) => m.objective_id === o.objective_id)) {
      const values = [m.baseline && `baseline ${m.baseline}`, m.target && `target ${m.target}`].filter(Boolean);
      out.push(`  - ${md(m.name)}${values.length ? ` — ${md(values.join(", "))}` : ""}`);
    }
  }
  out.push("");
  for (const col of view.columns) {
    out.push(`## ${col.label} (${col.cards.length})`, "");
    if (col.cards.length === 0) out.push("_Nothing planned._");
    for (const card of col.cards) out.push(cardLine(card));
    out.push("");
  }
  const open = openRisks(view.risks);
  out.push(`## Risks, blockers and pending decisions (${open.length} open)`, "");
  if (open.length === 0) out.push("_None open._");
  for (const r of open) {
    const owner = r.owner ? `owner: ${md(r.owner)}` : "_no owner_";
    const item = r.item_title ? ` · on **${md(r.item_title)}**` : "";
    out.push(`- ${KIND_LABEL[r.kind]}: ${md(r.title)} · ${owner}${item}`);
  }
  out.push("");
  out.push("## Recent decisions", "");
  if (view.recent_decisions.length === 0) out.push("_No decisions recorded yet._");
  for (const d of view.recent_decisions.slice(0, 5)) out.push(decisionLine(d));
  out.push("");
  return out.join("\n");
}
