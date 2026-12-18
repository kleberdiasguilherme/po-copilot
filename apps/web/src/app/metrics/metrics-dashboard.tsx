"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { wakeApi } from "../wake";
import {
  ERROR_LABEL,
  formatMs,
  formatRate,
  formatUsd,
  MODE_LABEL,
  moduleLabel,
  projectionText,
  slowestModule,
  usefulRate,
  type MetricsSnapshot,
  type QualityScore,
} from "./metrics";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

type State =
  | { kind: "loading"; waking: boolean }
  | { kind: "error"; message: string }
  | { kind: "ready"; data: MetricsSnapshot };

const CARD = "rounded-xl border border-black/10 p-5 dark:border-white/15";
const MUTED = "text-black/60 dark:text-white/60";

export function MetricsDashboard({ quality }: { quality: QualityScore[] | null }) {
  const [state, setState] = useState<State>({ kind: "loading", waking: false });

  useEffect(() => {
    if (!API_URL) return;
    const apiUrl = API_URL;
    let cancelled = false;
    const controller = new AbortController();
    (async () => {
      const awake = await wakeApi(apiUrl, {
        signal: controller.signal,
        onSlow: () => !cancelled && setState({ kind: "loading", waking: true }),
      });
      if (cancelled) return;
      if (!awake) {
        setState({ kind: "error", message: "The API did not answer. Try again in a minute." });
        return;
      }
      try {
        const response = await fetch(`${apiUrl}/api/metrics`, { signal: controller.signal });
        if (!response.ok) {
          const body = await response.json().catch(() => null);
          throw new Error(body?.detail ?? `The API answered ${response.status}.`);
        }
        const data = (await response.json()) as MetricsSnapshot;
        if (!cancelled) setState({ kind: "ready", data });
      } catch (error) {
        if (!cancelled && !controller.signal.aborted) {
          setState({
            kind: "error",
            message: error instanceof Error ? error.message : "The metrics could not be loaded.",
          });
        }
      }
    })();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, []);

  if (!API_URL) {
    return (
      <p className={`mt-8 text-sm ${MUTED}`}>
        The API is not configured for this build, so there are no usage numbers to show.
      </p>
    );
  }

  return (
    <div className="mt-8 flex flex-col gap-6">
      {state.kind === "loading" && (
        <p className={`text-sm ${MUTED}`} aria-live="polite">
          {state.waking
            ? "Starting the demo server (free hosting sleeps when idle) — usually under a minute…"
            : "Loading the metrics…"}
        </p>
      )}
      {state.kind === "error" && (
        <p
          role="alert"
          className="rounded-lg border border-amber-500/40 bg-amber-50 p-4 text-sm dark:bg-amber-950/30"
        >
          {state.message}
        </p>
      )}
      {state.kind === "ready" && <AtAGlance data={state.data} quality={quality} />}
      {state.kind === "ready" && <CostAndLatency data={state.data} />}
      <Quality data={state.kind === "ready" ? state.data : null} quality={quality} />
      {state.kind === "ready" && <Errors data={state.data} />}
      {state.kind === "ready" && <Adoption data={state.data} />}
      {state.kind === "ready" && <HowItIsMeasured data={state.data} />}
    </div>
  );
}

function Tile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-lg bg-black/[.03] p-4 dark:bg-white/[.06]">
      <p className={`text-xs font-medium uppercase tracking-wide ${MUTED}`}>{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      <p className={`mt-1 text-xs ${MUTED}`}>{detail}</p>
    </div>
  );
}

