import type { Metadata } from "next";

import { PilotPanel } from "./pilot-panel";

export const metadata: Metadata = {
  title: "Pilot — PO Copilot",
  description:
    "For invited pilot users: paste your invite code, answer the short entry and exit forms.",
  robots: { index: false },
};

export default function PilotPage() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">Pilot</h1>
        <p className="mt-3 text-black/70 dark:text-white/70">
          For invited pilot users. Your invite code gives you your own daily quota on the demo
          model, without an API key. Use only your own non-confidential material or the synthetic
          examples — never company data you are not allowed to share.
        </p>
      </header>
      <PilotPanel />
    </main>
  );
}
