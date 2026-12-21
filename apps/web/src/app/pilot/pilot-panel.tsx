"use client";

// The /pilot page (F9-S1, US-090 and US-091): the invite code, the pilot's
// quota, and the entry and exit forms.

import Link from "next/link";
import { useEffect, useState } from "react";

import { browserStorage } from "../user-story/saved";
import { modelLabel } from "../user-story/byok";
import {
  entryProblem,
  EXIT_FORM_WHEN,
  exitBody,
  exitProblem,
  normalizeCode,
  parsePilotStatus,
  pilotModeText,
  readInviteCode,
  RATED_MODULES,
  ROLES,
  TEAM_SIZES,
  TOOLS,
  writeInviteCode,
  INVITE_HEADER,
  type EntryForm,
  type ExitForm,
  type PilotStatus,
} from "./pilot";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

type Load =
  | { kind: "none" }
  | { kind: "loading" }
  | { kind: "ok"; status: PilotStatus }
  | { kind: "error"; message: string };

const box = "mt-8 rounded-xl border border-black/10 p-5 dark:border-white/15";
const input =
  "mt-1 w-full rounded-md border border-black/20 bg-transparent px-3 py-2 text-sm dark:border-white/25";
const primary =
  "rounded-lg bg-black px-4 py-2 text-sm font-medium text-white hover:bg-black/80 disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-white/80";
const secondary =
  "rounded-lg border border-black/15 px-4 py-2 text-sm font-medium hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10";

async function errorText(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // Not JSON.
  }
  return `The server answered ${response.status}. Try again in a moment.`;
}

export function PilotPanel() {
  const [code, setCode] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const [load, setLoad] = useState<Load>({ kind: "none" });

  async function refresh(current: string | null) {
    if (!current) {
      setLoad({ kind: "none" });
      return;
    }
    if (!API_URL) {
      setLoad({ kind: "error", message: "The API address is not configured on this site." });
      return;
    }
    setLoad({ kind: "loading" });
    try {
      const response = await fetch(`${API_URL}/api/pilot`, {
        headers: { [INVITE_HEADER]: current },
      });
      if (!response.ok) {
        setLoad({ kind: "error", message: await errorText(response) });
        return;
      }
      const status = parsePilotStatus(await response.json());
      setLoad(
        status
          ? { kind: "ok", status }
          : { kind: "error", message: "Unexpected answer from the server." },
      );
    } catch {
      setLoad({
        kind: "error",
        message: "Could not reach the server. The free server may take up to a minute to wake up.",
      });
    }
  }

  useEffect(() => {
    const saved = readInviteCode(browserStorage());
    // Reads the browser storage, an external system, once on mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- see above
    setCode(saved);
    void refresh(saved);
  }, []);

  function save() {
    const valid = normalizeCode(typed);
    if (!valid) {
      setLoad({ kind: "error", message: "An invite code looks like PC-ABCD-EFGH." });
      return;
    }
    writeInviteCode(browserStorage(), valid);
    setCode(valid);
    setTyped("");
    void refresh(valid);
  }

  function remove() {
    writeInviteCode(browserStorage(), null);
    setCode(null);
    setLoad({ kind: "none" });
  }

  return (
    <>
      <section className={box} aria-labelledby="invite-title">
        <h2 id="invite-title" className="text-lg font-semibold">
          Your invite code
        </h2>
        {code ? (
          <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <span>
              Saved on this browser: <code className="font-mono">{code}</code>
            </span>
            <button type="button" className={secondary} onClick={remove}>
              Remove code
            </button>
          </div>
        ) : (
          <form
            className="mt-3 flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              save();
            }}
          >
            <label className="text-sm">
              Invite code
              <input
                className={`${input} font-mono uppercase`}
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                placeholder="PC-ABCD-EFGH"
                autoComplete="off"
              />
            </label>
            <button type="submit" className={primary}>
              Save code
            </button>
          </form>
        )}
        <p className="mt-3 text-xs text-black/55 dark:text-white/55">
          The code stays only in this browser and goes with each request to the API. The server
          keeps only a hash of it. Removing it here switches you back to the free demo.
        </p>
        {load.kind === "loading" && <p className="mt-3 text-sm">Checking your invite…</p>}
        {load.kind === "error" && (
          <p role="alert" className="mt-3 text-sm text-red-700 dark:text-red-400">
            {load.message}
          </p>
        )}
        {load.kind === "ok" && <StatusLine status={load.status} />}
      </section>

      {load.kind === "ok" && code && (
        <>
          <EntrySection
            code={code}
            done={load.status.entry_form_done}
            onSent={() => void refresh(code)}
          />
          <ExitSection
            code={code}
            done={load.status.exit_form_done}
            onSent={() => void refresh(code)}
          />
          <WhatWeMeasure />
        </>
      )}
    </>
  );
}

