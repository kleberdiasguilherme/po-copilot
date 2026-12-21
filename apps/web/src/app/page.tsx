import Link from "next/link";

import { ApiStatus } from "./api-status";
import { EXAMPLE_INPUT, EXAMPLE_OUTPUT } from "./example";
import { HERO_BADGE, HERO_TEXT } from "./hero";
import { DEMO_PER_HOUR, MODULES, STATUS_LABEL, YOU_ARE_HERE } from "./status";
import { YouAreHere } from "./you-are-here";

const GITHUB_URL = "https://github.com/kleberdiasguilherme/po-copilot";

// Com a URL da API no build, o backend esta publicado (Render, ADR-007) e a
// feature construida e "Live". Sem ela (local sem backend, previews), o selo
// continua honesto: construida, mas rodando so localmente.
const API_PUBLISHED = Boolean(process.env.NEXT_PUBLIC_API_URL);
const LINKEDIN_URL = "https://www.linkedin.com/in/kleberdiasguilherme/";

// A home lista os modulos alem dela mesma; o texto de cada um vem de status.ts,
// no futuro enquanto nao estiver no ar (US-037).
const productModules = MODULES.filter((item) => item.slug !== "home");

function GitHubIcon() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className="h-4 w-4 fill-current">
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
    </svg>
  );
}

function LinkedInIcon() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className="h-4 w-4 fill-current">
      <path d="M13.63 13.63h-2.37V9.92c0-.89-.02-2.03-1.24-2.03-1.24 0-1.43.97-1.43 1.97v3.77H6.22V6h2.28v1.04h.03c.32-.6 1.09-1.24 2.25-1.24 2.4 0 2.85 1.58 2.85 3.64v4.19ZM3.55 4.96a1.38 1.38 0 1 1 0-2.76 1.38 1.38 0 0 1 0 2.76Zm1.19 8.67H2.36V6h2.38v7.63ZM14.82 0H1.18C.53 0 0 .52 0 1.16v13.68C0 15.48.53 16 1.18 16h13.64c.65 0 1.18-.52 1.18-1.16V1.16C16 .52 15.47 0 14.82 0Z" />
    </svg>
  );
}

/** Exemplo estatico de entrada e saida: o resultado antes de qualquer clique. */
function StaticExample() {
  const story = EXAMPLE_OUTPUT;
  return (
    <figure
      aria-label="Example: input and generated user story"
      className="rounded-xl border border-black/10 text-sm dark:border-white/15"
    >
      <div className="border-b border-black/10 p-5 dark:border-white/15">
        <p className="font-mono text-xs tracking-wide text-black/50 uppercase dark:text-white/50">
          You type
        </p>
        <p className="mt-2 leading-relaxed text-black/80 dark:text-white/80">
          {EXAMPLE_INPUT}
        </p>
      </div>
      <div className="p-5">
        <p className="font-mono text-xs tracking-wide text-black/50 uppercase dark:text-white/50">
          You get (excerpt)
        </p>
        <p className="mt-2 font-semibold">{story.title}</p>
        <p className="mt-2 leading-relaxed text-black/80 dark:text-white/80">
          <strong className="font-medium">As a</strong> {story.as_a},{" "}
          <strong className="font-medium">I want</strong> {story.i_want},{" "}
          <strong className="font-medium">so that</strong> {story.so_that}.
        </p>
        <div className="mt-3 space-y-3">
          {story.acceptance_criteria.map((criterion) => (
            <pre
              key={criterion.scenario}
              className="overflow-x-auto rounded-lg bg-black/[0.03] p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap dark:bg-white/[0.05]"
            >
              {[
                `Scenario: ${criterion.scenario}`,
                ...criterion.given.map((step, i) => `  ${i ? "And" : "Given"} ${step}`),
                ...criterion.when.map((step, i) => `  ${i ? "And" : "When"} ${step}`),
                ...criterion.then.map((step, i) => `  ${i ? "And" : "Then"} ${step}`),
              ].join("\n")}
            </pre>
          ))}
        </div>
        <figcaption className="mt-3 text-xs text-black/50 dark:text-white/50">
          Static example, written in advance. The real output also has
          assumptions to confirm, a definition of done, edge cases, open
          questions, what is out of scope and a success metric.
        </figcaption>
      </div>
    </figure>
  );
}

