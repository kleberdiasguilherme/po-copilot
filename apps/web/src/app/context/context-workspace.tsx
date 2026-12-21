"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { loadSample, SAMPLE_BUTTON, SAMPLE_DOCUMENT, sampleLoadedNote } from "../samples";
import { YOU_ARE_HERE } from "../status";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import {
  browserSessionStorage,
  byokHeaders,
  modelLabel,
  readByok,
  usingOwnKey,
  type ByokSettings,
} from "../user-story/byok";
import { browserStorage } from "../user-story/saved";
import { McpConnect } from "./mcp-connect";
import {
  DELETE_CONFIRM_TEXT,
  deletionMessage,
  exportFileName,
  exportUrl,
  fileError,
  formatSize,
  documentsUrl,
  highlightQuote,
  notFoundExplanation,
  parseAnswer,
  personalDataQuestion,
  parseDocuments,
  passageFor,
  readWorkspace,
  reindexNote,
  reindexUrl,
  similarityPercent,
  QUESTION_CONSENT_HINT,
  QUESTION_CONSENT_LABEL,
  votePayload,
  voteThanks,
  voteUrl,
  workspaceHeaders,
  writeWorkspace,
  type AskResponse,
  type DocumentItem,
  type Passage,
  type QueryVote,
  type WorkspaceCredentials,
} from "./workspace";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

// Os mesmos numeros da API (ADR-011); a resposta do upload os repete.
const MAX_DOCUMENT_BYTES = 100 * 1024;
const MAX_DOCUMENTS = 10;
const NOTICE =
  "Demo workspace — do not upload confidential data. Deleted after 7 days of inactivity.";

const EXPIRED_MESSAGE =
  "Your workspace was not found: it was deleted after 7 days without use, or from another tab. Start a new one.";

type Busy =
  | null
  | "waking"
  | "workspace"
  | "export"
  | "upload"
  | "ask"
  | "vote"
  | `delete:${string}`
  | `reindex:${string}`;

type ApiResult = { status: number; body: unknown };

async function call(path: string, init: RequestInit = {}): Promise<ApiResult> {
  const response = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
  markAwake();
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  return { status: response.status, body };
}

function detail(result: ApiResult, fallback: string): string {
  const value = (result.body as { detail?: unknown } | null)?.detail;
  return typeof value === "string" ? value : fallback;
}

const BUTTON =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-black px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white";
const SECONDARY =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white";
const FIELD =
  "w-full rounded-lg border border-black/15 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-black disabled:opacity-60 dark:border-white/20 dark:bg-black dark:focus-visible:outline-white";

