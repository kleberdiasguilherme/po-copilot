"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import {
  parseDocuments,
  readWorkspace,
  workspaceHeaders,
  writeWorkspace,
  type DocumentItem,
  type WorkspaceCredentials,
} from "../context/workspace";
import { YOU_ARE_HERE } from "../status";
import { browserSessionStorage, byokHeaders, readByok, usingOwnKey } from "../user-story/byok";
import { storyLabels } from "../user-story/labels";
import { browserStorage } from "../user-story/saved";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import { LinearExport } from "./linear-export";
import {
  HORIZON_LABEL,
  IMPACT_LABEL,
  IMPACT_STEPS,
  STEPS,
  canStart,
  contextDecision,
  criterionToText,
  horizonBody,
  parseFinish,
  parseHorizon,
  parsePriority,
  parseStart,
  parseStory,
  priorityBody,
  riceScore,
  storyBody,
  suggestedValues,
  textToCriterion,
  usageLine,
  valuesError,
  auditUrl,
  MAX_APPROVER_CHARS,
  withApprover,
  type Approvals,
  type FinishResult,
  type Horizon,
  type HorizonResult,
  type PriorityResult,
  type StartResult,
  type Story,
  type StoryResult,
  type Usage,
  type Values,
} from "./workflow";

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
const LINK = "underline underline-offset-2";
const DECISION_BADGE: Record<string, string> = {
  approved: "bg-emerald-500/15 text-emerald-900 dark:text-emerald-300",
  edited: "bg-sky-500/15 text-sky-900 dark:text-sky-300",
  discarded: "bg-black/10 text-black/70 dark:bg-white/15 dark:text-white/70",
};

function headersFor(creds: WorkspaceCredentials, json = true): Record<string, string> {
  return {
    ...workspaceHeaders(creds),
    ...byokHeaders(readByok(browserSessionStorage(), browserStorage())),
    ...(json ? { "Content-Type": "application/json" } : {}),
  };
}

type StoryDraft = { title: string; as_a: string; i_want: string; so_that: string; criteria: string[] };

function draftOf(story: Story): StoryDraft {
  return {
    title: story.title,
    as_a: story.as_a,
    i_want: story.i_want,
    so_that: story.so_that,
    criteria: story.acceptance_criteria.map((c) => criterionToText(c, storyLabels(story))),
  };
}

