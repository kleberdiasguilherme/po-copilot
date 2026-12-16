import type { YouAreHere as YouAreHereData } from "./status";

/** Bloco de orientacao no topo da pagina (US-043): onde estou e o que vem. */
export function YouAreHere({ data }: { data: YouAreHereData }) {
  const { current, total, label } = data.progress;

  return (
    <section
      aria-label="You are here"
      className="rounded-xl border border-black/10 bg-black/[0.02] p-5 text-sm dark:border-white/15 dark:bg-white/[0.03]"
    >
      <p className="font-mono text-xs tracking-wide text-black/50 uppercase dark:text-white/50">
        You are here
      </p>
      <p className="mt-1 font-medium">{data.stage}</p>

      <dl className="mt-4 grid gap-3 sm:grid-cols-3">
        <div>
          <dt className="text-black/50 dark:text-white/50">Next step</dt>
          <dd className="mt-0.5 text-black/80 dark:text-white/80">{data.nextStep}</dd>
        </div>
        <div>
          <dt className="text-black/50 dark:text-white/50">Why</dt>
          <dd className="mt-0.5 text-black/80 dark:text-white/80">{data.why}</dd>
        </div>
        <div>
          <dt className="text-black/50 dark:text-white/50">Done when</dt>
          <dd className="mt-0.5 text-black/80 dark:text-white/80">{data.doneWhen}</dd>
        </div>
      </dl>

      <div className="mt-4 flex items-center gap-3">
        <progress
          value={current}
          max={total}
          aria-label="Progress"
          className="h-1.5 w-32 overflow-hidden rounded-full [&::-moz-progress-bar]:bg-emerald-500 [&::-webkit-progress-bar]:bg-black/10 [&::-webkit-progress-value]:bg-emerald-500 dark:[&::-webkit-progress-bar]:bg-white/15"
        />
        <span className="text-black/60 dark:text-white/60">{label}</span>
      </div>
    </section>
  );
}
