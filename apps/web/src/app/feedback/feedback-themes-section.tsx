"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { workspaceHeaders, type WorkspaceCredentials } from "../context/workspace";
import {
  browserSessionStorage,
  byokHeaders,
  modelLabel,
  readByok,
  usingOwnKey,
  type ByokSettings,
} from "../user-story/byok";
import { backlogFromOpportunityHref } from "../backlog/backlog";
import { opportunityAnchor, storyHref, writeHandoff } from "../user-story/opportunity";
import { browserStorage } from "../user-story/saved";
import { markAwake, wakeApi } from "../wake";
import {
  NO_FILTER,
  STRENGTH_LABEL,
  STRENGTH_RULE,
  countsText,
  filterOptions,
  filterThemes,
  linkedStories,
  parseThemeRows,
  parseThemes,
  rowLabel,
  runNote,
  storyHandoff,
  themeRowsText,
  trendText,
  type Strength,
  type Theme,
  type ThemeFilter,
  type ThemeRow,
  type ThemesState,
} from "./feedback-themes";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

const BUTTON =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-black px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white";
const LINK_BUTTON =
  "text-left underline decoration-black/30 underline-offset-2 hover:decoration-black focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:decoration-white/30 dark:hover:decoration-white dark:focus-visible:outline-white";
const FIELD =
  "rounded-lg border border-black/15 bg-white px-2 py-1.5 text-sm focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-black disabled:opacity-60 dark:border-white/20 dark:bg-black dark:focus-visible:outline-white";

const STRENGTH_STYLE: Record<Strength, string> = {
  strong: "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300",
  medium: "bg-sky-500/15 text-sky-800 dark:text-sky-300",
  weak: "bg-amber-500/20 text-amber-900 dark:text-amber-200",
};

type ApiResult = { status: number; body: unknown };

async function call(path: string, init: RequestInit = {}): Promise<ApiResult> {
  const response = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
  markAwake();
  const body = await response.json().catch(() => null);
  return { status: response.status, body };
}

function detail(result: ApiResult, fallback: string): string {
  const value = (result.body as { detail?: unknown } | null)?.detail;
  return typeof value === "string" ? value : fallback;
}

type Props = {
  credentials: WorkspaceCredentials;
  // Linhas de feedback no workspace: muda a cada importacao ou limpeza, e a
  // secao recarrega os temas.
  totalRows: number;
  disabled: boolean;
  onExpired: () => void;
};

