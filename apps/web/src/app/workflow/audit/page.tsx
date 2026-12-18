import type { Metadata } from "next";
import { Suspense } from "react";

import { AuditTrail } from "./audit-trail";

export const metadata: Metadata = {
  title: "Audit trail — PO Copilot",
  description:
    "Every step of a refinement workflow: the sources it used, the model and cost of each call, who approved it and what was edited before approving.",
};

export default function WorkflowAuditPage() {
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      {/* A tela le o ?run= da URL: no build estatico, so no navegador. */}
      <Suspense fallback={<p className="text-sm">Loading the audit trail…</p>}>
        <AuditTrail />
      </Suspense>
    </main>
  );
}