function AtAGlance({ data, quality }: { data: MetricsSnapshot; quality: QualityScore[] | null }) {
  const credit = data.demo_credit;
  const slowest = slowestModule(data.modules);
  const story = quality?.find((q) => q.key === "story") ?? null;
  const storyVotes = usefulRate(data, "story");
  return (
    <section aria-labelledby="glance" className={CARD}>
      <h2 id="glance" className="text-lg font-semibold">
        At a glance
      </h2>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile
          label="Demo spend this month"
          value={formatUsd(credit.month_usd)}
          detail={`Today ${formatUsd(credit.today_usd)} · paid from the project's credit`}
        />
        <Tile
          label="Slowest module (p95)"
          value={slowest ? formatMs(slowest.latency_p95_ms) : "—"}
          detail={
            slowest
              ? `${moduleLabel(slowest.module)} · ${MODE_LABEL[slowest.mode]}`
              : "No generation in the window yet"
          }
        />
        <Tile
          label="Story quality"
          value={story?.score != null ? `${story.score.toFixed(2)} / 5` : "—"}
          detail={`Eval ${story?.date ?? "not run"} · useful votes ${formatRate(storyVotes?.useful_rate ?? null)} (${storyVotes?.votes ?? 0})`}
        />
        <Tile
          label="Demo credit left"
          value={formatUsd(credit.remaining_usd)}
          detail={
            credit.days_left === null
              ? "No recent demo spend to project"
              : `~${Math.floor(credit.days_left)} days at the current pace`
          }
        />
      </div>
      <p className="mt-4 text-sm">{projectionText(credit)}</p>
      <p className={`mt-1 text-xs ${MUTED}`}>
        Balance {formatUsd(credit.balance_usd)} read on {credit.balance_as_of}, minus{" "}
        {formatUsd(credit.spent_since_balance_usd)} the demo spent since then. Estimated from
        tokens; the Anthropic invoice is the source of truth.
      </p>
    </section>
  );
}

