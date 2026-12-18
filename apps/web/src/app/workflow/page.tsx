import type { Metadata } from "next";

import { WorkflowFlow } from "./workflow-flow";

export const metadata: Metadata = {
  title: "Refinement package — PO Copilot",
  description:
    "A fixed workflow that prepares context, a story with evidence, suggested priority and a roadmap horizon — stopping for your approval at every step.",
};

export default function WorkflowPage() {
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <WorkflowFlow />
    </main>
  );
}
