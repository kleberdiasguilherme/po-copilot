"use client";

import Link from "next/link";
import { useEffect, useState, type DragEvent, type FormEvent } from "react";

import { STATUSES, type Horizon } from "../backlog/backlog";
import { readWorkspace, workspaceHeaders, writeWorkspace, type WorkspaceCredentials } from "../context/workspace";
import { YOU_ARE_HERE } from "../status";
import { browserSessionStorage, byokHeaders, readByok } from "../user-story/byok";
import { browserStorage } from "../user-story/saved";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import {
  EMPTY_RISK,
  KIND_LABEL,
  MAX_NOTE_CHARS,
  MAX_OWNER_CHARS,
  MAX_RISK_TITLE_CHARS,
  evidenceLines,
  executiveMarkdown,
  openRisks,
  parseSummary,
  riskBody,
  riskFormOf,
  risksFor,
  statusLabel,
  unknownItems,
  type RiskForm,
  type Summary,
} from "./executive";
import { changeLine, confirmBody, parseImpact, type Impact, type RoadmapChange } from "./impact";
import { ImpactPreview } from "./impact-preview";
import {
  ALERT_NO_OBJECTIVE,
  allCards,
  DRAG_TYPE,
  EMPTY_METRIC,
  EMPTY_OBJECTIVE,
  HORIZON_HINT,
  HORIZON_LABEL,
  HORIZON_ORDER,
  MAX_DESCRIPTION_CHARS,
  MAX_HOW_CHARS,
  MAX_PERIOD_CHARS,
  MAX_TITLE_CHARS,
  MAX_VALUE_CHARS,
  alertSummary,
  dropHorizon,
  findCard,
  linkBody,
  metricBody,
  metricFormOf,
  metricLabel,
  metricsFor,
  objectiveBody,
  objectiveFormOf,
  parseRoadmap,
  relinkCard,
  usage,
  type Card,
  type MetricForm,
  type ObjectiveForm,
  type Risk,
  type RiskKind,
  type RoadmapView,
} from "./roadmap";

type Mode = "board" | "team" | "executive";
const MODES: { value: Mode; label: string; hint: string }[] = [
  { value: "board", label: "Board", hint: "Plan: move cards, link objectives and metrics" },
  { value: "team", label: "Team detail", hint: "Dependencies, evidence and risks open on every card" },
  { value: "executive", label: "Executive", hint: "One page to share: Markdown or print to PDF" },
];

const API_URL = process.env.NEXT_PUBLIC_API_URL;
const NOTICE =
  "Demo workspace — do not upload confidential data. Deleted after 7 days of inactivity.";
const EXPIRED_MESSAGE =
  "Your workspace was not found: it was deleted after 7 days without use, or from another tab. Start a new one.";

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
const SMALL_FIELD =
  "w-full rounded-md border border-black/15 bg-white px-2 py-1 text-xs focus-visible:outline-2 focus-visible:outline-black disabled:opacity-60 dark:border-white/20 dark:bg-black dark:focus-visible:outline-white";
const LINK = "underline underline-offset-2";
const ALERT_BADGE = "rounded bg-amber-500/15 px-1.5 py-0.5 text-xs text-amber-900 dark:text-amber-300";

const STATUS_LABEL = Object.fromEntries(STATUSES.map((s) => [s.value, s.label]));