export function WorkflowFlow() {
  const [credentials, setCredentials] = useState<WorkspaceCredentials | null>(null);
  const [restored, setRestored] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[] | null>(null);
  const [ownKey, setOwnKey] = useState(false);

  const [description, setDescription] = useState("");
  const [useDocuments, setUseDocuments] = useState(true);
  const [chosen, setChosen] = useState<string[] | null>(null);

  const [approvals, setApprovals] = useState<Approvals>({});
  const [usage, setUsage] = useState<Usage | null>(null);
  const [start, setStart] = useState<StartResult | null>(null);
  const [kept, setKept] = useState<string[]>([]);
  const [story, setStory] = useState<StoryResult | null>(null);
  const [edited, setEdited] = useState<Story | null>(null);
  const [draft, setDraft] = useState<StoryDraft | null>(null);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [priority, setPriority] = useState<PriorityResult | null>(null);
  const [values, setValues] = useState<Partial<Values>>({});
  const [discardedValues, setDiscardedValues] = useState(false);
  const [horizon, setHorizon] = useState<HorizonResult | null>(null);
  const [chosenHorizon, setChosenHorizon] = useState<Horizon | "none">("now");
  const [finished, setFinished] = useState<FinishResult | null>(null);
  const [ended, setEnded] = useState<string | null>(null);
  const [approver, setApprover] = useState("");

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- sincroniza com o
       localStorage, um sistema externo que so existe depois da montagem */
    setCredentials(readWorkspace(browserStorage()));
    setOwnKey(usingOwnKey(readByok(browserSessionStorage(), browserStorage())));
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  function forget(message: string) {
    writeWorkspace(browserStorage(), null);
    setCredentials(null);
    setDocuments(null);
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

  useEffect(() => {
    if (!restored || !credentials || documents !== null || !API_URL) return;
    let cancelled = false;
    void (async () => {
      setBusy("waking");
      try {
        if (!(await ensureAwake()) || cancelled) return;
        const result = await call(`/api/workspaces/${credentials.id}/documents`, {
          headers: workspaceHeaders(credentials),
        });
        if (cancelled) return;
        if (result.status === 404) return forget(EXPIRED_MESSAGE);
        const docs = result.status === 200 ? parseDocuments(result.body) : null;
        if (!docs) return setError(detail(result, "Could not load your documents. Try again."));
        setDocuments(docs);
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

  function reset() {
    setApprovals({});
    setUsage(null);
    setStart(null);
    setKept([]);
    setStory(null);
    setEdited(null);
    setDraft(null);
    setDraftError(null);
    setPriority(null);
    setValues({});
    setDiscardedValues(false);
    setHorizon(null);
    setChosenHorizon("now");
    setFinished(null);
    setEnded(null);
    setError(null);
  }

  async function post(path: string, body: unknown): Promise<ApiResult | null> {
    if (!credentials) return null;
    // Todo passo depois do inicio aprova o anterior: leva o nome para a trilha.
    const payload = path && typeof body === "object" && body !== null ? withApprover(body, approver) : body;
    const result = await call(`/api/workspaces/${credentials.id}/workflows${path}`, {
      method: "POST",
      body: JSON.stringify(payload),
      headers: headersFor(credentials),
    });
    if (result.status === 404 && detail(result, "") === "Workspace not found.") {
      forget(EXPIRED_MESSAGE);
      return null;
    }
    return result;
  }

  // Passo 1: o contexto (busca, sem modelo).
  function begin(event: FormEvent) {
    event.preventDefault();
    if (description.trim().length < 10) {
      setError("Describe the problem in at least 10 characters.");
      return;
    }
    reset();
    setOwnKey(usingOwnKey(readByok(browserSessionStorage(), browserStorage())));
    void run("context", async () => {
      const ids = chosen ?? null;
      const result = await post("", {
        description: description.trim(),
        use_documents: useDocuments && (documents?.length ?? 0) > 0,
        document_ids: ids && ids.length > 0 ? ids : null,
      });
      if (!result) return;
      const parsed = result.status === 201 ? parseStart(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not start the workflow. Try again."));
      setStart(parsed);
      setKept(parsed.passages.map((p) => p.chunk_id));
      setUsage(parsed.usage);
    });
  }

  // Aprovar o contexto (inteiro, editado ou descartado) gera a story.
  function approveContext(discard: boolean) {
    if (!start) return;
    const keep = discard ? [] : kept;
    void run("story", async () => {
      const result = await post(`/${start.run_id}/story`, storyBody(keep, start.passages));
      if (!result) return;
      const parsed = result.status === 200 ? parseStory(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not generate the story. Try again."));
      setApprovals({ context: contextDecision(keep, start.passages) });
      if (discard) setKept([]);
      setStory(parsed);
      setEdited(null);
      setDraft(null);
      setUsage(parsed.usage);
    });
  }

  function regenerateStory() {
    if (!start) return;
    void run("story", async () => {
      const result = await post(`/${start.run_id}/story`, storyBody(kept, start.passages));
      if (!result) return;
      const parsed = result.status === 200 ? parseStory(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not generate the story again."));
      setStory(parsed);
      setEdited(null);
      setDraft(null);
      setUsage(parsed.usage);
    });
  }

  function saveDraft() {
    if (!story || !draft) return;
    const criteria = draft.criteria.map(textToCriterion);
    const bad = criteria.findIndex((c) => c === null);
    if (bad >= 0) {
      setDraftError(
        `Criterion ${bad + 1} needs a "Scenario:" line and at least one Given, When and Then line (extra steps start with And).`,
      );
      return;
    }
    if (![draft.title, draft.as_a, draft.i_want, draft.so_that].every((v) => v.trim())) {
      setDraftError("Title, As a, I want and So that cannot be empty.");
      return;
    }
    const base = edited ?? story.story;
    setEdited({
      ...base,
      title: draft.title.trim(),
      as_a: draft.as_a.trim(),
      i_want: draft.i_want.trim(),
      so_that: draft.so_that.trim(),
      acceptance_criteria: criteria.filter((c) => c !== null),
    });
    setDraft(null);
    setDraftError(null);
  }

  // Aprovar a story (a versao aprovada: a editada, se houver) pede os valores.
  function approveStory() {
    if (!start || !story) return;
    const body = priorityBody(story.story, edited);
    void run("priority", async () => {
      const result = await post(`/${start.run_id}/priority`, body);
      if (!result) return;
      const parsed = result.status === 200 ? parsePriority(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not suggest the priority values. Try again."));
      setApprovals((a) => ({ ...a, story: body.edited_sections.length ? "edited" : "approved" }));
      setPriority(parsed);
      setValues(suggestedValues(parsed));
      setDiscardedValues(false);
      setUsage(parsed.usage);
    });
  }

  function discardStory() {
    setEnded(
      "You discarded the story, so the workflow stopped here. Nothing was saved to your backlog. Start again with a sharper problem statement.",
    );
  }

  // Aprovar os valores pede o horizonte (no codigo, sem modelo).
  function approveValues() {
    if (!start) return;
    const problem = valuesError(values);
    if (problem) return setError(problem);
    const approved = values as Values;
    void run("horizon", async () => {
      const result = await post(`/${start.run_id}/horizon`, horizonBody(priority, approved, discardedValues));
      if (!result) return;
      const parsed = result.status === 200 ? parseHorizon(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not suggest a horizon. Try again."));
      const edits = horizonBody(priority, approved, discardedValues);
      setApprovals((a) => ({
        ...a,
        priority: discardedValues ? "discarded" : edits.edited_fields.length ? "edited" : "approved",
      }));
      setHorizon(parsed);
      setChosenHorizon(parsed.horizon);
      setUsage(parsed.usage);
    });
  }

  function finish(discard: boolean) {
    if (!start || !horizon) return;
    const chosenValue = discard || chosenHorizon === "none" ? null : chosenHorizon;
    void run("finish", async () => {
      const result = await post(`/${start.run_id}/finish`, { horizon: chosenValue });
      if (!result) return;
      const parsed = result.status === 200 ? parseFinish(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not save the package. Try again."));
      setApprovals((a) => ({
        ...a,
        horizon: chosenValue === null ? "discarded" : chosenValue === horizon.horizon ? "approved" : "edited",
      }));
      setFinished(parsed);
      setUsage(parsed.usage);
    });
  }

  const shownStory = edited ?? story?.story ?? null;
  const step = finished ? 5 : horizon ? 4 : priority ? 3 : story ? 2 : 1;

  return (
    <div className="flex flex-col gap-8">
      <YouAreHere
        data={{
          ...YOU_ARE_HERE.workflow,
          progress: {
            current: Math.min(step, 4),
            total: 4,
            label: finished ? "Done: the package is saved" : `Step ${step} of 4: ${STEPS[step - 1].title}`,
          },
        }}
        refreshKey={finished}
      />

      <header className="flex flex-col gap-3">
        <h1 className="text-3xl font-semibold tracking-tight">Refinement package</h1>
        <p className="max-w-3xl text-black/70 dark:text-white/70">
          A fixed sequence, not an autonomous agent: context → story → suggested priority → suggested horizon. Every
          step stops and waits for you to <strong>approve, edit or discard</strong> it, and the next one works from
          what you approved — never from what was generated. Nothing reaches your backlog until the last approval.
        </p>
        <p className="rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-900 dark:text-amber-200">{NOTICE}</p>
        {credentials && (
          <div className="flex flex-wrap items-end gap-x-6 gap-y-2 text-sm">
            <label className="flex flex-col gap-1">
              <span>
                Your name for the audit trail <span className="text-black/60 dark:text-white/60">(optional)</span>
              </span>
              <input
                className={`${FIELD} sm:w-64`}
                maxLength={MAX_APPROVER_CHARS}
                value={approver}
                onChange={(e) => setApprover(e.target.value)}
                placeholder="Anonymous (this workspace)"
              />
            </label>
            <Link className={LINK} href="/workflow/audit">
              Past workflows and their audit trails
            </Link>
          </div>
        )}
      </header>

      {!API_URL && (
        <p className="text-sm text-red-700 dark:text-red-400">The API address is not configured for this site.</p>
      )}
      {error && (
        <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {busy === "waking" && <p className="text-sm text-black/60 dark:text-white/60">Waking up the demo server…</p>}

      {restored && !credentials && (
        <section className="flex flex-col items-start gap-3 rounded-xl border border-black/10 p-5 dark:border-white/15">
          <p className="text-sm">
            The workflow saves the approved story and backlog item to a workspace. Start one (anonymous, no login), or
            open <Link className={LINK} href="/context">RAG context</Link> first to add documents.
          </p>
          <button type="button" className={BUTTON} disabled={busy !== null} onClick={startWorkspace}>
            Start a workspace
          </button>
        </section>
      )}

      {credentials && (
        <>
          {usage && (
            <p
              aria-live="polite"
              className="sticky top-2 z-10 rounded-lg border border-black/10 bg-white/90 px-3 py-2 text-sm backdrop-blur dark:border-white/15 dark:bg-black/80"
            >
              <strong>This workflow:</strong> {usageLine(usage)}
              {usage.model ? ` · ${usage.model}` : ""}
            </p>
          )}

          {/* Passo 1 */}
          <section className="flex flex-col gap-4 rounded-xl border border-black/10 p-5 dark:border-white/15">
            <StepHeader index={1} approvals={approvals} />
            <form onSubmit={begin} className="flex flex-col gap-3">
              <label className="flex flex-col gap-1 text-sm font-medium">
                Describe the problem
                <textarea
                  className={FIELD}
                  rows={3}
                  maxLength={4000}
                  value={description}
                  disabled={start !== null}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Customers wait weeks for a refund after cancelling and open tickets about it."
                />
              </label>
              <fieldset className="flex flex-col gap-2 text-sm" disabled={start !== null}>
                <legend className="font-medium">Sources</legend>
                {documents && documents.length === 0 && (
                  <p className="text-black/60 dark:text-white/60">
                    Your workspace has no documents, so the story will use only your description.{" "}
                    <Link className={LINK} href="/context">Add documents</Link>.
                  </p>
                )}
                {documents && documents.length > 0 && (
                  <>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={useDocuments} onChange={(e) => setUseDocuments(e.target.checked)} />
                      Search my documents for context
                    </label>
                    {useDocuments && (
                      <ul className="ml-6 flex flex-col gap-1">
                        {documents.map((d) => {
                          const on = chosen === null || chosen.includes(d.document_id);
                          return (
                            <li key={d.document_id}>
                              <label className="flex items-center gap-2">
                                <input
                                  type="checkbox"
                                  checked={on}
                                  onChange={() => {
                                    const all = documents.map((x) => x.document_id);
                                    const current = chosen ?? all;
                                    const next = on
                                      ? current.filter((id) => id !== d.document_id)
                                      : [...current, d.document_id];
                                    setChosen(next.length === all.length ? null : next);
                                  }}
                                />
                                {d.title}
                              </label>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </>
                )}
              </fieldset>
              {ownKey ? (
                <p className="text-xs text-black/60 dark:text-white/60">
                  Using your own Anthropic key (set on <Link className={LINK} href="/user-story">User stories</Link>): the
                  calls are billed to your account.
                </p>
              ) : (
                <p className="text-xs text-black/60 dark:text-white/60">
                  Free demo: the whole workflow counts as 1 generation, with at most 4 model calls. Searching costs no
                  generation.
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                {start === null ? (
                  <button type="submit" className={BUTTON} disabled={busy !== null || !API_URL}>
                    {busy === "context" ? "Searching…" : "Start: find context"}
                  </button>
                ) : (
                  <button type="button" className={SECONDARY} disabled={busy !== null} onClick={reset}>
                    Start over
                  </button>
                )}
              </div>
            </form>

            {start && (
              <div className="flex flex-col gap-3">
                {!start.searched ? (
                  <p className="text-sm">No search ran (no documents chosen). The story will use only your description.</p>
                ) : start.passages.length === 0 ? (
                  <p className="text-sm">
                    No passage was close enough to the problem ({start.retrieved} checked). The story will use only your
                    description.
                  </p>
                ) : (
                  <>
                    <p className="text-sm">
                      {start.passages.length} passage(s) found. Uncheck what should not be used as evidence.
                    </p>
                    <ul className="flex flex-col gap-2">
                      {start.passages.map((p, i) => (
                        <li key={p.chunk_id} className="rounded-lg border border-black/10 p-3 text-sm dark:border-white/15">
                          <label className="flex items-start gap-2">
                            <input
                              type="checkbox"
                              disabled={approvals.context !== undefined}
                              checked={kept.includes(p.chunk_id)}
                              onChange={(e) =>
                                setKept((k) =>
                                  e.target.checked ? [...k, p.chunk_id] : k.filter((id) => id !== p.chunk_id),
                                )
                              }
                            />
                            <span>
                              <span className="font-medium">
                                [{i + 1}] {p.document_title}
                              </span>{" "}
                              <span className="text-black/50 dark:text-white/50">
                                · {Math.round(p.similarity * 100)}% similar
                              </span>
                              <span className="mt-1 block whitespace-pre-wrap text-black/80 dark:text-white/80">{p.text}</span>
                            </span>
                          </label>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {approvals.context === undefined && (
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className={BUTTON} disabled={busy !== null} onClick={() => approveContext(false)}>
                      {busy === "story"
                        ? "Generating the story…"
                        : kept.length === start.passages.length
                          ? "Approve context → generate story"
                          : "Approve my selection → generate story"}
                    </button>
                    {start.passages.length > 0 && (
                      <button type="button" className={SECONDARY} disabled={busy !== null} onClick={() => approveContext(true)}>
                        Discard context (use only the description)
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </section>

          {/* Passo 2 */}
          {canStart("story", approvals) && story && shownStory && (
            <section className="flex flex-col gap-4 rounded-xl border border-black/10 p-5 dark:border-white/15">
              <StepHeader index={2} approvals={approvals} />
              {draft === null ? (
                <StoryView story={shownStory} edited={edited !== null} sources={story.sources.map((s) => s.document_title)} />
              ) : (
                <div className="flex flex-col gap-3 text-sm">
                  <label className="flex flex-col gap-1">
                    Title
                    <input className={FIELD} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
                  </label>
                  {(["as_a", "i_want", "so_that"] as const).map((f) => (
                    <label key={f} className="flex flex-col gap-1">
                      {f === "as_a" ? "As a" : f === "i_want" ? "I want" : "So that"}
                      <input className={FIELD} value={draft[f]} onChange={(e) => setDraft({ ...draft, [f]: e.target.value })} />
                    </label>
                  ))}
                  {draft.criteria.map((text, i) => (
                    <label key={i} className="flex flex-col gap-1">
                      Acceptance criterion {i + 1}
                      <textarea
                        className={`${FIELD} font-mono text-xs`}
                        rows={5}
                        value={text}
                        onChange={(e) =>
                          setDraft({ ...draft, criteria: draft.criteria.map((c, j) => (j === i ? e.target.value : c)) })
                        }
                      />
                    </label>
                  ))}
                  {draftError && <p className="text-red-700 dark:text-red-400">{draftError}</p>}
                  <div className="flex gap-2">
                    <button type="button" className={BUTTON} onClick={saveDraft}>
                      Save my edits
                    </button>
                    <button type="button" className={SECONDARY} onClick={() => { setDraft(null); setDraftError(null); }}>
                      Cancel
                    </button>
                  </div>
                </div>
              )}
              {approvals.story === undefined && draft === null && !ended && (
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={BUTTON} disabled={busy !== null} onClick={approveStory}>
                    {busy === "priority"
                      ? "Suggesting priority…"
                      : edited
                        ? "Approve my edited story → suggest priority"
                        : "Approve story → suggest priority"}
                  </button>
                  <button type="button" className={SECONDARY} disabled={busy !== null} onClick={() => setDraft(draftOf(shownStory))}>
                    Edit
                  </button>
                  <button
                    type="button"
                    className={SECONDARY}
                    disabled={busy !== null || (usage?.model_calls ?? 0) >= (usage?.max_model_calls ?? 4) - 1}
                    onClick={regenerateStory}
                    title="Uses 1 more of this workflow's model calls"
                  >
                    Generate again
                  </button>
                  <button type="button" className={SECONDARY} disabled={busy !== null} onClick={discardStory}>
                    Discard
                  </button>
                </div>
              )}
              {ended && <p className="rounded-lg bg-black/5 px-3 py-2 text-sm dark:bg-white/10">{ended}</p>}
            </section>
          )}

          {/* Passo 3 */}
          {canStart("priority", approvals) && priority && (
            <section className="flex flex-col gap-4 rounded-xl border border-black/10 p-5 dark:border-white/15">
              <StepHeader index={3} approvals={approvals} />
              {!discardedValues && (
                <ul className="flex flex-col gap-1 text-sm">
                  {(["reach", "impact", "confidence"] as const).map((f) => (
                    <li key={f}>
                      <span className="font-medium capitalize">{f}</span>:{" "}
                      {priority[f].valid ? priority[f].value : "out of range — not filled"}{" "}
                      <span className="text-black/60 dark:text-white/60">— {priority[f].reason}</span>
                    </li>
                  ))}
                </ul>
              )}
              <div className="grid gap-3 text-sm sm:grid-cols-4">
                <label className="flex flex-col gap-1">
                  Reach (per quarter)
                  <input
                    type="number"
                    min={0}
                    className={FIELD}
                    disabled={approvals.priority !== undefined}
                    value={values.reach ?? ""}
                    onChange={(e) => setValues({ ...values, reach: e.target.value === "" ? undefined : Number(e.target.value) })}
                  />
                </label>
                <label className="flex flex-col gap-1">
                  Impact
                  <select
                    className={FIELD}
                    disabled={approvals.priority !== undefined}
                    value={values.impact ?? ""}
                    onChange={(e) => setValues({ ...values, impact: e.target.value === "" ? undefined : Number(e.target.value) })}
                  >
                    <option value="">—</option>
                    {IMPACT_STEPS.map((s) => (
                      <option key={s} value={s}>
                        {IMPACT_LABEL[String(s)]}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  Confidence (%)
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className={FIELD}
                    disabled={approvals.priority !== undefined}
                    value={values.confidence ?? ""}
                    onChange={(e) =>
                      setValues({ ...values, confidence: e.target.value === "" ? undefined : Number(e.target.value) })
                    }
                  />
                </label>
                <label className="flex flex-col gap-1">
                  Effort (person-months, yours)
                  <input
                    type="number"
                    min={0}
                    step="0.5"
                    className={FIELD}
                    disabled={approvals.priority !== undefined}
                    value={values.effort ?? ""}
                    onChange={(e) => setValues({ ...values, effort: e.target.value === "" ? undefined : Number(e.target.value) })}
                  />
                </label>
              </div>
              {valuesError(values) === null && (
                <p className="text-sm text-black/60 dark:text-white/60">
                  RICE = {values.reach} × {values.impact} × {values.confidence}% ÷ {values.effort} ={" "}
                  {riceScore(values as Values).toFixed(2)}
                </p>
              )}
              {approvals.priority === undefined && (
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={BUTTON} disabled={busy !== null} onClick={approveValues}>
                    {busy === "horizon" ? "Placing…" : "Approve values → suggest horizon"}
                  </button>
                  {!discardedValues && (
                    <button
                      type="button"
                      className={SECONDARY}
                      disabled={busy !== null}
                      onClick={() => {
                        setDiscardedValues(true);
                        setValues({});
                      }}
                    >
                      Discard the suggestion (fill in my own)
                    </button>
                  )}
                </div>
              )}
            </section>
          )}

          {/* Passo 4 */}
          {canStart("horizon", approvals) && horizon && (
            <section className="flex flex-col gap-4 rounded-xl border border-black/10 p-5 dark:border-white/15">
              <StepHeader index={4} approvals={approvals} />
              <p className="text-sm">
                Suggested: <strong>{HORIZON_LABEL[horizon.horizon]}</strong>. {horizon.reason}
              </p>
              <fieldset className="flex flex-wrap gap-4 text-sm" disabled={finished !== null}>
                <legend className="mb-1 font-medium">Place it in</legend>
                {(["now", "next", "later", "none"] as const).map((h) => (
                  <label key={h} className="flex items-center gap-2">
                    <input type="radio" name="horizon" checked={chosenHorizon === h} onChange={() => setChosenHorizon(h)} />
                    {h === "none" ? "Not on the roadmap yet" : HORIZON_LABEL[h]}
                    {h === horizon.horizon ? " (suggested)" : ""}
                  </label>
                ))}
              </fieldset>
              {!finished && (
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={BUTTON} disabled={busy !== null} onClick={() => finish(false)}>
                    {busy === "finish" ? "Saving…" : "Approve and save the package"}
                  </button>
                  <button type="button" className={SECONDARY} disabled={busy !== null} onClick={() => finish(true)}>
                    Discard the horizon (save without placing)
                  </button>
                </div>
              )}
              {finished && (
                <div className="rounded-lg bg-emerald-500/10 px-3 py-2 text-sm">
                  <p>
                    Saved: the story is in your workspace and <strong>“{finished.item.title}”</strong> is in the{" "}
                    <Link className={LINK} href="/backlog">Backlog</Link>
                    {finished.item.horizon
                      ? ` and on the Roadmap in ${HORIZON_LABEL[finished.item.horizon as Horizon]}`
                      : " (not placed on the roadmap)"}
                    , with the values you approved.
                  </p>
                  <p className="mt-1">
                    Next: open the <Link className={LINK} href="/roadmap">Roadmap</Link> to link it to an objective and a
                    metric.
                  </p>
                  {start && (
                    <p className="mt-1">
                      Every step is recorded:{" "}
                      <Link className={LINK} href={auditUrl(start.run_id)}>
                        open the audit trail
                      </Link>{" "}
                      — sources, model, cost, who approved and what you edited.
                    </p>
                  )}
                </div>
              )}
            </section>
          )}
          {finished && start && credentials && (
            <LinearExport credentials={credentials} runId={start.run_id} approver={approver} />
          )}
        </>
      )}
    </div>
  );
}

function StepHeader({ index, approvals }: { index: number; approvals: Approvals }) {
  const s = STEPS[index - 1];
  const decision = approvals[s.id];
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h2 className="text-lg font-semibold">
        {index}. {s.title}
      </h2>
      <span className="flex items-center gap-2 text-xs text-black/60 dark:text-white/60">
        {s.source}
        {s.model ? " · model call" : " · no model call"}
        {decision && <span className={`rounded px-1.5 py-0.5 ${DECISION_BADGE[decision]}`}>{decision} by you</span>}
      </span>
    </div>
  );
}

function StoryView({ story, edited, sources }: { story: Story; edited: boolean; sources: string[] }) {
  const evidence = Array.isArray(story.problem_and_evidence)
    ? (story.problem_and_evidence as { claim: string; kind: string }[])
    : [];
  return (
    <div className="flex flex-col gap-3 text-sm">
      <h3 className="text-base font-semibold">
        {story.title}{" "}
        {edited && <span className="ml-1 rounded bg-sky-500/15 px-1.5 py-0.5 text-xs font-normal">edited by you</span>}
      </h3>
      <p>
        {storyLabels(story).asA} {story.as_a}, {storyLabels(story).iWant} {story.i_want},{" "}
        {storyLabels(story).soThat} {story.so_that}.
      </p>
      {evidence.length > 0 && (
        <div>
          <p className="font-medium">Problem and evidence</p>
          <ul className="ml-5 list-disc">
            {evidence.map((c, i) => (
              <li key={i}>
                <span className="mr-1 rounded bg-black/5 px-1 text-xs dark:bg-white/10">
                  {c.kind === "evidence" ? "Evidence" : "To confirm"}
                </span>
                {c.claim}
              </li>
            ))}
          </ul>
        </div>
      )}
      {story.assumptions.length > 0 && (
        <div>
          <p className="font-medium">Assumptions</p>
          <ul className="ml-5 list-disc">
            {story.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <p className="font-medium">Acceptance criteria</p>
        <ol className="ml-5 list-decimal">
          {story.acceptance_criteria.map((c, i) => (
            <li key={i} className="mb-1 whitespace-pre-wrap font-mono text-xs">
              {criterionToText(c, storyLabels(story))}
            </li>
          ))}
        </ol>
      </div>
      <p className="text-xs text-black/60 dark:text-white/60">
        Sources: {sources.length ? sources.join(", ") : "your description only"}. The full story (definition of done,
        edge cases, questions) is saved with it and opens in User stories.
      </p>
    </div>
  );
}