export function ContextWorkspace() {
  const [credentials, setCredentials] = useState<WorkspaceCredentials | null>(null);
  const [restored, setRestored] = useState(false);
  const [documents, setDocuments] = useState<DocumentItem[] | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  // F8-S3 (US-086): the confirmation of what "Delete this workspace now" removed.
  const [notice, setNotice] = useState<string | null>(null);
  const [byok, setByok] = useState<ByokSettings | null>(null);

  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploadNote, setUploadNote] = useState<string | null>(null);
  const [personalWarning, setPersonalWarning] = useState<string | null>(null);
  // F8-S2 (US-085): "this looks like personal data — index anyway?" (nothing stored yet).
  const [personalQuestion, setPersonalQuestion] = useState<string | null>(null);
  const [instructionWarning, setInstructionWarning] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const [question, setQuestion] = useState("");
  const [askedQuestion, setAskedQuestion] = useState("");
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const [openChunk, setOpenChunk] = useState<string | null>(null);
  const [vote, setVote] = useState<QueryVote | null>(null);
  // F6-S4 (US-079): desmarcada por padrao; so vale num voto "not useful".
  const [allowExample, setAllowExample] = useState(false);

  // O storage so existe no navegador: a leitura espera a montagem.
  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- sincroniza com o
       localStorage, um sistema externo que so existe depois da montagem */
    setCredentials(readWorkspace(browserStorage()));
    setByok(readByok(browserSessionStorage(), browserStorage()));
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  async function ensureAwake(): Promise<boolean> {
    if (!API_URL) return false;
    const awake = await wakeApi(API_URL, { onSlow: () => setBusy("waking") });
    if (!awake) {
      setError(
        "The demo server did not wake up in time. The free tier can take a minute or two — try again shortly.",
      );
    }
    return awake;
  }

  function forget(message: string | null) {
    writeWorkspace(browserStorage(), null);
    setCredentials(null);
    setDocuments(null);
    setAnswer(null);
    setError(message);
  }

  async function loadDocuments(creds: WorkspaceCredentials) {
    const result = await call(`/api/workspaces/${creds.id}/documents`, {
      headers: workspaceHeaders(creds),
    });
    if (result.status === 404) return forget(EXPIRED_MESSAGE);
    const docs = result.status === 200 ? parseDocuments(result.body) : null;
    if (!docs) return setError(detail(result, "Could not load your documents. Try again."));
    setDocuments(docs);
  }

  // Com um workspace salvo, a lista carrega na montagem (e acorda o servidor).
  useEffect(() => {
    if (!restored || !credentials || documents !== null || !API_URL) return;
    let cancelled = false;
    void (async () => {
      setBusy("waking");
      try {
        if (!(await ensureAwake()) || cancelled) return;
        await loadDocuments(credentials);
      } catch {
        if (!cancelled) setError("Could not reach the API. Try again in a moment.");
      } finally {
        if (!cancelled) setBusy(null);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- so na montagem e ao trocar de workspace
  }, [restored, credentials]);

  async function run(kind: Busy, task: () => Promise<void>) {
    if (busy) return;
    setError(null);
    setNotice(null);
    setBusy(kind);
    try {
      if (!(await ensureAwake())) return;
      setBusy(kind);
      await task();
    } catch {
      setError("Could not reach the API. Try again in a moment.");
    } finally {
      setBusy(null);
    }
  }

  function startWorkspace() {
    void run("workspace", async () => {
      const result = await call("/api/workspaces", { method: "POST" });
      const body = result.body as { workspace_id?: unknown; workspace_token?: unknown } | null;
      if (
        result.status !== 201 ||
        typeof body?.workspace_id !== "string" ||
        typeof body.workspace_token !== "string"
      ) {
        setError(detail(result, "Could not create a workspace. Try again."));
        return;
      }
      const creds = { id: body.workspace_id, token: body.workspace_token };
      writeWorkspace(browserStorage(), creds);
      setDocuments([]);
      setCredentials(creds);
    });
  }

  // F8-S3 (US-086): apaga na hora, e a tela diz o que o servidor removeu.
  function deleteWorkspace() {
    if (!credentials) return;
    if (!window.confirm(DELETE_CONFIRM_TEXT)) return;
    void run("workspace", async () => {
      const result = await call(`/api/workspaces/${credentials.id}`, {
        method: "DELETE",
        headers: workspaceHeaders(credentials),
      });
      if (result.status === 200 || result.status === 204 || result.status === 404) {
        forget(null);
        setNotice(deletionMessage(result.status, result.body));
      } else {
        setError(detail(result, "Could not delete the workspace. Try again."));
      }
    });
  }

  // F8-S3 (US-086): tudo do workspace num arquivo JSON, antes de apagar.
  function downloadWorkspace() {
    if (!credentials) return;
    void run("export", async () => {
      const response = await fetch(`${API_URL}${exportUrl(credentials.id)}`, {
        cache: "no-store",
        headers: workspaceHeaders(credentials),
      });
      markAwake();
      if (response.status === 404) return forget(EXPIRED_MESSAGE);
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        setError(detail({ status: response.status, body }, "Could not export the workspace. Try again."));
        return;
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = exportFileName();
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    });
  }

  async function fillWithSample() {
    setError(null);
    try {
      const sampleText = await loadSample(SAMPLE_DOCUMENT);
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      setTitle(SAMPLE_DOCUMENT.title);
      setText(sampleText);
      setUploadNote(sampleLoadedNote(SAMPLE_DOCUMENT, "Add document"));
    } catch {
      setError("Could not load the sample. Try again.");
    }
  }

  function addDocument(event: FormEvent) {
    event.preventDefault();
    upload(false);
  }

  function upload(confirmPersonalData: boolean) {
    if (!credentials) return;
    setUploadNote(null);
    setPersonalWarning(null);
    setInstructionWarning(null);
    setPersonalQuestion(null);
    if (file) {
      const problem = fileError(file.name, file.size, MAX_DOCUMENT_BYTES);
      if (problem) return setError(problem);
    } else if (!title.trim() || !text.trim()) {
      return setError("Give the document a title and paste its text, or choose a file.");
    } else if (new TextEncoder().encode(text).length > MAX_DOCUMENT_BYTES) {
      return setError("Documents are limited to 100 KB of text.");
    }
    void run("upload", async () => {
      let init: RequestInit;
      if (file) {
        const form = new FormData();
        form.append("file", file);
        if (title.trim()) form.append("title", title.trim());
        init = { method: "POST", body: form, headers: workspaceHeaders(credentials) };
      } else {
        init = {
          method: "POST",
          body: JSON.stringify({ title: title.trim(), text }),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        };
      }
      const result = await call(documentsUrl(credentials.id, confirmPersonalData), init);
      if (result.status === 404) return forget(EXPIRED_MESSAGE);
      const question = personalDataQuestion(result.status, result.body);
      if (question) {
        // Nothing was stored: ask, and keep the title, text and file for the retry.
        setPersonalQuestion(question.detail);
        return;
      }
      if (result.status !== 201) {
        setError(detail(result, "Could not add the document. Try again."));
        return;
      }
      const body = result.body as {
        title?: string;
        chunk_count?: number;
        personal_data_warning?: string | null;
        instruction_like_warning?: string | null;
      };
      setUploadNote(
        `Added "${body.title ?? "document"}" — ${body.chunk_count ?? "?"} passage${body.chunk_count === 1 ? "" : "s"} indexed.`,
      );
      setPersonalWarning(body.personal_data_warning ?? null);
      setInstructionWarning(body.instruction_like_warning ?? null);
      setTitle("");
      setText("");
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      await loadDocuments(credentials);
    });
  }

  function removeDocument(doc: DocumentItem) {
    if (!credentials) return;
    void run(`delete:${doc.document_id}`, async () => {
      const result = await call(
        `/api/workspaces/${credentials.id}/documents/${doc.document_id}`,
        { method: "DELETE", headers: workspaceHeaders(credentials) },
      );
      if (result.status !== 204 && result.status !== 404) {
        setError(detail(result, "Could not remove the document. Try again."));
        return;
      }
      // Uma resposta antiga pode citar o documento removido: some junto.
      if (answer?.passages.some((p) => p.document_id === doc.document_id)) setAnswer(null);
      await loadDocuments(credentials);
    });
  }

  function reindexDocument(doc: DocumentItem) {
    if (!credentials) return;
    setUploadNote(null);
    void run(`reindex:${doc.document_id}`, async () => {
      const result = await call(reindexUrl(credentials.id, doc.document_id), {
        method: "POST",
        headers: workspaceHeaders(credentials),
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") {
        return forget(EXPIRED_MESSAGE);
      }
      if (result.status !== 200) {
        setError(detail(result, "Could not reindex the document. Try again."));
        return;
      }
      setUploadNote(reindexNote(doc.title, result.body));
      // Os trechos ganharam ids novos: a resposta na tela aponta para os antigos.
      if (answer?.passages.some((p) => p.document_id === doc.document_id)) setAnswer(null);
      await loadDocuments(credentials);
    });
  }

  function sendVote(value: QueryVote) {
    if (!credentials || !answer?.query_id) return;
    const queryId = answer.query_id;
    void run("vote", async () => {
      const result = await call(voteUrl(credentials.id, queryId), {
        method: "PUT",
        body: JSON.stringify(votePayload(value, allowExample)),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status !== 204) {
        setError(detail(result, "Could not record the vote. Try again."));
        return;
      }
      setVote(value);
    });
  }

  function ask(event: FormEvent) {
    event.preventDefault();
    if (!credentials) return;
    const q = question.trim();
    if (q.length < 3) return setError("Write a question of at least 3 characters.");
    // A chave pode ter mudado na aba do gerador: le de novo a cada pergunta.
    const settings = readByok(browserSessionStorage(), browserStorage());
    setByok(settings);
    void run("ask", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/ask`, {
        method: "POST",
        body: JSON.stringify({ question: q }),
        headers: {
          ...workspaceHeaders(credentials),
          ...byokHeaders(settings),
          "Content-Type": "application/json",
        },
      });
      if (result.status === 404) return forget(EXPIRED_MESSAGE);
      const parsed = result.status === 200 ? parseAnswer(result.body) : null;
      if (!parsed) {
        setError(detail(result, "Could not get an answer. Try again."));
        return;
      }
      setAskedQuestion(q);
      setAnswer(parsed);
      setOpenChunk(null);
      setVote(null);
      setAllowExample(false);
    });
  }

  const docCount = documents?.length ?? 0;
  const full = docCount >= MAX_DOCUMENTS;
  const statusText =
    busy === "waking"
      ? "Starting the demo server (free hosting sleeps when idle) — usually under a minute…"
      : busy === "upload"
        ? "Splitting the document into passages and indexing them…"
        : busy === "ask"
          ? "Searching your documents…"
          : busy?.startsWith("reindex:")
            ? "Splitting the document again and re-embedding its passages…"
            : null;

  return (
    <div>
      <YouAreHere data={YOU_ARE_HERE.context} />

      <h1 className="mt-8 text-3xl font-semibold tracking-tight text-balance sm:text-4xl">
        RAG context
      </h1>
      <p className="mt-4 max-w-2xl text-base leading-relaxed text-black/70 text-pretty dark:text-white/70">
        Add product documents, then ask questions answered only from them. Every quote in an
        answer is checked word for word against the passage it cites; when no passage is close
        enough, you get &ldquo;not enough evidence&rdquo; and no model is called. Retrieval is
        semantic search (Voyage embeddings + pgvector).
      </p>

      {!API_URL && (
        <p className="mt-6 rounded-lg border border-amber-500/40 bg-amber-500/10 p-4 text-sm">
          This build has no API configured (NEXT_PUBLIC_API_URL), so the workspace is disabled.
        </p>
      )}

      <p
        role="note"
        className="mt-6 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-black/80 dark:text-white/80"
      >
        {NOTICE} Use synthetic documents only.
      </p>

      {notice && (
        <p role="status" className="mt-4 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm">
          {error}
        </p>
      )}
      <p aria-live="polite" className="mt-2 min-h-5 text-sm text-black/60 dark:text-white/60">
        {statusText}
      </p>

      {restored && !credentials && (
        <section className="mt-4 rounded-xl border border-black/10 p-5 dark:border-white/15">
          <h2 className="text-lg font-medium">Start a demo workspace</h2>
          <p className="mt-2 text-sm text-black/70 dark:text-white/70">
            No login: the server gives this browser a workspace id and a secret token, kept in
            this browser&apos;s local storage. Up to {MAX_DOCUMENTS} documents of 100 KB
            (.txt, .md, .csv or pasted text). Clearing the browser data loses the workspace.
          </p>
          <button
            type="button"
            className={`${BUTTON} mt-4`}
            disabled={!API_URL || busy !== null}
            onClick={startWorkspace}
          >
            {busy === "workspace" ? "Creating…" : "Start a workspace"}
          </button>
        </section>
      )}

      {credentials && (
        <>
          <section aria-labelledby="docs-heading" className="mt-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id="docs-heading" className="text-lg font-medium">
                Documents{" "}
                <span className="text-sm font-normal text-black/50 dark:text-white/50">
                  {docCount} of {MAX_DOCUMENTS}
                </span>
              </h2>
              <div className="flex flex-wrap items-baseline gap-3 text-sm">
                <button
                  type="button"
                  className="text-black/60 underline underline-offset-2 hover:text-black dark:text-white/60 dark:hover:text-white"
                  disabled={busy !== null}
                  onClick={downloadWorkspace}
                >
                  {busy === "export" ? "Preparing the file…" : "Download my data (JSON)"}
                </button>
                <button
                  type="button"
                  className="text-red-700 underline underline-offset-2 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300"
                  disabled={busy !== null}
                  onClick={deleteWorkspace}
                >
                  Delete this workspace now
                </button>
                <Link
                  href="/privacy"
                  className="text-black/60 underline underline-offset-2 hover:text-black dark:text-white/60 dark:hover:text-white"
                >
                  What is stored?
                </Link>
              </div>
            </div>
            {documents === null ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">Loading…</p>
            ) : documents.length === 0 ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">
                No documents yet. Add one below.
              </p>
            ) : (
              <ul className="mt-3 divide-y divide-black/10 rounded-xl border border-black/10 dark:divide-white/15 dark:border-white/15">
                {documents.map((doc) => (
                  <li key={doc.document_id} className="flex items-center justify-between gap-3 px-4 py-3">
                    <div className="min-w-0">
                      <p className="truncate font-medium">{doc.title}</p>
                      <p className="text-xs text-black/50 dark:text-white/50">
                        {doc.source_format} · {formatSize(doc.size_bytes)} · {doc.chunk_count}{" "}
                        passage{doc.chunk_count === 1 ? "" : "s"}
                      </p>
                    </div>
                    <div className="flex shrink-0 flex-wrap justify-end gap-2">
                      <button
                        type="button"
                        className={SECONDARY}
                        disabled={busy !== null}
                        onClick={() => reindexDocument(doc)}
                        aria-label={`Reindex ${doc.title}`}
                        title="Split the document into passages again and re-embed them"
                      >
                        {busy === `reindex:${doc.document_id}` ? "Reindexing…" : "Reindex"}
                      </button>
                      <button
                        type="button"
                        className={SECONDARY}
                        disabled={busy !== null}
                        onClick={() => removeDocument(doc)}
                        aria-label={`Remove ${doc.title}`}
                      >
                        {busy === `delete:${doc.document_id}` ? "Removing…" : "Remove"}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {API_URL && <McpConnect apiUrl={API_URL} credentials={credentials} />}

          <section aria-labelledby="add-heading" className="mt-8">
            <h2 id="add-heading" className="text-lg font-medium">
              Add a document
            </h2>
            {full ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">
                This workspace has the maximum of {MAX_DOCUMENTS} documents. Remove one to add
                another.
              </p>
            ) : (
              <form onSubmit={addDocument} className="mt-3 space-y-3">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <button
                    type="button"
                    className="rounded-lg border border-black/15 px-3 py-1.5 text-sm hover:bg-black/5 disabled:opacity-60 dark:border-white/20 dark:hover:bg-white/10"
                    disabled={busy !== null}
                    onClick={() => void fillWithSample()}
                  >
                    {SAMPLE_BUTTON}
                  </button>
                  <span className="text-black/60 dark:text-white/60">
                    Synthetic: an invented subscription policy. Loading it calls no AI model.
                  </span>
                </div>
                <label className="block text-sm">
                  <span className="text-black/70 dark:text-white/70">Title</span>
                  <input
                    className={`${FIELD} mt-1`}
                    value={title}
                    maxLength={200}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Refund policy (optional for a file: the file name is used)"
                    disabled={busy !== null}
                  />
                </label>
                <label className="block text-sm">
                  <span className="text-black/70 dark:text-white/70">Paste the text</span>
                  <textarea
                    className={`${FIELD} mt-1 min-h-32`}
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    placeholder="Customers can ask for a refund within 30 days of delivery…"
                    disabled={busy !== null || file !== null}
                  />
                </label>
                <label className="block text-sm">
                  <span className="text-black/70 dark:text-white/70">
                    …or choose a file (.txt, .md, .csv — up to 100 KB)
                  </span>
                  <input
                    ref={fileRef}
                    type="file"
                    accept=".txt,.md,.markdown,.csv,text/plain,text/markdown,text/csv"
                    className="mt-1 block text-sm"
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                    disabled={busy !== null}
                  />
                </label>
                <button type="submit" className={BUTTON} disabled={!API_URL || busy !== null}>
                  {busy === "upload" ? "Adding…" : "Add document"}
                </button>
              </form>
            )}
            {uploadNote && <p className="mt-3 text-sm text-emerald-700 dark:text-emerald-400">{uploadNote}</p>}
            {personalQuestion && (
              <div
                role="alertdialog"
                aria-label="Personal data found"
                className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm"
              >
                <p className="font-medium">Personal data found — nothing stored yet</p>
                <p className="mt-1">{personalQuestion}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button type="button" className={SECONDARY} disabled={busy !== null} onClick={() => upload(true)}>
                    Index anyway
                  </button>
                  <button
                    type="button"
                    className={SECONDARY}
                    disabled={busy !== null}
                    onClick={() => setPersonalQuestion(null)}
                  >
                    Cancel and edit the text
                  </button>
                </div>
              </div>
            )}
            {personalWarning && (
              <p role="alert" className="mt-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
                {personalWarning}
              </p>
            )}
            {instructionWarning && (
              <p role="alert" className="mt-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
                {instructionWarning}
              </p>
            )}
          </section>

          <section aria-labelledby="ask-heading" className="mt-10">
            <h2 id="ask-heading" className="text-lg font-medium">
              Ask your documents
            </h2>
            <p className="mt-1 text-xs text-black/60 dark:text-white/60">
              {byok && usingOwnKey(byok)
                ? `Answers use your Anthropic key (${modelLabel(byok.model || "claude-haiku-5-5")}), set on the User Story page.`
                : "Answers use the free demo, which shares its hourly limit with the User Story Generator. Questions with no close passage are free. "}
              {!(byok && usingOwnKey(byok)) && (
                <Link href="/user-story" className="underline underline-offset-2">
                  Use your own key
                </Link>
              )}
            </p>
            <form onSubmit={ask} className="mt-3 flex flex-col gap-3 sm:flex-row">
              <input
                className={FIELD}
                value={question}
                maxLength={500}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="What is the refund window?"
                aria-label="Question"
                disabled={busy !== null}
              />
              <button type="submit" className={`${BUTTON} shrink-0`} disabled={!API_URL || busy !== null}>
                {busy === "ask" ? "Asking…" : "Ask"}
              </button>
            </form>

            {answer && (
              <AnswerView
                question={askedQuestion}
                answer={answer}
                openChunk={openChunk}
                onToggle={(id) => setOpenChunk((current) => (current === id ? null : id))}
              />
            )}
            {answer?.query_id && (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
                <span className="text-black/60 dark:text-white/60">Was this answer useful?</span>
                {(["useful", "not_useful"] as const).map((value) => (
                  <button
                    key={value}
                    type="button"
                    className={`${SECONDARY} ${vote === value ? "bg-black/5 dark:bg-white/10" : ""}`}
                    aria-pressed={vote === value}
                    disabled={busy !== null}
                    onClick={() => sendVote(value)}
                  >
                    {value === "useful" ? "Useful" : "Not useful"}
                  </button>
                ))}
                {vote && (
                  <span role="status" className="text-black/60 dark:text-white/60">
                    {voteThanks(vote)}
                  </span>
                )}
                <label className="flex w-full items-start gap-1.5 text-xs text-black/60 dark:text-white/60">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={allowExample}
                    disabled={busy !== null}
                    onChange={(event) => setAllowExample(event.target.checked)}
                  />
                  <span>
                    {QUESTION_CONSENT_LABEL}. {QUESTION_CONSENT_HINT}
                  </span>
                </label>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}

const CONFIDENCE_STYLE = {
  high: "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300",
  medium: "bg-amber-500/15 text-amber-800 dark:text-amber-300",
  low: "bg-red-500/15 text-red-800 dark:text-red-300",
};

function AnswerView({
  question,
  answer,
  openChunk,
  onToggle,
}: {
  question: string;
  answer: AskResponse;
  openChunk: string | null;
  onToggle: (chunkId: string) => void;
}) {
  const explanation = notFoundExplanation(answer);
  const openPassage = openChunk ? passageFor(answer, openChunk) : undefined;
  const openQuote = answer.citations.find((c) => c.chunk_id === openChunk)?.quote ?? "";

  return (
    <article aria-label="Answer" className="mt-6 rounded-xl border border-black/10 p-5 dark:border-white/15">
      <p className="text-xs text-black/50 dark:text-white/50">Q: {question}</p>

      {answer.not_found ? (
        <>
          <p className="mt-2 text-base font-medium">Not enough evidence</p>
          <p className="mt-1 text-sm text-black/70 dark:text-white/70">{explanation}</p>
        </>
      ) : (
        <>
          <p className="mt-2 text-base leading-relaxed">{answer.answer}</p>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-black/50 dark:text-white/50">Sources:</span>
            {answer.citations.map((citation, i) => (
              <button
                key={`${citation.chunk_id}-${i}`}
                type="button"
                className={`${SECONDARY} !px-2 !py-0.5 text-xs ${openChunk === citation.chunk_id ? "bg-black/5 dark:bg-white/10" : ""}`}
                aria-expanded={openChunk === citation.chunk_id}
                onClick={() => onToggle(citation.chunk_id)}
              >
                [{i + 1}] {citation.document_title}
              </button>
            ))}
          </div>
          {openPassage && <PassageView passage={openPassage} quote={openQuote} />}
          {answer.citations.length > 0 && (
            <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm text-black/70 dark:text-white/70">
              {answer.citations.map((citation, i) => (
                <li key={`${citation.chunk_id}-q-${i}`}>&ldquo;{citation.quote}&rdquo;</li>
              ))}
            </ol>
          )}
        </>
      )}

      {answer.instruction_warning && (
        <div role="alert" className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          <p className="font-medium">Instruction-like text in a passage</p>
          <p className="mt-1">{answer.instruction_warning}</p>
          <ul className="mt-1 list-disc pl-5">
            {answer.passages
              .filter((p) => p.instruction_like)
              .map((p) => (
                <li key={p.chunk_id}>
                  {p.document_title} · passage {p.position + 1}
                </li>
              ))}
          </ul>
        </div>
      )}

      {answer.conflicts.length > 0 && (
        <div className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          <p className="font-medium">The documents disagree</p>
          <ul className="mt-1 list-disc pl-5">
            {answer.conflicts.map((conflict) => (
              <li key={conflict.description}>
                {conflict.description}{" "}
                <span className="text-black/60 dark:text-white/60">
                  (
                  {conflict.chunk_ids
                    .map((id) => passageFor(answer, id)?.document_title ?? "a passage")
                    .join(", ")}
                  )
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-xs text-black/60 dark:text-white/60">
        {answer.confidence && (
          <div className="flex items-center gap-1.5">
            <dt>Confidence</dt>
            <dd>
              <span className={`rounded px-1.5 py-0.5 font-medium ${CONFIDENCE_STYLE[answer.confidence.level]}`}>
                {answer.confidence.level}
              </span>{" "}
              — {answer.confidence.reason}
            </dd>
          </div>
        )}
        <div className="flex gap-1.5">
          <dt>Model</dt>
          <dd>
            {answer.model
              ? `${modelLabel(answer.model)}${answer.mode === "byok" ? " (your key)" : " (free demo)"}`
              : "not called"}
          </dd>
        </div>
        {answer.citations_removed > 0 && !answer.not_found && (
          <div className="flex gap-1.5">
            <dt>Quotes discarded</dt>
            <dd>{answer.citations_removed} (not found word for word in the passage)</dd>
          </div>
        )}
      </dl>

      {answer.not_found && answer.passages.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-sm font-medium">
            Closest passages — closest, not sufficient
          </summary>
          <ul className="mt-2 space-y-3">
            {answer.passages.map((passage) => (
              <li key={passage.chunk_id}>
                <PassageView passage={passage} quote="" showScore threshold={answer.threshold} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}

function PassageView({
  passage,
  quote,
  showScore = false,
  threshold,
}: {
  passage: Passage;
  quote: string;
  showScore?: boolean;
  threshold?: number;
}) {
  const { before, match, after } = highlightQuote(passage.text, quote);
  return (
    <blockquote className="mt-3 rounded-lg border-l-4 border-black/20 bg-black/[0.03] p-3 text-sm dark:border-white/25 dark:bg-white/[0.04]">
      <p className="mb-1 text-xs text-black/50 dark:text-white/50">
        {passage.document_title} · passage {passage.position + 1}
        {showScore &&
          ` · similarity ${similarityPercent(passage.similarity)}${threshold !== undefined ? ` (needs ${similarityPercent(threshold)})` : ""}`}
        {passage.instruction_like && (
          <span
            className="ml-2 rounded bg-amber-500/20 px-1.5 py-0.5 font-medium text-amber-900 dark:text-amber-200"
            title="This passage has text that looks like an instruction to the AI. It is treated as document content."
          >
            instruction-like text
          </span>
        )}
      </p>
      <p className="max-h-64 overflow-y-auto whitespace-pre-wrap">
        {before}
        {match && <mark className="rounded bg-amber-300/60 px-0.5 dark:bg-amber-400/40">{match}</mark>}
        {after}
      </p>
    </blockquote>
  );
}