export function RoadmapWorkspace() {
  const [credentials, setCredentials] = useState<WorkspaceCredentials | null>(null);
  const [restored, setRestored] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [view, setView] = useState<RoadmapView | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [pending, setPending] = useState<{ itemId: string; change: RoadmapChange; impact: Impact } | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("board");
  const [summary, setSummary] = useState<Summary | null>(null);

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- sincroniza com o
       localStorage, um sistema externo que so existe depois da montagem */
    setCredentials(readWorkspace(browserStorage()));
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  function forget(message: string) {
    writeWorkspace(browserStorage(), null);
    setCredentials(null);
    setView(null);
    setError(message);
  }

  async function ensureAwake(): Promise<boolean> {
    if (!API_URL) return false;
    const awake = await wakeApi(API_URL, { onSlow: () => setBusy("waking") });
    if (!awake) {
      setError("The demo server did not wake up in time. The free tier can take a minute or two — try again shortly.");
    }
    return awake;
  }

  async function run(kind: string, task: () => Promise<void>) {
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

  async function load(creds: WorkspaceCredentials) {
    const result = await call(`/api/workspaces/${creds.id}/roadmap`, { headers: workspaceHeaders(creds) });
    if (result.status === 404) return forget(EXPIRED_MESSAGE);
    const parsed = result.status === 200 ? parseRoadmap(result.body) : null;
    if (!parsed) return setError(detail(result, "Could not load the roadmap. Try again."));
    setView(parsed);
  }

  useEffect(() => {
    if (!restored || !credentials || view !== null || !API_URL) return;
    let cancelled = false;
    void (async () => {
      setBusy("waking");
      try {
        if (!(await ensureAwake()) || cancelled) return;
        await load(credentials);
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

  async function patchItem(itemId: string, body: Record<string, unknown>): Promise<ApiResult | null> {
    if (!credentials) return null;
    return call(`/api/workspaces/${credentials.id}/backlog/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
      headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
    });
  }

  // F5-S2: mover um cartao ou mudar as dependencias pede a previa de impacto
  // (nada e gravado); so "Confirm the change", com motivo, grava.
  async function requestPreview(itemId: string, change: RoadmapChange): Promise<string | null> {
    if (!view || busy || !credentials) return null;
    setNote(null);
    setPending(null);
    let problem: string | null = null;
    await run("preview", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/roadmap/preview`, {
        method: "POST",
        body: JSON.stringify({ item_id: itemId, change }),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      const impact = result.status === 200 ? parseImpact(result.body) : null;
      if (!impact) {
        problem = detail(result, "Could not compute the impact. Nothing changed.");
        setError(problem);
        return;
      }
      setPending({ itemId, change, impact });
      setConfirmError(null);
    });
    return problem;
  }

  function move(itemId: string, horizon: Horizon | null) {
    if (!view) return;
    const card = findCard(view, itemId);
    if (!card || card.horizon === horizon) return;
    void requestPreview(itemId, { horizon });
  }

  function confirmPending(reason: string, decidedBy: string) {
    if (!pending || !credentials) return;
    const { itemId, change, impact } = pending;
    void run("confirm", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/roadmap/changes`, {
        method: "POST",
        body: JSON.stringify(confirmBody(itemId, change, impact, reason, decidedBy)),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      if (result.status === 409) {
        // O backlog mudou desde a previa: mostra a nova, nada foi gravado.
        await load(credentials);
        const fresh = await call(`/api/workspaces/${credentials.id}/roadmap/preview`, {
          method: "POST",
          body: JSON.stringify({ item_id: itemId, change }),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        });
        const again = fresh.status === 200 ? parseImpact(fresh.body) : null;
        if (again) setPending({ itemId, change, impact: again });
        else setPending(null);
        setConfirmError(detail(result, "The backlog changed since this preview. Nothing was saved."));
        if (!again) setError(detail(fresh, "Could not compute the impact. Nothing changed."));
        return;
      }
      if (result.status !== 201) {
        setConfirmError(detail(result, "Could not save the change. Nothing changed."));
        return;
      }
      setPending(null);
      setNote(`Saved: ${impact.changes.map(changeLine).join(" · ")} for "${impact.title}". It is in the Backlog decision log.`);
      await load(credentials);
    });
  }

  async function relink(card: Card, objectiveId: string | null, metricId: string | null): Promise<boolean> {
    if (!view) return false;
    const body = linkBody(card, objectiveId, metricId);
    if (Object.keys(body).length === 0) return true;
    let ok = false;
    await run("link", async () => {
      const result = await patchItem(card.item_id, body);
      if (result?.status !== 200) {
        setError(detail(result ?? { status: 0, body: null }, "Could not save the links. Nothing changed."));
        return;
      }
      setView((current) => (current ? relinkCard(current, card.item_id, objectiveId, metricId) : current));
      setNote(`Saved the links of "${card.title}".`);
      ok = true;
    });
    return ok;
  }

  async function save(path: string, method: "POST" | "PATCH" | "DELETE", body: unknown, done: string): Promise<string | null> {
    if (!credentials) return "Start a workspace first.";
    let problem: string | null = null;
    await run("roadmap", async () => {
      const result = await call(`/api/workspaces/${credentials.id}${path}`, {
        method,
        body: body === null ? undefined : JSON.stringify(body),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status >= 300) {
        if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
        problem = detail(result, "Could not save. Try again.");
        return;
      }
      setNote(done);
      await load(credentials);
    });
    return problem;
  }

  // F5-S3 (US-073): o resumo executivo. Usa o demo ou a chave do visitante,
  // como o "Explain the ranking"; nada e gravado.
  function generateSummary() {
    if (!credentials) return;
    void run("summary", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/roadmap/summary`, {
        method: "POST",
        headers: { ...workspaceHeaders(credentials), ...byokHeaders(readByok(browserSessionStorage(), browserStorage())) },
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      const parsed = result.status === 200 ? parseSummary(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not write the summary. Try again."));
      // A API ja conferiu; a tela confere de novo contra o que esta na tela.
      if (view && unknownItems(parsed, view).length > 0) {
        return setError("The summary named an item that is not on the roadmap, so it was not shown. Try again.");
      }
      setSummary(parsed);
      setNote(
        parsed.source === "model"
          ? `Summary written by AI; every item it names is on the roadmap${
              parsed.discarded ? ` (${parsed.discarded} sentence${parsed.discarded === 1 ? "" : "s"} that did not pass the check left out)` : ""
            }.`
          : "No AI sentence passed the check, so the summary below is written from the data by code.",
      );
    });
  }

  function downloadMarkdown() {
    if (!view) return;
    const today = new Date().toISOString().slice(0, 10);
    const blob = new Blob([executiveMarkdown(view, summary, today)], { type: "text/markdown;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = href;
    link.download = `roadmap-executive-${today}.md`;
    link.click();
    URL.revokeObjectURL(href);
  }

  async function copyMarkdown() {
    if (!view) return;
    try {
      await navigator.clipboard.writeText(executiveMarkdown(view, summary, new Date().toISOString().slice(0, 10)));
      setNote("Copied the executive view as Markdown.");
    } catch {
      setError("Could not copy. Use Download .md instead.");
    }
  }

  function onDrop(event: DragEvent, target: string) {
    event.preventDefault();
    setOver(null);
    setDragging(null);
    const itemId = event.dataTransfer.getData(DRAG_TYPE);
    const horizon = dropHorizon(target);
    if (itemId && horizon !== undefined) move(itemId, horizon);
  }

  function dropZone(target: string) {
    return {
      onDragOver: (e: DragEvent) => {
        if (!dragging) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        if (over !== target) setOver(target);
      },
      onDragLeave: () => setOver((o) => (o === target ? null : o)),
      onDrop: (e: DragEvent) => onDrop(e, target),
    };
  }

  const alerts = view ? alertSummary(view) : [];
  const disabled = busy !== null;

  return (
    <div className="flex flex-col gap-8">
      <header className="print:hidden">
        <h1 className="text-3xl font-semibold tracking-tight">Roadmap</h1>
        <p className="mt-2 text-black/70 dark:text-white/70">
          Now / Next / Later is a view of your{" "}
          <Link className={LINK} href="/backlog">
            backlog
          </Link>
          , not a separate document: each card is a backlog item, and it should point to the objective and the
          metric it serves.
        </p>
      </header>

      <YouAreHere data={YOU_ARE_HERE.roadmap} refreshKey={view} />

      <p className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-2 text-sm text-amber-900 print:hidden dark:text-amber-200">
        {NOTICE}
      </p>

      {error && (
        <p role="alert" className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-2 text-sm text-red-800 print:hidden dark:text-red-300">
          {error}
        </p>
      )}
      {note && (
        <p role="status" className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-sm text-emerald-900 print:hidden dark:text-emerald-200">
          {note}
        </p>
      )}

      {!API_URL && <p className="text-sm text-red-700">The API address is not configured.</p>}

      {restored && !credentials && (
        <section className="rounded-xl border border-black/10 p-5 dark:border-white/15">
          <p className="text-sm">The roadmap lives in your workspace, next to the backlog.</p>
          <button type="button" className={`${BUTTON} mt-3`} onClick={startWorkspace} disabled={disabled || !API_URL}>
            {busy === "workspace" ? "Creating…" : "Start a workspace"}
          </button>
        </section>
      )}

      {credentials && !view && busy && (
        <p className="text-sm text-black/60 dark:text-white/60">
          {busy === "waking" ? "Waking up the free server (up to a minute)…" : "Loading…"}
        </p>
      )}

      {view && (
        <div role="tablist" aria-label="Roadmap views" className="flex flex-wrap items-center gap-2 print:hidden">
          {MODES.map((m) => (
            <button
              key={m.value}
              type="button"
              role="tab"
              aria-selected={mode === m.value}
              title={m.hint}
              className={mode === m.value ? `${BUTTON} px-3 py-1.5` : SECONDARY}
              onClick={() => setMode(m.value)}
            >
              {m.label}
            </button>
          ))}
          <span className="text-xs text-black/50 dark:text-white/50">{MODES.find((m) => m.value === mode)?.hint}</span>
        </div>
      )}

      {view && mode === "executive" && (
        <ExecutiveView
          view={view}
          summary={summary}
          busy={busy}
          onGenerate={generateSummary}
          onDownload={downloadMarkdown}
          onCopy={() => void copyMarkdown()}
        />
      )}

      {view && mode !== "executive" && (
        <>
          <section aria-label="Links to check" className="text-sm">
            {alerts.length === 0 ? (
              <p className="text-emerald-800 dark:text-emerald-300">
                Every card on the roadmap points to an objective and a metric.
              </p>
            ) : (
              <ul className="list-inside list-disc text-amber-900 dark:text-amber-300">
                {alerts.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            )}
          </section>

          {pending && (
            <ImpactPreview
              key={`${pending.itemId}:${JSON.stringify(pending.change)}`}
              impact={pending.impact}
              busy={busy === "confirm"}
              error={confirmError}
              onConfirm={confirmPending}
              onCancel={() => {
                setPending(null);
                setConfirmError(null);
                setNote("Cancelled. Nothing changed.");
              }}
            />
          )}

          <section aria-label="Now, Next, Later" className="grid gap-4 md:grid-cols-3">
            {view.columns.map((column) => (
              <div
                key={column.horizon}
                {...dropZone(column.horizon)}
                className={`flex min-h-40 flex-col gap-3 rounded-xl border p-3 ${
                  over === column.horizon
                    ? "border-emerald-500 bg-emerald-500/5"
                    : "border-black/10 bg-black/[0.02] dark:border-white/15 dark:bg-white/[0.03]"
                }`}
              >
                <div>
                  <h2 className="font-semibold">
                    {column.label} <span className="text-sm font-normal text-black/50 dark:text-white/50">({column.cards.length})</span>
                  </h2>
                  <p className="text-xs text-black/50 dark:text-white/50">{HORIZON_HINT[column.horizon]}</p>
                </div>
                {column.cards.length === 0 && (
                  <p className="text-xs text-black/40 dark:text-white/40">Drag a card here, or use “Move to”.</p>
                )}
                {column.cards.map((card) => (
                  <RoadmapCard
                    key={card.item_id}
                    card={card}
                    view={view}
                    detail={mode === "team"}
                    disabled={disabled}
                    onMove={(h) => move(card.item_id, h)}
                    onLink={(o, m) => relink(card, o, m)}
                    onDependencies={(ids) => requestPreview(card.item_id, { dependencies: ids })}
                    onDragStart={() => setDragging(card.item_id)}
                    onDragEnd={() => {
                      setDragging(null);
                      setOver(null);
                    }}
                  />
                ))}
              </div>
            ))}
          </section>

          <section
            aria-label="Not on the roadmap yet"
            {...dropZone("unplanned")}
            className={`rounded-xl border border-dashed p-3 ${over === "unplanned" ? "border-emerald-500" : "border-black/20 dark:border-white/25"}`}
          >
            <h2 className="font-semibold">Not on the roadmap yet ({view.unplanned.length})</h2>
            <p className="text-xs text-black/50 dark:text-white/50">
              Backlog items with no horizon. Drag one to a column, or use “Move to”.
              {view.dropped > 0 && ` ${view.dropped} dropped item${view.dropped === 1 ? " is" : "s are"} left out.`}
            </p>
            {view.unplanned.length === 0 && view.columns.every((c) => c.cards.length === 0) && (
              <p className="mt-2 text-sm">
                Your backlog is empty.{" "}
                <Link className={LINK} href="/backlog">
                  Add items in the Backlog
                </Link>{" "}
                (or import a CSV with an <code>objective</code>, <code>metric</code> and <code>horizon</code> column).
              </p>
            )}
            <div className="mt-3 grid gap-3 md:grid-cols-3">
              {view.unplanned.map((card) => (
                <RoadmapCard
                  key={card.item_id}
                  card={card}
                  view={view}
                  detail={mode === "team"}
                  disabled={disabled}
                  onMove={(h) => move(card.item_id, h)}
                  onLink={(o, m) => relink(card, o, m)}
                  onDependencies={(ids) => requestPreview(card.item_id, { dependencies: ids })}
                  onDragStart={() => setDragging(card.item_id)}
                  onDragEnd={() => {
                    setDragging(null);
                    setOver(null);
                  }}
                />
              ))}
            </div>
          </section>

          <RisksPanel view={view} disabled={disabled} save={save} />

          <ObjectivesPanel view={view} disabled={disabled} save={save} />
        </>
      )}
    </div>
  );
}

function RoadmapCard({
  card,
  view,
  detail,
  disabled,
  onMove,
  onLink,
  onDependencies,
  onDragStart,
  onDragEnd,
}: {
  card: Card;
  view: RoadmapView;
  /** Visao do time (F5-S3): dependencias, evidencia e riscos abertos. */
  detail: boolean;
  disabled: boolean;
  onMove: (horizon: Horizon | null) => void;
  onLink: (objectiveId: string | null, metricId: string | null) => Promise<boolean>;
  onDependencies: (itemIds: string[]) => Promise<string | null>;
  onDragStart: () => void;
  onDragEnd: () => void;
}) {
  const [linking, setLinking] = useState(false);
  const [editingDeps, setEditingDeps] = useState(false);
  const [deps, setDeps] = useState<string[]>([]);
  const [depsError, setDepsError] = useState<string | null>(null);

  function openDeps() {
    setDeps(card.depends_on.map((d) => d.item_id));
    setDepsError(null);
    setEditingDeps(true);
  }

  async function submitDeps(event: FormEvent) {
    event.preventDefault();
    // Abre a previa (nada e gravado); um ciclo volta como erro aqui.
    const problem = await onDependencies(deps);
    setDepsError(problem);
    if (!problem) setEditingDeps(false);
  }

  const others = allCards(view).filter((c) => c.item_id !== card.item_id);
  const [objectiveId, setObjectiveId] = useState(card.objective?.objective_id ?? "");
  const [metricId, setMetricId] = useState(card.metric?.metric_id ?? "");

  function openLinks() {
    setObjectiveId(card.objective?.objective_id ?? "");
    setMetricId(card.metric?.metric_id ?? "");
    setLinking(true);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await onLink(objectiveId || null, metricId || null)) setLinking(false);
  }

  return (
    <article
      draggable={!disabled}
      onDragStart={(e) => {
        e.dataTransfer.setData(DRAG_TYPE, card.item_id);
        e.dataTransfer.effectAllowed = "move";
        onDragStart();
      }}
      onDragEnd={onDragEnd}
      className="cursor-grab rounded-lg border border-black/10 bg-white p-3 text-sm shadow-sm active:cursor-grabbing dark:border-white/15 dark:bg-black"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="font-medium">{card.title}</p>
        <span className="shrink-0 rounded bg-black/5 px-1.5 py-0.5 text-xs dark:bg-white/10">
          {STATUS_LABEL[card.status] ?? card.status}
        </span>
      </div>
      <dl className="mt-2 space-y-1 text-xs">
        <div>
          <dt className="inline text-black/50 dark:text-white/50">Objective: </dt>
          <dd className="inline">
            {card.objective ? card.objective.title : <span className={ALERT_BADGE}>{ALERT_NO_OBJECTIVE}</span>}
          </dd>
        </div>
        <div>
          <dt className="inline text-black/50 dark:text-white/50">Metric: </dt>
          <dd className="inline">{card.metric ? card.metric.name : <span className={ALERT_BADGE}>no metric</span>}</dd>
        </div>
        {card.depends_on.length > 0 && (
          <div>
            <dt className="inline text-black/50 dark:text-white/50">Depends on: </dt>
            <dd className="inline">{card.depends_on.map((d) => d.title).join(" · ")}</dd>
          </div>
        )}
      </dl>
      {card.blocked_by.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs">
          {card.blocked_by.map((b) => (
            <li key={b.item_id}>
              <span className="rounded bg-red-500/15 px-1.5 py-0.5 text-red-900 dark:text-red-300">{b.text}</span>
            </li>
          ))}
        </ul>
      )}
      {detail && <CardDetail card={card} risks={risksFor(card, view.risks)} />}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label className="text-xs">
          <span className="sr-only">Move “{card.title}” to</span>
          <select
            className={SMALL_FIELD}
            value={card.horizon ?? ""}
            disabled={disabled}
            onChange={(e) => onMove((e.target.value || null) as Horizon | null)}
          >
            <option value="">Move to… (not on the roadmap)</option>
            {HORIZON_ORDER.map((h) => (
              <option key={h} value={h}>
                {card.horizon === h ? `${HORIZON_LABEL[h]} (here)` : `Move to ${HORIZON_LABEL[h]}`}
              </option>
            ))}
          </select>
        </label>
        {!linking && (
          <button type="button" className={`${SECONDARY} px-2 py-1 text-xs`} disabled={disabled} onClick={openLinks}>
            Link objective / metric
          </button>
        )}
        {!editingDeps && (
          <button type="button" className={`${SECONDARY} px-2 py-1 text-xs`} disabled={disabled} onClick={openDeps}>
            Dependencies…
          </button>
        )}
      </div>
      {editingDeps && (
        <form onSubmit={submitDeps} className="mt-3 space-y-2 border-t border-black/10 pt-3 dark:border-white/15">
          <p className="text-xs">“{card.title}” depends on:</p>
          {others.length === 0 && <p className="text-xs">No other items in the backlog.</p>}
          <div className="max-h-40 space-y-1 overflow-y-auto">
            {others.map((o) => (
              <label key={o.item_id} className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  checked={deps.includes(o.item_id)}
                  disabled={disabled}
                  onChange={(e) =>
                    setDeps(e.target.checked ? [...deps, o.item_id] : deps.filter((d) => d !== o.item_id))
                  }
                />
                {o.title}
                <span className="text-black/50 dark:text-white/50">
                  ({o.horizon ? HORIZON_LABEL[o.horizon] : "not on the roadmap"})
                </span>
              </label>
            ))}
          </div>
          {depsError && (
            <p role="alert" className="text-xs text-red-700 dark:text-red-400">
              {depsError}
            </p>
          )}
          <div className="flex gap-2">
            <button type="submit" className={`${BUTTON} px-3 py-1 text-xs`} disabled={disabled}>
              Preview the impact
            </button>
            <button type="button" className={`${SECONDARY} px-2 py-1 text-xs`} onClick={() => setEditingDeps(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {linking && (
        <form onSubmit={submit} className="mt-3 space-y-2 border-t border-black/10 pt-3 dark:border-white/15">
          {view.objectives.length === 0 && view.metrics.length === 0 ? (
            <p className="text-xs">Add an objective or a metric below first.</p>
          ) : null}
          <label className="block text-xs">
            Objective
            <select className={`${SMALL_FIELD} mt-1`} value={objectiveId} onChange={(e) => setObjectiveId(e.target.value)} disabled={disabled}>
              <option value="">None</option>
              {view.objectives.map((o) => (
                <option key={o.objective_id} value={o.objective_id}>
                  {o.period ? `${o.title} (${o.period})` : o.title}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs">
            Metric
            <select className={`${SMALL_FIELD} mt-1`} value={metricId} onChange={(e) => setMetricId(e.target.value)} disabled={disabled}>
              <option value="">None</option>
              {metricsFor(view, objectiveId || null).map((m) => (
                <option key={m.metric_id} value={m.metric_id}>
                  {metricLabel(m)}
                </option>
              ))}
            </select>
          </label>
          <div className="flex gap-2">
            <button type="submit" className={`${BUTTON} px-3 py-1 text-xs`} disabled={disabled}>
              Save links
            </button>
            <button type="button" className={`${SECONDARY} px-2 py-1 text-xs`} onClick={() => setLinking(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </article>
  );
}

function CardDetail({ card, risks }: { card: Card; risks: Risk[] }) {
  const evidence = evidenceLines(card.evidence);
  return (
    <div className="mt-2 space-y-1 border-t border-black/10 pt-2 text-xs dark:border-white/15">
      <p>
        <span className="text-black/50 dark:text-white/50">Evidence: </span>
        {evidence.length ? evidence.join(" · ") : <span className={ALERT_BADGE}>no evidence linked</span>}
      </p>
      <p>
        <span className="text-black/50 dark:text-white/50">Dependencies: </span>
        {card.depends_on.length ? card.depends_on.map((d) => d.title).join(" · ") : "none"}
      </p>
      {risks.length > 0 && (
        <ul className="space-y-0.5">
          {risks.map((r) => (
            <li key={r.risk_id}>
              <span className="rounded bg-red-500/10 px-1.5 py-0.5">
                {KIND_LABEL[r.kind]}: {r.title} · {r.owner ? `owner ${r.owner}` : "no owner"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RisksPanel({ view, disabled, save }: { view: RoadmapView; disabled: boolean; save: Save }) {
  const [form, setForm] = useState<RiskForm>(EMPTY_RISK);
  const [editing, setEditing] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const items = allCards(view);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = riskBody(form);
    if (typeof body === "string") return setProblem(body);
    const failed = editing
      ? await save(`/roadmap/risks/${editing}`, "PATCH", body, `Saved "${body.title}".`)
      : await save("/roadmap/risks", "POST", body, `Added "${body.title}".`);
    setProblem(failed);
    if (!failed) {
      setForm(EMPTY_RISK);
      setEditing(null);
    }
  }

  async function toggle(r: Risk) {
    const status = r.status === "open" ? "closed" : "open";
    setProblem(await save(`/roadmap/risks/${r.risk_id}`, "PATCH", { status }, `"${r.title}" is ${statusLabel(r.kind, status).toLowerCase()}.`));
  }

  async function remove(r: Risk) {
    if (!window.confirm(`Delete "${r.title}"?`)) return;
    setProblem(await save(`/roadmap/risks/${r.risk_id}`, "DELETE", null, `Deleted "${r.title}".`));
  }

  const open = openRisks(view.risks).length;

  return (
    <section aria-label="Risks, blockers and pending decisions" className="rounded-xl border border-black/10 p-4 dark:border-white/15">
      <h2 className="font-semibold">
        Risks, blockers and pending decisions ({open} open)
      </h2>
      <p className="text-xs text-black/50 dark:text-white/50">
        Each one with an owner and, when it concerns one, the backlog item. They go to the executive view.
      </p>
      <ul className="mt-3 space-y-2 text-sm">
        {view.risks.map((r) => (
          <li key={r.risk_id} className={`flex items-start justify-between gap-2 ${r.status === "closed" ? "opacity-60" : ""}`}>
            <span>
              <span className="mr-1 rounded bg-black/5 px-1.5 py-0.5 text-xs dark:bg-white/10">{KIND_LABEL[r.kind]}</span>
              {r.title}
              <span className="block text-xs text-black/50 dark:text-white/50">
                {statusLabel(r.kind, r.status)} · {r.owner ? `owner: ${r.owner}` : <span className={ALERT_BADGE}>no owner</span>}
                {r.item_title && ` · on “${r.item_title}”`}
                {r.note && ` · ${r.note}`}
              </span>
            </span>
            <span className="flex shrink-0 flex-wrap justify-end gap-1">
              <button type="button" className={`${SECONDARY} px-2 py-0.5 text-xs`} disabled={disabled} onClick={() => void toggle(r)}>
                {r.status === "open" ? (r.kind === "decision" ? "Mark decided" : "Close") : "Reopen"}
              </button>
              <button
                type="button"
                className={`${SECONDARY} px-2 py-0.5 text-xs`}
                disabled={disabled}
                onClick={() => {
                  setEditing(r.risk_id);
                  setForm(riskFormOf(r));
                  setProblem(null);
                }}
              >
                Edit
              </button>
              <button type="button" className={`${SECONDARY} px-2 py-0.5 text-xs`} disabled={disabled} onClick={() => void remove(r)}>
                Delete
              </button>
            </span>
          </li>
        ))}
      </ul>
      <form onSubmit={submit} className="mt-4 grid gap-2 md:grid-cols-2">
        <label className="block text-sm">
          Kind
          <select className={`${FIELD} mt-1`} value={form.kind} disabled={disabled} onChange={(e) => setForm({ ...form, kind: e.target.value as RiskKind })}>
            {(Object.keys(KIND_LABEL) as RiskKind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k]}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          {editing ? "Edit" : "New"} — what is it?
          <input className={`${FIELD} mt-1`} value={form.title} maxLength={MAX_RISK_TITLE_CHARS} disabled={disabled} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="Legal has not reviewed the audit log export" />
        </label>
        <label className="block text-sm">
          Owner
          <input className={`${FIELD} mt-1`} value={form.owner} maxLength={MAX_OWNER_CHARS} disabled={disabled} onChange={(e) => setForm({ ...form, owner: e.target.value })} placeholder="Ana (Legal)" />
        </label>
        <label className="block text-sm">
          Backlog item (optional)
          <select className={`${FIELD} mt-1`} value={form.item_id} disabled={disabled} onChange={(e) => setForm({ ...form, item_id: e.target.value })}>
            <option value="">None</option>
            {items.map((c) => (
              <option key={c.item_id} value={c.item_id}>
                {c.title}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm md:col-span-2">
          Note (optional)
          <input className={`${FIELD} mt-1`} value={form.note} maxLength={MAX_NOTE_CHARS} disabled={disabled} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        </label>
        {problem && <p role="alert" className="text-sm text-red-700 md:col-span-2 dark:text-red-400">{problem}</p>}
        <div className="flex gap-2 md:col-span-2">
          <button type="submit" className={BUTTON} disabled={disabled}>
            {editing ? "Save" : "Add"}
          </button>
          {editing && (
            <button type="button" className={SECONDARY} onClick={() => { setEditing(null); setForm(EMPTY_RISK); setProblem(null); }}>
              Cancel
            </button>
          )}
        </div>
      </form>
    </section>
  );
}

function ExecutiveView({
  view,
  summary,
  busy,
  onGenerate,
  onDownload,
  onCopy,
}: {
  view: RoadmapView;
  summary: Summary | null;
  busy: string | null;
  onGenerate: () => void;
  onDownload: () => void;
  onCopy: () => void;
}) {
  const open = openRisks(view.risks);
  const nothingPlanned = view.columns.every((c) => c.cards.length === 0);
  return (
    <section aria-label="Executive view" className="flex flex-col gap-6">
      <div className="flex flex-wrap gap-2 print:hidden">
        <button type="button" className={BUTTON} disabled={busy !== null || nothingPlanned} onClick={onGenerate}>
          {busy === "summary" ? "Writing the summary…" : summary ? "Write the summary again" : "Write the summary (AI)"}
        </button>
        <button type="button" className={SECONDARY} onClick={onDownload}>
          Download .md
        </button>
        <button type="button" className={SECONDARY} onClick={onCopy}>
          Copy Markdown
        </button>
        <button type="button" className={SECONDARY} onClick={() => window.print()}>
          Print / save as PDF
        </button>
      </div>
      {nothingPlanned && (
        <p className="text-sm print:hidden">Nothing is on the roadmap yet: move backlog items to Now, Next or Later on the Board first.</p>
      )}

      <article className="rounded-xl border border-black/10 p-6 print:border-0 print:p-0 dark:border-white/15">
        <h2 className="text-2xl font-semibold">Roadmap — executive view</h2>
        <p className="text-xs text-black/50 dark:text-white/50">{new Date().toISOString().slice(0, 10)}</p>

        {summary && summary.bullets.length > 0 && (
          <div className="mt-4">
            <h3 className="font-semibold">Summary</h3>
            <ul className="mt-1 list-inside list-disc text-sm">
              {summary.bullets.map((b) => (
                <li key={b.text}>{b.text}</li>
              ))}
            </ul>
            <p className="mt-1 text-xs text-black/50 dark:text-white/50">
              {summary.source === "model"
                ? `Written by AI (${summary.model ?? "model"}) from the roadmap data; every item it names was checked to exist.`
                : "Written from the roadmap data by code (no AI sentence passed the check)."}
            </p>
          </div>
        )}

        <h3 className="mt-6 font-semibold">Objectives</h3>
        {view.objectives.length === 0 && <p className="text-sm">No objectives yet.</p>}
        <ul className="mt-1 space-y-1 text-sm">
          {view.objectives.map((o) => (
            <li key={o.objective_id}>
              <span className="font-medium">{o.title}</span>
              {o.period && <span className="text-black/50 dark:text-white/50"> · {o.period}</span>}
              {view.metrics
                .filter((m) => m.objective_id === o.objective_id)
                .map((m) => (
                  <span key={m.metric_id} className="block pl-4 text-xs">
                    {metricLabel(m)}
                  </span>
                ))}
            </li>
          ))}
        </ul>

        <div className="mt-6 grid gap-4 md:grid-cols-3 print:grid-cols-3">
          {view.columns.map((col) => (
            <div key={col.horizon}>
              <h3 className="font-semibold">
                {col.label} ({col.cards.length})
              </h3>
              {col.cards.length === 0 && <p className="text-sm text-black/50 dark:text-white/50">Nothing planned.</p>}
              <ul className="mt-1 space-y-2 text-sm">
                {col.cards.map((c) => (
                  <li key={c.item_id}>
                    <span className="font-medium">{c.title}</span>
                    <span className="block text-xs text-black/60 dark:text-white/60">
                      {c.objective ? c.objective.title : ALERT_NO_OBJECTIVE} · {c.metric ? c.metric.name : "no metric"}
                    </span>
                    {c.blocked_by.map((b) => (
                      <span key={b.item_id} className="block text-xs text-red-800 dark:text-red-300">
                        {b.text}
                      </span>
                    ))}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        <h3 className="mt-6 font-semibold">Risks, blockers and pending decisions ({open.length} open)</h3>
        {open.length === 0 && <p className="text-sm">None open.</p>}
        <ul className="mt-1 space-y-1 text-sm">
          {open.map((r) => (
            <li key={r.risk_id}>
              {KIND_LABEL[r.kind]}: {r.title} · {r.owner ? `owner: ${r.owner}` : "no owner"}
              {r.item_title && ` · on “${r.item_title}”`}
            </li>
          ))}
        </ul>

        <h3 className="mt-6 font-semibold">Recent decisions</h3>
        {view.recent_decisions.length === 0 && <p className="text-sm">No decisions recorded yet.</p>}
        <ul className="mt-1 space-y-1 text-sm">
          {view.recent_decisions.slice(0, 5).map((d) => (
            <li key={d.decision_id}>
              <span className="text-black/50 dark:text-white/50">{d.created_at.slice(0, 10)}: </span>
              <span className="font-medium">{d.item_title}</span> {d.text}
              {d.reason && <span className="text-black/60 dark:text-white/60"> — “{d.reason}”</span>}
            </li>
          ))}
        </ul>
      </article>
    </section>
  );
}

type Save = (path: string, method: "POST" | "PATCH" | "DELETE", body: unknown, done: string) => Promise<string | null>;

function ObjectivesPanel({ view, disabled, save }: { view: RoadmapView; disabled: boolean; save: Save }) {
  const [objective, setObjective] = useState<ObjectiveForm>(EMPTY_OBJECTIVE);
  const [editingObjective, setEditingObjective] = useState<string | null>(null);
  const [objectiveError, setObjectiveError] = useState<string | null>(null);
  const [metric, setMetric] = useState<MetricForm>(EMPTY_METRIC);
  const [editingMetric, setEditingMetric] = useState<string | null>(null);
  const [metricError, setMetricError] = useState<string | null>(null);

  async function submitObjective(event: FormEvent) {
    event.preventDefault();
    const body = objectiveBody(objective);
    if (typeof body === "string") return setObjectiveError(body);
    const problem = editingObjective
      ? await save(`/objectives/${editingObjective}`, "PATCH", body, `Saved the objective "${body.title}".`)
      : await save("/objectives", "POST", body, `Added the objective "${body.title}".`);
    setObjectiveError(problem);
    if (!problem) {
      setObjective(EMPTY_OBJECTIVE);
      setEditingObjective(null);
    }
  }

  async function submitMetric(event: FormEvent) {
    event.preventDefault();
    const body = metricBody(metric);
    if (typeof body === "string") return setMetricError(body);
    const problem = editingMetric
      ? await save(`/metrics/${editingMetric}`, "PATCH", body, `Saved the metric "${body.name}".`)
      : await save("/metrics", "POST", body, `Added the metric "${body.name}".`);
    setMetricError(problem);
    if (!problem) {
      setMetric(EMPTY_METRIC);
      setEditingMetric(null);
    }
  }

  async function remove(kind: "objective" | "metric", id: string, name: string) {
    const used = usage(view, kind, id);
    const warning = used ? ` ${used} item${used === 1 ? "" : "s"} will lose this link.` : "";
    if (!window.confirm(`Delete the ${kind} "${name}"?${warning} The items stay in the backlog.`)) return;
    const problem = await save(`/${kind === "objective" ? "objectives" : "metrics"}/${id}`, "DELETE", null, `Deleted the ${kind} "${name}".`);
    if (kind === "objective") setObjectiveError(problem);
    else setMetricError(problem);
  }

  const objectiveTitle = (id: string | null) => view.objectives.find((o) => o.objective_id === id)?.title;

  return (
    <section aria-label="Objectives and metrics" className="grid gap-6 md:grid-cols-2">
      <div className="rounded-xl border border-black/10 p-4 dark:border-white/15">
        <h2 className="font-semibold">Objectives ({view.objectives.length})</h2>
        <p className="text-xs text-black/50 dark:text-white/50">The outcomes the roadmap serves, e.g. “Enterprise churn below 3%”.</p>
        <ul className="mt-3 space-y-2 text-sm">
          {view.objectives.map((o) => (
            <li key={o.objective_id} className="flex items-start justify-between gap-2">
              <span>
                {o.title}
                {o.period && <span className="text-black/50 dark:text-white/50"> · {o.period}</span>}
                <span className="block text-xs text-black/50 dark:text-white/50">
                  {usage(view, "objective", o.objective_id)} item(s)
                </span>
              </span>
              <span className="flex shrink-0 flex-wrap justify-end gap-1">
                <button
                  type="button"
                  className={`${SECONDARY} px-2 py-0.5 text-xs`}
                  disabled={disabled}
                  onClick={() => {
                    setEditingObjective(o.objective_id);
                    setObjective(objectiveFormOf(o));
                    setObjectiveError(null);
                  }}
                >
                  Edit
                </button>
                <button type="button" className={`${SECONDARY} px-2 py-0.5 text-xs`} disabled={disabled} onClick={() => remove("objective", o.objective_id, o.title)}>
                  Delete
                </button>
              </span>
            </li>
          ))}
        </ul>
        <form onSubmit={submitObjective} className="mt-4 space-y-2">
          <label className="block text-sm">
            {editingObjective ? "Edit objective" : "New objective"}
            <input className={`${FIELD} mt-1`} value={objective.title} maxLength={MAX_TITLE_CHARS} disabled={disabled} onChange={(e) => setObjective({ ...objective, title: e.target.value })} placeholder="Enterprise churn below 3%" />
          </label>
          <label className="block text-sm">
            Period (optional)
            <input className={`${FIELD} mt-1`} value={objective.period} maxLength={MAX_PERIOD_CHARS} disabled={disabled} onChange={(e) => setObjective({ ...objective, period: e.target.value })} placeholder="Q1 2027" />
          </label>
          <label className="block text-sm">
            Description (optional)
            <textarea className={`${FIELD} mt-1 h-16`} value={objective.description} maxLength={MAX_DESCRIPTION_CHARS} disabled={disabled} onChange={(e) => setObjective({ ...objective, description: e.target.value })} />
          </label>
          {objectiveError && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{objectiveError}</p>}
          <div className="flex gap-2">
            <button type="submit" className={BUTTON} disabled={disabled}>
              {editingObjective ? "Save objective" : "Add objective"}
            </button>
            {editingObjective && (
              <button type="button" className={SECONDARY} onClick={() => { setEditingObjective(null); setObjective(EMPTY_OBJECTIVE); setObjectiveError(null); }}>
                Cancel
              </button>
            )}
          </div>
        </form>
      </div>

      <div className="rounded-xl border border-black/10 p-4 dark:border-white/15">
        <h2 className="font-semibold">Metrics ({view.metrics.length})</h2>
        <p className="text-xs text-black/50 dark:text-white/50">How you will know: a baseline, a target and how it is measured.</p>
        <ul className="mt-3 space-y-2 text-sm">
          {view.metrics.map((m) => (
            <li key={m.metric_id} className="flex items-start justify-between gap-2">
              <span>
                {metricLabel(m)}
                <span className="block text-xs text-black/50 dark:text-white/50">
                  {m.objective_id ? `Objective: ${objectiveTitle(m.objective_id) ?? "—"}` : "No objective"} ·{" "}
                  {usage(view, "metric", m.metric_id)} item(s)
                  {m.how_to_measure && ` · ${m.how_to_measure}`}
                </span>
              </span>
              <span className="flex shrink-0 flex-wrap justify-end gap-1">
                <button
                  type="button"
                  className={`${SECONDARY} px-2 py-0.5 text-xs`}
                  disabled={disabled}
                  onClick={() => {
                    setEditingMetric(m.metric_id);
                    setMetric(metricFormOf(m));
                    setMetricError(null);
                  }}
                >
                  Edit
                </button>
                <button type="button" className={`${SECONDARY} px-2 py-0.5 text-xs`} disabled={disabled} onClick={() => remove("metric", m.metric_id, m.name)}>
                  Delete
                </button>
              </span>
            </li>
          ))}
        </ul>
        <form onSubmit={submitMetric} className="mt-4 space-y-2">
          <label className="block text-sm">
            {editingMetric ? "Edit metric" : "New metric"}
            <input className={`${FIELD} mt-1`} value={metric.name} maxLength={MAX_TITLE_CHARS} disabled={disabled} onChange={(e) => setMetric({ ...metric, name: e.target.value })} placeholder="Monthly enterprise churn" />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="block text-sm">
              Baseline
              <input className={`${FIELD} mt-1`} value={metric.baseline} maxLength={MAX_VALUE_CHARS} disabled={disabled} onChange={(e) => setMetric({ ...metric, baseline: e.target.value })} placeholder="4.1%" />
            </label>
            <label className="block text-sm">
              Target
              <input className={`${FIELD} mt-1`} value={metric.target} maxLength={MAX_VALUE_CHARS} disabled={disabled} onChange={(e) => setMetric({ ...metric, target: e.target.value })} placeholder="3%" />
            </label>
          </div>
          <label className="block text-sm">
            How to measure (optional)
            <input className={`${FIELD} mt-1`} value={metric.how_to_measure} maxLength={MAX_HOW_CHARS} disabled={disabled} onChange={(e) => setMetric({ ...metric, how_to_measure: e.target.value })} placeholder="Cancelled accounts ÷ active accounts, monthly" />
          </label>
          <label className="block text-sm">
            Objective (optional)
            <select className={`${FIELD} mt-1`} value={metric.objective_id} disabled={disabled} onChange={(e) => setMetric({ ...metric, objective_id: e.target.value })}>
              <option value="">None</option>
              {view.objectives.map((o) => (
                <option key={o.objective_id} value={o.objective_id}>
                  {o.title}
                </option>
              ))}
            </select>
          </label>
          {metricError && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{metricError}</p>}
          <div className="flex gap-2">
            <button type="submit" className={BUTTON} disabled={disabled}>
              {editingMetric ? "Save metric" : "Add metric"}
            </button>
            {editingMetric && (
              <button type="button" className={SECONDARY} onClick={() => { setEditingMetric(null); setMetric(EMPTY_METRIC); setMetricError(null); }}>
                Cancel
              </button>
            )}
          </div>
        </form>
      </div>
    </section>
  );
}
