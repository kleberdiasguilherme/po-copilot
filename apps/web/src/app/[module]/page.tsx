import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { STATUS_LABEL, findPlannedModule, plannedModules } from "../status";

// Uma pagina curta por modulo ainda nao construido (US-043): a navegacao nunca
// leva a um 404. So os slugs de status.ts existem; o resto e 404 de verdade.
export const dynamicParams = false;

export function generateStaticParams() {
  return plannedModules().map((item) => ({ module: item.href.slice(1) }));
}

export async function generateMetadata(
  props: PageProps<"/[module]">,
): Promise<Metadata> {
  const { module: slug } = await props.params;
  const item = findPlannedModule(slug);
  return item
    ? { title: `${item.label} (${STATUS_LABEL[item.status].toLowerCase()}) — PO Copilot` }
    : {};
}

export default async function PlannedModulePage(props: PageProps<"/[module]">) {
  const { module: slug } = await props.params;
  const item = findPlannedModule(slug);
  if (!item) notFound();

  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 py-16 sm:px-8 sm:py-20">
      <p className="font-mono text-xs tracking-wide text-black/50 uppercase dark:text-white/50">
        {STATUS_LABEL[item.status]} — phase {item.phase}
      </p>
      <h1 className="mt-3 text-3xl font-semibold tracking-tight text-balance sm:text-4xl">
        {item.label}
      </h1>
      <p className="mt-4 max-w-2xl text-base leading-relaxed text-black/70 text-pretty dark:text-white/70">
        {item.summary} It is not built yet.
      </p>

      <h2 className="mt-10 text-sm font-medium tracking-wide text-black/50 uppercase dark:text-white/50">
        Done when
      </h2>
      <ul className="mt-3 list-disc space-y-1.5 pl-5 text-base text-black/80 dark:text-white/80">
        {item.doneWhen.map((criterion) => (
          <li key={criterion}>{criterion}</li>
        ))}
      </ul>

      <Link
        href="/user-story"
        className="mt-10 inline-flex items-center gap-2 rounded-lg bg-black px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white"
      >
        Meanwhile, try the User Story Generator <span aria-hidden="true">→</span>
      </Link>
    </main>
  );
}