export default function Home() {
  return (
    <div className="flex flex-1 flex-col">
      <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
        {/* Hero primeiro: o botao principal precisa caber acima da dobra, mesmo
            numa tela de 600 px de altura (criterio da F0: o proximo clique em
            30 s). O "You are here" vem logo depois. */}
        <section className="grid gap-10 lg:grid-cols-2 lg:items-start">
          <div>
            <p className="inline-flex items-center gap-2 rounded-full border border-black/10 px-3 py-1 text-xs font-medium tracking-wide text-black/60 dark:border-white/15 dark:text-white/60">
              <span
                aria-hidden="true"
                className="h-1.5 w-1.5 rounded-full bg-emerald-500"
              />
              {HERO_BADGE}
            </p>

            <h1 className="mt-6 text-4xl font-semibold tracking-tight text-balance sm:text-5xl">
              PO Copilot
            </h1>

            <p className="mt-6 max-w-xl text-lg leading-relaxed text-black/70 text-pretty dark:text-white/70">
              {HERO_TEXT}
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                href="/user-story"
                className="inline-flex items-center gap-2 rounded-lg bg-black px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white"
              >
                Try the User Story Generator <span aria-hidden="true">→</span>
              </Link>
            </div>
            <p className="mt-3 text-sm text-black/55 dark:text-white/55">
              Free demo: up to {DEMO_PER_HOUR} AI generations per hour —
              stories and document questions share them. For real use, bring
              your own Anthropic key — it stays in your browser.
            </p>

            <div className="mt-5 flex flex-wrap items-center gap-5 text-sm text-black/60 dark:text-white/60">
              <a
                href={GITHUB_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-2 underline-offset-4 hover:text-black hover:underline dark:hover:text-white"
              >
                <GitHubIcon />
                View the source
              </a>
              <a
                href={LINKEDIN_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-2 underline-offset-4 hover:text-black hover:underline dark:hover:text-white"
              >
                <LinkedInIcon />
                Kleber Dias Guilherme
              </a>
              <Link
                href="/evolution"
                className="inline-flex items-center gap-2 underline-offset-4 hover:text-black hover:underline dark:hover:text-white"
              >
                How it evolved <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>

          <StaticExample />
        </section>

        <div className="mt-16">
          <YouAreHere data={YOU_ARE_HERE.home} />
        </div>

        {/* Modulos */}
        <section aria-labelledby="modules-heading" className="mt-20 sm:mt-24">
          <h2
            id="modules-heading"
            className="text-sm font-medium tracking-wide text-black/50 uppercase dark:text-white/50"
          >
            Modules
          </h2>

          <ul className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {productModules.map((item) => {
              const live = item.status === "live";
              return (
                <li
                  key={item.slug}
                  className="flex flex-col rounded-xl border border-black/10 p-6 transition-colors hover:border-black/25 dark:border-white/15 dark:hover:border-white/30"
                >
                  {live ? (
                    <span className="inline-flex items-center gap-2 font-mono text-xs text-black/60 dark:text-white/60">
                      <span
                        aria-hidden="true"
                        className={`h-1.5 w-1.5 rounded-full ${
                          API_PUBLISHED ? "bg-emerald-500" : "bg-amber-500"
                        }`}
                      />
                      {API_PUBLISHED ? "Live" : "Built — runs locally"}
                    </span>
                  ) : (
                    <span className="font-mono text-xs text-black/45 dark:text-white/45">
                      {STATUS_LABEL[item.status]} — {item.phase}
                    </span>
                  )}
                  <h3 className="mt-3 text-lg font-semibold tracking-tight">
                    {item.label}
                  </h3>
                  <p className="mt-3 text-sm leading-relaxed text-black/65 text-pretty dark:text-white/65">
                    {item.summary}
                  </p>
                  <Link
                    href={item.href}
                    className="mt-auto inline-flex items-center gap-1 self-start pt-5 text-sm font-medium underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:focus-visible:outline-white"
                  >
                    {live ? "Try it" : "See the done criteria"}{" "}
                    <span aria-hidden="true">→</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      </main>

      <footer className="border-t border-black/10 dark:border-white/15">
        <div className="mx-auto flex w-full max-w-5xl flex-col gap-4 px-6 py-8 text-sm text-black/55 sm:flex-row sm:items-center sm:justify-between sm:px-8 dark:text-white/55">
          <p>
            Built by{" "}
            <a
              href={LINKEDIN_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="underline underline-offset-4 hover:text-black dark:hover:text-white"
            >
              Kleber Dias Guilherme
            </a>
            . MIT licensed.
          </p>

          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:gap-6">
            <ApiStatus />
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 hover:text-black dark:hover:text-white"
            >
              <GitHubIcon />
              kleberdiasguilherme/po-copilot
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
