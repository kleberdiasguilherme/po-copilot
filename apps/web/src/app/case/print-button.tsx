"use client";

export function PrintButton() {
  return (
    <button
      type="button"
      onClick={() => window.print()}
      className="rounded-lg border border-black/15 px-3 py-1.5 text-sm font-medium hover:bg-black/5 print:hidden dark:border-white/20 dark:hover:bg-white/10"
    >
      Print / save as PDF
    </button>
  );
}
