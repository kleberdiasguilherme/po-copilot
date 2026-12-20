// Contexto e campos opcionais do gerador (F2-S1, US-054). Logica pura, sem
// React: o node --test a testa direto.
//
// A regra: campo vazio nao vai para a API. Sem nenhum campo e sem fonte, o
// corpo do pedido e o mesmo de antes ({ description }), e o modelo recebe so a
// descricao.

import type { WorkspaceCredentials } from "../context/workspace";
import type { StorageLike } from "./saved";

export const OPTIONS_KEY = "po-copilot:user-story:options:v1";

export type OutputLanguage = "" | "en" | "pt-BR";

export type StoryOptions = {
  persona: string;
  platform: string;
  // "" = o padrao do prompt: o idioma da descricao.
  outputLanguage: OutputLanguage;
  constraints: string;
  knownFacts: string;
  targetMetric: string;
};

export const EMPTY_OPTIONS: StoryOptions = {
  persona: "",
  platform: "",
  outputLanguage: "",
  constraints: "",
  knownFacts: "",
  targetMetric: "",
};

// Os mesmos tetos da API (StoryContext).
export const OPTION_LIMITS = {
  persona: 300,
  platform: 300,
  constraints: 1000,
  knownFacts: 2000,
  targetMetric: 300,
} as const;

export type TextOption = keyof typeof OPTION_LIMITS;

export const OPTION_FIELDS: {
  key: TextOption;
  label: string;
  placeholder: string;
  multiline: boolean;
}[] = [
  { key: "persona", label: "Persona", placeholder: "e.g. Support agent handling refunds", multiline: false },
  { key: "platform", label: "Platform", placeholder: "e.g. Web app, desktop only", multiline: false },
  {
    key: "constraints",
    label: "Constraints",
    placeholder: "e.g. No new third-party services; must ship before the March release",
    multiline: true,
  },
  {
    key: "knownFacts",
    label: "Known facts",
    placeholder: "One per line, e.g. 30% of tickets are about refunds",
    multiline: true,
  },
  {
    key: "targetMetric",
    label: "Target metric",
    placeholder: "e.g. Refund tickets drop 30% within 8 weeks",
    multiline: false,
  },
];

export const LANGUAGE_OPTIONS: { value: OutputLanguage; label: string }[] = [
  // O prompt (user_story_v3.md, "Language") escreve no idioma da descricao
  // quando nao ha output_language — nao em ingles (revisao de 20/12).
  { value: "", label: "Default (same as the description)" },
  { value: "en", label: "English" },
  { value: "pt-BR", label: "Português (Brasil)" },
];

/** O objeto `context` da API: so os campos preenchidos, ou undefined. */
export function contextPayload(options: StoryOptions): Record<string, string> | undefined {
  const payload: Record<string, string> = {};
  const map: [TextOption, string][] = [
    ["persona", "persona"],
    ["platform", "platform"],
    ["constraints", "constraints"],
    ["knownFacts", "known_facts"],
    ["targetMetric", "target_metric"],
  ];
  for (const [key, apiName] of map) {
    const value = options[key].trim();
    if (value) payload[apiName] = value;
  }
  if (options.outputLanguage) payload.output_language = options.outputLanguage;
  return Object.keys(payload).length > 0 ? payload : undefined;
}

/** Quantos campos estao preenchidos: vai no titulo do painel recolhido. */
export function filledCount(options: StoryOptions): number {
  const texts = OPTION_FIELDS.filter(({ key }) => options[key].trim()).length;
  return texts + (options.outputLanguage ? 1 : 0);
}

// --- Fontes ------------------------------------------------------------------

export type SourceChoice = {
  use: boolean;
  // true: todos os documentos do workspace, inclusive os que entrarem depois.
  all: boolean;
  documentIds: string[];
};

export const NO_SOURCES: SourceChoice = { use: false, all: true, documentIds: [] };

/** Escolheu usar fontes, mas desmarcou todos os documentos. */
export function sourcesError(choice: SourceChoice): string | null {
  if (choice.use && !choice.all && choice.documentIds.length === 0) {
    return "Pick at least one document, or turn off “Use documents as sources”.";
  }
  return null;
}

/** O objeto `sources` da API, ou undefined quando nao ha fonte. */
export function sourcesPayload(
  workspace: WorkspaceCredentials | null,
  choice: SourceChoice,
): { workspace_id: string; document_ids?: string[] } | undefined {
  if (!workspace || !choice.use || sourcesError(choice)) return undefined;
  if (choice.all) return { workspace_id: workspace.id };
  return { workspace_id: workspace.id, document_ids: [...choice.documentIds] };
}

/** Os documentos escolhidos que ainda existem (um pode ter sido removido). */
export function keepExisting(choice: SourceChoice, existingIds: string[]): SourceChoice {
  const existing = new Set(existingIds);
  return { ...choice, documentIds: choice.documentIds.filter((id) => existing.has(id)) };
}