function StatusLine({ status }: { status: PilotStatus }) {
  return (
    <div className="mt-4 space-y-1 text-sm">
      <p role="status" className="font-medium">
        {pilotModeText(status, modelLabel(status.model))}
      </p>
      <p className="text-black/60 dark:text-white/60">
        Invite {status.label} · {status.daily_quota} generations per 24 hours · valid until{" "}
        {new Date(status.expires_at).toLocaleDateString()}
      </p>
      {!status.budget_available && (
        <p className="text-black/70 dark:text-white/70">
          The pilot budget is used up. Thank you! You can keep going with your own Anthropic key on
          the{" "}
          <Link href="/user-story" className="underline">
            User Story
          </Link>{" "}
          page.
        </p>
      )}
      <p>
        Start on the{" "}
        <Link href="/user-story" className="underline">
          User Story Generator
        </Link>
        , then try{" "}
        <Link href="/context" className="underline">
          RAG context
        </Link>
        ,{" "}
        <Link href="/feedback" className="underline">
          Feedback
        </Link>
        ,{" "}
        <Link href="/backlog" className="underline">
          Backlog
        </Link>
        ,{" "}
        <Link href="/roadmap" className="underline">
          Roadmap
        </Link>{" "}
        and{" "}
        <Link href="/workflow" className="underline">
          Workflow
        </Link>
        .
      </p>
    </div>
  );
}

