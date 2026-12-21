// Dados e textos da pagina /evolution (correcao de 21/12). O data.json e gerado
// do repo por `python -m case.evolution` e commitado: a pagina nao chama nada
// em runtime. Aqui ficam so os tipos, as contas e os rotulos da tela.

export type Lang = "en" | "pt";
export type Text = Record<Lang, string>;

export type PhaseStatus = "done" | "in_progress";

export type Phase = {
  id: string;
  title: Text;
  chip: Text | null;
  proves: Text;
  status: PhaseStatus;
  sessions: number;
  sessions_done: number;
  first_merge: string | null;
  last_merge: string | null;
  prs: { number: number; title: string; date: string }[];
  result: Text;
  source: string;
};

export type Story = {
  id: string;
  phase: string | null;
  title: string | null;
  pr: number | null;
  date: string | null;
  eval_report: string | null;
};

export type Adr = {
  id: string;
  date: string;
  title: string;
  status: string;
  supersedes: string[];
  superseded_by: string[];
  file: string;
};

export type EvolutionData = {
  built_from: { last_merge: string | null; last_pr: number | null; script: string };
  repo: string;
  sessions: { done: number; total: number };
  pilot_end: string;
  track: string[];
  state: Record<"you_are_here" | "next_step" | "why" | "done_when" | "not_live", Text>;
  modules: { label: string; status: string }[];
  phases: Phase[];
  fixes: { number: number; title: string; date: string }[];
  roadmap: {
    why_order: Text[];
    after_pilot: (Text & { source: string })[];
    note: Text;
  };
  stories: Story[];
  adrs: Adr[];
  eval_reports: { title: string; file: string }[];
};

export const TABS = ["timeline", "roadmap", "backlog", "decisions"] as const;
export type Tab = (typeof TABS)[number];

export const UI: Record<Lang, Record<string, string>> = {
  en: {
    title: "PO Copilot — evolution into an AI Product Manager tool",
    lead: "Not a course: the tool putting into practice what an AI PM needs to master.",
    track: "The track",
    done: "shipped",
    in_progress: "in progress",
    realState: "Real state today",
    liveNow: "Live",
    notLive: "Not live yet",
    youAreHere: "You are here",
    nextStep: "Next step",
    why: "Why",
    doneWhen: "Done when",
    sessionsDone: "sessions done",
    of: "of",
    timeline: "Timeline",
    roadmap: "Roadmap",
    backlog: "Backlog",
    decisions: "Decisions",
    proves: "Proves",
    result: "Measured result",
    source: "source",
    sessions: "sessions",
    prs: "Pull requests",
    fixes: "Corrections between phases",
    whyOrder: "Why this order",
    afterPilot: "After the pilot",
    story: "Story",
    phase: "Phase",
    pr: "PR",
    evalReport: "Eval report",
    report: "report",
    decision: "Decision",
    date: "Date",
    status: "Status",
    supersedes: "supersedes",
    supersededBy: "superseded by",
    builtFrom: "Built from the repository by",
    lastMerge: "last merge",
    language: "Language",
    caseLink: "Read the case study",
    noPr: "no PR",
  },
  pt: {
    title: "PO Copilot — evolução para ferramenta de AI Product Manager",
    lead: "Não é um curso: é a ferramenta pondo em prática o que um AI PM precisa dominar.",
    track: "A trilha",
    done: "entregue",
    in_progress: "em andamento",
    realState: "Estado real hoje",
    liveNow: "No ar",
    notLive: "Ainda não está no ar",
    youAreHere: "Você está aqui",
    nextStep: "Próximo passo",
    why: "Por quê",
    doneWhen: "Pronto quando",
    sessionsDone: "sessões feitas",
    of: "de",
    timeline: "Linha do tempo",
    roadmap: "Roadmap",
    backlog: "Backlog",
    decisions: "Decisões",
    proves: "Prova",
    result: "Resultado medido",
    source: "fonte",
    sessions: "sessões",
    prs: "Pull requests",
    fixes: "Correções entre as fases",
    whyOrder: "Por que esta ordem",
    afterPilot: "Depois do piloto",
    story: "Story",
    phase: "Fase",
    pr: "PR",
    evalReport: "Relatório de eval",
    report: "relatório",
    decision: "Decisão",
    date: "Data",
    status: "Status",
    supersedes: "substitui",
    supersededBy: "substituído por",
    builtFrom: "Montado a partir do repositório por",
    lastMerge: "último merge",
    language: "Idioma",
    caseLink: "Ler o case",
    noPr: "sem PR",
  },
};

export function progress(data: Pick<EvolutionData, "sessions">) {
  const { done, total } = data.sessions;
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;
  return { done, total, percent };
}

export function progressLabel(data: Pick<EvolutionData, "sessions">, lang: Lang): string {
  const { done, total, percent } = progress(data);
  const t = UI[lang];
  return `${done} ${t.of} ${total} ${t.sessionsDone} · ${percent}%`;
}

/** Os chips da trilha, na ordem do data.json, com o estado real da fase. */
export function trackChips(data: Pick<EvolutionData, "track" | "phases">) {
  return data.track.flatMap((id) => {
    const phase = data.phases.find((p) => p.id === id);
    if (!phase || !phase.chip) return [];
    return [{ id, chip: phase.chip, status: phase.status }];
  });
}

export function statusIcon(status: PhaseStatus): string {
  return status === "done" ? "✅" : "🚧";
}

export function phaseAnchor(id: string): string {
  return `phase-${id.toLowerCase()}`;
}

/** Stories que a pagina cita sem PR — deve ser sempre vazio (o gerador recusa). */
export function storiesWithoutPr(data: Pick<EvolutionData, "stories">): string[] {
  return data.stories.filter((s) => !s.pr).map((s) => s.id);
}

export function prUrl(repo: string, n: number): string {
  return `${repo}/pull/${n}`;
}

export function fileUrl(repo: string, file: string): string {
  return `${repo}/blob/main/${file}`;
}

/** "2026-12-17" ou "2026-12-17 → 2026-12-18". */
export function dateRange(phase: Pick<Phase, "first_merge" | "last_merge">): string {
  const { first_merge: a, last_merge: b } = phase;
  if (!a) return "—";
  return !b || a === b ? a : `${a} → ${b}`;
}
