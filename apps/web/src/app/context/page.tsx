import type { Metadata } from "next";

import { ContextWorkspace } from "./context-workspace";

export const metadata: Metadata = {
  title: "RAG context — PO Copilot",
  description:
    "Add product documents to a demo workspace and ask questions answered only from them, with every quote checked against the cited passage.",
};

export default function ContextPage() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <ContextWorkspace />
    </main>
  );
}
