import type { Metadata } from "next";

import { RoadmapWorkspace } from "./roadmap-workspace";

export const metadata: Metadata = {
  title: "Roadmap — PO Copilot",
  description:
    "A Now / Next / Later view of your backlog, with every card linked to the objective and the metric it serves — and a flag when it is not.",
};

export default function RoadmapPage() {
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <RoadmapWorkspace />
    </main>
  );
}
