"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { readWorkspace, workspaceHeaders, type WorkspaceCredentials } from "../../context/workspace";
import { storyHref } from "../../user-story/opportunity";
import { browserStorage } from "../../user-story/saved";
import { markAwake, wakeApi } from "../../wake";
import { safeLinearUrl } from "../linear";
import { LinearExport } from "../linear-export";
import {
  AUDIT_STEP_LABEL,
  STAGE_LABEL,
  auditUrl,
  costText,
  eventSummary,
  fieldEditLines,
  isApproval,
  parseAudit,
  parseRuns,
  runFromSearch,
  sectionLabel,
  sourceLabel,
  type AuditEntry,
  type AuditSource,
  type AuditTrail as Trail,
  type RunSummary,
  type StoryChange,
} from "../workflow";

const API_URL = process.env.NEXT_PUBLIC_API_URL;
const LINK = "underline underline-offset-2";
const CARD = "rounded-xl border border-black/10 p-5 dark:border-white/15";
const ACTION_BADGE: Record<string, string> = {
  approved: "bg-emerald-500/15 text-emerald-900 dark:text-emerald-300",
  edited: "bg-sky-500/15 text-sky-900 dark:text-sky-300",
  discarded: "bg-black/10 text-black/70 dark:bg-white/15 dark:text-white/70",
  saved: "bg-emerald-500/15 text-emerald-900 dark:text-emerald-300",
  exported: "bg-violet-500/15 text-violet-900 dark:text-violet-300",
};
const NEUTRAL_BADGE = "bg-black/5 text-black/70 dark:bg-white/10 dark:text-white/70";

function when(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "medium" });
}

async function load(path: string, creds: WorkspaceCredentials): Promise<{ status: number; body: unknown }> {
  const response = await fetch(`${API_URL}${path}`, { cache: "no-store", headers: workspaceHeaders(creds) });
  markAwake();
  return { status: response.status, body: await response.json().catch(() => null) };
}

