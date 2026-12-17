import type { Metadata } from "next";

import { FeedbackWorkspace } from "./feedback-workspace";

export const metadata: Metadata = {
  title: "Feedback — PO Copilot",
  description:
    "Import raw feedback as CSV or pasted text, map the columns, and see duplicates and noise flagged — every row traceable to its original id.",
};

export default function FeedbackPage() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <FeedbackWorkspace />
    </main>
  );
}
