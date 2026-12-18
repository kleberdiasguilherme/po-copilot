// Tela /context (F1-S4, US-051): workspace anonimo, documentos e pergunta com
// fontes. Logica pura, sem React: o node --test a testa direto.
//
// O par id + token do workspace fica so no localStorage deste navegador (o
// servidor guarda so o hash do token, ADR-011). Perder o par e perder o
// workspace: nao ha recuperacao, de proposito.

import { pilotHeaders } from "../pilot/pilot.ts";
import type { StorageLike } from "../user-story/saved";

export const WORKSPACE_KEY = "po-copilot:workspace:v1";

export type WorkspaceCredentials = { id: string; token: string };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function readWorkspace(storage: StorageLike | null): WorkspaceCredentials | null {
  try {
    const raw = storage?.getItem(WORKSPACE_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as unknown;
    if (typeof value !== "object" || value === null) return null;
    const { id, token } = value as Record<string, unknown>;
    if (typeof id !== "string" || !UUID.test(id)) return null;
    if (typeof token !== "string" || !token) return null;
    return { id, token };
  } catch {
    return null;
  }
}

export function writeWorkspace(
  storage: StorageLike | null,
  credentials: WorkspaceCredentials | null,
): void {
  try {
    if (credentials) storage?.setItem(WORKSPACE_KEY, JSON.stringify(credentials));
    else storage?.removeItem(WORKSPACE_KEY);
  } catch {
    // Bloqueado ou cheio: o workspace vale so ate o reload.
  }
}

export function workspaceHeaders(credentials: WorkspaceCredentials): Record<string, string> {
  // F9-S1: a pilot's invite code goes with every workspace request, so the
  // steps that call no model (saves, decisions) count for the pilot.
  return { "X-Workspace-Token": credentials.token, ...pilotHeaders() };
}

/** Um documento da lista (GET /api/workspaces/{id}/documents). */
export type DocumentItem = {
  document_id: string;
  title: string;
  source_format: string;
  size_bytes: number;
  chunk_count: number;
  created_at: string;
};

export function parseDocuments(value: unknown): DocumentItem[] | null {
  if (typeof value !== "object" || value === null) return null;
  const docs = (value as Record<string, unknown>).documents;
  if (!Array.isArray(docs)) return null;
  const ok = docs.every(
    (d) =>
      typeof d === "object" &&
      d !== null &&
      typeof d.document_id === "string" &&
      typeof d.title === "string" &&
      typeof d.source_format === "string" &&
      typeof d.size_bytes === "number" &&
      typeof d.chunk_count === "number",
  );
  return ok ? (docs as DocumentItem[]) : null;
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
}

const SUPPORTED = [".txt", ".md", ".markdown", ".csv"];

/** O arquivo antes de enviar: o mesmo que a API confere, sem gastar nada. */
export function fileError(name: string, size: number, maxBytes: number): string | null {
  const lower = name.toLowerCase();
  if (!SUPPORTED.some((ext) => lower.endsWith(ext))) {
    return "Only .txt, .md and .csv files are supported. PDF is not supported yet.";
  }
  if (size > maxBytes + 3) return `Documents are limited to ${Math.round(maxBytes / 1024)} KB of text.`;
  if (size === 0) return "The file is empty.";
  return null;
}

// --- Resposta (POST /api/workspaces/{id}/ask) ---------------------------------

export type Passage = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  position: number;
  text: string;
  similarity: number;
  // F8-S2 (US-085): text that looks like an instruction to the AI. Flag only:
  // the passage is shown whole. Older APIs do not send it (treated as false).
  instruction_like?: boolean;
};

export type Citation = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  quote: string;
};

export type NotFoundReason = "no_documents" | "below_threshold" | "model_not_found" | "unverified";

