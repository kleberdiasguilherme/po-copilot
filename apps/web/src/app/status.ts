// Fonte unica do estado do produto que a interface mostra: a navegacao, as
// paginas "planned" e os blocos "You are here". Estatico de proposito (F0,
// US-043). Desde a F5-S3 (US-074), com um workspace, o "You are here" e
// calculado dos dados (progress.ts); o texto daqui e o que vale sem workspace.
//
// Regra (plano, secao 4): nada aqui anuncia como "live" o que nao esta no ar.
// Mudou o estado de um modulo? Mude aqui, no mesmo PR que entrega.

export type ModuleStatus = "live" | "building" | "planned" | "blocked" | "done";

export type Module = {
  slug: string;
  label: string;
  href: string;
  status: ModuleStatus;
  /** Fase do plano de evolucao que entrega o modulo. */
  phase: string;
  /** O que o modulo vai fazer, no futuro enquanto nao estiver no ar. */
  summary: string;
  /** Criterio de pronto, mostrado na pagina "planned". */
  doneWhen: string[];
};

export const STATUS_LABEL: Record<ModuleStatus, string> = {
  live: "Live",
  building: "Building",
  planned: "Planned",
  blocked: "Blocked",
  done: "Done",
};

// Rotas com pagina propria; os demais modulos usam a rota dinamica /[module].
const BUILT_ROUTES = new Set([
  "/",
  "/user-story",
  "/context",
  "/feedback",
  "/backlog",
  "/roadmap",
  "/evals",
  "/workflow",
  "/metrics",
  "/case",
]);

