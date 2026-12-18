import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Metadata } from "next";

import { parseHistory, summarize } from "../evals/history";
import { MetricsDashboard } from "./metrics-dashboard";
import { qualityScores, type QualityScore } from "./metrics";

export const metadata: Metadata = {
  title: "Metrics & costs — PO Copilot",
  description:
    "Cost, latency, errors, usage and quality of the AI features on one page — aggregates only, from the product's own database.",
};

// A nota dos evals e lida no build, como no /evals; o resto vem da API no
// navegador, a cada visita.
export const dynamic = "force-static";

function readQuality(): QualityScore[] | null {
  const candidates = [
    path.join(process.cwd(), "..", "..", "evals", "history.csv"),
    path.join(process.cwd(), "evals", "history.csv"),
  ];
  const found = candidates.find((file) => existsSync(file));
  if (!found) return null;
  return qualityScores(summarize(parseHistory(readFileSync(found, "utf-8"))));
}

export default function MetricsPage() {
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <header className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight">Metrics &amp; costs</h1>
        <p className="mt-3 text-black/70 dark:text-white/70">
          What the AI features cost, how fast they answer, how often they fail, how much they are
          used and how good they are — on one page. Every number is an aggregate computed from the
          product&apos;s own database: no text, no workspace and no key ever leaves it.
        </p>
      </header>
      <MetricsDashboard quality={readQuality()} />
    </main>
  );
}
