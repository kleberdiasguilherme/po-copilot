"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { readWorkspace, workspaceHeaders, writeWorkspace, type WorkspaceCredentials } from "../context/workspace";
import { changeLine, confirmBody, parseImpact, splitPatch, type Impact, type RoadmapChange } from "../roadmap/impact";
import { ImpactPreview } from "../roadmap/impact-preview";
import { YOU_ARE_HERE } from "../status";
import { browserSessionStorage, byokHeaders, modelLabel, readByok, usingOwnKey } from "../user-story/byok";
import { feedbackHref, storyHref } from "../user-story/opportunity";
import { browserStorage } from "../user-story/saved";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import {
  CSV_EXAMPLE,
  EMPTY_FORM,
  IMPACT_LABEL,
  IMPACT_STEPS,
  HORIZONS,
  NUMBER_FIELDS,
  RISKS,
  STATUSES,
  WSJF_FIELDS,
  WSJF_STEPS,
  canSuggest,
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
  suggestionNote,
  unconfirmedSuggestions,
  type BacklogItem,
  type EditableField,
  type ItemForm,
} from "./backlog";
import {
  EMPTY_DECISION,
  MAX_DECIDED_BY_CHARS,
  MAX_REASON_CHARS,
  checkDecision,
  decidedRows,
  decisionBody,
  decisionNote,
  dormantNote,
  logLine,
  parseDecisionLog,
  type DecidedRow,
  type DecisionForm,
  type DecisionLog,
  type DecisionRecord,
  type FormProblem,
} from "./decisions";
import {
  applyDecisions,
  applyOverrides,
  configKey,
  displayRows,
  fieldValueText,
  overrideNotes,
  rankItems,
  sensitivity,
  sensitivitySummary,
  serverMatches,
  stepNote,
  type Override,
  type SensitivityLine,
  type SensitivityStep,
  type ServerRanking,
} from "./prioritization";
import {
  DEFAULT_CONFIG,
  formatScore,
  parseMultiplier,
  parseRanking,
  rankingQuery,
  rationaleStatus,
  rationaleSummary,
  type RankingConfig,
} from "./ranking";

const API_URL = process.env.NEXT_PUBLIC_API_URL;
const NOTICE =
  "Demo workspace — do not upload confidential data. Deleted after 7 days of inactivity.";
const EXPIRED_MESSAGE =
  "Your workspace was not found: it was deleted after 7 days without use, or from another tab. Start a new one.";
// O modelo de colunas do CSV (US-065), no repo publico.
const IMPORT_GUIDE_URL =
  "https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/backlog-import.md";
const MAX_IMPORT_BYTES = 256 * 1024;

