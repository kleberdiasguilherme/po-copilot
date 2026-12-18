"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { readWorkspace, workspaceHeaders } from "./context/workspace";
import { liveYouAreHere, parseProgress, type Progress } from "./progress";
import type { YouAreHere as YouAreHereData } from "./status";
import { browserStorage } from "./user-story/saved";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

/**
 * Bloco de orientacao no topo da pagina (US-043): onde estou e o que vem.
 * F5-S3 (US-074): com um workspace neste navegador, o bloco e calculado dos
 * dados (GET .../progress, progress.ts); sem workspace, ou se a API nao
 * responder, fica o texto fixo do modulo. `refreshKey` pede de novo quando a
 * pagina muda algo (ex.: o roadmap liga uma metrica).
 */
export function YouAreHere({ data, refreshKey }: { data: YouAreHereData; refreshKey?: unknown }) {
  const [progress, setProgress] = useState<Progress | null>(null);

  useEffect(() => {
    const creds = readWorkspace(browserStorage());
    if (!creds || !API_URL) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await fetch(`${API_URL}/api/workspaces/${creds.id}/progress`, {
          cache: "no-store",
          headers: workspaceHeaders(creds),
          signal: controller.signal,
        });
        if (!response.ok) return;
        const parsed = parseProgress(await response.json());
        if (parsed) setProgress(parsed);
      } catch {
        // Sem resposta: fica o texto fixo.
      }
    })();
    return () => controller.abort();
  }, [refreshKey]);

  // Calculado a cada render: `data` muda de objeto a cada render em algumas
  // paginas (o gerador de story), e nao pode disparar outra busca.
  const live = progress ? liveYouAreHere(data, progress) : null;
  const shown = live ?? data;
  const { current, total, label } = shown.progress;

  return (
    <section
      aria-label="You are here"
      className="rounded-xl border border-black/10 bg-black/[0.02] p-5 text-sm print:hidden dark:border-white/15 dark:bg-white/[0.03]"
    >
      <p className="font-mono text-xs tracking-wide text-black/50 uppercase dark:text-white/50">
        You are here
      </p>
      <p className="mt-1 font-medium">{shown.stage}</p>

      <dl className="mt-4 grid gap-3 sm:grid-cols-3">
        <div>
          <dt className="text-black/50 dark:text-white/50">Next step</dt>
          <dd className="mt-0.5 text-black/80 dark:text-white/80">
            {shown.nextStep}
            {shown.nextHref && (
              <>
                {" "}
                <Link className="underline underline-offset-2" href={shown.nextHref}>
                  Go
                </Link>
              </>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-black/50 dark:text-white/50">Why</dt>
          <dd className="mt-0.5 text-black/80 dark:text-white/80">{shown.why}</dd>
        </div>
        <div>
          <dt className="text-black/50 dark:text-white/50">Done when</dt>
          <dd className="mt-0.5 text-black/80 dark:text-white/80">{shown.doneWhen}</dd>
        </div>
      </dl>

      {shown.onThisPage && (
        <p className="mt-3 text-black/70 dark:text-white/70">
          <span className="text-black/50 dark:text-white/50">On this page: </span>
          {shown.onThisPage}
        </p>
      )}

      <div className="mt-4 flex items-center gap-3">
        <progress
          value={current}
          max={total}
          aria-label="Progress"
          className="h-1.5 w-32 overflow-hidden rounded-full [&::-moz-progress-bar]:bg-emerald-500 [&::-webkit-progress-bar]:bg-black/10 [&::-webkit-progress-value]:bg-emerald-500 dark:[&::-webkit-progress-bar]:bg-white/15"
        />
        <span className="text-black/60 dark:text-white/60">{label}</span>
        {live && <span className="text-xs text-black/40 dark:text-white/40">· from your workspace</span>}
      </div>
    </section>
  );
}
