"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { readWorkspace, workspaceHeaders, writeWorkspace, type WorkspaceCredentials } from "../context/workspace";
import { loadSample, SAMPLE_BUTTON, SAMPLE_FEEDBACK, sampleLoadedNote } from "../samples";
import { YOU_ARE_HERE } from "../status";
import { browserStorage } from "../user-story/saved";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import {
  FIELDS,
  MAX_CONTENT_BYTES,
  MAX_ROWS_PER_IMPORT,
  buildImportBody,
  guessMapping,
  importNote,
  importProblem,
  itemBadges,
  listUrl,
  parseFeedbackList,
  parseImportResult,
  pastedLineCount,
  previewCsv,
  rowName,
  type ColumnMapping,
  type Delimiter,
  type FeedbackFilter,
  type FeedbackList,
} from "./feedback-import";
import { FeedbackThemesSection } from "./feedback-themes-section";

const API_URL = process.env.NEXT_PUBLIC_API_URL;
const PAGE = 100;
const NOTICE =
  "Demo workspace — do not upload confidential data. Deleted after 7 days of inactivity.";
const EXPIRED_MESSAGE =
  "Your workspace was not found: it was deleted after 7 days without use, or from another tab. Start a new one.";

type Busy = null | "waking" | "workspace" | "import" | "load" | "clear";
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

const FILTERS: { value: FeedbackFilter; label: string }[] = [
  { value: "all", label: "All rows" },
  { value: "duplicates", label: "Duplicates" },
  { value: "noise", label: "Noise" },
];