function useSend(code: string, path: string, onSent: () => void) {
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function send(body: unknown) {
    if (!API_URL) return;
    setSending(true);
    setMessage(null);
    try {
      const response = await fetch(`${API_URL}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", [INVITE_HEADER]: code },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        setMessage(await errorText(response));
        return;
      }
      onSent();
    } catch {
      setMessage("Could not reach the server. Nothing was saved; try again.");
    } finally {
      setSending(false);
    }
  }

  return { sending, message, setMessage, send };
}

const EMPTY_ENTRY: EntryForm = {
  role: "",
  team_size: "",
  minutes_per_story_before: Number.NaN,
  tool: "",
};

function EntrySection({ code, done, onSent }: { code: string; done: boolean; onSent: () => void }) {
  const [form, setForm] = useState<EntryForm>(EMPTY_ENTRY);
  const { sending, message, setMessage, send } = useSend(code, "/api/pilot/entry", onSent);

  if (done) {
    return (
      <section className={box}>
        <h2 className="text-lg font-semibold">1. Entry form</h2>
        <p className="mt-2 text-sm">✓ Sent. Thank you — it is answered once.</p>
      </section>
    );
  }

  return (
    <section className={box} aria-labelledby="entry-title">
      <h2 id="entry-title" className="text-lg font-semibold">
        1. Entry form (once, 1 minute)
      </h2>
      <p className="mt-1 text-sm text-black/60 dark:text-white/60">
        Only choices and one number — no free text. It is the “before” of the pilot.
      </p>
      <form
        className="mt-4 grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          const problem = entryProblem(form);
          if (problem) {
            setMessage(problem);
            return;
          }
          void send(form);
        }}
      >
        <label className="text-sm">
          Your role
          <select
            className={input}
            value={form.role}
            onChange={(e) => setForm({ ...form, role: e.target.value })}
          >
            <option value="">Choose…</option>
            {ROLES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Team size
          <select
            className={input}
            value={form.team_size}
            onChange={(e) => setForm({ ...form, team_size: e.target.value })}
          >
            <option value="">Choose…</option>
            {TEAM_SIZES.map((size) => (
              <option key={size} value={size}>
                {size} people
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Minutes to write a story ready for review, today
          <input
            className={input}
            type="number"
            min={1}
            max={2400}
            inputMode="numeric"
            value={Number.isNaN(form.minutes_per_story_before) ? "" : form.minutes_per_story_before}
            onChange={(e) =>
              setForm({ ...form, minutes_per_story_before: Number.parseInt(e.target.value, 10) })
            }
          />
        </label>
        <label className="text-sm">
          Where your backlog lives
          <select
            className={input}
            value={form.tool}
            onChange={(e) => setForm({ ...form, tool: e.target.value })}
          >
            <option value="">Choose…</option>
            {TOOLS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="sm:col-span-2">
          <button type="submit" className={primary} disabled={sending}>
            {sending ? "Sending…" : "Send the entry form"}
          </button>
          {message && (
            <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
              {message}
            </p>
          )}
        </div>
      </form>
    </section>
  );
}

const EMPTY_EXIT: ExitForm = {
  ratings: {},
  would_use_again: "",
  missing: "",
  quote_permission: "",
  quote_name: "",
};

function ExitSection({ code, done, onSent }: { code: string; done: boolean; onSent: () => void }) {
  const [form, setForm] = useState<ExitForm>(EMPTY_EXIT);
  const [open, setOpen] = useState(false);
  const { sending, message, setMessage, send } = useSend(code, "/api/pilot/exit", () => {
    setOpen(false);
    onSent();
  });

  return (
    <section className={box} aria-labelledby="exit-title">
      <h2 id="exit-title" className="text-lg font-semibold">
        2. Exit form (at the end of the pilot, 3 minutes)
      </h2>
      <p
        role="note"
        className="mt-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-black/80 dark:text-white/80"
      >
        {EXIT_FORM_WHEN}
      </p>
      {done && !open && (
        <p className="mt-2 text-sm">✓ Sent. Thank you! Sending it again replaces your answers.</p>
      )}
      {!open ? (
        <button type="button" className={`${secondary} mt-3`} onClick={() => setOpen(true)}>
          {done ? "Change my answers" : "Open the exit form"}
        </button>
      ) : (
        <form
          className="mt-4 space-y-5"
          onSubmit={(e) => {
            e.preventDefault();
            const problem = exitProblem(form);
            if (problem) {
              setMessage(problem);
              return;
            }
            void send(exitBody(form));
          }}
        >
          <fieldset>
            <legend className="text-sm font-medium">
              How useful was each module? (1 = not useful, 5 = very useful; skip what you did not
              use)
            </legend>
            <div className="mt-2 space-y-2">
              {RATED_MODULES.map(([module, label]) => (
                <div key={module} className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="w-64">{label}</span>
                  {[1, 2, 3, 4, 5].map((n) => (
                    <label key={n} className="inline-flex items-center gap-1">
                      <input
                        type="radio"
                        name={`rating-${module}`}
                        checked={form.ratings[module] === n}
                        onChange={() =>
                          setForm({ ...form, ratings: { ...form.ratings, [module]: n } })
                        }
                      />
                      {n}
                    </label>
                  ))}
                  <label className="inline-flex items-center gap-1 text-black/55 dark:text-white/55">
                    <input
                      type="radio"
                      name={`rating-${module}`}
                      checked={!form.ratings[module]}
                      onChange={() =>
                        setForm({ ...form, ratings: { ...form.ratings, [module]: null } })
                      }
                    />
                    did not use
                  </label>
                </div>
              ))}
            </div>
          </fieldset>

          <fieldset>
            <legend className="text-sm font-medium">Would you use it again?</legend>
            <div className="mt-2 flex gap-4 text-sm">
              {(["yes", "maybe", "no"] as const).map((v) => (
                <label key={v} className="inline-flex items-center gap-1">
                  <input
                    type="radio"
                    name="would-use-again"
                    checked={form.would_use_again === v}
                    onChange={() => setForm({ ...form, would_use_again: v })}
                  />
                  {v}
                </label>
              ))}
            </div>
          </fieldset>

          <label className="block text-sm font-medium">
            What was missing? (optional)
            <textarea
              className={input}
              rows={4}
              maxLength={2000}
              value={form.missing}
              onChange={(e) => setForm({ ...form, missing: e.target.value })}
            />
            <span className="text-xs font-normal text-black/55 dark:text-white/55">
              Read by hand for the case study; never part of the exported numbers. Do not include
              confidential information.
            </span>
          </label>

          <fieldset>
            <legend className="text-sm font-medium">May we quote you in the case study?</legend>
            <div className="mt-2 flex flex-wrap gap-4 text-sm">
              {(
                [
                  ["no", "No"],
                  ["anonymous", "Yes, anonymously"],
                  ["with_name", "Yes, with my name"],
                ] as const
              ).map(([v, label]) => (
                <label key={v} className="inline-flex items-center gap-1">
                  <input
                    type="radio"
                    name="quote-permission"
                    checked={form.quote_permission === v}
                    onChange={() => setForm({ ...form, quote_permission: v })}
                  />
                  {label}
                </label>
              ))}
            </div>
            {form.quote_permission === "with_name" && (
              <label className="mt-2 block text-sm">
                Name to quote
                <input
                  className={input}
                  maxLength={100}
                  value={form.quote_name}
                  onChange={(e) => setForm({ ...form, quote_name: e.target.value })}
                />
              </label>
            )}
          </fieldset>

          <div>
            <button type="submit" className={primary} disabled={sending}>
              {sending ? "Sending…" : "Send the exit form"}
            </button>
            {message && (
              <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
                {message}
              </p>
            )}
          </div>
        </form>
      )}
    </section>
  );
}

function WhatWeMeasure() {
  return (
    <section className={box}>
      <h2 className="text-lg font-semibold">What is measured during the pilot</h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-black/70 dark:text-white/70">
        <li>Time from your first use to your first approved story (copied, exported or approved in the workflow).</li>
        <li>Share of story sections you edited after generation.</li>
        <li>Which modules you used, how many generations and decisions.</li>
      </ul>
      <p className="mt-2 text-sm text-black/70 dark:text-white/70">
        Only counts, times and ratings: never the text of your stories, documents or feedback.
        Details on the{" "}
        <Link href="/privacy" className="underline">
          privacy page
        </Link>
        .
      </p>
    </section>
  );
}
