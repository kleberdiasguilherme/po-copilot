"use client";

// "Connect Linear" e "Send to Linear" para um pacote aprovado (F7-S3, US-081).
// Nada chega ao Linear antes da confirmacao: "Send to Linear" so mostra o que
// sera criado (montado no servidor, sem falar com o Linear), e so "Create in
// Linear" cria a issue. Cada envio pede essa confirmacao de novo.

import { useEffect, useState } from "react";

import { workspaceHeaders, type WorkspaceCredentials } from "../context/workspace";
import { browserSessionStorage } from "../user-story/byok";
import { browserStorage } from "../user-story/saved";
import { markAwake } from "../wake";
import {
  EMPTY_LINEAR,
  REVOKE_HINT,
  createBody,
  isLinearKeyFormat,
  linearHeaders,
  parseCreated,
  parsePreview,
  parseTeams,
  readLinear,
  safeLinearUrl,
  teamLabel,
  writeLinear,
  type LinearCreated,
  type LinearPreview,
  type LinearSettings,
  type Team,
} from "./linear";

const API_URL = process.env.NEXT_PUBLIC_API_URL;
const BUTTON =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-black px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white";
const SECONDARY =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white";
const FIELD =
  "w-full rounded-lg border border-black/15 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-black disabled:opacity-60 dark:border-white/20 dark:bg-black dark:focus-visible:outline-white";
const LINK = "underline underline-offset-2";

type ApiResult = { status: number; body: unknown };

async function post(path: string, body: unknown, headers: Record<string, string>): Promise<ApiResult> {
  const response = await fetch(`${API_URL}${path}`, {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...headers },
    body: body === null ? undefined : JSON.stringify(body),
  });
  markAwake();
  return { status: response.status, body: await response.json().catch(() => null) };
}

function detail(result: ApiResult, fallback: string): string {
  const value = (result.body as { detail?: unknown } | null)?.detail;
  return typeof value === "string" ? value : fallback;
}

