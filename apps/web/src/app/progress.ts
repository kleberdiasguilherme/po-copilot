// "You are here" calculado a partir do workspace (F5-S3, US-074). Logica pura,
// sem React e sem imports de valor: o node --test a testa direto.
//
// A API (GET /api/workspaces/{id}/progress) devolve so contagens e os titulos
// dos cartoes de Now que faltam ligar; a regra do proximo passo fica aqui. Sem
// workspace (ou com a API dormindo), o bloco mostra o texto fixo de status.ts.

import type { YouAreHere } from "./status";

export type Progress = {
  documents: number;
  feedback_rows: number;
  stories: number;
  backlog_items: number;
  decisions: number;
  objectives: number;
  metrics: number;
  on_roadmap: number;
  now_items: number;
  now_without_metric: string[];
  now_without_objective: string[];
  now_blocked: string[];
  open_risks: number;
  open_risks_without_owner: number;
};

const NUMBERS = [
  "documents",
  "feedback_rows",
  "stories",
  "backlog_items",
  "decisions",
  "objectives",
  "metrics",
  "on_roadmap",
  "now_items",
  "open_risks",
  "open_risks_without_owner",
] as const;
const LISTS = ["now_without_metric", "now_without_objective", "now_blocked"] as const;

export function parseProgress(value: unknown): Progress | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  if (!NUMBERS.every((k) => typeof v[k] === "number")) return null;
  if (!LISTS.every((k) => Array.isArray(v[k]) && (v[k] as unknown[]).every((t) => typeof t === "string"))) {
    return null;
  }
  return v as unknown as Progress;
}

