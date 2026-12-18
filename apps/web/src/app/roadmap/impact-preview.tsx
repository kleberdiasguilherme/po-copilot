"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { MAX_DECIDED_BY_CHARS, MAX_REASON_CHARS, changeLine, checkReason, impactSections, type Impact } from "./impact";

const BUTTON =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-black px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white";
const SECONDARY =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white";
const FIELD =
  "w-full rounded-lg border bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-black disabled:opacity-60 dark:bg-black dark:focus-visible:outline-white";

const TONE: Record<string, string> = {
  warning: "border-amber-500/40 bg-amber-500/10 text-amber-950 dark:text-amber-200",
  good: "border-emerald-500/40 bg-emerald-500/10 text-emerald-950 dark:text-emerald-200",
  info: "border-black/10 bg-black/[0.03] dark:border-white/15 dark:bg-white/[0.04]",
};

/**
 * A previa de impacto de uma mudanca de roadmap: o que muda, quem fica
 * bloqueado, objetivos e metricas que ficam descobertos. Nada foi gravado;
 * "Confirm" exige motivo, "Cancel" descarta.
 */
export function ImpactPreview({
  impact,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  impact: Impact;
  busy: boolean;
  error: string | null;
  onConfirm: (reason: string, decidedBy: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const [decidedBy, setDecidedBy] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const ref = useRef<HTMLElement>(null);
  const reasonRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    ref.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [impact.digest]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const issue = checkReason(reason);
    setProblem(issue);
    if (issue) {
      reasonRef.current?.focus();
      return;
    }
    onConfirm(reason, decidedBy);
  }

  const shown = problem ?? error;

  return (
    <section
      ref={ref}
      role="dialog"
      aria-label={`Impact of changing “${impact.title}”`}
      className="rounded-xl border-2 border-black/80 bg-white p-4 shadow-lg dark:border-white/80 dark:bg-black"
    >
      <h2 className="font-semibold">Impact preview — nothing is saved yet</h2>
      <p className="mt-1 text-sm">
        <span className="font-medium">“{impact.title}”</span>:{" "}
        {impact.changes.length ? impact.changes.map(changeLine).join(" · ") : "no change"}
      </p>
      <div className="mt-3 space-y-2">
        {impactSections(impact).map((section) => (
          <div key={section.title} className={`rounded-lg border px-3 py-2 text-sm ${TONE[section.tone]}`}>
            <p className="font-medium">{section.title}</p>
            <ul className="mt-1 list-inside list-disc">
              {section.lines.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      {impact.no_change ? (
        <div className="mt-3">
          <button type="button" className={SECONDARY} onClick={onCancel}>
            Close
          </button>
        </div>
      ) : (
        <form onSubmit={submit} className="mt-4 space-y-2" noValidate>
          <label className="block text-sm">
            Reason for this change (required — it goes to the decision log)
            <textarea
              ref={reasonRef}
              className={`${FIELD} mt-1 h-16 ${problem ? "border-red-600" : "border-black/15 dark:border-white/20"}`}
              value={reason}
              maxLength={MAX_REASON_CHARS}
              disabled={busy}
              aria-invalid={problem !== null}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Waiting for the vendor contract"
            />
          </label>
          <label className="block text-sm">
            Your name (optional)
            <input
              className={`${FIELD} mt-1 border-black/15 dark:border-white/20`}
              value={decidedBy}
              maxLength={MAX_DECIDED_BY_CHARS}
              disabled={busy}
              onChange={(e) => setDecidedBy(e.target.value)}
              placeholder="Anonymous (this workspace)"
            />
          </label>
          {shown && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-400">
              {shown}
            </p>
          )}
          <div className="flex gap-2">
            <button type="submit" className={BUTTON} disabled={busy}>
              {busy ? "Saving…" : "Confirm the change"}
            </button>
            <button type="button" className={SECONDARY} disabled={busy} onClick={onCancel}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
