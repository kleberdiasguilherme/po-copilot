"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { readWorkspace, workspaceHeaders, writeWorkspace, type WorkspaceCredentials } from "../context/workspace";
import { YOU_ARE_HERE } from "../status";
import { feedbackHref, storyHref } from "../user-story/opportunity";
import { browserStorage } from "../user-story/saved";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import {
  CSV_EXAMPLE,
  EMPTY_FORM,
  IMPACT_LABEL,
  IMPACT_STEPS,
  NUMBER_FIELDS,
  RISKS,
  STATUSES,
  createBody,
  evidenceSummary,
  fieldNote,
  formFromItem,
  formToFields,
  formatNumber,
  importErrors,
  importNote,
  incomingFromSearch,
  incomingNote,
  incomingUrl,
  missingRice,
  parseBacklogList,
  parseImportResult,
  parseItemResponse,
  patchBody,
  type BacklogItem,
  type EditableField,
  type ItemForm,
} from "./backlog";

const API_URL = process.env.NEXT_PUBLIC_API_URL;
const NOTICE =
  "Demo workspace — do not upload confidential data. Deleted after 7 days of inactivity.";
const EXPIRED_MESSAGE =
  "Your workspace was not found: it was deleted after 7 days without use, or from another tab. Start a new one.";
// O modelo de colunas do CSV (US-065), no repo publico.
const IMPORT_GUIDE_URL =
  "https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/backlog-import.md";
const MAX_IMPORT_BYTES = 256 * 1024;

type Busy = null | "waking" | "workspace" | "load" | "save" | "delete" | "import" | "link";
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
const LINK = "underline underline-offset-2";

const PROVENANCE_STYLE: Record<string, string> = {
  you: "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300",
  imported: "bg-black/10 text-black/70 dark:bg-white/15 dark:text-white/70",
  "AI suggested": "bg-violet-500/15 text-violet-800 dark:text-violet-300",
};

function ProvenanceBadge({ item, field }: { item: BacklogItem; field: EditableField }) {
  const note = fieldNote(item, field);
  if (!note) return null;
  return (
    <span
      className={`ml-1 rounded px-1 py-0.5 text-[10px] font-medium ${PROVENANCE_STYLE[note] ?? ""}`}
      title={`Where this value came from: ${note}`}
    >
      {note}
    </span>
  );
}