export function toggleDocument(choice: SourceChoice, documentId: string): SourceChoice {
  const has = choice.documentIds.includes(documentId);
  return {
    ...choice,
    all: false,
    documentIds: has
      ? choice.documentIds.filter((id) => id !== documentId)
      : [...choice.documentIds, documentId],
  };
}

/**
 * O objeto `sources` de uma story criada a partir de uma oportunidade (F3-S4):
 * as linhas do tema sempre, e os documentos so se o PO marcou alguns. Com a
 * oportunidade, "todos os documentos" nao vai: a API so busca nos marcados.
 */
export function opportunitySourcesPayload(
  workspace: WorkspaceCredentials,
  opportunityId: string,
  choice: SourceChoice,
): { workspace_id: string; opportunity_id: string; document_ids?: string[] } {
  const documents =
    choice.use && !choice.all && choice.documentIds.length > 0
      ? { document_ids: [...choice.documentIds] }
      : {};
  return { workspace_id: workspace.id, opportunity_id: opportunityId, ...documents };
}

/**
 * O corpo do POST: sem contexto nem fonte, exatamente { description }. Com
 * `opportunityId` (F3-S4), as linhas de feedback da oportunidade vao como fontes.
 */
export function requestBody(
  description: string,
  options: StoryOptions,
  workspace: WorkspaceCredentials | null,
  choice: SourceChoice,
  opportunityId: string | null = null,
): Record<string, unknown> {
  const body: Record<string, unknown> = { description };
  const context = contextPayload(options);
  if (context) body.context = context;
  const sources =
    workspace && opportunityId
      ? opportunitySourcesPayload(workspace, opportunityId, choice)
      : sourcesPayload(workspace, choice);
  if (sources) body.sources = sources;
  return body;
}

// --- O que voltou no `done` ----------------------------------------------------

export type StorySource = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  position: number;
  text: string;
  similarity: number;
  // F3-S4: "feedback" e uma linha de feedback de uma oportunidade (chunk_id e o
  // id da linha, document_id o do tema). Ausente nas stories de antes: documento.
  kind?: "document" | "feedback";
};

/** `sources` do evento done: lista (pode ser vazia) ou null (nao pediu). */
export function parseStorySources(value: unknown): StorySource[] | null {
  if (!Array.isArray(value)) return null;
  const ok = value.every(
    (s) =>
      typeof s === "object" &&
      s !== null &&
      typeof s.chunk_id === "string" &&
      typeof s.document_title === "string" &&
      typeof s.text === "string" &&
      typeof s.similarity === "number",
  );
  return ok ? (value as StorySource[]) : null;
}

/** Uma frase sobre as fontes da story na tela. Null sem fontes pedidas. */
export function sourcesNote(sources: StorySource[] | null | undefined): string | null {
  if (sources === null || sources === undefined) return null;
  if (sources.length === 0) {
    return "No passage in the selected documents was close enough to the description, so the story was written from the description alone.";
  }
  const feedback = sources.filter((s) => s.kind === "feedback");
  const documents = sources.filter((s) => s.kind !== "feedback");
  const parts: string[] = [];
  if (feedback.length > 0) {
    parts.push(`${feedback.length} customer feedback row${feedback.length === 1 ? "" : "s"}`);
  }
  if (documents.length > 0) {
    const titles = [...new Set(documents.map((s) => s.document_title))];
    const passages = `${documents.length} passage${documents.length === 1 ? "" : "s"}`;
    parts.push(`${passages} from: ${titles.join(", ")}`);
  }
  return `Written with ${parts.join(" and ")}.`;
}

// --- Guardar no navegador -------------------------------------------------------

export function readOptions(storage: StorageLike | null): StoryOptions {
  try {
    const raw = storage?.getItem(OPTIONS_KEY);
    if (!raw) return EMPTY_OPTIONS;
    const value = JSON.parse(raw) as Record<string, unknown>;
    if (typeof value !== "object" || value === null) return EMPTY_OPTIONS;
    const text = (key: TextOption) =>
      typeof value[key] === "string" ? (value[key] as string).slice(0, OPTION_LIMITS[key]) : "";
    const language = LANGUAGE_OPTIONS.some((o) => o.value === value.outputLanguage)
      ? (value.outputLanguage as OutputLanguage)
      : "";
    return {
      persona: text("persona"),
      platform: text("platform"),
      outputLanguage: language,
      constraints: text("constraints"),
      knownFacts: text("knownFacts"),
      targetMetric: text("targetMetric"),
    };
  } catch {
    return EMPTY_OPTIONS;
  }
}

export function writeOptions(storage: StorageLike | null, options: StoryOptions): void {
  try {
    if (filledCount(options) === 0) storage?.removeItem(OPTIONS_KEY);
    else storage?.setItem(OPTIONS_KEY, JSON.stringify(options));
  } catch {
    // Bloqueado ou cheio: os campos valem so ate o reload.
  }
}
