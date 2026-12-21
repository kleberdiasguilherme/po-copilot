"use client";

import Link from "next/link";
import { useState } from "react";

import {
  dateRange,
  fileUrl,
  phaseAnchor,
  progress,
  progressLabel,
  prUrl,
  statusIcon,
  TABS,
  trackChips,
  UI,
  type EvolutionData,
  type Lang,
  type Tab,
} from "./evolution";

const CARD = "rounded-xl border border-black/10 p-4 dark:border-white/15";
const LINK = "underline underline-offset-2";

/** A jornada do PO Copilot (correcao de 21/12): trilha, estado real, 4 cards e abas. */
export function EvolutionView({ data }: { data: EvolutionData }) {
  const [lang, setLang] = useState<Lang>("en");
  const [tab, setTab] = useState<Tab>("timeline");
  const t = UI[lang];
  const { percent } = progress(data);
  const live = data.modules.filter((m) => m.status === "live");

  function openPhase(id: string) {
    setTab("timeline");
    // Espera a aba renderizar antes de rolar ate a fase.
    requestAnimationFrame(() =>
      document.getElementById(phaseAnchor(id))?.scrollIntoView({ behavior: "smooth" }),
    );
  }

  return (
    <main lang={lang} className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <div className="flex flex-wrap items-center justify-end gap-2 text-sm" role="group" aria-label={t.language}>
        {(["en", "pt"] as const).map((code) => (
          <button
            key={code}
            type="button"
            onClick={() => setLang(code)}
            aria-pressed={lang === code}
            className={`rounded-md px-3 py-1 font-medium ${
              lang === code
                ? "bg-black text-white dark:bg-white dark:text-black"
                : "border border-black/15 text-black/70 dark:border-white/20 dark:text-white/70"
            }`}
          >
            {code.toUpperCase()}
          </button>
        ))}
      </div>

      {/* Hero */}
      <header className="mt-4">
        <h1 className="max-w-3xl text-3xl font-semibold tracking-tight text-balance sm:text-4xl">
          {t.title}
        </h1>
        <p className="mt-3 max-w-2xl text-lg text-black/70 dark:text-white/70">{t.lead}</p>
        <p className="mt-3 text-sm">
          <Link className={LINK} href="/case">
            {t.caseLink} →
          </Link>
        </p>
      </header>

      {/* Trilha */}
      <section aria-labelledby="track" className="mt-8">
        <h2 id="track" className="text-sm font-medium text-black/60 dark:text-white/60">
          {t.track}
        </h2>
        <ol className="mt-3 flex flex-wrap items-center gap-2">
          {trackChips(data).map((chip, i, all) => (
            <li key={chip.id} className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => openPhase(chip.id)}
                className={`rounded-full border px-3 py-1 text-sm transition-colors ${
                  chip.status === "done"
                    ? "border-emerald-500/40 bg-emerald-500/10 hover:bg-emerald-500/20"
                    : "border-amber-500/50 bg-amber-500/10 hover:bg-amber-500/20"
                }`}
              >
                <span aria-hidden="true">{statusIcon(chip.status)} </span>
                {chip.chip[lang]}
                <span className="sr-only"> ({t[chip.status]})</span>
              </button>
              {i < all.length - 1 && (
                <span aria-hidden="true" className="text-black/30 dark:text-white/30">
                  →
                </span>
              )}
            </li>
          ))}
        </ol>
      </section>

      {/* Estado real */}
      <section
        aria-labelledby="real-state"
        className="mt-8 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-sm text-amber-950 dark:text-amber-100"
      >
        <h2 id="real-state" className="font-semibold">
          {t.realState}
        </h2>
        <p className="mt-2">
          <strong>{t.liveNow}:</strong> {live.map((m) => m.label).join(" · ")}.
        </p>
        <p className="mt-1">
          <strong>{t.notLive}:</strong> {data.state.not_live[lang]}
        </p>
      </section>

      {/* 4 cards */}
      <section className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StateCard title={t.youAreHere} text={data.state.you_are_here[lang]} />
        <StateCard title={t.nextStep} text={data.state.next_step[lang]} highlight />
        <StateCard title={t.why} text={data.state.why[lang]} />
        <StateCard title={t.doneWhen} text={data.state.done_when[lang]} />
      </section>
      <div className="mt-4">
        <div
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-label={progressLabel(data, lang)}
          className="h-2 w-full overflow-hidden rounded-full bg-black/10 dark:bg-white/10"
        >
          <div className="h-full rounded-full bg-sky-500" style={{ width: `${percent}%` }} />
        </div>
        <p className="mt-1 text-sm text-black/60 dark:text-white/60">{progressLabel(data, lang)}</p>
      </div>

      {/* Abas */}
      <div className="mt-10">
        <div role="tablist" aria-label="Evolution" className="flex flex-wrap gap-1 border-b border-black/10 dark:border-white/15">
          {TABS.map((name) => (
            <button
              key={name}
              id={`tab-${name}`}
              type="button"
              role="tab"
              aria-selected={tab === name}
              aria-controls={`panel-${name}`}
              onClick={() => setTab(name)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
                tab === name
                  ? "border-sky-500 text-black dark:text-white"
                  : "border-transparent text-black/60 hover:text-black dark:text-white/60 dark:hover:text-white"
              }`}
            >
              {t[name]}
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="mt-6">
          {tab === "timeline" && <Timeline data={data} lang={lang} />}
          {tab === "roadmap" && <Roadmap data={data} lang={lang} />}
          {tab === "backlog" && <Backlog data={data} lang={lang} />}
          {tab === "decisions" && <Decisions data={data} lang={lang} />}
        </div>
      </div>

      <p className="mt-12 text-xs text-black/50 dark:text-white/50">
        {t.builtFrom} <code>{data.built_from.script}</code> ({t.lastMerge}: {data.built_from.last_merge}, PR #
        {data.built_from.last_pr}).
      </p>
    </main>
  );
}

function StateCard({ title, text, highlight = false }: { title: string; text: string; highlight?: boolean }) {
  return (
    <div
      className={
        highlight
          ? "rounded-xl border border-sky-500/60 bg-sky-500/10 p-4 ring-1 ring-sky-500/30"
          : CARD
      }
    >
      <h3 className="text-xs font-semibold tracking-wide text-black/60 uppercase dark:text-white/60">{title}</h3>
      <p className="mt-2 text-sm leading-relaxed">{text}</p>
    </div>
  );
}

type Props = { data: EvolutionData; lang: Lang };

function Timeline({ data, lang }: Props) {
  const t = UI[lang];
  return (
    <div className="flex flex-col gap-4">
      <ol className="flex flex-col gap-4">
        {data.phases.map((phase) => (
          <li key={phase.id} id={phaseAnchor(phase.id)} className={`${CARD} scroll-mt-6`}>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="font-semibold">
                <span aria-hidden="true">{statusIcon(phase.status)} </span>
                {phase.id} · {phase.title[lang]}
              </h3>
              <span className="text-xs text-black/55 dark:text-white/55">
                {dateRange(phase)} · {phase.sessions_done}/{phase.sessions} {t.sessions} · {t[phase.status]}
              </span>
            </div>
            <p className="mt-2 text-sm text-black/70 dark:text-white/70">
              <strong>{t.proves}:</strong> {phase.proves[lang]}
            </p>
            <p className="mt-1 text-sm">
              <strong>{t.result}:</strong> {phase.result[lang]}{" "}
              <a className={`${LINK} text-black/55 dark:text-white/55`} href={fileUrl(data.repo, phase.source)}>
                ({t.source})
              </a>
            </p>
            <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-black/60 dark:text-white/60">
              <span>{t.prs}:</span>
              {phase.prs.map((pr) => (
                <a key={pr.number} className={LINK} href={prUrl(data.repo, pr.number)} title={pr.title}>
                  #{pr.number}
                </a>
              ))}
            </p>
          </li>
        ))}
      </ol>
      {data.fixes.length > 0 && (
        <div className={CARD}>
          <h3 className="text-sm font-semibold">{t.fixes}</h3>
          <ul className="mt-2 flex flex-col gap-1 text-sm text-black/70 dark:text-white/70">
            {data.fixes.map((fix) => (
              <li key={fix.number}>
                <a className={LINK} href={prUrl(data.repo, fix.number)}>
                  #{fix.number}
                </a>{" "}
                · {fix.date} · {fix.title}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Roadmap({ data, lang }: Props) {
  const t = UI[lang];
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      <div className={CARD}>
        <h3 className="font-semibold">{t.whyOrder}</h3>
        <ol className="mt-3 list-decimal space-y-2 pl-5 text-sm">
          {data.roadmap.why_order.map((item, i) => (
            <li key={i}>{item[lang]}</li>
          ))}
        </ol>
      </div>
      <div className={CARD}>
        <h3 className="font-semibold">{t.afterPilot}</h3>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-sm">
          {data.roadmap.after_pilot.map((item, i) => (
            <li key={i}>
              {item[lang]}{" "}
              <a className={`${LINK} text-black/55 dark:text-white/55`} href={fileUrl(data.repo, item.source)}>
                ({t.source})
              </a>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-black/60 dark:text-white/60">{data.roadmap.note[lang]}</p>
      </div>
    </div>
  );
}

function Backlog({ data, lang }: Props) {
  const t = UI[lang];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-black/55 dark:text-white/55">
          <tr>
            <th scope="col" className="py-1 pr-3 font-medium">{t.story}</th>
            <th scope="col" className="py-1 pr-3 font-medium">{t.phase}</th>
            <th scope="col" className="py-1 pr-3 font-medium">{t.status}</th>
            <th scope="col" className="py-1 pr-3 font-medium">{t.pr}</th>
            <th scope="col" className="py-1 font-medium">{t.evalReport}</th>
          </tr>
        </thead>
        <tbody>
          {data.stories.map((story) => (
            <tr key={story.id} className="border-t border-black/5 align-top dark:border-white/10">
              <td className="py-1.5 pr-3">
                <span className="font-medium whitespace-nowrap">{story.id}</span>
                <span className="block text-xs text-black/60 dark:text-white/60">{story.title}</span>
              </td>
              <td className="py-1.5 pr-3">{story.phase ?? "—"}</td>
              <td className="py-1.5 pr-3 whitespace-nowrap">{story.pr ? `✅ ${t.done}` : "—"}</td>
              <td className="py-1.5 pr-3">
                {story.pr ? (
                  <a className={LINK} href={prUrl(data.repo, story.pr)}>
                    #{story.pr}
                  </a>
                ) : (
                  t.noPr
                )}
              </td>
              <td className="py-1.5">
                {story.eval_report ? (
                  <a className={LINK} href={fileUrl(data.repo, story.eval_report)}>
                    {t.report}
                  </a>
                ) : (
                  "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Decisions({ data, lang }: Props) {
  const t = UI[lang];
  return (
    <ul className="flex flex-col gap-3">
      {data.adrs.map((adr) => (
        <li key={adr.id} className={CARD}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <a className={`${LINK} font-semibold`} href={fileUrl(data.repo, adr.file)}>
              {adr.id}
            </a>
            <span className="text-xs text-black/55 dark:text-white/55">
              {adr.date} · {adr.status}
            </span>
          </div>
          <p className="mt-1 text-sm">{adr.title}</p>
          {(adr.supersedes.length > 0 || adr.superseded_by.length > 0) && (
            <p className="mt-1 text-xs text-black/60 dark:text-white/60">
              {adr.supersedes.length > 0 && `${t.supersedes} ${adr.supersedes.join(", ")}`}
              {adr.supersedes.length > 0 && adr.superseded_by.length > 0 && " · "}
              {adr.superseded_by.length > 0 && `${t.supersededBy} ${adr.superseded_by.join(", ")}`}
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}