export function BacklogWorkspace() {
  const [credentials, setCredentials] = useState<WorkspaceCredentials | null>(null);
  const [restored, setRestored] = useState(false);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [items, setItems] = useState<BacklogItem[] | null>(null);

  const [form, setForm] = useState<ItemForm>(EMPTY_FORM);
  const [editing, setEditing] = useState<BacklogItem | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const formRef = useRef<HTMLElement>(null);

  const [csv, setCsv] = useState("");
  const [csvErrors, setCsvErrors] = useState<string[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- sincroniza com o
       localStorage, um sistema externo que so existe depois da montagem */
    setCredentials(readWorkspace(browserStorage()));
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

  function forget(message: string) {
    writeWorkspace(browserStorage(), null);
    setCredentials(null);
    setItems(null);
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

  async function loadItems(creds: WorkspaceCredentials) {
    const result = await call(`/api/workspaces/${creds.id}/backlog`, { headers: workspaceHeaders(creds) });
    if (result.status === 404) return forget(EXPIRED_MESSAGE);
    const parsed = result.status === 200 ? parseBacklogList(result.body) : null;
    if (!parsed) return setError(detail(result, "Could not load the backlog. Try again."));
    setItems(parsed);
  }

  // Na montagem: vindo de uma story ou de uma oportunidade (?story= ou
  // ?opportunity=), cria o item ligado; depois carrega a lista. A URL perde o
  // parametro, para um reload nao repetir o pedido.
  useEffect(() => {
    if (!restored || !credentials || items !== null || !API_URL) return;
    let cancelled = false;
    const incoming = incomingFromSearch(window.location.search);
    void (async () => {
      setBusy("waking");
      try {
        if (!(await ensureAwake()) || cancelled) return;
        if (incoming) {
          window.history.replaceState(null, "", "/backlog");
          const result = await call(incomingUrl(credentials.id, incoming), {
            method: "POST",
            headers: workspaceHeaders(credentials),
          });
          const parsed = parseItemResponse(result.body);
          if (parsed && (result.status === 200 || result.status === 201)) {
            setNote(incomingNote(incoming, parsed.item, parsed.created));
          } else if (result.status !== 404 || detail(result, "") !== "Workspace not found.") {
            setError(detail(result, "Could not add it to the backlog. Try again."));
          }
        }
        await loadItems(credentials);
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
      if (result.status !== 201 || typeof body?.workspace_id !== "string" || typeof body.workspace_token !== "string") {
        setError(detail(result, "Could not create a workspace. Try again."));
        return;
      }
      const creds = { id: body.workspace_id, token: body.workspace_token };
      writeWorkspace(browserStorage(), creds);
      setCredentials(creds);
    });
  }

  function resetForm() {
    setForm(EMPTY_FORM);
    setEditing(null);
    setFormError(null);
  }

  function startEdit(item: BacklogItem) {
    setEditing(item);
    setForm(formFromItem(item));
    setFormError(null);
    setNote(null);
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function submitItem(event: FormEvent) {
    event.preventDefault();
    if (!credentials) return;
    const fields = formToFields(form);
    if (typeof fields === "string") return setFormError(fields);
    setFormError(null);
    const target = editing;
    const body = target ? patchBody(target, fields) : createBody(fields);
    if (target && Object.keys(body).length === 0) {
      resetForm();
      setNote("Nothing changed.");
      return;
    }
    void run("save", async () => {
      const result = await call(
        target ? `/api/workspaces/${credentials.id}/backlog/${target.item_id}` : `/api/workspaces/${credentials.id}/backlog`,
        {
          method: target ? "PATCH" : "POST",
          body: JSON.stringify(body),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        },
      );
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      const parsed = result.status === 200 || result.status === 201 ? parseItemResponse(result.body) : null;
      if (!parsed) {
        setFormError(detail(result, "Could not save the item. Check the values and try again."));
        return;
      }
      setNote(target ? `Saved "${parsed.item.title}".` : `Added "${parsed.item.title}".`);
      resetForm();
      await loadItems(credentials);
    });
  }

  function deleteItem(item: BacklogItem) {
    if (!credentials) return;
    if (!window.confirm(`Delete "${item.title}" from the backlog?`)) return;
    void run("delete", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/backlog/${item.item_id}`, {
        method: "DELETE",
        headers: workspaceHeaders(credentials),
      });
      if (result.status !== 204 && result.status !== 404) {
        setError(detail(result, "Could not delete the item. Try again."));
        return;
      }
      if (editing?.item_id === item.item_id) resetForm();
      setNote(`Deleted "${item.title}".`);
      await loadItems(credentials);
    });
  }

  async function chooseFile(file: File | undefined) {
    setCsvErrors([]);
    if (!file) return;
    if (file.size > MAX_IMPORT_BYTES) {
      setError(`Backlog imports are limited to ${MAX_IMPORT_BYTES / 1024} KB.`);
      return;
    }
    setCsv(await file.text());
  }

  function submitImport(event: FormEvent) {
    event.preventDefault();
    if (!credentials || !csv.trim()) return;
    setCsvErrors([]);
    void run("import", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/backlog/import`, {
        method: "POST",
        body: JSON.stringify({ content: csv }),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status === 404) return forget(EXPIRED_MESSAGE);
      const parsed = result.status === 201 ? parseImportResult(result.body) : null;
      if (!parsed) {
        const problems = importErrors(result.body);
        setError(problems?.message ?? "Could not import the file. Try again.");
        setCsvErrors(problems?.errors ?? []);
        return;
      }
      setNote(importNote(parsed));
      setCsv("");
      if (fileRef.current) fileRef.current.value = "";
      await loadItems(credentials);
    });
  }

  const titles = new Map((items ?? []).map((i) => [i.item_id, i.title]));
  const statusText =
    busy === "waking"
      ? "Starting the demo server (free hosting sleeps when idle) — usually under a minute…"
      : busy === "import"
        ? "Importing…"
        : null;

  return (
    <div>
      <YouAreHere data={YOU_ARE_HERE.backlog} />

      <h1 className="mt-8 text-3xl font-semibold tracking-tight text-balance sm:text-4xl">Backlog</h1>
      <p className="mt-4 max-w-2xl text-base leading-relaxed text-black/70 text-pretty dark:text-white/70">
        Backlog items with the inputs a ranking needs — Reach, Impact, Confidence, Effort — plus
        risk, dependencies, cost and evidence links. Every value says where it came from: typed
        by <strong>you</strong>, <strong>imported</strong> from a CSV, a story or a feedback
        opportunity, or (next) <strong>AI suggested</strong> until you confirm it. No AI model is
        called on this page yet.
      </p>
      <p className="mt-2 text-sm text-black/60 dark:text-white/60">
        Coming next: the RICE / WSJF ranking computed in code, with a written rationale that quotes
        the numbers, then sensitivity and your recorded decisions.
      </p>

      {!API_URL && (
        <p className="mt-6 rounded-lg border border-amber-500/40 bg-amber-500/10 p-4 text-sm">
          This build has no API configured (NEXT_PUBLIC_API_URL), so the workspace is disabled.
        </p>
      )}

      <p role="note" className="mt-6 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-black/80 dark:text-white/80">
        {NOTICE} Use synthetic data only.
      </p>

      {error && (
        <div role="alert" className="mt-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm">
          <p>{error}</p>
          {csvErrors.length > 0 && (
            <ul className="mt-2 list-disc pl-5 font-mono text-xs">
              {csvErrors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {note && (
        <p role="status" className="mt-4 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm">
          {note}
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
            <Link href="/feedback" className={LINK}>
              Feedback
            </Link>{" "}
            and{" "}
            <Link href="/context" className={LINK}>
              RAG context
            </Link>
            , kept in this browser.
          </p>
          <button type="button" className={`${BUTTON} mt-4`} disabled={!API_URL || busy !== null} onClick={startWorkspace}>
            {busy === "workspace" ? "Creating…" : "Start a workspace"}
          </button>
        </section>
      )}

      {credentials && (
        <>
          <section aria-labelledby="items-heading" className="mt-6">
            <h2 id="items-heading" className="text-lg font-medium">
              Items{" "}
              {items && (
                <span className="text-sm font-normal text-black/50 dark:text-white/50">{items.length}</span>
              )}
            </h2>
            {items === null ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">{busy ? "Loading…" : "—"}</p>
            ) : items.length === 0 ? (
              <p className="mt-2 text-sm text-black/60 dark:text-white/60">
                No items yet. Add one below, import a CSV, or use <strong>Add to backlog</strong> on a
                feedback opportunity or at the end of a story.
              </p>
            ) : (
              <ul className="mt-3 space-y-3">
                {items.map((item) => (
                  <ItemCard
                    key={item.item_id}
                    item={item}
                    titles={titles}
                    disabled={busy !== null}
                    onEdit={() => startEdit(item)}
                    onDelete={() => deleteItem(item)}
                  />
                ))}
              </ul>
            )}
          </section>

          <section ref={formRef} aria-labelledby="form-heading" className="mt-10 scroll-mt-24">
            <h2 id="form-heading" className="text-lg font-medium">
              {editing ? `Edit "${editing.title}"` : "Add an item"}
            </h2>
            <form onSubmit={submitItem} className="mt-3 space-y-4">
              <label className="block text-sm">
                <span className="text-black/70 dark:text-white/70">Title (required)</span>
                <input
                  className={`${FIELD} mt-1`}
                  value={form.title}
                  maxLength={160}
                  disabled={busy !== null}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                />
              </label>
              <label className="block text-sm">
                <span className="text-black/70 dark:text-white/70">Description</span>
                <textarea
                  className={`${FIELD} mt-1 h-20`}
                  value={form.description}
                  maxLength={2000}
                  disabled={busy !== null}
                  onChange={(e) => setForm({ ...form, description: e.target.value })}
                />
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                {NUMBER_FIELDS.slice(0, 1).map(({ field, label, hint }) => (
                  <NumberInput key={field} label={label} hint={hint} value={form[field]} disabled={busy !== null} onChange={(v) => setForm({ ...form, [field]: v })} />
                ))}
                <label className="block text-sm">
                  <span className="text-black/70 dark:text-white/70">Impact</span>
                  <select
                    className={`${FIELD} mt-1`}
                    value={form.impact}
                    disabled={busy !== null}
                    onChange={(e) => setForm({ ...form, impact: e.target.value })}
                  >
                    <option value="">Not estimated</option>
                    {IMPACT_STEPS.map((step) => (
                      <option key={step} value={String(step)}>
                        {IMPACT_LABEL[String(step)]}
                      </option>
                    ))}
                  </select>
                  <span className="mt-0.5 block text-xs text-black/50 dark:text-white/50">The RICE scale</span>
                </label>
                {NUMBER_FIELDS.slice(1).map(({ field, label, hint }) => (
                  <NumberInput key={field} label={label} hint={hint} value={form[field]} disabled={busy !== null} onChange={(v) => setForm({ ...form, [field]: v })} />
                ))}
                <label className="block text-sm">
                  <span className="text-black/70 dark:text-white/70">Risk</span>
                  <select className={`${FIELD} mt-1`} value={form.risk} disabled={busy !== null} onChange={(e) => setForm({ ...form, risk: e.target.value })}>
                    <option value="">Not assessed</option>
                    {RISKS.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="text-black/70 dark:text-white/70">Status</span>
                  <select
                    className={`${FIELD} mt-1`}
                    value={form.status}
                    disabled={busy !== null}
                    onChange={(e) => setForm({ ...form, status: e.target.value as ItemForm["status"] })}
                  >
                    {STATUSES.map((s) => (
                      <option key={s.value} value={s.value}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {items && items.filter((i) => i.item_id !== editing?.item_id).length > 0 && (
                <fieldset className="text-sm">
                  <legend className="text-black/70 dark:text-white/70">Depends on</legend>
                  <div className="mt-1 flex max-h-40 flex-col gap-1 overflow-y-auto">
                    {items
                      .filter((i) => i.item_id !== editing?.item_id)
                      .map((i) => (
                        <label key={i.item_id} className="inline-flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={form.dependencies.includes(i.item_id)}
                            disabled={busy !== null}
                            onChange={(e) =>
                              setForm({
                                ...form,
                                dependencies: e.target.checked
                                  ? [...form.dependencies, i.item_id]
                                  : form.dependencies.filter((d) => d !== i.item_id),
                              })
                            }
                          />
                          {i.title}
                        </label>
                      ))}
                  </div>
                </fieldset>
              )}
              <label className="block text-sm">
                <span className="text-black/70 dark:text-white/70">Evidence links (one URL per line)</span>
                <textarea
                  className={`${FIELD} mt-1 h-16 font-mono text-xs`}
                  value={form.urls}
                  disabled={busy !== null}
                  placeholder="https://example.com/tickets/42"
                  onChange={(e) => setForm({ ...form, urls: e.target.value })}
                />
                <span className="mt-0.5 block text-xs text-black/50 dark:text-white/50">
                  Links to a story, an opportunity or feedback rows are added by &ldquo;Add to backlog&rdquo; and kept when you edit.
                </span>
              </label>
              {formError && (
                <p role="alert" className="text-sm text-red-700 dark:text-red-400">
                  {formError}
                </p>
              )}
              <div className="flex flex-wrap gap-3">
                <button type="submit" className={BUTTON} disabled={!API_URL || busy !== null}>
                  {busy === "save" ? "Saving…" : editing ? "Save changes" : "Add item"}
                </button>
                {editing && (
                  <button type="button" className={SECONDARY} disabled={busy !== null} onClick={resetForm}>
                    Cancel
                  </button>
                )}
              </div>
            </form>
          </section>

          <section aria-labelledby="import-heading" className="mt-10">
            <h2 id="import-heading" className="text-lg font-medium">
              Import a CSV
            </h2>
            <p className="mt-1 text-sm text-black/60 dark:text-white/60">
              One item per row. Only <code>title</code> is required; the other columns are{" "}
              <code>id</code>, <code>description</code>, <code>reach</code>, <code>impact</code>,{" "}
              <code>confidence</code>, <code>effort</code>, <code>risk</code>, <code>depends_on</code> (ids
              of other rows), <code>estimated_cost</code>, <code>status</code> and <code>evidence</code>{" "}
              (URLs). A file with any invalid row imports nothing and lists the rows to fix.{" "}
              <a href={IMPORT_GUIDE_URL} target="_blank" rel="noreferrer" className={LINK}>
                Column model
              </a>
              .
            </p>
            <form onSubmit={submitImport} className="mt-3 space-y-3">
              <input
                ref={fileRef}
                type="file"
                accept=".csv,text/csv,text/plain"
                className="block w-full text-sm"
                disabled={busy !== null}
                onChange={(e) => void chooseFile(e.target.files?.[0])}
              />
              <textarea
                className={`${FIELD} h-32 font-mono text-xs`}
                value={csv}
                disabled={busy !== null}
                placeholder={CSV_EXAMPLE}
                aria-label="CSV content"
                onChange={(e) => setCsv(e.target.value)}
              />
              <div className="flex flex-wrap gap-3">
                <button type="submit" className={BUTTON} disabled={!API_URL || busy !== null || !csv.trim()}>
                  {busy === "import" ? "Importing…" : "Import"}
                </button>
                <button type="button" className={SECONDARY} disabled={busy !== null} onClick={() => setCsv(CSV_EXAMPLE)}>
                  Use the example
                </button>
              </div>
            </form>
          </section>
        </>
      )}
    </div>
  );
}

function NumberInput({
  label,
  hint,
  value,
  disabled,
  onChange,
}: {
  label: string;
  hint: string;
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <label className="block text-sm">
      <span className="text-black/70 dark:text-white/70">{label}</span>
      <input className={`${FIELD} mt-1`} inputMode="decimal" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
      <span className="mt-0.5 block text-xs text-black/50 dark:text-white/50">{hint}</span>
    </label>
  );
}

function ItemCard({
  item,
  titles,
  disabled,
  onEdit,
  onDelete,
}: {
  item: BacklogItem;
  titles: Map<string, string>;
  disabled: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const missing = missingRice(item);
  const { links, feedbackRows } = evidenceSummary(item);
  const status = STATUSES.find((s) => s.value === item.status)?.label ?? item.status;
  const values: { field: EditableField; label: string; value: string }[] = [
    { field: "reach", label: "Reach", value: formatNumber(item.reach) },
    { field: "impact", label: "Impact", value: formatNumber(item.impact) },
    { field: "confidence", label: "Confidence", value: item.confidence === null ? "—" : `${formatNumber(item.confidence)}%` },
    { field: "effort", label: "Effort", value: formatNumber(item.effort) },
    { field: "risk", label: "Risk", value: item.risk ?? "—" },
    { field: "estimated_cost", label: "Cost", value: formatNumber(item.estimated_cost) },
  ];

  return (
    <li className="rounded-xl border border-black/10 p-4 dark:border-white/15">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-medium">
          {item.title}
          <ProvenanceBadge item={item} field="title" />
          {item.external_id && (
            <span className="ml-2 font-mono text-xs text-black/50 dark:text-white/50">{item.external_id}</span>
          )}
        </p>
        <span className="rounded bg-black/5 px-1.5 py-0.5 text-xs dark:bg-white/10">{status}</span>
      </div>
      {item.description && <p className="mt-1 text-sm text-black/70 dark:text-white/70">{item.description}</p>}
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-3">
        {values.map((v) => (
          <div key={v.field} className="flex items-baseline gap-1">
            <dt className="text-black/50 dark:text-white/50">{v.label}</dt>
            <dd>
              {v.value}
              <ProvenanceBadge item={item} field={v.field} />
            </dd>
          </div>
        ))}
      </dl>
      {missing.length > 0 && (
        <p className="mt-2 text-xs text-amber-800 dark:text-amber-300">
          To rank it, fill in: {missing.join(", ")}.
        </p>
      )}
      {item.dependencies.length > 0 && (
        <p className="mt-2 text-xs text-black/60 dark:text-white/60">
          Depends on: {item.dependencies.map((d) => titles.get(d) ?? "an item").join(" · ")}
        </p>
      )}
      {(links.length > 0 || feedbackRows > 0) && (
        <div className="mt-2 text-xs text-black/60 dark:text-white/60">
          Evidence:
          <ul className="mt-1 space-y-0.5">
            {links.map((link) => (
              <li key={`${link.kind}-${link.ref}`}>
                {link.kind === "story" ? (
                  item.story_linked ? (
                    <Link href={storyHref(link.ref)} className={LINK}>
                      {link.label}
                    </Link>
                  ) : (
                    <span>{link.label} (story deleted)</span>
                  )
                ) : link.kind === "opportunity" ? (
                  item.opportunity_linked ? (
                    <Link href={feedbackHref({ opportunity_id: link.ref })} className={LINK}>
                      {link.label}
                    </Link>
                  ) : (
                    <span>{link.label} (themes generated again)</span>
                  )
                ) : (
                  <a href={link.ref} target="_blank" rel="noreferrer noopener" className={`${LINK} break-all`}>
                    {link.label}
                  </a>
                )}
              </li>
            ))}
            {feedbackRows > 0 && (
              <li>
                {feedbackRows} feedback row{feedbackRows === 1 ? "" : "s"} (
                {item.evidence
                  .filter((e) => e.kind === "feedback")
                  .slice(0, 3)
                  .map((e) => e.label.split(" · ")[0].replace(/^Feedback /, ""))
                  .join(", ")}
                {feedbackRows > 3 ? ", …" : ""})
              </li>
            )}
          </ul>
        </div>
      )}
      <div className="mt-3 flex gap-2">
        <button type="button" className={SECONDARY} disabled={disabled} onClick={onEdit}>
          Edit
        </button>
        <button type="button" className={SECONDARY} disabled={disabled} onClick={onDelete}>
          Delete
        </button>
      </div>
    </li>
  );
}