export function FeedbackWorkspace() {
  const [credentials, setCredentials] = useState<WorkspaceCredentials | null>(null);
  const [restored, setRestored] = useState(false);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);

  const [format, setFormat] = useState<"csv" | "paste">("csv");
  const [content, setContent] = useState("");
  const [fileName, setFileName] = useState<string | null>(null);
  const [delimiter, setDelimiter] = useState<Delimiter | null>(null);
  const [mapping, setMapping] = useState<ColumnMapping | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const [note, setNote] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [list, setList] = useState<FeedbackList | null>(null);
  const [filter, setFilter] = useState<FeedbackFilter>("all");

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- sincroniza com o
       localStorage, um sistema externo que so existe depois da montagem */
    setCredentials(readWorkspace(browserStorage()));
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  const preview = useMemo(
    () => (format === "csv" && content.trim() ? previewCsv(content, delimiter ?? undefined) : null),
    [format, content, delimiter],
  );
  const rowCount = format === "csv" ? (preview?.rowCount ?? 0) : pastedLineCount(content);

  function setNewContent(value: string, nextFormat = format) {
    setContent(value);
    setNote(null);
    setWarning(null);
    if (nextFormat === "csv") {
      const p = previewCsv(value);
      setDelimiter(p?.delimiter ?? null);
      setMapping(p ? guessMapping(p.header, p.sample) : null);
    }
  }

  async function chooseFile(file: File | undefined) {
    setError(null);
    if (!file) return;
    if (file.size > MAX_CONTENT_BYTES + 3) {
      setError(`Feedback imports are limited to ${MAX_CONTENT_BYTES / 1024} KB of text.`);
      return;
    }
    const lower = file.name.toLowerCase();
    if (!lower.endsWith(".csv") && !lower.endsWith(".txt")) {
      setError("Choose a .csv file (with a header row) or a .txt file with one comment per line.");
      return;
    }
    const nextFormat = lower.endsWith(".csv") ? "csv" : "paste";
    setFormat(nextFormat);
    setFileName(file.name);
    setNewContent(await file.text(), nextFormat);
  }

  async function fillWithSample() {
    setError(null);
    try {
      const text = await loadSample(SAMPLE_FEEDBACK);
      if (fileRef.current) fileRef.current.value = "";
      setFormat("csv");
      setFileName(SAMPLE_FEEDBACK.fileName);
      setNewContent(text, "csv");
      setNote(sampleLoadedNote(SAMPLE_FEEDBACK, "Import"));
    } catch {
      setError("Could not load the sample. Try again.");
    }
  }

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

  function forget(message: string) {
    writeWorkspace(browserStorage(), null);
    setCredentials(null);
    setList(null);
    setError(message);
  }

  async function run(kind: Busy, task: () => Promise<void>) {
    if (busy) return;
    setError(null);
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

  async function loadList(creds: WorkspaceCredentials, nextFilter: FeedbackFilter, offset: number) {
    const result = await call(listUrl(creds.id, nextFilter, offset, PAGE), {
      headers: workspaceHeaders(creds),
    });
    if (result.status === 404) return forget(EXPIRED_MESSAGE);
    const parsed = result.status === 200 ? parseFeedbackList(result.body) : null;
    if (!parsed) return setError(detail(result, "Could not load your feedback. Try again."));
    setFilter(nextFilter);
    setList(parsed);
  }

  // Com um workspace salvo, o feedback ja importado carrega na montagem.
  useEffect(() => {
    if (!restored || !credentials || list !== null || !API_URL) return;
    let cancelled = false;
    void (async () => {
      setBusy("waking");
      try {
        if (!(await ensureAwake()) || cancelled) return;
        await loadList(credentials, "all", 0);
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
      setCredentials(creds);
    });
  }

  function submitImport(event: FormEvent) {
    event.preventDefault();
    if (!credentials) return;
    const problem = importProblem(content, rowCount);
    if (problem) return setError(problem);
    const body = buildImportBody(format, content, mapping, preview?.delimiter ?? ",");
    if (!body) return setError('Choose which column has the feedback text.');
    void run("import", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/feedback/import`, {
        method: "POST",
        body: JSON.stringify(body),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status === 404) return forget(EXPIRED_MESSAGE);
      const parsed = result.status === 201 ? parseImportResult(result.body) : null;
      if (!parsed) {
        setError(detail(result, "Could not import the feedback. Try again."));
        return;
      }
      setNote(importNote(parsed));
      setWarning(parsed.personal_data_warning);
      setContent("");
      setFileName(null);
      setMapping(null);
      if (fileRef.current) fileRef.current.value = "";
      await loadList(credentials, "all", 0);
    });
  }

  function clearFeedback() {
    if (!credentials) return;
    if (!window.confirm("Delete all imported feedback from this workspace? Documents stay.")) return;
    void run("clear", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/feedback`, {
        method: "DELETE",
        headers: workspaceHeaders(credentials),
      });
      if (result.status === 404) return forget(EXPIRED_MESSAGE);
      if (result.status !== 204) {
        setError(detail(result, "Could not clear the feedback. Try again."));
        return;
      }
      setNote("All imported feedback was deleted.");
      setWarning(null);
      await loadList(credentials, "all", 0);
    });
  }

  function showPage(nextFilter: FeedbackFilter, offset: number) {
    if (!credentials) return;
    void run("load", () => loadList(credentials, nextFilter, offset));
  }

  const statusText =
    busy === "waking"
      ? "Starting the demo server (free hosting sleeps when idle) — usually under a minute…"
      : busy === "import"
        ? "Importing, grouping duplicates and flagging noise…"
        : null;
  const summary = list?.summary;

  return (
    <div>
      <YouAreHere data={YOU_ARE_HERE.feedback} />

      <h1 className="mt-8 text-3xl font-semibold tracking-tight text-balance sm:text-4xl">
        Feedback
      </h1>
      <p className="mt-4 max-w-2xl text-base leading-relaxed text-black/70 text-pretty dark:text-white/70">
        Import raw feedback — support tickets, NPS comments, app reviews — as a CSV or pasted
        text. Duplicates (identical text, or nearly identical wording) are grouped and counted,
        and noise like &ldquo;ok&rdquo; or &ldquo;teste&rdquo; is flagged. Nothing is deleted,
        and every row keeps its original id. No AI model is called at this step.
      </p>
      <p className="mt-2 text-sm text-black/60 dark:text-white/60">
        Then generate themes: similar rows are grouped in code, and each theme comes with quotes
        you can open to the original row and opportunities labelled by strength of evidence.
        Each opportunity has a &ldquo;Create story from opportunity&rdquo; button that opens the
        User Story Generator with the cited rows as sources.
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
        {NOTICE} Use synthetic feedback only.
      </p>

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
            No login: the same workspace as{" "}
            <Link href="/context" className="underline underline-offset-2">
              RAG context
            </Link>
            , kept in this browser. Up to {MAX_ROWS_PER_IMPORT} feedback rows.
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
          <section aria-labelledby="import-heading" className="mt-4">
            <h2 id="import-heading" className="text-lg font-medium">
              Import feedback
            </h2>
            <form onSubmit={submitImport} className="mt-3 space-y-4">
              <label className="block text-sm">
                <span className="text-black/70 dark:text-white/70">
                  Choose a file (.csv with a header row, or .txt with one comment per line)
                </span>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".csv,.txt,text/csv,text/plain"
                  className="mt-1 block w-full text-sm"
                  disabled={busy !== null}
                  onChange={(e) => void chooseFile(e.target.files?.[0])}
                />
              </label>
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
                  Synthetic: 300 invented SaaS comments. Loading it calls no AI model.
                </span>
              </div>

              <fieldset className="text-sm">
                <legend className="text-black/70 dark:text-white/70">…or paste it as</legend>
                <div className="mt-1 flex flex-wrap gap-4">
                  {(
                    [
                      ["csv", "CSV with a header row"],
                      ["paste", "One comment per line"],
                    ] as const
                  ).map(([value, label]) => (
                    <label key={value} className="inline-flex items-center gap-2">
                      <input
                        type="radio"
                        name="format"
                        value={value}
                        checked={format === value}
                        disabled={busy !== null}
                        onChange={() => {
                          setFormat(value);
                          setNewContent(content, value);
                        }}
                      />
                      {label}
                    </label>
                  ))}
                </div>
              </fieldset>

              <label className="block text-sm">
                <span className="text-black/70 dark:text-white/70">
                  {fileName ? `Content of ${fileName}` : "Paste the feedback"}
                </span>
                <textarea
                  className={`${FIELD} mt-1 h-40 font-mono text-xs`}
                  value={content}
                  disabled={busy !== null}
                  onChange={(e) => {
                    setFileName(null);
                    setNewContent(e.target.value);
                  }}
                  placeholder={
                    format === "csv"
                      ? "id,date,source,segment,text\nFB-1,2026-11-03,ticket,smb,Reports take ages to load."
                      : "Reports take ages to load.\nI was charged twice this month."
                  }
                />
              </label>

              {format === "csv" && preview && (
                <div className="rounded-xl border border-black/10 p-4 dark:border-white/15">
                  <h3 className="text-sm font-medium">Map the columns</h3>
                  <p className="mt-1 text-xs text-black/60 dark:text-white/60">
                    {preview.rowCount} row{preview.rowCount === 1 ? "" : "s"} · separator{" "}
                    {preview.delimiter === "\t" ? "tab" : `"${preview.delimiter}"`}. Only the
                    feedback text is required.
                  </p>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2">
                    {FIELDS.map(({ field, label, required, hint }) => (
                      <label key={field} className="block text-sm">
                        <span className="text-black/70 dark:text-white/70">
                          {label}
                          {required ? " (required)" : ""}
                        </span>
                        <select
                          className={`${FIELD} mt-1`}
                          value={mapping?.[field] ?? ""}
                          disabled={busy !== null}
                          onChange={(e) => {
                            const value = e.target.value;
                            setMapping((current) => {
                              const next = { ...(current ?? { text: "" }) } as ColumnMapping;
                              if (field === "text") next.text = value;
                              else if (value) next[field] = value;
                              else delete next[field];
                              return next;
                            });
                          }}
                        >
                          <option value="">{required ? "Choose a column" : "Not in this file"}</option>
                          {preview.header.map((name) => (
                            <option key={name} value={name}>
                              {name}
                            </option>
                          ))}
                        </select>
                        <span className="mt-0.5 block text-xs text-black/50 dark:text-white/50">{hint}</span>
                      </label>
                    ))}
                  </div>
                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <caption className="mb-1 text-left text-black/60 dark:text-white/60">
                        First rows
                      </caption>
                      <thead>
                        <tr>
                          {preview.header.map((name) => (
                            <th key={name} className="border-b border-black/10 px-2 py-1 font-medium dark:border-white/15">
                              {name}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {preview.sample.map((row, i) => (
                          <tr key={i}>
                            {preview.header.map((name, col) => (
                              <td key={name} className="max-w-56 truncate px-2 py-1 align-top">
                                {row[col] ?? ""}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-3">
                <button type="submit" className={BUTTON} disabled={!API_URL || busy !== null || !content.trim()}>
                  {busy === "import"
                    ? "Importing…"
                    : rowCount > 0
                      ? `Import ${rowCount} row${rowCount === 1 ? "" : "s"}`
                      : "Import"}
                </button>
                <span className="text-xs text-black/50 dark:text-white/50">
                  Up to {MAX_ROWS_PER_IMPORT} rows and {MAX_CONTENT_BYTES / 1024} KB per import.
                </span>
              </div>
            </form>
          </section>

          {note && (
            <p role="status" className="mt-6 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm">
              {note}
            </p>
          )}
          {warning && (
            <p role="alert" className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
              {warning}
            </p>
          )}

          <section aria-labelledby="rows-heading" className="mt-8">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id="rows-heading" className="text-lg font-medium">
                Imported feedback{" "}
                {summary && (
                  <span className="text-sm font-normal text-black/50 dark:text-white/50">
                    {summary.total} rows · {summary.duplicate_groups} duplicate groups ·{" "}
                    {summary.noise} noise
                  </span>
                )}
              </h2>
              {summary && summary.total > 0 && (
                <button
                  type="button"
                  className="text-sm text-black/60 underline underline-offset-2 hover:text-black dark:text-white/60 dark:hover:text-white"
                  disabled={busy !== null}
                  onClick={clearFeedback}
                >
                  Clear feedback
                </button>
              )}
            </div>

            {list === null ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">
                {busy ? "Loading…" : "Nothing imported yet."}
              </p>
            ) : list.summary.total === 0 ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">
                Nothing imported yet. No CSV at hand? Click <strong>{SAMPLE_BUTTON}</strong> above
                to load the synthetic dataset of the repository{" "}
                {/* break-all (revisao de 20/12): o caminho inteiro numa linha so
                    passava dos 375 px do celular. */}
                (<code className="break-all">evals/fixtures/feedback/saas_feedback_synthetic.csv</code>).
              </p>
            ) : (
              <>
                <div role="tablist" aria-label="Filter rows" className="mt-3 flex flex-wrap gap-2">
                  {FILTERS.map(({ value, label }) => (
                    <button
                      key={value}
                      type="button"
                      role="tab"
                      aria-selected={filter === value}
                      className={`${SECONDARY} ${filter === value ? "bg-black/10 dark:bg-white/15" : ""}`}
                      disabled={busy !== null}
                      onClick={() => showPage(value, 0)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <p className="mt-2 text-xs text-black/50 dark:text-white/50">
                  {list.filtered_total === 0
                    ? "No rows in this view."
                    : `Rows ${list.offset + 1}–${list.offset + list.items.length} of ${list.filtered_total}.`}
                </p>
                <ul className="mt-2 divide-y divide-black/10 rounded-xl border border-black/10 dark:divide-white/15 dark:border-white/15">
                  {list.items.map((item) => (
                    <li key={item.item_id} className="px-4 py-3">
                      <p className="text-sm">{item.text}</p>
                      <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-black/50 dark:text-white/50">
                        <span className="font-mono">{rowName(item)}</span>
                        {item.date && <span>{item.date}</span>}
                        {item.source && <span>{item.source}</span>}
                        {item.segment && <span>{item.segment}</span>}
                        {itemBadges(item).map((badge) => (
                          <span
                            key={badge.label}
                            className={
                              badge.tone === "noise"
                                ? "rounded bg-black/10 px-1.5 py-0.5 text-black/70 dark:bg-white/15 dark:text-white/70"
                                : "rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-800 dark:text-sky-300"
                            }
                          >
                            {badge.label}
                          </span>
                        ))}
                      </p>
                    </li>
                  ))}
                </ul>
                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    type="button"
                    className={SECONDARY}
                    disabled={busy !== null || list.offset === 0}
                    onClick={() => showPage(filter, Math.max(0, list.offset - PAGE))}
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    className={SECONDARY}
                    disabled={busy !== null || list.offset + list.items.length >= list.filtered_total}
                    onClick={() => showPage(filter, list.offset + PAGE)}
                  >
                    Next
                  </button>
                </div>
              </>
            )}
          </section>

          {list !== null && (
            <FeedbackThemesSection
              credentials={credentials}
              totalRows={list.summary.total}
              disabled={busy !== null}
              onExpired={() => forget(EXPIRED_MESSAGE)}
            />
          )}
        </>
      )}
    </div>
  );
}