type Busy =
  | null
  | "waking"
  | "workspace"
  | "load"
  | "save"
  | "delete"
  | "import"
  | "link"
  | "rationale"
  | "suggest"
  | "confirm"
  | "decision"
  | "preview"
  | "roadmap";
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

  const [config, setConfig] = useState<RankingConfig>(DEFAULT_CONFIG);
  const configRef = useRef<RankingConfig>(DEFAULT_CONFIG);
  // A resposta da API (justificativa guardada) e a config com que foi pedida.
  // Posicao, score e conta da tela sao calculados aqui, na hora (F4-S3).
  const [server, setServer] = useState<ServerRanking | null>(null);
  const rankingRequest = useRef(0);
  // Valores de "e se" ainda nao salvos, por item.
  const [overrides, setOverrides] = useState<Record<string, Override>>({});
  const [suggesting, setSuggesting] = useState<string | null>(null);
  // F4-S4: as decisoes em vigor e o registro (GET .../backlog/decisions).
  const [decisions, setDecisions] = useState<DecisionLog | null>(null);

  const [form, setForm] = useState<ItemForm>(EMPTY_FORM);
  const [editing, setEditing] = useState<BacklogItem | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const formRef = useRef<HTMLElement>(null);
  // F5-S2: a mudanca de horizonte/status/dependencias esperando confirmacao.
  const [pendingChange, setPendingChange] = useState<{
    item: BacklogItem;
    change: RoadmapChange;
    rest: Record<string, unknown>;
    impact: Impact;
  } | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);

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
    // Os valores de "e se" valiam para a lista antiga.
    setOverrides({});
    const log = await call(`/api/workspaces/${creds.id}/backlog/decisions`, { headers: workspaceHeaders(creds) });
    const parsedLog = log.status === 200 ? parseDecisionLog(log.body) : null;
    if (!parsedLog) return setError(detail(log, "Could not load your decisions. Try again."));
    setDecisions(parsedLog);
    await loadRanking(creds, configRef.current);
  }

  // Grava uma decisao (motivo obrigatorio, conferido antes na tela e de novo
  // na API). Devolve a mensagem de erro para o painel, ou null se gravou.
  async function saveDecision(itemId: string, title: string, decision: DecisionForm): Promise<string | null> {
    if (!credentials || busy) return "Wait for the current action to finish.";
    let problem: string | null = null;
    await run("decision", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/backlog/${itemId}/decision`, {
        method: "POST",
        body: JSON.stringify(decisionBody(decision, configRef.current)),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      if (result.status !== 201) {
        problem = detail(result, "Could not save the decision. Try again.");
        return;
      }
      setNote(
        decision.action === "clear"
          ? `Cleared your decision on "${title}": it follows the computed ranking again.`
          : `Decision recorded for "${title}". A recalculation keeps it; the computed position is shown next to it.`,
      );
      await loadItems(credentials);
    });
    return problem;
  }

  // A tela recalcula o ranking sozinha (prioritization.ts, a mesma formula da
  // API). A API so devolve a justificativa guardada e se ela esta
  // desatualizada; sem modelo, nao gasta nada. A resposta de um pedido antigo
  // e ignorada.
  async function loadRanking(creds: WorkspaceCredentials, cfg: RankingConfig) {
    const request = ++rankingRequest.current;
    const result = await call(`/api/workspaces/${creds.id}/backlog/ranking${rankingQuery(cfg)}`, {
      headers: workspaceHeaders(creds),
    });
    if (request !== rankingRequest.current) return;
    const parsed = result.status === 200 ? parseRanking(result.body) : null;
    if (!parsed) return setError(detail(result, "Could not load the saved rationale. Try again."));
    setServer({ result: parsed, configKey: configKey(cfg) });
  }

  // Trocar modelo ou pesos: o ranking muda na hora; a justificativa guardada
  // vem depois, em segundo plano, sem travar a tela.
  function changeConfig(next: RankingConfig) {
    setConfig(next);
    configRef.current = next;
    if (!credentials) return;
    loadRanking(credentials, next).catch(() => undefined);
  }

  function tryValue(itemId: string, patch: Override) {
    setNote(null);
    setOverrides((current) => ({ ...current, [itemId]: { ...current[itemId], ...patch } }));
  }

  // Salvar os valores de "e se": viram valores seus (proveniencia "you").
  function saveOverrides() {
    if (!credentials || !items) return;
    const pending = Object.entries(overrides);
    if (pending.length === 0) return;
    void run("save", async () => {
      for (const [itemId, patch] of pending) {
        const result = await call(`/api/workspaces/${credentials.id}/backlog/${itemId}`, {
          method: "PATCH",
          body: JSON.stringify(patch),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        });
        if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
        if (result.status !== 200) {
          setError(detail(result, "Could not save the values. Try again."));
          await loadItems(credentials);
          return;
        }
      }
      setNote(`Saved ${pending.length === 1 ? "the new value" : "the new values"} as yours.`);
      await loadItems(credentials);
    });
  }

  function aiHeaders(): Record<string, string> {
    return byokHeaders(readByok(browserSessionStorage(), browserStorage()));
  }

  function explainRanking() {
    if (!credentials) return;
    void run("rationale", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/backlog/ranking/rationale`, {
        method: "POST",
        body: JSON.stringify(configRef.current),
        headers: { ...workspaceHeaders(credentials), ...aiHeaders(), "Content-Type": "application/json" },
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      const parsed = result.status === 200 ? parseRanking(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not write the rationale. Try again."));
      rankingRequest.current++;
      setServer({ result: parsed, configKey: configKey(configRef.current) });
      setNote(
        parsed.rationale && parsed.rationale.discarded
          ? "Rationale written. Paragraphs whose numbers did not match the table were discarded."
          : "Rationale written; every number in it matches the table.",
      );
    });
  }

  function suggestValues(item: BacklogItem) {
    if (!credentials) return;
    setSuggesting(item.item_id);
    void run("suggest", async () => {
      try {
        const result = await call(`/api/workspaces/${credentials.id}/backlog/${item.item_id}/suggest`, {
          method: "POST",
          headers: { ...workspaceHeaders(credentials), ...aiHeaders() },
        });
        if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
        const parsed = result.status === 200 ? parseItemResponse(result.body) : null;
        if (!parsed) return setError(detail(result, "Could not get a suggestion. Try again."));
        const pending = unconfirmedSuggestions(parsed.item).length;
        setNote(
          pending
            ? `AI suggested ${pending} value${pending === 1 ? "" : "s"} for "${parsed.item.title}". They stay "AI suggested" until you confirm them.`
            : `The AI made a suggestion for "${parsed.item.title}", but your values were kept.`,
        );
        await loadItems(credentials);
      } finally {
        setSuggesting(null);
      }
    });
  }

  function confirmValues(item: BacklogItem) {
    if (!credentials) return;
    const fields = unconfirmedSuggestions(item);
    if (fields.length === 0) return;
    void run("confirm", async () => {
      const result = await call(`/api/workspaces/${credentials.id}/backlog/${item.item_id}/confirm`, {
        method: "POST",
        body: JSON.stringify({ fields }),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      const parsed = result.status === 200 ? parseItemResponse(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not confirm the values. Try again."));
      setNote(`Confirmed ${fields.join(", ")} for "${item.title}".`);
      await loadItems(credentials);
    });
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
    setPendingChange(null);
  }

  function startEdit(item: BacklogItem) {
    setPendingChange(null);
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
    // F5-S2: horizonte, status e dependencias de um item que ja existe passam
    // pela previa de impacto; o resto do formulario so e gravado junto, depois
    // de confirmado.
    const split = target ? splitPatch(body) : null;
    if (target && split?.change) {
      const change = split.change;
      void run("preview", async () => {
        const result = await call(`/api/workspaces/${credentials.id}/roadmap/preview`, {
          method: "POST",
          body: JSON.stringify({ item_id: target.item_id, change }),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        });
        if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
        const impact = result.status === 200 ? parseImpact(result.body) : null;
        if (!impact) {
          setFormError(detail(result, "Could not compute the impact. Nothing was saved."));
          return;
        }
        setPendingChange({ item: target, change, rest: split.rest, impact });
        setConfirmError(null);
      });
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

  function confirmPendingChange(reason: string, decidedBy: string) {
    if (!credentials || !pendingChange) return;
    const { item, change, rest, impact } = pendingChange;
    void run("roadmap", async () => {
      // A mudanca de roadmap primeiro (a previa confirmada vale para o item
      // como estava); o resto do formulario vai depois, pelo PATCH.
      const result = await call(`/api/workspaces/${credentials.id}/roadmap/changes`, {
        method: "POST",
        body: JSON.stringify(confirmBody(item.item_id, change, impact, reason, decidedBy)),
        headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
      });
      if (result.status === 404 && detail(result, "") === "Workspace not found.") return forget(EXPIRED_MESSAGE);
      if (result.status !== 201) {
        // 409: o backlog mudou desde a previa. A previa nova aparece no lugar.
        const fresh = await call(`/api/workspaces/${credentials.id}/roadmap/preview`, {
          method: "POST",
          body: JSON.stringify({ item_id: item.item_id, change }),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        });
        const again = result.status === 409 && fresh.status === 200 ? parseImpact(fresh.body) : null;
        if (again) setPendingChange({ item, change, rest, impact: again });
        setConfirmError(detail(result, "Could not save the change. Nothing was saved."));
        await loadItems(credentials);
        return;
      }
      if (Object.keys(rest).length > 0) {
        const saved = await call(`/api/workspaces/${credentials.id}/backlog/${item.item_id}`, {
          method: "PATCH",
          body: JSON.stringify(rest),
          headers: { ...workspaceHeaders(credentials), "Content-Type": "application/json" },
        });
        if (saved.status !== 200) {
          setPendingChange(null);
          setFormError(
            `The roadmap change was saved, but the other fields were not: ${detail(saved, "check the values and try again.")}`,
          );
          await loadItems(credentials);
          return;
        }
      }
      setPendingChange(null);
      resetForm();
      setNote(`Saved "${item.title}": ${impact.changes.map(changeLine).join(" · ")}. It is in the decision log.`);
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
        Backlog items with the inputs a ranking needs — Reach, Impact, Confidence, Effort (or the
        WSJF inputs) — plus risk, dependencies, cost and evidence links. Every value says where it
        came from: typed by <strong>you</strong>, <strong>imported</strong> from a CSV, a story or
        a feedback opportunity, or <strong>AI suggested</strong> until you confirm it. The ranking
        is computed in code; the AI only suggests inputs and writes a rationale whose numbers are
        checked against the table. You approve, change or reject each position with a reason, and a
        recalculation never overwrites your decision.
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
          <RankingSection
            config={config}
            items={items}
            server={server}
            overrides={overrides}
            titles={titles}
            busy={busy}
            onConfig={changeConfig}
            onExplain={explainRanking}
            onTry={tryValue}
            onSaveOverrides={saveOverrides}
            onDiscardOverrides={() => setOverrides({})}
            decisions={decisions}
            onDecide={saveDecision}
          />

          <DecisionLogSection decisions={decisions} />

          <section aria-labelledby="items-heading" className="mt-10">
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
                    suggesting={suggesting === item.item_id}
                    onEdit={() => startEdit(item)}
                    onDelete={() => deleteItem(item)}
                    onSuggest={() => suggestValues(item)}
                    onConfirm={() => confirmValues(item)}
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
              <label className="block text-sm">
                <span className="text-black/70 dark:text-white/70">Roadmap horizon (optional)</span>
                <select
                  className={`${FIELD} mt-1`}
                  value={form.horizon}
                  disabled={busy !== null}
                  onChange={(e) => setForm({ ...form, horizon: e.target.value as ItemForm["horizon"] })}
                >
                  <option value="">Not on the roadmap</option>
                  {HORIZONS.map((h) => (
                    <option key={h.value} value={h.value}>
                      {h.label}
                    </option>
                  ))}
                </select>
                <span className="mt-1 block text-xs text-black/50 dark:text-white/50">
                  Link the objective and the metric on the{" "}
                  <Link className={LINK} href="/roadmap">
                    Roadmap
                  </Link>
                  .
                </span>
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
                {WSJF_FIELDS.map(({ field, label }) => (
                  <label key={field} className="block text-sm">
                    <span className="text-black/70 dark:text-white/70">{label}</span>
                    <select
                      className={`${FIELD} mt-1`}
                      value={form[field]}
                      disabled={busy !== null}
                      onChange={(e) => setForm({ ...form, [field]: e.target.value })}
                    >
                      <option value="">Not estimated</option>
                      {WSJF_STEPS.map((step) => (
                        <option key={step} value={String(step)}>
                          {step}
                        </option>
                      ))}
                    </select>
                    <span className="mt-0.5 block text-xs text-black/50 dark:text-white/50">WSJF only (1–20)</span>
                  </label>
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
            {pendingChange && (
              <div className="mt-4">
                <ImpactPreview
                  key={`${pendingChange.item.item_id}:${JSON.stringify(pendingChange.change)}`}
                  impact={pendingChange.impact}
                  busy={busy === "roadmap"}
                  error={confirmError}
                  onConfirm={confirmPendingChange}
                  onCancel={() => {
                    setPendingChange(null);
                    setConfirmError(null);
                    setNote("Cancelled. Nothing was saved; your edits are still in the form.");
                  }}
                />
              </div>
            )}
          </section>

          <section aria-labelledby="import-heading" className="mt-10">
            <h2 id="import-heading" className="text-lg font-medium">
              Import a CSV
            </h2>
            <p className="mt-1 text-sm text-black/60 dark:text-white/60">
              One item per row. Only <code>title</code> is required; the other columns are{" "}
              <code>id</code>, <code>description</code>, <code>reach</code>, <code>impact</code>,{" "}
              <code>confidence</code>, <code>effort</code>, <code>business_value</code>,{" "}
              <code>time_criticality</code>, <code>risk_reduction</code> (WSJF, 1–20),{" "}
              <code>risk</code>, <code>depends_on</code> (ids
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

function RankingSection({
  config,
  items,
  server,
  overrides,
  titles,
  busy,
  onConfig,
  onExplain,
  onTry,
  onSaveOverrides,
  onDiscardOverrides,
  decisions,
  onDecide,
}: {
  config: RankingConfig;
  items: BacklogItem[] | null;
  server: ServerRanking | null;
  overrides: Record<string, Override>;
  titles: Map<string, string>;
  busy: Busy;
  onConfig: (next: RankingConfig) => void;
  onExplain: () => void;
  onTry: (itemId: string, patch: Override) => void;
  onSaveOverrides: () => void;
  onDiscardOverrides: () => void;
  decisions: DecisionLog | null;
  onDecide: (itemId: string, title: string, form: DecisionForm) => Promise<string | null>;
}) {
  const [weights, setWeights] = useState({
    low: String(config.risk_multipliers.low),
    medium: String(config.risk_multipliers.medium),
    high: String(config.risk_multipliers.high),
  });
  const [weightError, setWeightError] = useState<string | null>(null);
  const [ownKey, setOwnKey] = useState<string | null>(null);
  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- le a chave do
       visitante do storage, que so existe depois da montagem */
    const settings = readByok(browserSessionStorage(), browserStorage());
    setOwnKey(usingOwnKey(settings) ? modelLabel(settings.model || "claude-haiku-5-5") : null);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  // Recalculado a cada render: mudar um valor, uma opcao ou um "e se" muda a
  // tabela na hora, sem API e sem modelo.
  const rows = items === null ? null : displayRows(items, config, overrides, server);
  const ranked = rows?.filter((r) => r.position !== null) ?? [];
  const unranked = rows?.filter((r) => r.position === null) ?? [];
  const matches = serverMatches(config, overrides, server);
  const meta = matches ? (server?.result.rationale ?? null) : null;
  const pendingNotes = items ? overrideNotes(items, overrides) : [];
  const whatIfItems = items === null ? [] : applyOverrides(items, overrides);
  // As posicoes com os valores salvos, para mostrar "was #N" num "e se".
  const savedPositions = new Map(
    pendingNotes.length > 0 && items ? rankItems(items, config).map((r) => [r.item_id, r.position]) : [],
  );
  const [openPanel, setOpenPanel] = useState<string | null>(null);
  const [deciding, setDeciding] = useState<string | null>(null);
  // F4-S4: a ordem da tela e a calculada com as suas decisoes por cima.
  const current = decisions?.current ?? [];
  const { ordered, rejected } = decidedRows(ranked, current, applyDecisions);
  const byItem = new Map(current.filter((d) => d.item_id).map((d) => [d.item_id as string, d]));

  function applyWeights() {
    const low = parseMultiplier(weights.low);
    const medium = parseMultiplier(weights.medium);
    const high = parseMultiplier(weights.high);
    if (low === null || medium === null || high === null) {
      setWeightError("Risk factors are numbers from 0 to 1 (1 = no penalty).");
      return;
    }
    setWeightError(null);
    onConfig({ ...config, risk_multipliers: { low, medium, high } });
  }

  return (
    <section aria-labelledby="ranking-heading" className="mt-6 rounded-xl border border-black/10 p-5 dark:border-white/15">
      <h2 id="ranking-heading" className="text-lg font-medium">
        Ranking
      </h2>
      <p className="mt-1 text-sm text-black/60 dark:text-white/60">
        Computed in code from the inputs — no AI model involved. Change a value or an option and the
        ranking is recomputed right here, in your browser. Open <strong>What changes its position?</strong> on
        an item to see where one step up or down in each input would put it, and try a value before saving it.
      </p>
      <div className="mt-4 flex flex-wrap items-end gap-4 text-sm">
        <label className="block">
          <span className="text-black/70 dark:text-white/70">Model</span>
          <select
            className={`${FIELD} mt-1`}
            value={config.model}
            disabled={busy !== null}
            onChange={(e) => onConfig({ ...config, model: e.target.value as RankingConfig["model"] })}
          >
            <option value="rice">RICE — Reach × Impact × Confidence ÷ Effort</option>
            <option value="wsjf">WSJF — (Value + Time criticality + Risk reduction) ÷ Effort</option>
          </select>
        </label>
        <label className="inline-flex items-center gap-2">
          <input
            type="checkbox"
            checked={config.dependencies_block}
            disabled={busy !== null}
            onChange={(e) => onConfig({ ...config, dependencies_block: e.target.checked })}
          />
          Dependencies block (an item comes after what it depends on)
        </label>
        <label className="inline-flex items-center gap-2">
          <input
            type="checkbox"
            checked={config.risk_penalty}
            disabled={busy !== null}
            onChange={(e) => onConfig({ ...config, risk_penalty: e.target.checked })}
          />
          Risk lowers the score
        </label>
      </div>
      {config.risk_penalty && (
        <div className="mt-3 flex flex-wrap items-end gap-3 text-sm">
          {(["low", "medium", "high"] as const).map((risk) => (
            <label key={risk} className="block w-24">
              <span className="text-black/70 dark:text-white/70">× {risk} risk</span>
              <input
                className={`${FIELD} mt-1`}
                inputMode="decimal"
                value={weights[risk]}
                disabled={busy !== null}
                onChange={(e) => setWeights({ ...weights, [risk]: e.target.value })}
              />
            </label>
          ))}
          <button type="button" className={SECONDARY} disabled={busy !== null} onClick={applyWeights}>
            Apply factors
          </button>
          {weightError && (
            <p role="alert" className="w-full text-xs text-red-700 dark:text-red-400">
              {weightError}
            </p>
          )}
        </div>
      )}

      {pendingNotes.length > 0 && (
        <div role="status" className="mt-4 rounded-lg border border-sky-500/40 bg-sky-500/10 p-3 text-sm">
          <p className="font-medium">What if — not saved</p>
          <ul className="mt-1 list-disc pl-5 text-xs text-black/80 dark:text-white/80">
            {pendingNotes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-black/60 dark:text-white/60">
            The ranking below uses these values. Saving makes them your values (provenance &ldquo;you&rdquo;).
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" className={SECONDARY} disabled={!API_URL || busy !== null} onClick={onSaveOverrides}>
              {busy === "save" ? "Saving…" : "Save as my values"}
            </button>
            <button type="button" className={SECONDARY} disabled={busy !== null} onClick={onDiscardOverrides}>
              Discard
            </button>
          </div>
        </div>
      )}

      {rows === null ? (
        <p className="mt-4 text-sm text-black/60 dark:text-white/60">{busy ? "Loading…" : "—"}</p>
      ) : ranked.length === 0 ? (
        <p className="mt-4 text-sm text-black/60 dark:text-white/60">
          No item can be ranked yet: fill in the {config.model === "rice" ? "Reach, Impact, Confidence and Effort" : "Business value, Time criticality, Risk reduction and Effort"} of at least one open item.
        </p>
      ) : (
        <ol className="mt-4 space-y-3">
          {ordered.map((decided) => {
            const row = decided.row;
            const status = rationaleStatus(row, meta);
            const saved = savedPositions.get(row.item_id) ?? null;
            const moved = pendingNotes.length > 0 && saved !== row.position;
            const open = openPanel === row.item_id;
            const note = decisionNote(decided);
            const decidingThis = deciding === row.item_id;
            return (
              <li
                key={row.item_id}
                className={`rounded-lg border p-3 ${decided.decision ? "border-emerald-600/40 dark:border-emerald-400/40" : "border-black/10 dark:border-white/15"}`}
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="font-medium">
                    <span className="mr-2 font-mono text-sm text-black/60 dark:text-white/60">#{decided.final}</span>
                    {row.title}
                    {decided.decision && (
                      <span className="ml-2 rounded bg-emerald-500/15 px-1 py-0.5 text-[10px] font-medium text-emerald-800 dark:text-emerald-300">
                        {decided.decision.action === "approve" ? "approved by you" : "placed by you"}
                        {decided.final !== row.position ? ` · computed #${row.position}` : ""}
                      </span>
                    )}
                    {moved && (
                      <span className="ml-2 rounded bg-sky-500/15 px-1 py-0.5 text-[10px] font-medium text-sky-800 dark:text-sky-300">
                        {saved === null ? "newly ranked" : `computed was #${saved}`}
                      </span>
                    )}
                    {row.held_back && (
                      <span className="ml-2 rounded bg-amber-500/15 px-1 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300">
                        after a dependency
                      </span>
                    )}
                  </p>
                  <span className="font-mono text-sm">score {formatScore(row.score)}</span>
                </div>
                {note && (
                  <p className="mt-1 rounded bg-emerald-500/10 p-2 text-sm text-black/80 dark:text-white/80">{note}</p>
                )}
                <p className="mt-1 text-xs text-black/70 dark:text-white/70">{row.explanation}</p>
                {status && (
                  <div className="mt-2 text-sm">
                    {row.rationale?.verified && row.rationale.text && (
                      <p className="rounded bg-violet-500/10 p-2 text-black/80 dark:text-white/80">{row.rationale.text}</p>
                    )}
                    <p
                      className={`mt-1 text-xs ${row.rationale && !row.rationale.verified ? "text-amber-800 dark:text-amber-300" : "text-black/50 dark:text-white/50"}`}
                    >
                      {status}
                    </p>
                  </div>
                )}
                <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
                  <button
                    type="button"
                    className="text-xs underline underline-offset-2"
                    aria-expanded={open}
                    aria-controls={`sensitivity-${row.item_id}`}
                    onClick={() => setOpenPanel(open ? null : row.item_id)}
                  >
                    {open ? "Hide what changes its position" : "What changes its position?"}
                  </button>
                  <button
                    type="button"
                    className="text-xs underline underline-offset-2"
                    aria-expanded={decidingThis}
                    aria-controls={`decision-${row.item_id}`}
                    disabled={pendingNotes.length > 0}
                    title={pendingNotes.length > 0 ? "Save or discard the what-if values first." : undefined}
                    onClick={() => setDeciding(decidingThis ? null : row.item_id)}
                  >
                    {decidingThis ? "Close the decision" : decided.decision ? "Change your decision…" : "Approve, change or reject…"}
                  </button>
                </div>
                {open && (
                  <>
                    {decided.decision && (
                      <p className="mt-2 text-xs text-black/60 dark:text-white/60">
                        Positions below are computed. Your decision keeps this item at #{decided.final} whatever they say.
                      </p>
                    )}
                    <SensitivityPanel
                      id={`sensitivity-${row.item_id}`}
                      items={whatIfItems}
                      config={config}
                      itemId={row.item_id}
                      disabled={busy !== null}
                      onTry={onTry}
                    />
                  </>
                )}
                {decidingThis && (
                  <DecisionPanel
                    id={`decision-${row.item_id}`}
                    decided={decided}
                    slots={ordered.length}
                    busy={busy}
                    onCancel={() => setDeciding(null)}
                    onSave={async (form) => {
                      const problem = await onDecide(row.item_id, row.title, form);
                      if (problem === null) setDeciding(null);
                      return problem;
                    }}
                  />
                )}
              </li>
            );
          })}
        </ol>
      )}
      {rejected.length > 0 && (
        <div className="mt-4">
          <h3 className="text-sm font-medium">Rejected by you ({rejected.length})</h3>
          <p className="text-xs text-black/60 dark:text-white/60">
            Out of the order until you clear the decision. The computed position is still shown.
          </p>
          <ul className="mt-2 space-y-2">
            {rejected.map((decided) => {
              const row = decided.row;
              const decidingThis = deciding === row.item_id;
              return (
                <li key={row.item_id} className="rounded-lg border border-red-600/30 p-3 text-sm dark:border-red-400/30">
                  <p className="font-medium">{row.title}</p>
                  <p className="mt-1 text-black/80 dark:text-white/80">{decisionNote(decided)}</p>
                  <button
                    type="button"
                    className="mt-1 text-xs underline underline-offset-2"
                    aria-expanded={decidingThis}
                    aria-controls={`decision-${row.item_id}`}
                    disabled={pendingNotes.length > 0}
                    onClick={() => setDeciding(decidingThis ? null : row.item_id)}
                  >
                    {decidingThis ? "Close the decision" : "Change your decision…"}
                  </button>
                  {decidingThis && (
                    <DecisionPanel
                      id={`decision-${row.item_id}`}
                      decided={decided}
                      slots={ordered.length + 1}
                      busy={busy}
                      onCancel={() => setDeciding(null)}
                      onSave={async (form) => {
                        const problem = await onDecide(row.item_id, row.title, form);
                        if (problem === null) setDeciding(null);
                        return problem;
                      }}
                    />
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {unranked.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer text-black/70 dark:text-white/70">
            Not ranked ({unranked.length})
          </summary>
          <ul className="mt-2 space-y-1 text-xs text-black/60 dark:text-white/60">
            {unranked.map((row) => {
              const dormant = byItem.get(row.item_id);
              return (
                <li key={row.item_id}>
                  <strong>{titles.get(row.item_id) ?? row.title}</strong> — {row.explanation}
                  {dormant && <> {dormantNote(dormant)}</>}
                </li>
              );
            })}
          </ul>
        </details>
      )}

      {ranked.length > 0 && (
        <div className="mt-5 border-t border-black/10 pt-4 dark:border-white/15">
          <button
            type="button"
            className={BUTTON}
            disabled={!API_URL || busy !== null || pendingNotes.length > 0}
            onClick={onExplain}
          >
            {busy === "rationale" ? "Writing the rationale…" : meta ? "Explain the ranking again (AI)" : "Explain the ranking (AI)"}
          </button>
          {pendingNotes.length > 0 && (
            <p className="mt-2 text-xs text-sky-800 dark:text-sky-300">
              Save or discard the what-if values first: the AI rationale describes saved values only.
            </p>
          )}
          <p className="mt-2 text-xs text-black/60 dark:text-white/60">
            One model call for the top {server?.result.max_rationale_items ?? 12} items. Each paragraph must quote the
            item&rsquo;s own inputs, and every number is checked against the table; a paragraph that does not match is
            discarded (after one retry).{" "}
            {ownKey ? `Uses your Anthropic key (${ownKey}).` : "Uses 1 of the free demo generations (Haiku 5.5)."}
          </p>
          {meta && <p className="mt-2 text-xs text-black/70 dark:text-white/70">{rationaleSummary(meta)}</p>}
        </div>
      )}
    </section>
  );
}

// Decisao humana (F4-S4, US-068): aprovar, mudar ou rejeitar a posicao
// calculada. O motivo e obrigatorio: sem ele, nada e enviado e o campo fica
// destacado (a API confere de novo).
function DecisionPanel({
  id,
  decided,
  slots,
  busy,
  onCancel,
  onSave,
}: {
  id: string;
  decided: DecidedRow;
  slots: number;
  busy: Busy;
  onCancel: () => void;
  onSave: (form: DecisionForm) => Promise<string | null>;
}) {
  const computed = decided.row.position;
  const [form, setForm] = useState<DecisionForm>(() => ({
    ...EMPTY_DECISION,
    action: "approve",
    position: String(decided.final ?? computed ?? ""),
  }));
  const [problem, setProblem] = useState<FormProblem | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const positionRef = useRef<HTMLInputElement>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setServerError(null);
    const found = checkDecision(form, slots);
    setProblem(found);
    if (found) {
      (found.field === "reason" ? reasonRef : positionRef).current?.focus();
      return;
    }
    const error = await onSave(form);
    if (error) setServerError(error);
  }

  const choices: { value: DecisionForm["action"]; label: string }[] = [
    { value: "approve", label: `Approve the computed #${computed}` },
    { value: "change", label: "Change the position" },
    { value: "reject", label: "Reject (take it out of the order)" },
  ];
  if (decided.decision) choices.push({ value: "clear", label: "Clear my decision (follow the computed ranking)" });
  const reasonInvalid = problem?.field === "reason";
  const positionInvalid = problem?.field === "position";

  return (
    <form id={id} onSubmit={submit} noValidate className="mt-2 space-y-3 rounded-lg bg-black/[0.03] p-3 text-sm dark:bg-white/[0.05]">
      <fieldset>
        <legend className="text-xs text-black/70 dark:text-white/70">Your decision</legend>
        <div className="mt-1 flex flex-col gap-1">
          {choices.map((c) => (
            <label key={c.value} className="inline-flex items-center gap-2">
              <input
                type="radio"
                name={`${id}-action`}
                value={c.value}
                checked={form.action === c.value}
                onChange={() => {
                  setForm({ ...form, action: c.value });
                  setProblem(null);
                }}
              />
              {c.label}
            </label>
          ))}
        </div>
      </fieldset>
      {form.action === "change" && (
        <label className="block w-32">
          <span className="text-xs text-black/70 dark:text-white/70">New position (1–{slots})</span>
          <input
            ref={positionRef}
            className={`${FIELD} mt-1 ${positionInvalid ? "border-red-600 outline-red-600 dark:border-red-400" : ""}`}
            inputMode="numeric"
            value={form.position}
            aria-invalid={positionInvalid}
            aria-describedby={positionInvalid ? `${id}-problem` : undefined}
            onChange={(e) => setForm({ ...form, position: e.target.value })}
          />
        </label>
      )}
      <label className="block">
        <span className="text-xs text-black/70 dark:text-white/70">Reason (required)</span>
        <textarea
          ref={reasonRef}
          className={`${FIELD} mt-1 ${reasonInvalid ? "border-red-600 bg-red-500/5 outline-red-600 dark:border-red-400" : ""}`}
          rows={2}
          maxLength={MAX_REASON_CHARS}
          value={form.reason}
          aria-invalid={reasonInvalid}
          aria-required
          aria-describedby={reasonInvalid ? `${id}-problem` : undefined}
          placeholder="Why? e.g. waiting for the legal review; the sales team committed it for Q1"
          onChange={(e) => {
            setForm({ ...form, reason: e.target.value });
            if (reasonInvalid) setProblem(null);
          }}
        />
      </label>
      <label className="block max-w-xs">
        <span className="text-xs text-black/70 dark:text-white/70">Your name (optional, shown in the log)</span>
        <input
          className={`${FIELD} mt-1`}
          maxLength={MAX_DECIDED_BY_CHARS}
          value={form.decided_by}
          onChange={(e) => setForm({ ...form, decided_by: e.target.value })}
        />
      </label>
      {(problem || serverError) && (
        <p id={`${id}-problem`} role="alert" className="text-xs text-red-700 dark:text-red-400">
          {problem?.message ?? serverError}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={SECONDARY} disabled={!API_URL || busy !== null}>
          {busy === "decision" ? "Saving…" : "Save the decision"}
        </button>
        <button type="button" className={SECONDARY} onClick={onCancel}>
          Cancel
        </button>
      </div>
      <p className="text-xs text-black/60 dark:text-white/60">
        No AI involved. Every decision is kept in the decision log with who, when, the position before and after, and
        the reason.
      </p>
    </form>
  );
}

function DecisionLogSection({ decisions }: { decisions: DecisionLog | null }) {
  if (!decisions || decisions.log.length === 0) return null;
  return (
    <details className="mt-4 rounded-xl border border-black/10 p-4 text-sm dark:border-white/15">
      <summary className="cursor-pointer font-medium">Decision log ({decisions.log.length})</summary>
      <ol className="mt-2 space-y-1 text-xs text-black/70 dark:text-white/70">
        {decisions.log.map((d: DecisionRecord) => (
          <li key={d.decision_id}>
            <time dateTime={d.created_at} className="font-mono text-black/50 dark:text-white/50">
              {new Date(d.created_at).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "short" })}
            </time>{" "}
            {logLine(d)}
          </li>
        ))}
      </ol>
    </details>
  );
}

// "O que muda a posicao" (F4-S3, US-067): cada entrada um passo para baixo e
// um para cima, com a posicao resultante. Calculado aqui, sem modelo. Clicar
// num passo aplica o valor como "e se", e o ranking inteiro muda na hora.
function SensitivityPanel({
  id,
  items,
  config,
  itemId,
  disabled,
  onTry,
}: {
  id: string;
  items: BacklogItem[];
  config: RankingConfig;
  itemId: string;
  disabled: boolean;
  onTry: (itemId: string, patch: Override) => void;
}) {
  const s = sensitivity(items, config, itemId);
  if (!s) return null;

  function stepCell(line: SensitivityLine, step: SensitivityStep | null) {
    if (!step) return <span className="text-black/40 dark:text-white/40">end of scale</span>;
    const tone =
      step.change > 0
        ? "text-emerald-800 dark:text-emerald-300"
        : step.change < 0
          ? "text-red-700 dark:text-red-400"
          : "text-black/60 dark:text-white/60";
    return (
      <button
        type="button"
        className={`rounded border border-black/15 px-1.5 py-0.5 text-left hover:bg-black/5 disabled:opacity-50 dark:border-white/20 dark:hover:bg-white/10 ${tone}`}
        disabled={disabled}
        title={`Try ${line.label} = ${fieldValueText(line.field, step.value)} (not saved)`}
        onClick={() => onTry(itemId, { [line.field]: step.value } as Override)}
      >
        {fieldValueText(line.field, step.value)} → {stepNote(s!.position, step)}
      </button>
    );
  }

  return (
    <div id={id} className="mt-2 rounded-lg bg-black/[0.03] p-3 text-xs dark:bg-white/[0.05]">
      <p className="font-medium">{sensitivitySummary(s)}</p>
      <table className="mt-2 w-full border-collapse text-left">
        <thead>
          <tr className="text-black/60 dark:text-white/60">
            <th scope="col" className="py-1 pr-2 font-normal">Input</th>
            <th scope="col" className="py-1 pr-2 font-normal">Now</th>
            <th scope="col" className="py-1 pr-2 font-normal">One step down</th>
            <th scope="col" className="py-1 font-normal">One step up</th>
          </tr>
        </thead>
        <tbody>
          {s.lines.map((line) => {
            const most = s.most_sensitive.includes(line.field);
            return (
              <tr key={line.field} className={most ? "bg-amber-500/15" : ""}>
                <th scope="row" className="py-1 pr-2 font-normal">
                  {line.label}
                  {most && <span className="ml-1 font-medium text-amber-800 dark:text-amber-300">most sensitive</span>}
                </th>
                <td className="py-1 pr-2 font-mono">{fieldValueText(line.field, line.current)}</td>
                <td className="py-1 pr-2">{stepCell(line, line.down)}</td>
                <td className="py-1">{stepCell(line, line.up)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 text-black/60 dark:text-white/60">
        Steps: Impact on the RICE scale (0.25–3); Business value, Time criticality and Risk reduction on the
        Fibonacci scale; Effort on 0.25, 0.5, 1, 2, 3, 5, 8, 13, 20; Confidence ±10 points; Reach ±25%. Only this item
        changes; click a step to try it.
      </p>
    </div>
  );
}

function ItemCard({
  item,
  titles,
  disabled,
  suggesting,
  onEdit,
  onDelete,
  onSuggest,
  onConfirm,
}: {
  item: BacklogItem;
  titles: Map<string, string>;
  disabled: boolean;
  suggesting: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onSuggest: () => void;
  onConfirm: () => void;
}) {
  const missing = missingRice(item);
  const { links, feedbackRows } = evidenceSummary(item);
  const status = STATUSES.find((s) => s.value === item.status)?.label ?? item.status;
  const pending = unconfirmedSuggestions(item);
  const notes = (["reach", "impact", "confidence"] as const)
    .map((f) => suggestionNote(item, f))
    .filter((n): n is string => n !== null);
  const values: { field: EditableField; label: string; value: string }[] = [
    { field: "reach", label: "Reach", value: formatNumber(item.reach) },
    { field: "impact", label: "Impact", value: formatNumber(item.impact) },
    { field: "confidence", label: "Confidence", value: item.confidence === null ? "—" : `${formatNumber(item.confidence)}%` },
    { field: "effort", label: "Effort", value: formatNumber(item.effort) },
    { field: "risk", label: "Risk", value: item.risk ?? "—" },
    { field: "estimated_cost", label: "Cost", value: formatNumber(item.estimated_cost) },
  ];
  for (const { field, label } of WSJF_FIELDS) {
    if (item[field] !== null) values.push({ field, label, value: formatNumber(item[field]) });
  }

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
      {(item.horizon || item.objective_title || item.metric_name) && (
        <p className="mt-1 text-xs">
          {item.horizon && (
            <>
              <span className="text-black/50 dark:text-white/50">Roadmap:</span>{" "}
              <Link className={LINK} href="/roadmap">
                {HORIZONS.find((h) => h.value === item.horizon)?.label}
              </Link>
              <ProvenanceBadge item={item} field="horizon" />{" "}
            </>
          )}
          {item.objective_title && (
            <>
              <span className="text-black/50 dark:text-white/50">Objective:</span> {item.objective_title}
              <ProvenanceBadge item={item} field="objective_id" />{" "}
            </>
          )}
          {item.metric_name && (
            <>
              <span className="text-black/50 dark:text-white/50">Metric:</span> {item.metric_name}
              <ProvenanceBadge item={item} field="metric_id" />
            </>
          )}
        </p>
      )}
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
          To rank it with RICE, fill in: {missing.join(", ")}.
        </p>
      )}
      {notes.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-xs text-violet-900 dark:text-violet-300">
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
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
      <div className="mt-3 flex flex-wrap gap-2">
        {pending.length > 0 && (
          <button type="button" className={SECONDARY} disabled={disabled} onClick={onConfirm}>
            Confirm AI values ({pending.join(", ")})
          </button>
        )}
        {canSuggest(item) && (
          <button
            type="button"
            className={SECONDARY}
            disabled={disabled}
            onClick={onSuggest}
            title="The AI reads the linked evidence and suggests Reach, Impact and Confidence. It only fills empty fields or its own earlier suggestions."
          >
            {suggesting ? "Suggesting…" : "Suggest Reach / Impact / Confidence (AI)"}
          </button>
        )}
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