export const MODULES: Module[] = [
  {
    slug: "home",
    label: "Home",
    href: "/",
    status: "live",
    phase: "F0",
    summary: "What PO Copilot does, with a real example, and what to click next.",
    doneWhen: ["A first-time visitor finds the next click without help."],
  },
  {
    slug: "rag-context",
    label: "RAG context",
    // Live desde a F1-S5 (remover, reindexar, registro em rag_queries e a
    // semente de 10 evals medida: docs/evals/2026-12-rag-seed.md).
    href: "/context",
    status: "live",
    phase: "F1",
    summary:
      "Upload product documents to a demo workspace and ask questions answered only from them, with every quote checked against the passage it cites.",
    doneWhen: [
      "An answer quotes the passage it came from.",
      'When nothing relevant exists, it says "not found" instead of inventing.',
      "Documents can be removed and are deleted after the retention period.",
    ],
  },
  {
    slug: "user-stories",
    label: "User stories",
    href: "/user-story",
    status: "live",
    phase: "M1",
    summary:
      "Turns a problem statement into a user story with Gherkin acceptance criteria, a definition of done and edge cases.",
    doneWhen: [
      "Every statement in the story has a source or is marked as an assumption to confirm.",
    ],
  },
  {
    slug: "feedback",
    label: "Feedback",
    // Live desde a F3-S4: importacao e limpeza (S2), temas e oportunidades
    // (S3) e oportunidade -> story com as linhas como fontes (S4).
    href: "/feedback",
    status: "live",
    phase: "F3",
    summary:
      "Imports raw feedback (tickets, NPS comments, reviews), flags duplicates and noise, groups it into themes with checked quotes and opportunities, and turns an opportunity into a user story that cites the original rows.",
    doneWhen: [
      "Every opportunity traces back to the original feedback rows.",
      "An opportunity can become a user story in one step.",
    ],
  },
  {
    slug: "backlog",
    label: "Backlog",
    // Live desde a F4-S4: itens (S1), ranking RICE/WSJF no codigo com
    // sugestao e justificativa conferida (S2), recalculo e sensibilidade no
    // navegador (S3) e a decisao humana registrada com motivo (S4).
    href: "/backlog",
    status: "live",
    phase: "F4",
    summary:
      "Ranks backlog items with RICE or WSJF computed in code, every value tagged with where it came from. The AI can suggest inputs (marked until you confirm) and explain the ranking with numbers checked against the table; you see what would change each position, then approve, change or reject it with a reason that a recalculation never overwrites.",
    doneWhen: [
      "The ranking explains why each item is where it is.",
      "Your override is recorded next to the suggested score.",
    ],
  },
  {
    slug: "roadmap",
    label: "Roadmap",
    // Live desde a F5-S3: objetivos, metricas e Now/Next/Later (S1),
    // dependencias e previa de impacto (S2), riscos, visao executiva com
    // resumo conferido e visao do time (S3).
    href: "/roadmap",
    status: "live",
    phase: "F5",
    summary:
      "A Now / Next / Later view of the backlog: each card links to an objective and a metric and is flagged when it does not, a change shows its impact before you confirm it, and risks have an owner. An executive view (with an AI summary that may only name items that exist) exports to Markdown or PDF.",
    doneWhen: [
      "Every item points to an objective or a metric.",
      "The impact of a change is shown before you confirm it.",
    ],
  },
  {
    slug: "evals",
    label: "Evals",
    // Live desde a F6-S4: dataset e checks (S1), runner e juiz (S2), gate de
    // regressao na CI (S3), pagina /evals e voto negativo que vira caso (S4).
    href: "/evals",
    status: "live",
    phase: "F6",
    summary:
      "Measures each AI module on a fixed synthetic dataset — deterministic checks in CI, a rubric judge for quality — shows the score and its trend per module, and blocks a prompt or model change that has no eval report or regresses. A consented \"not useful\" vote can become a new test case.",
    doneWhen: [
      "A prompt or model change cannot merge without an eval report.",
      "A failure reported by a user becomes a new test case.",
    ],
  },
  {
    slug: "workflow",
    label: "Workflow",
    // Live desde a F7-S1 (US-080, ADR-014): o "Pacote de refinamento", passos
    // fixos com aprovacao humana em cada um. A trilha de auditoria entrou na
    // S2 (US-082); a exportacao para o Linear com confirmacao, na S3 (US-081).
    href: "/workflow",
    status: "live",
    phase: "F7",
    summary:
      "A refinement package in fixed steps — context from your documents, a story with evidence, suggested priority values and a suggested roadmap horizon — that stops at every step for you to approve, edit or discard. The next step uses what you approved, and the model calls, tokens and cost are shown as it runs. Every run keeps an audit trail: sources, model, cost, who approved and what was edited before approving. A finished package can be sent to Linear with your own API key, after a confirmation showing exactly what will be created.",
    doneWhen: [
      "No step starts before you approve, edit or discard the previous one.",
      "Every step that uses AI shows its calls and cost.",
    ],
  },
  {
    slug: "metrics",
    label: "Metrics & costs",
    // Live desde a F8-S1 (US-084): agregados do proprio banco (usage_events).
    href: "/metrics",
    status: "live",
    phase: "F8",
    summary:
      "Cost, quality and usage of the AI features on one page: cost per generation and demo spend this month, latency p50/p95 and time to first token, errors by type, generations per day and returning workspaces, the latest eval score and the useful-vote rate per module, and how many days the demo credit lasts at the current pace. Aggregates only — no text, workspace or key.",
    doneWhen: ["Cost, quality and value are visible on the same dashboard."],
  },
  {
    slug: "case",
    label: "Case",
    // Building desde a F9-S2 (US-092): o case v0, gerado por `python -m
    // case.build` dos ADRs, evals e /metrics. Falta o piloto (F9-S4) e a
    // revisao do Kleber; so entao vira live.
    href: "/case",
    status: "building",
    phase: "F9",
    summary:
      "A draft case study built from the project's records — decisions, evals, metrics and limitations, every number with its source. The pilot results are not yet in it: that section comes after the pilot.",
    doneWhen: [
      "The case cites evidence from the pilot, its limitations and next steps.",
    ],
  },
];

/** Modulos sem pagina propria: viram paginas "planned" em /[module]. */
export function plannedModules(): Module[] {
  return MODULES.filter((item) => !BUILT_ROUTES.has(item.href));
}

export function findPlannedModule(slug: string): Module | undefined {
  return plannedModules().find((item) => item.href === `/${slug}`);
}

export type YouAreHere = {
  stage: string;
  nextStep: string;
  why: string;
  doneWhen: string;
  progress: { current: number; total: number; label: string };
  // F5-S3 (US-074): com um workspace, o bloco e calculado dos dados
  // (progress.ts): o proximo passo tem um link, e o texto fixo do modulo
  // passa para "On this page".
  nextHref?: string;
  onThisPage?: string;
};

const liveCount = MODULES.filter((item) => item.status === "live").length;

// O limite por IP do demo (apps/api/app/config.py, rate_limit_requests;
// ADR-016). O indicador do gerador le o valor ao vivo de /api/quota; este e so
// o texto estatico da home e do "You are here".
export const DEMO_PER_HOUR = 10;