export type AskResponse = {
  // A linha em rag_queries (US-053): o voto aponta para ela. Null se o
  // servidor nao conseguiu registrar a pergunta: a resposta vale, sem voto.
  query_id: string | null;
  not_found: boolean;
  not_found_reason: NotFoundReason | null;
  answer: string;
  citations: Citation[];
  confidence: { level: "low" | "medium" | "high"; reason: string } | null;
  conflicts: { description: string; chunk_ids: string[] }[];
  passages: Passage[];
  citations_removed: number;
  model: string | null;
  mode: "demo" | "byok" | null;
  threshold: number;
  retrieval: string;
  // F8-S2 (US-085): set when a passage sent to the model looks like an instruction.
  instruction_warning?: string | null;
};

// --- Guardrails (F8-S2, US-085) -----------------------------------------------

export const PERSONAL_DATA_CONFIRMATION_CODE = "personal_data_confirmation_required";

export type PersonalDataQuestion = { detail: string; personal_data: Record<string, number> };

/** The 409 "this looks like personal data — index anyway?" of the upload, or null. */
export function personalDataQuestion(status: number, body: unknown): PersonalDataQuestion | null {
  if (status !== 409 || typeof body !== "object" || body === null) return null;
  const v = body as Record<string, unknown>;
  if (v.code !== PERSONAL_DATA_CONFIRMATION_CODE || typeof v.detail !== "string") return null;
  const found = typeof v.personal_data === "object" && v.personal_data !== null ? v.personal_data : {};
  return { detail: v.detail, personal_data: found as Record<string, number> };
}

/** The upload URL, with the confirmation only after the user said "index anyway". */
export function documentsUrl(workspaceId: string, confirmPersonalData: boolean): string {
  const base = `/api/workspaces/${workspaceId}/documents`;
  return confirmPersonalData ? `${base}?confirm_personal_data=true` : base;
}

// --- Controle de dados (F8-S3, US-086) --------------------------------------

export function exportUrl(workspaceId: string): string {
  return `/api/workspaces/${workspaceId}/export`;
}

/** The file name of the download, with the day: one file per export. */
export function exportFileName(now: Date = new Date()): string {
  return `po-copilot-workspace-${now.toISOString().slice(0, 10)}.json`;
}

export const DELETE_CONFIRM_TEXT =
  "Delete this workspace now? Its documents, passages, questions, stories, feedback, backlog, roadmap, workflow runs and audit trail are deleted at once, for good. Download your data first if you want a copy.";

function plural(count: number, label: string): string {
  // "documents" -> "1 document"; "other records" -> "1 other record".
  return count === 1 ? `1 ${label.replace(/s$/, "")}` : `${count} ${label}`;
}

/**
 * The confirmation after DELETE /api/workspaces/{id}: what the server says it
 * removed. A 404 (already gone) or an unexpected body gets a generic line.
 */
export function deletionMessage(status: number, body: unknown): string {
  const browserNote =
    " Stories kept in this browser stay until you delete them on the User Story page.";
  if (status === 404) return `This workspace was already deleted.${browserNote}`;
  const deleted = (body as { deleted?: unknown } | null)?.deleted;
  if (typeof deleted !== "object" || deleted === null) {
    return `Workspace deleted, with everything in it.${browserNote}`;
  }
  const parts = Object.entries(deleted as Record<string, unknown>)
    .filter((entry): entry is [string, number] => typeof entry[1] === "number" && entry[1] > 0)
    .map(([label, count]) => plural(count, label));
  const what = parts.length > 0 ? parts.join(", ") : "it was empty";
  return `Workspace deleted now: ${what}. Nothing of it is left on the server.${browserNote}`;
}

export function parseAnswer(value: unknown): AskResponse | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  const ok =
    (v.query_id === null || v.query_id === undefined || typeof v.query_id === "string") &&
    typeof v.not_found === "boolean" &&
    typeof v.answer === "string" &&
    Array.isArray(v.citations) &&
    Array.isArray(v.conflicts) &&
    Array.isArray(v.passages) &&
    typeof v.citations_removed === "number" &&
    typeof v.threshold === "number" &&
    (v.confidence === null || typeof v.confidence === "object") &&
    v.passages.every(
      (p) => typeof p === "object" && p !== null && typeof p.chunk_id === "string" && typeof p.text === "string",
    ) &&
    v.citations.every(
      (c) => typeof c === "object" && c !== null && typeof c.chunk_id === "string" && typeof c.quote === "string",
    );
  // Uma API antiga (antes da F1-S5) nao manda query_id: vale como null.
  return ok ? ({ ...v, query_id: v.query_id ?? null } as AskResponse) : null;
}