export function LinearExport({
  credentials,
  runId,
  approver,
  onExported,
}: {
  credentials: WorkspaceCredentials;
  runId: string;
  approver: string;
  onExported?: (created: LinearCreated) => void;
}) {
  const [settings, setSettings] = useState<LinearSettings>(EMPTY_LINEAR);
  const [draftKey, setDraftKey] = useState("");
  const [remember, setRemember] = useState(false);
  const [show, setShow] = useState(false);
  const [teams, setTeams] = useState<Team[] | null>(null);
  const [teamId, setTeamId] = useState("");
  const [preview, setPreview] = useState<LinearPreview | null>(null);
  const [created, setCreated] = useState<LinearCreated | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- le o storage, que so existe depois da montagem
    setSettings(readLinear(browserSessionStorage(), browserStorage()));
  }, []);

  const connected = isLinearKeyFormat(settings.apiKey);
  const base = `/api/workspaces/${credentials.id}/workflows/${runId}/linear`;

  async function task(kind: string, work: () => Promise<void>) {
    if (busy || !API_URL) return;
    setBusy(kind);
    setError(null);
    try {
      await work();
    } catch {
      setError("Could not reach the API. Try again in a moment.");
    } finally {
      setBusy(null);
    }
  }

  function connect(key: string, keep: boolean) {
    const next = { apiKey: key.trim(), remember: keep };
    if (!isLinearKeyFormat(next.apiKey)) {
      setError("That does not look like a Linear personal API key (it starts with lin_api_).");
      return;
    }
    void task("connect", async () => {
      const result = await post("/api/linear/teams", null, linearHeaders(next));
      const parsed = result.status === 200 ? parseTeams(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not connect to Linear. Try again."));
      writeLinear(browserSessionStorage(), browserStorage(), next);
      setSettings(next);
      setDraftKey("");
      setTeams(parsed);
      setTeamId(parsed[0]?.id ?? "");
      if (parsed.length === 0) setError("This key sees no team in Linear. Create a team there first.");
    });
  }

  function disconnect() {
    writeLinear(browserSessionStorage(), browserStorage(), EMPTY_LINEAR);
    setSettings(EMPTY_LINEAR);
    setTeams(null);
    setTeamId("");
    setPreview(null);
    setError(null);
  }

  // "Send to Linear": so a confirmacao. Nenhuma requisicao ao Linear.
  function review() {
    const team = teams?.find((t) => t.id === teamId);
    if (!team) return setError("Pick a Linear team first.");
    void task("preview", async () => {
      const result = await post(`${base}/preview`, { team }, workspaceHeaders(credentials));
      const parsed = result.status === 200 ? parsePreview(result.body) : null;
      if (!parsed) return setError(detail(result, "Could not prepare the issue. Try again."));
      setCreated(null);
      setPreview(parsed);
    });
  }

  function confirmCreate() {
    if (!preview) return;
    void task("create", async () => {
      const result = await post(base, createBody(preview, approver), {
        ...workspaceHeaders(credentials),
        ...linearHeaders(settings),
      });
      const parsed = result.status === 200 ? parseCreated(result.body) : null;
      if (!parsed) {
        if (result.status === 409) setPreview(null);
        return setError(detail(result, "Linear did not create the issue. Nothing was created; try again."));
      }
      setPreview(null);
      setCreated(parsed);
      onExported?.(parsed);
    });
  }

  if (!API_URL) return null;
  const createdUrl = created ? safeLinearUrl(created.url) : null;

  return (
    <section
      aria-labelledby="linear-export"
      className="flex flex-col gap-3 rounded-xl border border-black/10 p-5 text-sm dark:border-white/15"
    >
      <h2 id="linear-export" className="text-lg font-semibold">
        Send to Linear
      </h2>
      <p className="text-black/70 dark:text-white/70">
        Creates one issue from the approved story in a Linear team you choose — only after you review exactly what will
        be created and confirm. Uses your own Linear personal API key: it stays in this browser and goes to our server
        only with each Linear request, never stored or logged.
      </p>

      {error && (
        <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-red-800 dark:text-red-300">
          {error}
        </p>
      )}

      {!connected ? (
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            connect(draftKey, remember);
          }}
        >
          <label className="flex flex-col gap-1">
            <span className="font-medium">Connect Linear — personal API key</span>
            <span className="flex gap-2">
              <input
                className={FIELD}
                type={show ? "text" : "password"}
                autoComplete="off"
                spellCheck={false}
                value={draftKey}
                onChange={(e) => setDraftKey(e.target.value)}
                placeholder="lin_api_…"
              />
              <button type="button" className={SECONDARY} onClick={() => setShow((s) => !s)}>
                {show ? "Hide" : "Show"}
              </button>
            </span>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Remember on this browser (otherwise it is forgotten when you close the tab)
          </label>
          <p className="text-xs text-black/60 dark:text-white/60">
            In Linear: Settings → Security &amp; access → Personal API keys → New key. Use a test workspace.
          </p>
          <div>
            <button type="submit" className={BUTTON} disabled={busy !== null || !draftKey.trim()}>
              {busy === "connect" ? "Connecting…" : "Connect"}
            </button>
          </div>
        </form>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-xs text-sky-900 dark:text-sky-300">
              Linear connected{settings.remember ? " · remembered on this browser" : " · this tab only"}
            </span>
            <button type="button" className={SECONDARY} onClick={disconnect}>
              Disconnect
            </button>
          </div>
          <p className="text-xs text-black/60 dark:text-white/60">{REVOKE_HINT}</p>

          {teams === null ? (
            <div>
              <button
                type="button"
                className={SECONDARY}
                disabled={busy !== null}
                onClick={() => connect(settings.apiKey, settings.remember)}
              >
                {busy === "connect" ? "Loading teams…" : "Load my Linear teams"}
              </button>
            </div>
          ) : (
            teams.length > 0 && (
              <div className="flex flex-wrap items-end gap-2">
                <label className="flex flex-col gap-1">
                  <span className="font-medium">Team</span>
                  <select
                    className={FIELD}
                    value={teamId}
                    onChange={(e) => {
                      setTeamId(e.target.value);
                      setPreview(null);
                    }}
                  >
                    {teams.map((t) => (
                      <option key={t.id} value={t.id}>
                        {teamLabel(t)}
                      </option>
                    ))}
                  </select>
                </label>
                <button type="button" className={BUTTON} disabled={busy !== null || !teamId} onClick={review}>
                  {busy === "preview" ? "Preparing…" : "Send to Linear"}
                </button>
              </div>
            )
          )}
        </div>
      )}

      {preview && (
        <div
          role="dialog"
          aria-label="Confirm what will be created in Linear"
          className="flex flex-col gap-2 rounded-lg border-2 border-amber-400 bg-amber-500/5 p-4"
        >
          <p className="font-semibold">Nothing has been sent yet. This is exactly what will be created in Linear:</p>
          <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[8rem_1fr]">
            <dt className="text-black/60 dark:text-white/60">Team</dt>
            <dd>{teamLabel(preview.team)}</dd>
            <dt className="text-black/60 dark:text-white/60">Title</dt>
            <dd className="font-medium">{preview.title}</dd>
            <dt className="text-black/60 dark:text-white/60">Labels</dt>
            <dd>
              {preview.labels.join(", ")}{" "}
              <span className="text-xs text-black/60 dark:text-white/60">(created in the team if missing)</span>
            </dd>
            <dt className="text-black/60 dark:text-white/60">Description</dt>
            <dd>
              <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-black/5 p-2 text-xs dark:bg-white/10">
                {preview.description}
              </pre>
            </dd>
          </dl>
          {preview.previous_exports.length > 0 && (
            <p className="rounded bg-amber-500/15 px-2 py-1">
              Already sent from this workflow: {preview.previous_exports.map((p) => p.identifier).join(", ")}. Creating
              again makes another issue.
            </p>
          )}
          <p className="text-xs text-black/60 dark:text-white/60">
            Confirming is recorded in the audit trail with your name ({approver.trim() || "Anonymous (this workspace)"})
            and the link of the issue.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={BUTTON} disabled={busy !== null} onClick={confirmCreate}>
              {busy === "create" ? "Creating…" : "Create in Linear"}
            </button>
            <button type="button" className={SECONDARY} disabled={busy !== null} onClick={() => setPreview(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {created && (
        <p className="rounded-lg bg-emerald-500/10 px-3 py-2">
          Created{" "}
          {createdUrl ? (
            <a className={LINK} href={createdUrl} target="_blank" rel="noopener noreferrer">
              {created.identifier}
            </a>
          ) : (
            created.identifier
          )}{" "}
          in {teamLabel(created.team)}: “{created.title}”.
          {created.created_labels.length > 0 && ` Labels created in the team: ${created.created_labels.join(", ")}.`}{" "}
          The link is in the audit trail.
        </p>
      )}
    </section>
  );
}