export function FeedbackThemesSection({ credentials, totalRows, disabled, onExpired }: Props) {
  const [state, setState] = useState<ThemesState | null>(null);
  const [busy, setBusy] = useState<null | "load" | "generate" | "rows">(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<ThemeFilter>(NO_FILTER);
  const [openRow, setOpenRow] = useState<{ row: ThemeRow; quote: string | null } | null>(null);
  const [themeRows, setThemeRows] = useState<{ themeId: string; rows: ThemeRow[] } | null>(null);
  const [byok, setByok] = useState<ByokSettings | null>(null);

  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- le os storages do
       navegador, que so existem depois da montagem */
    setByok(readByok(browserSessionStorage(), browserStorage()));
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  useEffect(() => {
    if (!API_URL) return;
    let cancelled = false;
    void (async () => {
      setBusy("load");
      try {
        const result = await call(`/api/workspaces/${credentials.id}/feedback/themes`, {
          headers: workspaceHeaders(credentials),
        });
        if (cancelled) return;
        if (result.status === 404) return onExpired();
        const parsed = result.status === 200 ? parseThemes(result.body) : null;
        if (!parsed) setError(detail(result, "Could not load the themes. Try again."));
        else setState(parsed);
      } catch {
        if (!cancelled) setError("Could not reach the API. Try again in a moment.");
      } finally {
        if (!cancelled) setBusy(null);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- recarrega quando o feedback muda
  }, [credentials.id, totalRows]);

  // O link "Open it in Feedback" da story (F3-S4) traz #opportunity-<id>: os
  // temas chegam depois do carregamento, entao a rolagem espera por eles.
  useEffect(() => {
    if (!state?.run) return;
    const id = window.location.hash.slice(1);
    if (!id.startsWith("opportunity-")) return;
    document.getElementById(id)?.scrollIntoView({ block: "center" });
  }, [state]);

  const themes = useMemo(() => state?.run?.themes ?? [], [state]);
  const segments = useMemo(() => filterOptions(themes, "segments"), [themes]);
  const sources = useMemo(() => filterOptions(themes, "sources"), [themes]);
  const visible = filterThemes(themes, filter);
  const filtered = filter.segment !== "" || filter.source !== "";

  async function generate() {
    if (busy || !API_URL) return;
    setError(null);
    setBusy("generate");
    try {
      if (!(await wakeApi(API_URL))) {
        setError("The demo server did not wake up in time. Try again shortly.");
        return;
      }
      const settings = readByok(browserSessionStorage(), browserStorage());
      setByok(settings);
      const result = await call(`/api/workspaces/${credentials.id}/feedback/themes`, {
        method: "POST",
        headers: { ...workspaceHeaders(credentials), ...byokHeaders(settings) },
      });
      if (result.status === 404) return onExpired();
      const parsed = result.status === 200 ? parseThemes(result.body) : null;
      if (!parsed) {
        setError(detail(result, "Could not generate themes. Try again."));
        return;
      }
      setState(parsed);
      setFilter(NO_FILTER);
      setThemeRows(null);
      setOpenRow(null);
    } catch {
      setError("Could not reach the API. Try again in a moment.");
    } finally {
      setBusy(null);
    }
  }

  async function showRows(theme: Theme) {
    if (busy) return;
    if (themeRows?.themeId === theme.theme_id) {
      setThemeRows(null);
      return;
    }
    setError(null);
    setBusy("rows");
    try {
      const result = await call(
        `/api/workspaces/${credentials.id}/feedback/themes/${theme.theme_id}/rows`,
        { headers: workspaceHeaders(credentials) },
      );
      if (result.status === 404) {
        setError("This theme is gone: generate the themes again.");
        return;
      }
      const rows = result.status === 200 ? parseThemeRows(result.body) : null;
      if (!rows) setError(detail(result, "Could not load the rows of this theme."));
      else setThemeRows({ themeId: theme.theme_id, rows });
    } catch {
      setError("Could not reach the API. Try again in a moment.");
    } finally {
      setBusy(null);
    }
  }

  const run = state?.run ?? null;
  const ownKey = byok !== null && usingOwnKey(byok);

  return (
    <section aria-labelledby="themes-heading" className="mt-10">
      <h2 id="themes-heading" className="text-lg font-medium">
        Themes and opportunities
      </h2>
      <p className="mt-1 max-w-2xl text-sm text-black/70 dark:text-white/70">
        Rows are grouped by meaning in code (embeddings + clustering), so the cost does not grow
        with the number of rows. The AI only names each theme from up to 12 sample rows and
        proposes opportunity hypotheses. Every quote is checked word for word against its row.
      </p>
      <p className="mt-1 text-xs text-black/50 dark:text-white/50">
        {ownKey
          ? `Uses your Anthropic key (${modelLabel(byok?.model || "claude-haiku-5-5")}), set on the User Story page.`
          : "Free demo: up to 12 small Haiku 5.5 calls per run, 2 runs per hour. You can use your own key on the "}
        {!ownKey && (
          <Link href="/user-story" className="underline underline-offset-2">
            User Story page
          </Link>
        )}
        {!ownKey && "."}
      </p>

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="button"
          className={BUTTON}
          disabled={!API_URL || disabled || busy !== null || totalRows === 0}
          onClick={() => void generate()}
        >
          {busy === "generate"
            ? "Grouping and naming themes…"
            : run
              ? "Generate themes again"
              : "Generate themes"}
        </button>
        {busy === "generate" && (
          <span aria-live="polite" className="text-sm text-black/60 dark:text-white/60">
            Usually 10–30 seconds.
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="mt-3 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm">
          {error}
        </p>
      )}

      {state?.stale && (
        <p role="status" className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          Feedback was imported or removed after these themes were made ({state.run?.total_rows}{" "}
          rows then, {state.current_total_rows} now). Generate them again to include it.
        </p>
      )}

      {busy === "load" && !state && (
        <p className="mt-3 text-sm text-black/60 dark:text-white/60">Loading themes…</p>
      )}
      {state && !run && totalRows > 0 && (
        <p className="mt-3 text-sm text-black/60 dark:text-white/60">
          No themes yet. Click Generate themes.
        </p>
      )}

      {run && (
        <>
          <p className="mt-3 text-xs text-black/50 dark:text-white/50">
            {runNote(run)}.{" "}
            {run.model && `Named by ${modelLabel(run.model)}${run.mode === "byok" ? " (your key)" : " (free demo)"}.`}
          </p>
          <p className="mt-1 text-xs text-black/50 dark:text-white/50">{STRENGTH_RULE}</p>

          {themes.length > 0 && (
            <div className="mt-3 flex flex-wrap items-end gap-3 text-sm">
              <label className="flex flex-col gap-1">
                <span className="text-xs text-black/60 dark:text-white/60">Segment</span>
                <select
                  className={FIELD}
                  value={filter.segment}
                  onChange={(e) => setFilter((f) => ({ ...f, segment: e.target.value }))}
                >
                  <option value="">All segments</option>
                  {segments.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-xs text-black/60 dark:text-white/60">Source</span>
                <select
                  className={FIELD}
                  value={filter.source}
                  onChange={(e) => setFilter((f) => ({ ...f, source: e.target.value }))}
                >
                  <option value="">All sources</option>
                  {sources.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </label>
              {filtered && (
                <span className="text-xs text-black/50 dark:text-white/50">
                  {visible.length} of {themes.length} themes have rows here.
                </span>
              )}
            </div>
          )}

          {themes.length === 0 && (
            <p className="mt-3 text-sm text-black/60 dark:text-white/60">
              No group of 3 or more similar rows was found, so there are no themes and no AI call
              was made.
            </p>
          )}

          <ol className="mt-4 space-y-4">
            {visible.map(({ theme, matching }) => (
              <li
                key={theme.theme_id}
                className="rounded-xl border border-black/10 p-4 dark:border-white/15"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h3 className="text-base font-medium">
                    {theme.position}. {theme.name}
                  </h3>
                  <span className="text-sm text-black/60 dark:text-white/60">
                    {themeRowsText(theme)}
                    {filtered && ` · up to ${matching} in this filter`}
                  </span>
                </div>
                <p className="mt-1 text-sm text-black/80 dark:text-white/80">{theme.summary}</p>
                <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-black/60 dark:text-white/60">
                  {theme.sentiment && <span>Sentiment: {theme.sentiment}</span>}
                  {trendText(theme.trend) && <span>Trend: {trendText(theme.trend)}</span>}
                  <span>Segments: {countsText(theme.segments)}</span>
                  <span>Sources: {countsText(theme.sources)}</span>
                </p>
                {!theme.coherent && (
                  <p className="mt-2 text-xs text-amber-900 dark:text-amber-200">
                    The AI thinks these rows may mix different topics. Open the rows before acting
                    on it.
                  </p>
                )}

                <h4 className="mt-3 text-sm font-medium">Quotes</h4>
                <ul className="mt-1 space-y-1">
                  {theme.quotes.map((q) => (
                    <li key={`${q.row.item_id}-${q.quote}`} className="text-sm">
                      <button
                        type="button"
                        className={LINK_BUTTON}
                        onClick={() => setOpenRow({ row: q.row, quote: q.quote })}
                        aria-label={`Open row ${rowLabel(q.row)}: ${q.quote}`}
                      >
                        &ldquo;{q.quote}&rdquo;
                      </button>{" "}
                      <span className="font-mono text-xs text-black/50 dark:text-white/50">
                        {rowLabel(q.row)}
                      </span>
                      {q.origin === "central" && (
                        <span className="ml-2 text-xs text-black/50 dark:text-white/50">
                          (start of the most central row)
                        </span>
                      )}
                    </li>
                  ))}
                </ul>

                <h4 className="mt-3 text-sm font-medium">Opportunities</h4>
                {theme.opportunities.length === 0 ? (
                  <p className="mt-1 text-sm text-black/60 dark:text-white/60">
                    No opportunity proposed for this group.
                  </p>
                ) : (
                  <ul className="mt-1 space-y-3">
                    {theme.opportunities.map((o) => {
                      const handoff = storyHandoff(credentials.id, theme, o);
                      const stories = linkedStories(o);
                      return (
                        <li
                          key={o.opportunity_id}
                          id={opportunityAnchor(o.opportunity_id)}
                          className="scroll-mt-24 rounded-lg text-sm target:bg-sky-500/10 target:p-2"
                        >
                          <span className="font-medium">{o.title}</span>{" "}
                          <span
                            className={`ml-1 rounded px-1.5 py-0.5 text-xs ${STRENGTH_STYLE[o.strength]}`}
                            title={STRENGTH_RULE}
                          >
                            {STRENGTH_LABEL[o.strength]} — {o.strength_reason}
                          </span>
                          <p className="mt-0.5 text-black/70 dark:text-white/70">{o.hypothesis}</p>
                          {handoff && (
                            <Link
                              href="/user-story"
                              onClick={() => writeHandoff(browserStorage(), handoff)}
                              className="mt-1.5 inline-block rounded-lg border border-black/15 px-3 py-1 text-xs font-medium hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white"
                            >
                              Create story from opportunity
                            </Link>
                          )}{" "}
                          <Link
                            href={backlogFromOpportunityHref(o.opportunity_id)}
                            className="mt-1.5 inline-block rounded-lg border border-black/15 px-3 py-1 text-xs font-medium hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white"
                          >
                            Add to backlog
                          </Link>
                          {stories.length > 0 && (
                            <p className="mt-1.5 text-xs text-black/60 dark:text-white/60">
                              Stories from this opportunity:{" "}
                              {stories.map((s, i) => (
                                <span key={s.generation_id}>
                                  {i > 0 && " · "}
                                  <Link
                                    href={storyHref(s.generation_id)}
                                    className="underline underline-offset-2"
                                  >
                                    {s.title}
                                  </Link>
                                </span>
                              ))}
                            </p>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}

                <button
                  type="button"
                  className="mt-3 text-sm text-black/60 underline underline-offset-2 hover:text-black dark:text-white/60 dark:hover:text-white"
                  disabled={busy !== null}
                  aria-expanded={themeRows?.themeId === theme.theme_id}
                  onClick={() => void showRows(theme)}
                >
                  {themeRows?.themeId === theme.theme_id
                    ? "Hide the rows"
                    : `Show all ${theme.row_count} rows`}
                </button>
                {themeRows?.themeId === theme.theme_id && (
                  <ul className="mt-2 max-h-80 divide-y divide-black/10 overflow-y-auto rounded-lg border border-black/10 dark:divide-white/15 dark:border-white/15">
                    {themeRows.rows.map((r) => (
                      <li key={r.item_id} className="px-3 py-2 text-sm">
                        <button
                          type="button"
                          className={LINK_BUTTON}
                          onClick={() => setOpenRow({ row: r, quote: null })}
                        >
                          {r.text}
                        </button>
                        <span className="ml-2 font-mono text-xs text-black/50 dark:text-white/50">
                          {rowLabel(r)}
                          {r.duplicate_of ? " · duplicate" : ""}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ol>
        </>
      )}

      {openRow && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="row-dialog-title"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-4 sm:items-center"
          onClick={() => setOpenRow(null)}
          onKeyDown={(e) => e.key === "Escape" && setOpenRow(null)}
        >
          <div
            className="w-full max-w-lg rounded-xl bg-white p-5 shadow-lg dark:bg-neutral-900"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="row-dialog-title" className="text-base font-medium">
              Original row <span className="font-mono">{rowLabel(openRow.row)}</span>
            </h3>
            <p className="mt-3 text-sm whitespace-pre-wrap">
              {highlight(openRow.row.text, openRow.quote)}
            </p>
            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-black/60 dark:text-white/60">
              <dt>Row in the import</dt>
              <dd>{openRow.row.row_number}</dd>
              <dt>Date</dt>
              <dd>{openRow.row.date ?? "—"}</dd>
              <dt>Source</dt>
              <dd>{openRow.row.source ?? "—"}</dd>
              <dt>Segment</dt>
              <dd>{openRow.row.segment ?? "—"}</dd>
            </dl>
            <button
              type="button"
              autoFocus
              className={`${BUTTON} mt-4`}
              onClick={() => setOpenRow(null)}
            >
              Close
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

/** A citacao destacada dentro da linha (ela existe ali, palavra por palavra). */
function highlight(text: string, quote: string | null) {
  if (!quote) return text;
  const at = text.indexOf(quote);
  if (at < 0) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark className="rounded bg-yellow-200 px-0.5 dark:bg-yellow-500/40 dark:text-white">
        {quote}
      </mark>
      {text.slice(at + quote.length)}
    </>
  );
}