// --- Voto e reindexacao (F1-S5, US-052/053) -----------------------------------

export type QueryVote = "useful" | "not_useful";

export function voteUrl(workspaceId: string, queryId: string): string {
  return `/api/workspaces/${workspaceId}/queries/${queryId}/vote`;
}

export function reindexUrl(workspaceId: string, documentId: string): string {
  return `/api/workspaces/${workspaceId}/documents/${documentId}/reindex`;
}

/** O que a tela diz depois de reindexar (POST .../reindex devolveu 200). */
export function reindexNote(title: string, body: unknown): string {
  const count = (body as { chunk_count?: unknown } | null)?.chunk_count;
  if (typeof count !== "number") return `Reindexed "${title}".`;
  return `Reindexed "${title}" — ${count} passage${count === 1 ? "" : "s"} re-embedded.`;
}

/**
 * O corpo do PUT .../vote. O consentimento (F6-S4, US-079) so vai num voto
 * "not useful" com a caixa marcada; votar de novo sem ela o retira.
 */
export function votePayload(
  vote: QueryVote,
  allowExampleUse = false,
): { vote: QueryVote; allow_example_use?: true } {
  return vote === "not_useful" && allowExampleUse ? { vote, allow_example_use: true } : { vote };
}

export const QUESTION_CONSENT_LABEL =
  "If not useful, allow this question to be used to improve quality";

export const QUESTION_CONSENT_HINT =
  "Off by default. E-mails, phone numbers and CPFs are removed, and a person reviews it before it becomes a test case. Your documents are never used.";

export function voteThanks(vote: QueryVote): string {
  return vote === "useful"
    ? "Thanks — marked as useful."
    : "Thanks — marked as not useful.";
}

/** Por que nao ha resposta, em palavras de quem usa. */
export function notFoundExplanation(answer: AskResponse): string | null {
  switch (answer.not_found_reason) {
    case "no_documents":
      return "This workspace has no documents yet. Add one, then ask again.";
    case "below_threshold":
      return "No passage in your documents is close enough to the question, so the model was not called (no cost). The closest passages are below — closest, not sufficient.";
    case "model_not_found":
      return "The model read the closest passages and found that they do not answer the question.";
    case "unverified":
      return `The model answered, but none of its quotes exist word for word in the cited passages (${answer.citations_removed} removed), so the answer was discarded instead of shown without a source.`;
    default:
      return null;
  }
}

export type Highlight = { before: string; match: string; after: string };

/**
 * Onde a citacao esta no trecho, para destacar ao abrir. Mesma regra da API:
 * espacos colapsados. Sem achar (nao deveria acontecer: a API ja conferiu),
 * devolve o trecho inteiro sem destaque.
 */
export function highlightQuote(text: string, quote: string): Highlight {
  const words = quote
    .trim()
    .replace(/^["'“”‘’]+|["'“”‘’]+$/g, "")
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/['‘’]/g, "['‘’]").replace(/["“”]/g, '["“”]'));
  if (words.length === 0) return { before: text, match: "", after: "" };
  const found = new RegExp(words.join("\\s+")).exec(text);
  if (!found) return { before: text, match: "", after: "" };
  return {
    before: text.slice(0, found.index),
    match: found[0],
    after: text.slice(found.index + found[0].length),
  };
}

export function similarityPercent(similarity: number): string {
  return `${Math.round(Math.max(0, Math.min(1, similarity)) * 100)}%`;
}

/** O trecho citado: o texto que abre ao clicar na citacao. */
export function passageFor(answer: AskResponse, chunkId: string): Passage | undefined {
  return answer.passages.find((p) => p.chunk_id === chunkId);
}