export function AuditTrail() {
  const [restored, setRestored] = useState(false);
  const [credentials, setCredentials] = useState<WorkspaceCredentials | null>(null);
  const runId = runFromSearch(useSearchParams().toString());
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [trail, setTrail] = useState<Trail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Sobe depois de uma exportacao: a trilha e lida de novo, com o link.
  const [reload, setReload] = useState(0);

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- le o localStorage,
       que so existe depois da montagem */
    setCredentials(readWorkspace(browserStorage()));
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  useEffect(() => {
    if (!restored || !credentials || !API_URL) return;
    let cancelled = false;
    void (async () => {
      // Trocou o run pela URL: limpa o que estava na tela.
      setRuns(null);
      setTrail(null);
      setError(null);
      setBusy(true);
      try {
        if (!(await wakeApi(API_URL))) {
          if (!cancelled) setError("The demo server did not wake up in time. Try again in a minute.");
          return;
        }
        const base = `/api/workspaces/${credentials.id}/workflows`;
        const result = await load(runId ? `${base}/${runId}/audit` : base, credentials);
        if (cancelled) return;
        if (result.status === 404) {
          setError(
            runId
              ? "This workflow was not found in your workspace. Only the 20 newest runs are kept, and the workspace is deleted after 7 days without use."
              : "Your workspace was not found: it was deleted after 7 days without use.",
          );
          return;
        }
        if (runId) {
          const parsed = result.status === 200 ? parseAudit(result.body) : null;
          if (!parsed) return setError("Could not load the audit trail. Try again.");
          setTrail(parsed);
        } else {
          const parsed = result.status === 200 ? parseRuns(result.body) : null;
          if (!parsed) return setError("Could not load your workflows. Try again.");
          setRuns(parsed);
        }
      } catch {
        if (!cancelled) setError("Could not reach the API. Try again in a moment.");
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [restored, credentials, runId, reload]);

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-2">
        <p className="text-sm">
          <Link className={LINK} href="/workflow">
            ← Refinement package
          </Link>
          {runId && (
            <>
              {" · "}
              <Link className={LINK} href="/workflow/audit">
                All workflows
              </Link>
            </>
          )}
        </p>
        <h1 className="text-3xl font-semibold tracking-tight">Audit trail</h1>
        <p className="max-w-3xl text-black/70 dark:text-white/70">
          Every step of a workflow, in order: the sources it used, the model, tokens and cost of each call, who approved
          it and when, and what was edited before approving. The trail keeps ids and numbers; the passages and the
          story come from your workspace.
        </p>
      </header>

      {!API_URL && <p className="text-sm text-red-700 dark:text-red-400">The API address is not configured for this site.</p>}
      {error && (
        <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {busy && <p className="text-sm text-black/60 dark:text-white/60">Loading… (the free server can take a minute to wake up)</p>}

      {restored && !credentials && (
        <p className={`${CARD} text-sm`}>
          No workspace on this browser yet. Run a <Link className={LINK} href="/workflow">refinement package</Link> first:
          its audit trail appears here.
        </p>
      )}

      {runs && <RunList runs={runs} />}
      {trail && <TrailView trail={trail} />}
      {trail && credentials && trail.run.stage === "done" && (
        <LinearExport
          credentials={credentials}
          runId={trail.run.run_id}
          approver=""
          onExported={() => setReload((n) => n + 1)}
        />
      )}
    </div>
  );
}

function RunList({ runs }: { runs: RunSummary[] }) {
  if (runs.length === 0) {
    return (
      <p className={`${CARD} text-sm`}>
        No workflow in this workspace yet. <Link className={LINK} href="/workflow">Start one</Link>.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-3">
      {runs.map((r) => (
        <li key={r.run_id} className={`${CARD} flex flex-col gap-1 text-sm`}>
          <Link className={`${LINK} font-medium`} href={auditUrl(r.run_id)}>
            {r.description_preview}
          </Link>
          <span className="text-black/60 dark:text-white/60">
            {when(r.created_at)} · {STAGE_LABEL[r.stage] ?? r.stage} · {r.events} events · {r.model_calls} model call
            {r.model_calls === 1 ? "" : "s"} · {costText(r.estimated_cost_usd)} ·{" "}
            {r.mode === "byok" ? "your own key" : "free demo"}
          </span>
        </li>
      ))}
    </ul>
  );
}

function TrailView({ trail }: { trail: Trail }) {
  const { run } = trail;
  const tokens = (run.input_tokens + run.output_tokens).toLocaleString("en-US");
  return (
    <>
      <section className={`${CARD} flex flex-col gap-2 text-sm`}>
        <p className="font-medium">Problem described</p>
        <p className="whitespace-pre-wrap">{run.description}</p>
        <p className="text-black/60 dark:text-white/60">
          {STAGE_LABEL[run.stage] ?? run.stage} · {run.model_calls} of {run.max_model_calls} model calls · {tokens} tokens ·{" "}
          {costText(run.estimated_cost_usd)} · {run.mode === "byok" ? "your own Anthropic key" : "free demo"}
        </p>
        {run.stage === "done" && (
          <p>
            Result:{" "}
            {run.story_generation_id && (
              <>
                <Link className={LINK} href={storyHref(run.story_generation_id)}>
                  the approved story
                </Link>{" "}
                and{" "}
              </>
            )}
            {run.item_id ? (
              <Link className={LINK} href="/backlog">
                its backlog item
              </Link>
            ) : (
              "its backlog item (deleted since)"
            )}
            .
          </p>
        )}
      </section>

      <ol className="flex flex-col gap-3" aria-label="Timeline of the workflow">
        {trail.entries.map((e) => (
          <EntryView key={e.seq} entry={e} changes={trail.story_changes} />
        ))}
      </ol>
    </>
  );
}

function EntryView({ entry: e, changes }: { entry: AuditEntry; changes: StoryChange[] }) {
  const removed = (e.edits.removed_passage_ids as unknown[] | undefined)?.length ?? 0;
  const fields = fieldEditLines(e);
  const issueUrl = typeof e.outputs.url === "string" ? safeLinearUrl(e.outputs.url) : null;
  return (
    <li className={`${CARD} flex flex-col gap-2 text-sm`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{AUDIT_STEP_LABEL[e.step] ?? e.step}</span>
        <span className={`rounded px-1.5 py-0.5 text-xs ${ACTION_BADGE[e.action] ?? NEUTRAL_BADGE}`}>
          {isApproval(e) ? `${e.action} by you` : e.action}
        </span>
        <span className="ml-auto text-xs text-black/60 dark:text-white/60">{when(e.created_at)}</span>
      </div>
      <p>{eventSummary(e)}</p>
      {e.step === "export" && e.action === "exported" && issueUrl && (
        <p>
          <a className={LINK} href={issueUrl} target="_blank" rel="noopener noreferrer">
            Open {String(e.outputs.identifier ?? "the issue")} in Linear
          </a>
        </p>
      )}

      {e.model ? (
        <p className="text-xs text-black/60 dark:text-white/60">
          Model {e.model} · {(e.input_tokens ?? 0).toLocaleString("en-US")} in /{" "}
          {(e.output_tokens ?? 0).toLocaleString("en-US")} out tokens ·{" "}
          {e.estimated_cost_usd === null ? "cost unknown" : costText(e.estimated_cost_usd)}
        </p>
      ) : (
        !isApproval(e) && <p className="text-xs text-black/60 dark:text-white/60">No model call · US$0</p>
      )}

      {isApproval(e) && (
        <p className="text-xs">
          Approved by <strong>{e.approver}</strong> on {when(e.approved_at)}
        </p>
      )}

      {e.sources.length > 0 && <Sources sources={e.sources} />}

      {e.step === "story" && e.action === "edited" && changes.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="font-medium">Edited before approving</p>
          {changes.map((c) => (
            <div key={c.section} className="grid gap-2 sm:grid-cols-2">
              <div>
                <p className="text-xs text-black/60 dark:text-white/60">{sectionLabel(c.section)} — generated</p>
                <pre className="whitespace-pre-wrap rounded bg-black/5 p-2 text-xs dark:bg-white/10">{c.before}</pre>
              </div>
              <div>
                <p className="text-xs text-black/60 dark:text-white/60">{sectionLabel(c.section)} — approved</p>
                <pre className="whitespace-pre-wrap rounded bg-sky-500/10 p-2 text-xs">{c.after}</pre>
              </div>
            </div>
          ))}
        </div>
      )}
      {fields.length > 0 && (
        <div>
          <p className="font-medium">Edited before approving (suggested → approved)</p>
          <ul className="ml-5 list-disc">
            {fields.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}
      {e.step === "context" && removed > 0 && (
        <p className="text-xs text-black/60 dark:text-white/60">
          {removed} passage{removed === 1 ? "" : "s"} removed before approving.
        </p>
      )}
    </li>
  );
}

function Sources({ sources }: { sources: AuditSource[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div>
      <p className="font-medium">Sources</p>
      <ul className="flex flex-col gap-1">
        {sources.map((s, i) => (
          <li key={s.chunk_id}>
            <button
              type="button"
              className={`${LINK} text-left`}
              aria-expanded={open === s.chunk_id}
              disabled={!s.text}
              onClick={() => setOpen(open === s.chunk_id ? null : s.chunk_id)}
            >
              {sourceLabel(s, i)}
            </button>
            {open === s.chunk_id && s.text && (
              <blockquote className="mt-1 whitespace-pre-wrap border-l-2 border-amber-400 bg-amber-500/10 px-3 py-2 text-xs">
                {s.text}
                {s.similarity !== null && (
                  <span className="mt-1 block text-black/60 dark:text-white/60">
                    Similarity {Math.round(s.similarity * 100)}% ·{" "}
                    <Link className={LINK} href="/context">
                      open RAG context
                    </Link>
                  </span>
                )}
              </blockquote>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
