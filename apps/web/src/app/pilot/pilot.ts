// The pilot invite (F9-S1, US-090 and US-091). Pure logic, no React: the
// storage comes as a parameter, and node --test passes a fake one.
//
// The code stays in this browser (localStorage) and goes to the API in the
// X-Invite-Code header of every request. The server keeps only its hash.

import { browserStorage, type StorageLike } from "../user-story/saved.ts";

export const PILOT_KEY = "po-copilot:pilot:v1";
export const INVITE_HEADER = "X-Invite-Code";

const CODE_PATTERN = /^PC-[A-Z0-9]{4}-[A-Z0-9]{4}$/;

/** The code as the API stores it, or null if it cannot be one. */
export function normalizeCode(raw: string): string | null {
  const code = raw.trim().toUpperCase();
  return CODE_PATTERN.test(code) ? code : null;
}

export function readInviteCode(storage: StorageLike | null): string | null {
  try {
    const raw = storage?.getItem(PILOT_KEY);
    return raw ? normalizeCode(raw) : null;
  } catch {
    return null;
  }
}

/** Saves a valid code; an empty or null one removes it. */
export function writeInviteCode(storage: StorageLike | null, code: string | null): void {
  try {
    const valid = code ? normalizeCode(code) : null;
    if (valid) storage?.setItem(PILOT_KEY, valid);
    else storage?.removeItem(PILOT_KEY);
  } catch {
    // Blocked or full: the code lasts until the reload.
  }
}

/**
 * The header of every API request while the pilot lasts. Empty without a
 * code, and outside the browser (tests, server rendering).
 */
export function pilotHeaders(storage: StorageLike | null = browserStorage()): Record<string, string> {
  const code = readInviteCode(storage);
  return code ? { [INVITE_HEADER]: code } : {};
}

/** GET /api/pilot. */
export type PilotStatus = {
  mode: "pilot";
  label: string;
  model: string;
  daily_quota: number;
  remaining_today: number;
  budget_available: boolean;
  expires_at: string;
  entry_form_done: boolean;
  exit_form_done: boolean;
};

export function parsePilotStatus(value: unknown): PilotStatus | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  const ok =
    v.mode === "pilot" &&
    typeof v.label === "string" &&
    typeof v.model === "string" &&
    typeof v.daily_quota === "number" &&
    typeof v.remaining_today === "number" &&
    typeof v.budget_available === "boolean" &&
    typeof v.expires_at === "string" &&
    typeof v.entry_form_done === "boolean" &&
    typeof v.exit_form_done === "boolean";
  return ok ? (v as PilotStatus) : null;
}

/** The mode line, like the demo's: "Pilot — 28 generations left today (Haiku 5.5)". */
export function pilotModeText(status: PilotStatus, modelLabel: string): string {
  if (!status.budget_available) return "Pilot — budget used up, use your own key";
  const n = status.remaining_today;
  if (n === 0) return `Pilot — no generations left in the last 24 hours (${modelLabel})`;
  return `Pilot — ${n} ${n === 1 ? "generation" : "generations"} left today (${modelLabel})`;
}

export function pilotExhausted(status: PilotStatus | null): boolean {
  return status !== null && (!status.budget_available || status.remaining_today === 0);
}

// --- Forms (US-091): fixed choices, the same as app/pilot.py -----------------

export const ROLES = [
  ["product_owner", "Product Owner"],
  ["product_manager", "Product Manager"],
  ["business_analyst", "Business Analyst"],
  ["founder", "Founder"],
  ["other", "Other"],
] as const;

export const TEAM_SIZES = ["1-3", "4-8", "9-15", "16+"] as const;

export const TOOLS = [
  ["jira", "Jira"],
  ["azure_devops", "Azure DevOps"],
  ["linear", "Linear"],
  ["notion", "Notion"],
  ["docs_or_sheets", "Docs or spreadsheets"],
  ["other", "Other"],
] as const;

export const RATED_MODULES = [
  ["story", "User Story Generator"],
  ["rag", "RAG context (questions with sources)"],
  ["feedback", "Feedback Synthesizer"],
  ["backlog", "Backlog"],
  ["roadmap", "Roadmap"],
  ["workflow", "Workflow with approvals"],
  ["metrics", "Metrics & costs"],
  ["evals", "Evals (AI quality page)"],
] as const;

/** Shown at the top of the exit form: it is the "after", sent at the end. */
export const EXIT_FORM_WHEN =
  "Send this form once, at the end of the pilot — after your last day of use, not on the first day. Your ratings are the “after” of the pilot.";

export type EntryForm = {
  role: string;
  team_size: string;
  minutes_per_story_before: number;
  tool: string;
};

export type ExitForm = {
  ratings: Record<string, number | null>;
  would_use_again: "yes" | "maybe" | "no" | "";
  missing: string;
  quote_permission: "no" | "anonymous" | "with_name" | "";
  quote_name: string;
};

/** What is missing before the entry form can be sent; null when complete. */
export function entryProblem(form: EntryForm): string | null {
  if (!form.role) return "Choose your role.";
  if (!form.team_size) return "Choose the size of your team.";
  const minutes = form.minutes_per_story_before;
  if (!Number.isInteger(minutes) || minutes < 1 || minutes > 2400) {
    return "Write how many minutes a reviewable story takes you today (1 to 2400).";
  }
  if (!form.tool) return "Choose the tool you use.";
  return null;
}

export function exitProblem(form: ExitForm): string | null {
  if (!form.would_use_again) return "Answer “Would you use it again?”.";
  if (!form.quote_permission) return "Choose whether we may quote you.";
  if (form.quote_permission === "with_name" && !form.quote_name.trim()) {
    return "Write the name to quote, or choose “anonymous”.";
  }
  return null;
}

/** The body of POST /api/pilot/exit. The name goes only with permission. */
export function exitBody(form: ExitForm): Record<string, unknown> {
  const body: Record<string, unknown> = {
    would_use_again: form.would_use_again,
    missing: form.missing.trim(),
    quote_permission: form.quote_permission,
  };
  for (const [module] of RATED_MODULES) {
    const rating = form.ratings[module];
    if (rating) body[`rating_${module}`] = rating;
  }
  if (form.quote_permission === "with_name") body.quote_name = form.quote_name.trim();
  return body;
}
