import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Metadata } from "next";

import {
  criterionLabel,
  deltaText,
  isRegression,
  parseHistory,
  REGRESSION_THRESHOLD,
  summarize,
  type ModuleSummary,
} from "./history";

export const metadata: Metadata = {
  title: "Evals — PO Copilot",
  description:
    "The quality score of each AI module, measured on a fixed synthetic dataset, and how it changed run after run.",
};

// Lido no build (US-078): a pagina e estatica e nao chama nada. Mudou o
// history.csv? O proximo deploy mostra.
export const dynamic = "force-static";

const REPO_URL = "https://github.com/kleberdiasguilherme/po-copilot";

/** O history.csv do repo. O build roda em apps/web; a raiz fica duas acima. */
function readHistory(): { text: string | null } {
  const candidates = [
    path.join(process.cwd(), "..", "..", "evals", "history.csv"),
    path.join(process.cwd(), "evals", "history.csv"),
  ];
  const found = candidates.find((file) => existsSync(file));
  return { text: found ? readFileSync(found, "utf-8") : null };
}

export default function EvalsPage() {
  const { text } = readHistory();
  const modules = text === null ? null : summarize(parseHistory(text));
  const measured = modules?.filter((m) => m.latest) ?? [];

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <header className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight">Evals</h1>
        <p className="mt-3 text-black/70 dark:text-white/70">
          Each AI module is measured on a fixed, fully synthetic dataset. Deterministic checks
          (schema, criteria count, quotes that exist in the source, “not found” when it should be)
          run in CI for free; quality is scored 1–5 per criterion by a judge reading a rubric. A
          pull request that changes a prompt or a model cannot merge without a new report, and a
          drop of more than {REGRESSION_THRESHOLD} on a main criterion blocks it.
        </p>
        <p className="mt-2 text-sm text-black/55 dark:text-white/55">
          Read from <code>evals/history.csv</code> when the site was built — one line per accepted
          run. {measured.length} of {modules?.length ?? 5} modules have an accepted run so far.
        </p>
      </header>

      {modules === null ? (
        <p role="alert" className="mt-8 rounded-lg border border-amber-500/40 bg-amber-50 p-4 text-sm dark:bg-amber-950/30">
          The eval history was not found when this page was built, so no score is shown. See{" "}
          <a className="underline" href={`${REPO_URL}/blob/main/evals/history.csv`}>
            evals/history.csv
          </a>{" "}
          in the repository.
        </p>
      ) : (
        <div className="mt-8 flex flex-col gap-6">
          {modules.map((summary) => (
            <ModuleCard key={summary.key} summary={summary} />
          ))}
        </div>
      )}

      <section className="mt-10 max-w-3xl text-sm text-black/65 dark:text-white/65">
        <h2 className="text-base font-semibold text-black dark:text-white">
          Where the cases come from
        </h2>
        <p className="mt-2">
          The dataset lives in <code>evals/cases/</code>: at least 20 cases per module, including
          prompt injections and questions the documents do not answer. When you mark a story or an
          answer as <strong>Not useful</strong> and tick “allow this example to be used to improve
          quality” (off by default), it can become a new case: personal data is removed and a
          person reviews it before it joins the dataset.
        </p>
      </section>
    </main>
  );
}

function ModuleCard({ summary }: { summary: ModuleSummary }) {
  const { latest } = summary;
  return (
    <section
      aria-labelledby={`evals-${summary.key}`}
      className="rounded-xl border border-black/10 p-5 dark:border-white/15"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={`evals-${summary.key}`} className="text-lg font-semibold">
          {summary.label}
        </h2>
        {latest && (
          <p className="text-sm text-black/55 dark:text-white/55">
            {summary.runs.length} accepted run{summary.runs.length === 1 ? "" : "s"} · latest{" "}
            {latest.date}
          </p>
        )}
      </div>

      {!latest ? (
        <p className="mt-2 text-sm text-black/60 dark:text-white/60">
          No accepted run yet. The cases and deterministic checks exist; the first judged run will
          appear here.
        </p>
      ) : (
        <>
          <p className="mt-1 text-sm text-black/60 dark:text-white/60">
            Prompt <code>{latest.prompt}</code> · model <code>{latest.model}</code> ·{" "}
            {latest.cases} cases ({latest.errors} errors, {latest.schemaFailures} schema failures)
            · generation cost US${latest.costUsd.toFixed(3)} · judge: {latest.judge || "—"}
          </p>
          {latest.override && (
            <p className="mt-2 text-sm text-amber-800 dark:text-amber-300">
              Accepted with a recorded regression: “{latest.override}”
            </p>
          )}
          <table className="mt-4 w-full text-left text-sm">
            <caption className="sr-only">
              {summary.label}: score per criterion (1 to 5) and change from the previous run
            </caption>
            <thead className="text-black/55 dark:text-white/55">
              <tr>
                <th scope="col" className="py-1 pr-4 font-medium">Criterion</th>
                <th scope="col" className="py-1 pr-4 text-right font-medium">Score</th>
                <th scope="col" className="py-1 pr-4 font-medium">Trend (oldest → latest)</th>
              </tr>
            </thead>
            <tbody>
              {summary.criteria.map((c) => {
                const delta = deltaText(c.delta);
                const regression = isRegression(c);
                return (
                  <tr key={c.name} className="border-t border-black/5 dark:border-white/10">
                    <th scope="row" className="py-1.5 pr-4 font-normal">
                      {criterionLabel(c.name)}
                      {c.main && (
                        <span className="ml-2 rounded bg-black/5 px-1.5 py-0.5 text-xs text-black/60 dark:bg-white/10 dark:text-white/60">
                          main
                        </span>
                      )}
                    </th>
                    <td className="py-1.5 pr-4 text-right font-medium tabular-nums">
                      {c.latest === null ? "not judged" : c.latest.toFixed(2)}
                    </td>
                    <td className="py-1.5 pr-4 tabular-nums text-black/65 dark:text-white/65">
                      {c.series.map((v) => (v === null ? "–" : v.toFixed(2))).join(" → ")}
                      {delta ? (
                        <span
                          className={`ml-2 ${regression ? "font-medium text-red-700 dark:text-red-400" : ""}`}
                        >
                          ({delta}
                          {regression ? ", regression" : ""})
                        </span>
                      ) : (
                        summary.runs.length === 1 && (
                          <span className="ml-2 text-black/45 dark:text-white/45">
                            (first run — the trend starts with the next one)
                          </span>
                        )
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-black/50 dark:text-white/50">
            Report:{" "}
            <a
              className="underline underline-offset-2"
              href={`${REPO_URL}/blob/main/docs/evals/${latest.run}.md`}
            >
              docs/evals/{latest.run}.md
            </a>
          </p>
        </>
      )}
    </section>
  );
}
