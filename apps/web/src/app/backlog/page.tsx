import type { Metadata } from "next";

import { BacklogWorkspace } from "./backlog-workspace";

export const metadata: Metadata = {
  title: "Backlog — PO Copilot",
  description:
    "Backlog items with RICE inputs, risk, dependencies and evidence links — every value tagged with where it came from: you, an import, or an AI suggestion.",
};

export default function BacklogPage() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <BacklogWorkspace />
    </main>
  );
}