/** “A”, “B” and “C” — ou “A”, “B”, “C” and 2 more. */
export function nameList(titles: string[], max = 3): string {
  const shown = titles.slice(0, max).map((t) => `“${t}”`);
  const rest = titles.length - shown.length;
  if (rest > 0) return `${shown.join(", ")} and ${rest} more`;
  if (shown.length <= 1) return shown.join("");
  return `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}

const nowItems = (n: number, verb: [string, string]) =>
  n === 1 ? `1 Now item ${verb[0]}` : `${n} Now items ${verb[1]}`;

/** Os passos do workspace, na ordem do fluxo do produto. */
export function workspaceSteps(p: Progress): { label: string; done: boolean }[] {
  const evidence = p.documents + p.feedback_rows + p.stories > 0;
  const placed = p.on_roadmap > 0 && p.now_items > 0;
  const linked = placed && p.now_without_metric.length === 0 && p.now_without_objective.length === 0;
  return [
    { label: "evidence collected", done: evidence },
    { label: "backlog items", done: p.backlog_items > 0 },
    { label: "something in Now", done: placed },
    { label: "Now items linked to an objective and a metric", done: linked },
    { label: "nothing blocked, every open risk owned", done: placed && p.now_blocked.length === 0 && p.open_risks_without_owner === 0 },
  ];
}

type Step = Pick<YouAreHere, "stage" | "nextStep" | "why" | "doneWhen"> & { nextHref: string };

/** O proximo passo recomendado, o primeiro que falta, por prioridade. */
export function nextWorkspaceStep(p: Progress): Step {
  const evidence = p.documents + p.feedback_rows + p.stories;
  if (p.backlog_items === 0 && evidence === 0) {
    return {
      stage: "Your workspace — gather evidence",
      nextStep: "Import feedback, add a document, or generate a user story from a problem you have.",
      nextHref: "/feedback",
      why: "Every later step — the backlog ranking, the roadmap, the executive summary — is only as good as the evidence behind it.",
      doneWhen: "The workspace has feedback rows, a document or a saved story.",
    };
  }
  if (p.backlog_items === 0) {
    return {
      stage: "Your workspace — turn evidence into backlog items",
      nextStep: "Add your first backlog item — or use Add to backlog on a feedback opportunity or a saved story, so the evidence comes along.",
      nextHref: "/backlog",
      why: "The ranking and the roadmap are views of the backlog; nothing can be prioritised until it is there.",
      doneWhen: "The backlog has at least one item with its inputs filled in.",
    };
  }
  if (p.on_roadmap === 0 || p.now_items === 0) {
    return {
      stage: "Your workspace — place the backlog on the roadmap",
      nextStep:
        p.on_roadmap === 0
          ? "Move backlog items into Now, Next or Later on the Roadmap."
          : "Nothing is in Now yet. Move what you are building now into the Now column.",
      nextHref: "/roadmap",
      why: "Now / Next / Later is a view of the backlog: it shows the direction without a separate document to keep in sync.",
      doneWhen: "At least one item is in Now.",
    };
  }
  const noMetric = p.now_without_metric;
  if (noMetric.length > 0) {
    return {
      stage: "Your workspace — link the Now items to outcomes",
      nextStep: `${nowItems(noMetric.length, ["has", "have"])} no metric — ${
        p.metrics === 0 ? "add a metric on the Roadmap, then link it to" : "link a metric to"
      } ${nameList(noMetric)}.`,
      nextHref: "/roadmap",
      why: "Without a metric nobody can tell whether the work in Now moved anything.",
      doneWhen: "Every Now item points to a metric (and an objective).",
    };
  }
  const noObjective = p.now_without_objective;
  if (noObjective.length > 0) {
    return {
      stage: "Your workspace — link the Now items to outcomes",
      nextStep: `${nowItems(noObjective.length, ["is", "are"])} not linked to an objective — ${
        p.objectives === 0 ? "add an objective on the Roadmap, then link it to" : "link an objective to"
      } ${nameList(noObjective)}.`,
      nextHref: "/roadmap",
      why: "A roadmap without objectives is a list of features.",
      doneWhen: "Every Now item points to an objective and a metric.",
    };
  }
  if (p.now_blocked.length > 0) {
    return {
      stage: "Your workspace — unblock Now",
      nextStep: `${nowItems(p.now_blocked.length, ["is", "are"])} blocked by a dependency planned later: ${nameList(
        p.now_blocked,
      )}. Move the dependency earlier, or the item later.`,
      nextHref: "/roadmap",
      why: "An item in Now that waits for something planned later cannot actually start.",
      doneWhen: "No Now item is “blocked by” another item.",
    };
  }
  if (p.open_risks_without_owner > 0) {
    const n = p.open_risks_without_owner;
    return {
      stage: "Your workspace — give every open risk an owner",
      nextStep: `${n === 1 ? "1 open risk, blocker or decision has" : `${n} open risks, blockers or decisions have`} no owner — assign one on the Roadmap.`,
      nextHref: "/roadmap",
      why: "A risk without an owner is a risk nobody is managing.",
      doneWhen: "Every open risk, blocker and pending decision has an owner.",
    };
  }
  return {
    stage: "Your workspace — ready to share",
    nextStep: "Open the executive view on the Roadmap, generate the summary, and download it as Markdown or print it to PDF.",
    nextHref: "/roadmap",
    why: "Every Now item is linked to an objective and a metric and nothing is blocked, so the roadmap can be shown as it is.",
    doneWhen: "The executive view is shared with the people who need it.",
  };
}

/** O bloco com os dados do workspace; o texto fixo do modulo vira "On this page". */
export function liveYouAreHere(base: YouAreHere, p: Progress): YouAreHere {
  const step = nextWorkspaceStep(p);
  const steps = workspaceSteps(p);
  const done = steps.filter((s) => s.done).length;
  return {
    stage: step.stage,
    nextStep: step.nextStep,
    nextHref: step.nextHref,
    why: step.why,
    doneWhen: step.doneWhen,
    onThisPage: base.nextStep,
    progress: { current: done, total: steps.length, label: `${done} of ${steps.length} workspace steps done` },
  };
}
