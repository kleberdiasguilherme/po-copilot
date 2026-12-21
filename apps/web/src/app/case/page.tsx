import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Metadata } from "next";
import Link from "next/link";

import { anchor, parseBlocks, parseInline, splitTitle, type Block, type Inline } from "./markdown";
import { PrintButton } from "./print-button";

export const metadata: Metadata = {
  title: "Case study — PO Copilot",
  description:
    "How PO Copilot was built and what the records say: decisions, evals, metrics and limitations, every number with its source.",
};

// Lido no build (US-092), como o /evals: a pagina e estatica e nao chama nada.
// O texto e o docs/case-study.md que `python -m case.build` gera e o Kleber
// revisa; mudou o arquivo, o proximo deploy mostra.
export const dynamic = "force-static";

const REPO_URL = "https://github.com/kleberdiasguilherme/po-copilot";

function readCase(): string | null {
  const candidates = [
    path.join(process.cwd(), "..", "..", "docs", "case-study.md"),
    path.join(process.cwd(), "docs", "case-study.md"),
  ];
  const found = candidates.find((file) => existsSync(file));
  return found ? readFileSync(found, "utf-8") : null;
}

export default function CasePage() {
  const text = readCase();
  const { title, body } = splitTitle(text === null ? [] : parseBlocks(text));
  const sections = body.filter(
    (b): b is Extract<Block, { kind: "heading" }> => b.kind === "heading" && b.level === 2,
  );

  return (
    <main className="mx-auto w-full max-w-4xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <h1 className="max-w-3xl text-3xl font-semibold tracking-tight text-balance">
          {title ?? "Case study"}
        </h1>
        <PrintButton />
      </header>
      <p className="mt-3 text-sm print:hidden">
        <Link className="underline underline-offset-2" href="/evolution">
          See the evolution at a glance — phases, backlog and decisions →
        </Link>
      </p>

      {text === null ? (
        <p role="alert" className="mt-8 rounded-lg border border-amber-500/40 bg-amber-50 p-4 text-sm dark:bg-amber-950/30">
          The case study was not found when this page was built. See{" "}
          <a className="underline" href={`${REPO_URL}/blob/main/docs/case-study.md`}>
            docs/case-study.md
          </a>{" "}
          in the repository.
        </p>
      ) : (
        <>
          <nav aria-label="Sections" className="mt-6 print:hidden">
            <ol className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-black/60 dark:text-white/60">
              {sections.map((s) => (
                <li key={s.text}>
                  <a className="underline-offset-2 hover:underline" href={`#${anchor(s.text)}`}>
                    {s.text}
                  </a>
                </li>
              ))}
            </ol>
          </nav>
          <article className="mt-8 flex flex-col gap-4 leading-relaxed text-black/80 dark:text-white/80">
            {body.map((block, index) => (
              <BlockView key={index} block={block} />
            ))}
          </article>
          <p className="mt-10 text-xs text-black/50 dark:text-white/50">
            Source of this page:{" "}
            <a className="underline underline-offset-2" href={`${REPO_URL}/blob/main/docs/case-study.md`}>
              docs/case-study.md
            </a>
            , built by <code>python -m case.build</code> from the repository records.
          </p>
        </>
      )}
    </main>
  );
}

function BlockView({ block }: { block: Block }) {
  switch (block.kind) {
    case "heading": {
      if (block.level === 2) {
        return (
          <h2 id={anchor(block.text)} className="mt-8 scroll-mt-6 text-xl font-semibold text-black dark:text-white">
            {block.text}
          </h2>
        );
      }
      return <h3 className="mt-4 text-base font-semibold text-black dark:text-white">{block.text}</h3>;
    }
    case "paragraph":
      return (
        <p>
          <InlineView tokens={parseInline(block.text)} />
        </p>
      );
    case "list":
      return (
        <ul className="list-disc space-y-2 pl-5">
          {block.items.map((item, i) => (
            <li key={i}>
              <InlineView tokens={parseInline(item)} />
            </li>
          ))}
        </ul>
      );
    case "quote":
      return (
        <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-950 dark:text-amber-100">
          {block.lines.map((line, i) => (
            <p key={i}>
              <InlineView tokens={parseInline(line)} />
            </p>
          ))}
        </div>
      );
    case "table":
      return (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-black/55 dark:text-white/55">
              <tr>
                {block.header.map((h, i) => (
                  <th key={i} scope="col" className="py-1 pr-4 align-bottom font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r} className="border-t border-black/5 align-top dark:border-white/10">
                  {row.map((c, i) => (
                    <td key={i} className="py-1.5 pr-4">
                      <InlineView tokens={parseInline(c)} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

function InlineView({ tokens }: { tokens: Inline[] }) {
  return (
    <>
      {tokens.map((t, i) => {
        switch (t.kind) {
          case "text":
            return <span key={i}>{t.text}</span>;
          case "code":
            return (
              <code key={i} className="break-all rounded bg-black/5 px-1 text-[0.9em] dark:bg-white/10">
                {t.text}
              </code>
            );
          case "strong":
            return (
              <strong key={i} className="font-semibold text-black dark:text-white">
                <InlineView tokens={t.children} />
              </strong>
            );
          case "em":
            return (
              <em key={i}>
                <InlineView tokens={t.children} />
              </em>
            );
          case "link":
            return (
              <a key={i} className="underline underline-offset-2" href={t.href}>
                <InlineView tokens={t.children} />
              </a>
            );
        }
      })}
    </>
  );
}
