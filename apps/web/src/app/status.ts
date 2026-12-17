// Fonte unica do estado do produto que a interface mostra: a navegacao, as
// paginas "planned" e os blocos "You are here". Estatico de proposito (F0,
// US-043); na F5 passa a vir dos dados do roadmap.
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
const BUILT_ROUTES = new Set(["/", "/user-story", "/context", "/feedback", "/backlog"]);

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
    // Building desde a F4-S1. A S2 trouxe o ranking (RICE/WSJF no codigo), a
    // sugestao da IA e a justificativa conferida; sensibilidade e decisoes
    // vem na S3 e na S4 (live na S4).
    href: "/backlog",
    status: "building",
    phase: "F4",
    summary:
      "Ranks backlog items with RICE or WSJF computed in code, every value tagged with where it came from. The AI can suggest inputs (marked until you confirm) and explain the ranking with numbers checked against the table. Sensitivity and your recorded decisions are coming next.",
    doneWhen: [
      "The ranking explains why each item is where it is.",
      "Your override is recorded next to the suggested score.",
    ],
  },
  {
    slug: "roadmap",
    label: "Roadmap",
    href: "/roadmap",
    status: "planned",
    phase: "F5",
    summary:
      "Will connect each roadmap item to an objective and a metric, in a Now / Next / Later view.",
    doneWhen: [
      "Every item points to an objective or a metric.",
      "The impact of a change is shown before you confirm it.",
    ],
  },
  {
    slug: "evals",
    label: "Evals",
    href: "/evals",
    status: "planned",
    phase: "F6",
    summary:
      "Will measure the quality of every generated artifact against a fixed dataset.",
    doneWhen: [
      "A prompt or model change cannot merge without an eval report.",
      "A failure reported by a user becomes a new test case.",
    ],
  },
  {
    slug: "metrics",
    label: "Metrics & costs",
    href: "/metrics",
    status: "planned",
    phase: "F8",
    summary:
      "Will show cost, quality and usage of the AI features on one page.",
    doneWhen: ["Cost, quality and value are visible on the same dashboard."],
  },
  {
    slug: "case",
    label: "Case",
    href: "/case",
    status: "planned",
    phase: "F9",
    summary:
      "Will publish a case study built from real pilot usage, with its limitations.",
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
};

const liveCount = MODULES.filter((item) => item.status === "live").length;

export const YOU_ARE_HERE = {
  home: {
    stage: "Start — see what PO Copilot does",
    nextStep: "Try the User Story Generator with one of your own problems.",
    why: "It is the module that is live today, and a story takes seconds. The free demo is limited; for real use, bring your own Anthropic key.",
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
    why: "The story is only as good as the problem statement behind it. The free demo allows a few stories per hour; with your own Anthropic key there is no demo limit.",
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
    stage: "Backlog — collect the items and rank them",
    nextStep:
      "Add items (type, import a CSV, or Add to backlog from feedback or a story), fill in the inputs or ask the AI to suggest them, confirm the suggestions, then read the ranking and click Explain the ranking.",
    why: "A ranking is only as honest as its inputs. Every value shows where it came from — you, an import, or an AI suggestion you still have to confirm — and the order is computed in code, so the AI can explain it but never change it.",
    doneWhen:
      "Each item you want ranked has its inputs confirmed by you, and every position has an explanation whose numbers match the table.",
    progress: { current: 2, total: 3, label: "Step 2 of 3: rank and explain (your decisions come next)" },
  },
} satisfies Record<string, YouAreHere>;