function CostAndLatency({ data }: { data: MetricsSnapshot }) {
  return (
    <section aria-labelledby="cost" className={CARD}>
      <h2 id="cost" className="text-lg font-semibold">
        Cost, latency and errors by module
      </h2>
      <p className={`mt-1 text-sm ${MUTED}`}>
        Last {data.window_days} days. A generation is one request: feedback themes and the
        workflow make several model calls in one, and their latency adds up.
      </p>
      {data.modules.length === 0 ? (
        <p className={`mt-3 text-sm ${MUTED}`}>No model call recorded in this window yet.</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[44rem] text-left text-sm">
            <caption className="sr-only">Cost, latency and error rate per module and mode</caption>
            <thead className={MUTED}>
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">Module</th>
                <th scope="col" className="py-1 pr-3 font-medium">Paid by</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">Generations</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">Cost / generation</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">Total</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">p50</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">p95</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">First token p50</th>
                <th scope="col" className="py-1 text-right font-medium">Error rate</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {data.modules.map((m) => (
                <tr key={`${m.module}-${m.mode}`} className="border-t border-black/5 dark:border-white/10">
                  <th scope="row" className="py-1.5 pr-3 font-normal">{moduleLabel(m.module)}</th>
                  <td className="py-1.5 pr-3">{MODE_LABEL[m.mode]}</td>
                  <td className="py-1.5 pr-3 text-right">{m.generations}</td>
                  <td className="py-1.5 pr-3 text-right">{formatUsd(m.cost_per_generation_usd)}</td>
                  <td className="py-1.5 pr-3 text-right">{formatUsd(m.cost_usd)}</td>
                  <td className="py-1.5 pr-3 text-right">{formatMs(m.latency_p50_ms)}</td>
                  <td className="py-1.5 pr-3 text-right">{formatMs(m.latency_p95_ms)}</td>
                  <td className="py-1.5 pr-3 text-right">{formatMs(m.first_token_p50_ms)}</td>
                  <td className="py-1.5 text-right">{formatRate(m.error_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className={`mt-2 text-xs ${MUTED}`}>
        First token is measured only on streamed generations (the story generator). &quot;Your own
        key&quot; is billed to the visitor and never counts against the demo credit.
      </p>
    </section>
  );
}

function Quality({ data, quality }: { data: MetricsSnapshot | null; quality: QualityScore[] | null }) {
  return (
    <section aria-labelledby="quality" className={CARD}>
      <h2 id="quality" className="text-lg font-semibold">
        Quality
      </h2>
      <p className={`mt-1 text-sm ${MUTED}`}>
        Eval score: the mean of the main criteria (1–5) of the latest accepted run, read from{" "}
        <code>evals/history.csv</code> when the site was built — details on{" "}
        <Link className="underline underline-offset-2" href="/evals">
          /evals
        </Link>
        .
      </p>
      {quality === null ? (
        <p className={`mt-3 text-sm ${MUTED}`}>The eval history was not found at build time.</p>
      ) : (
        <ul className="mt-3 grid gap-2 sm:grid-cols-2">
          {quality.map((q) => {
            const votes = data ? usefulRate(data, q.key) : null;
            return (
              <li key={q.key} className="rounded-lg bg-black/[.03] p-3 text-sm dark:bg-white/[.06]">
                <span className="font-medium">{q.label}</span>:{" "}
                {q.score === null ? (
                  <span className={MUTED}>no accepted eval run yet</span>
                ) : (
                  <span className="tabular-nums">
                    {q.score.toFixed(2)} / 5{" "}
                    <span className={MUTED}>
                      ({q.prompt}, {q.model}, {q.date})
                    </span>
                  </span>
                )}
                {votes && (
                  <span className={`block ${MUTED}`}>
                    Useful votes: {formatRate(votes.useful_rate)} of {votes.votes}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {data && (
        <p className={`mt-3 text-sm ${MUTED}`}>
          RAG questions: {data.rag.questions} · &quot;not enough evidence&quot;{" "}
          {formatRate(data.rag.not_found_rate)} · citations dropped because the quote was not in the
          source: {data.rag.citations_removed}. Questions leave with their workspace after 7 days,
          so these cover at most the last week.
        </p>
      )}
    </section>
  );
}

function Errors({ data }: { data: MetricsSnapshot }) {
  return (
    <section aria-labelledby="errors" className={CARD}>
      <h2 id="errors" className="text-lg font-semibold">
        Errors by type
      </h2>
      {data.errors.length === 0 ? (
        <p className={`mt-2 text-sm ${MUTED}`}>No failed model call in the last {data.window_days} days.</p>
      ) : (
        <ul className="mt-2 text-sm">
          {data.errors.map((e) => (
            <li key={`${e.module}-${e.kind}`} className="tabular-nums">
              {ERROR_LABEL[e.kind] ?? e.kind} · {moduleLabel(e.module)}: {e.calls} call
              {e.calls === 1 ? "" : "s"}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Adoption({ data }: { data: MetricsSnapshot }) {
  const a = data.adoption;
  const total = a.generations_per_day.reduce((sum, d) => sum + d.generations, 0);
  return (
    <section aria-labelledby="adoption" className={CARD}>
      <h2 id="adoption" className="text-lg font-semibold">
        Usage
      </h2>
      <p className="mt-2 text-sm">
        Workspaces used in the last 7 days: <strong>{a.active_workspaces_7d}</strong> ({a.new_workspaces_7d}{" "}
        new) · came back on a later day: <strong>{a.returning_workspaces_7d}</strong> (
        {formatRate(a.returning_rate)}).
      </p>
      <p className={`mt-1 text-xs ${MUTED}`}>
        Workspaces expire after 7 days without use, so a weekly return rate is the widest view
        the data allows.
      </p>
      <table className="mt-3 text-left text-sm">
        <caption className={`text-left text-sm ${MUTED}`}>
          Generations per day, all modules, last {a.generations_per_day.length} days ({total} in
          total; demo quota {data.daily_generation_quota} a day)
        </caption>
        <thead className={MUTED}>
          <tr>
            <th scope="col" className="py-1 pr-6 font-medium">Day (UTC)</th>
            <th scope="col" className="py-1 text-right font-medium">Generations</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {[...a.generations_per_day].reverse().map((d) => (
            <tr key={d.day} className="border-t border-black/5 dark:border-white/10">
              <td className="py-1 pr-6">{d.day}</td>
              <td className="py-1 text-right">{d.generations}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function HowItIsMeasured({ data }: { data: MetricsSnapshot }) {
  return (
    <section className={`max-w-3xl text-sm ${MUTED}`}>
      <h2 className="text-base font-semibold text-black dark:text-white">How this is measured</h2>
      <p className="mt-2">
        Every model call writes one row with the module, who paid (demo or your own key), the
        model, tokens, estimated cost, latency, time to first token and the error type — never the
        prompt, the answer, the workspace or the key. Rows are kept 90 days. Cost uses the price
        table in <code>apps/api/app/pricing.py</code>:
      </p>
      <ul className="mt-2 list-disc pl-5">
        {data.prices.map((p) => (
          <li key={p.model}>
            <code>{p.model}</code>: US${p.input_per_million_usd} in / US$
            {p.output_per_million_usd} out per million tokens (as of {p.as_of})
            {p.model === data.demo_model ? " — the demo model" : ""}
          </li>
        ))}
      </ul>
      <p className="mt-2">
        Embeddings (Voyage) are on the free tier and not counted. Eval runs and development are
        not product calls and are not on this page. Computed {new Date(data.generated_at).toUTCString()}
        ; refreshed at most once a minute.
      </p>
    </section>
  );
}