export const YOU_ARE_HERE = {
  home: {
    stage: "Start — see what PO Copilot does",
    nextStep:
      "Try the User Story Generator with one of your own problems. Then add documents or feedback so the next story cites its evidence, and take it to the backlog and the roadmap.",
    why: `${liveCount - 1} modules are live, and the User Story Generator is the fastest way in: a story takes seconds. The free demo is limited; for real use, bring your own Anthropic key.`,
    doneWhen: "You have a story with testable acceptance criteria to review.",
    progress: {
      current: liveCount,
      total: MODULES.length,
      label: `${liveCount} of ${MODULES.length} modules live`,
    },
  },
  userStory: {
    stage: "User stories — describe the problem",
    nextStep:
      "Write the problem in a sentence or two — or start from an example — then generate.",
    why: `The story is only as good as the problem statement behind it. The free demo allows up to ${DEMO_PER_HOUR} generations per hour, shared with document questions; with your own Anthropic key there is no demo limit.`,
    doneWhen:
      "You reviewed the acceptance criteria and copied the story you will use.",
    // Com uma story na tela, o gerador troca para o passo 2
    // (user-story/next-steps.ts, reviewStage).
    progress: { current: 1, total: 2, label: "Step 1 of 2: describe, then review" },
  },
  context: {
    stage: "RAG context — add documents, then ask",
    nextStep:
      "Add one or two synthetic documents (paste or .txt/.md/.csv), then ask a question they answer — and one they don't.",
    why: "Every answer must cite the passage it came from. When nothing relevant is found, you get \"not enough evidence\" instead of an invented answer, and no model call is made.",
    doneWhen:
      "You opened a citation and saw the exact passage, and a question outside your documents came back as not enough evidence.",
    progress: { current: 1, total: 2, label: "Step 1 of 2: add documents, then ask" },
  },
  feedback: {
    stage: "Feedback — import, find themes, then turn an opportunity into a story",
    nextStep:
      "Import a synthetic CSV (or paste one comment per line) and map the text column. Click Generate themes, open a quote to see the original row, then click Create story from opportunity.",
    why: "Themes are only as trustworthy as the rows behind them. Duplicates are grouped and noise is flagged, never deleted; every quote is checked word for word against its row, and the strength of evidence comes from row counts and sources, not from the model. A story made from an opportunity cites those same rows.",
    doneWhen:
      "Every theme shows how many rows back it, a quote you opened to its original row, and a story created from an opportunity that links back to it.",
    progress: { current: 1, total: 2, label: "Step 1 of 2: import, generate themes, create a story" },
  },
  backlog: {
    stage: "Backlog — collect, rank, then decide",
    nextStep:
      "Add items (type, import a CSV, or Add to backlog from feedback or a story) and fill in the inputs or ask the AI to suggest them. Read the ranking, open What changes its position?, then Approve, change or reject each position with a reason.",
    why: "A ranking is only as honest as its inputs. Every value shows where it came from, the order is computed in code, and the decision stays yours: it is logged with its reason, and a recalculation shows the computed position next to it instead of overwriting it.",
    doneWhen:
      "Every position you rely on was approved, changed or rejected by you with a reason, and the decision log shows it.",
    progress: { current: 3, total: 3, label: "Step 3 of 3: rank, explain and decide" },
  },
  roadmap: {
    stage: "Roadmap — set objectives, place and link the backlog, then share",
    nextStep:
      "Add an objective and a metric, drag backlog items into Now, Next or Later and link each card. List the risks with an owner, then open the Executive view to export it.",
    why: "A roadmap without outcomes is a list of features. The roadmap is a view of the backlog, so moving a card changes the item itself — after a preview of what it breaks, confirmed with a reason — and a card with no objective, no metric or a blocking dependency is flagged instead of hidden.",
    doneWhen: "No card in Now is flagged “not linked to an objective”, “no metric” or “blocked by”, and the executive view is shared.",
    progress: { current: 3, total: 3, label: "Step 3 of 3: risks, executive view and team view" },
  },
  workflow: {
    stage: "Workflow — prepare a refinement package, one approved step at a time",
    nextStep:
      "Describe the problem and choose the sources. Then approve, edit or discard each step: the context, the story, the priority values and the horizon.",
    why: "The AI prepares, you decide. It is a fixed sequence, not an agent that picks its own tools, and each step works only from what you approved. On the free demo the whole workflow counts as 1 generation; with your own Anthropic key it is billed to you.",
    doneWhen:
      "The approved story is saved and its backlog item has the values and the horizon you approved.",
    progress: { current: 1, total: 4, label: "Step 1 of 4: Context" },
  },
} satisfies Record<string, YouAreHere>;
