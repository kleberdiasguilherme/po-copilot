import type { Metadata } from "next";
import Link from "next/link";

import {
  HOW_TO_DELETE,
  NEVER_STORED,
  SENT_TO,
  STORED_IN_BROWSER,
  STORED_ON_SERVER,
} from "./privacy";

export const metadata: Metadata = {
  title: "Privacy & your data — PO Copilot",
  description:
    "What is sent to Anthropic and Voyage, what stays in the database and for how long, how to delete it, and what is never stored.",
};

const SECTION = "mt-10";
const H2 = "text-xl font-semibold tracking-tight";
const MUTED = "text-black/70 dark:text-white/70";
const CARD = "rounded-lg border border-black/10 p-4 dark:border-white/15";

export default function PrivacyPage() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-6 py-10 sm:px-8 sm:py-14">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">Privacy &amp; your data</h1>
        <p className={`mt-3 ${MUTED}`}>
          PO Copilot is a free demo with anonymous workspaces: no account, no name, no e-mail.
          This page says, in plain words, where your text goes, what is kept and for how long, and
          how to delete it. Please use synthetic data — do not upload confidential documents.
        </p>
      </header>

      <section aria-labelledby="sent" className={SECTION}>
        <h2 id="sent" className={H2}>
          What is sent to other services
        </h2>
        <ul className="mt-4 space-y-3">
          {SENT_TO.map((recipient) => (
            <li key={recipient.name} className={CARD}>
              <p className="font-medium">{recipient.name}</p>
              <p className={`mt-1 text-sm ${MUTED}`}>
                <span className="font-medium">What: </span>
                {recipient.what}
              </p>
              <p className={`mt-1 text-sm ${MUTED}`}>
                <span className="font-medium">When: </span>
                {recipient.when}
              </p>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="stored" className={SECTION}>
        <h2 id="stored" className={H2}>
          What stays in the database, and for how long
        </h2>
        <ul className="mt-4 space-y-3">
          {STORED_ON_SERVER.map((item) => (
            <li key={item.what} className={CARD}>
              <p className="text-sm">{item.what}</p>
              <p className={`mt-1 text-sm ${MUTED}`}>
                <span className="font-medium">How long: </span>
                {item.howLong}
              </p>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="browser" className={SECTION}>
        <h2 id="browser" className={H2}>
          What stays only in this browser
        </h2>
        <p className={`mt-2 text-sm ${MUTED}`}>
          These copies live in your browser&apos;s storage. The server never sees them.
        </p>
        <ul className="mt-4 space-y-2 text-sm">
          {STORED_IN_BROWSER.map((item) => (
            <li key={item.key}>
              {item.what} <code className="text-xs text-black/50 dark:text-white/50">{item.key}</code>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="delete" className={SECTION}>
        <h2 id="delete" className={H2}>
          How to delete it
        </h2>
        <ol className="mt-4 list-decimal space-y-3 pl-5 text-sm">
          {HOW_TO_DELETE.map((step) => (
            <li key={step.title}>
              <span className="font-medium">{step.title}. </span>
              <span className={MUTED}>{step.text}</span>
            </li>
          ))}
        </ol>
        <p className="mt-4 text-sm">
          <Link href="/context" className="font-medium underline underline-offset-4">
            Go to RAG context to download or delete your workspace
          </Link>
        </p>
      </section>

      <section aria-labelledby="never" className={SECTION}>
        <h2 id="never" className={H2}>
          What is never stored
        </h2>
        <ul className="mt-4 list-disc space-y-2 pl-5 text-sm">
          {NEVER_STORED.map((line) => (
            <li key={line} className={MUTED}>
              {line}
            </li>
          ))}
        </ul>
      </section>

      <p className={`mt-12 text-xs ${MUTED}`}>
        The code is open: the retention rules are in ADR-011, and the export and delete are in{" "}
        <code>apps/api/app/workspace_data.py</code>.
      </p>
    </main>
  );
}
