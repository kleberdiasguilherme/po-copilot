// The /privacy page as data (F8-S3, US-086). Plain words, and only what the
// code does today: privacy.test.mts checks the browser keys against the
// modules that write them, so a new key cannot go undocumented.

/** Same numbers as the API (ADR-011, app/feedback_store.py, app/usage.py). */
export const WORKSPACE_RETENTION_DAYS = 7;
export const EXAMPLE_RETENTION_DAYS = 30;
export const USAGE_RETENTION_DAYS = 90;
// app/pilot.py RETENTION_DAYS_AFTER_EXPIRY (F9-S1).
export const PILOT_RETENTION_DAYS_AFTER_EXPIRY = 90;

export type Recipient = {
  name: string;
  what: string;
  when: string;
};

/** Who receives your text, and only when you use the feature that needs it. */
export const SENT_TO: Recipient[] = [
  {
    name: "Anthropic (Claude models)",
    what: "Your description and the optional fields; the story sections you refine; the passages retrieved for a question or used as sources; feedback samples of each theme; backlog items you ask to rank or explain; the roadmap you summarize.",
    when: "Only when you click Generate, Refine, Ask, Generate themes, Explain, Suggest, Write the summary or run the workflow. With your own key, the call is billed to your Anthropic account.",
  },
  {
    name: "Voyage AI (embeddings for search)",
    what: "The text of the documents you upload (in passages), your questions, the description when you use workspace sources, and the feedback rows when themes are generated.",
    when: "On upload, reindex, question, story with sources and Generate themes. Voyage returns numbers (vectors); the feedback vectors are not stored.",
  },
  {
    name: "Linear",
    what: "The approved story package: title, description in Markdown and labels.",
    when: "Only after you connect your own Linear key and confirm the exact issue on the screen. Nothing is sent before that confirmation.",
  },
  {
    name: "Your own AI assistant (MCP, optional)",
    what: "Passages, stories and backlog items of your workspace, read-only.",
    when: "Only if you copy the MCP configuration from RAG context into your own Claude Desktop or Claude Code. The assistant then works under your own account.",
  },
];

export type StoredItem = {
  what: string;
  howLong: string;
};

/** What the server keeps (Neon Postgres). */
export const STORED_ON_SERVER: StoredItem[] = [
  {
    what: "Your workspace: documents and their passages, your questions (with the passages cited and your vote), stories and their versions, imported feedback, themes, backlog, decisions, roadmap, workflow runs and their audit trail.",
    howLong: `Until you delete it, or ${WORKSPACE_RETENTION_DAYS} days after its last use — then everything in it is deleted automatically.`,
  },
  {
    what: "Useful / not useful votes: the vote and the reasons you ticked, with the prompt version. Not tied to a workspace.",
    howLong: "Kept, without any of your text.",
  },
  {
    what: "Your description, only if you ticked “Allow this example to be used to improve quality” on a not-useful vote.",
    howLong: `${EXAMPLE_RETENTION_DAYS} days, then the text is erased and only the vote stays.`,
  },
  {
    what: "Usage numbers for the /metrics page: module, model, tokens, estimated cost, latency, error type. No text, no workspace, no key, no IP address.",
    howLong: `${USAGE_RETENTION_DAYS} days.`,
  },
  {
    what: "Pilot users only (with an invite code): the entry form (role, team size, minutes per story, tool), the exit form (ratings, “would use again”, what was missing, permission to quote and, only if you choose it, the name to quote), and counts of what you did (stories saved and how many sections you edited, stories approved, decisions). No story, document or feedback text. Exported for the case study only as counts, times and ratings.",
    howLong: `Until ${PILOT_RETENTION_DAYS_AFTER_EXPIRY} days after your invite expires, then deleted. Ask the project owner to delete it sooner.`,
  },
  {
    what: "Server logs (Render): the same kind of numbers and ids. Keys and tokens are masked before a line is written; your text is not logged.",
    howLong: "As long as the hosting plan keeps logs.",
  },
];

export type BrowserItem = {
  key: string;
  what: string;
};

/** What stays only in this browser. The server never sees these copies. */
export const STORED_IN_BROWSER: BrowserItem[] = [
  { key: "po-copilot:workspace:v1", what: "The workspace id and token (the only copy of the token)." },
  { key: "po-copilot:user-story:draft:v1", what: "The description you are typing and the last story." },
  { key: "po-copilot:user-story:history:v1", what: "Your last 10 stories, with versions and edits." },
  { key: "po-copilot:user-story:options:v1", what: "The optional fields of the story form." },
  {
    key: "po-copilot:user-story:from-opportunity:v1",
    what: "A feedback opportunity on its way to the story generator.",
  },
  {
    key: "po-copilot:byok:v1",
    what: "Your Anthropic key — in this tab only, unless you tick “Remember on this browser”.",
  },
  {
    key: "po-copilot:pilot:v1",
    what: "Your pilot invite code, if you were invited. Remove it on the Pilot page.",
  },
  {
    key: "po-copilot:linear:v1",
    what: "Your Linear key — in this tab only, unless you tick “Remember on this browser”.",
  },
];

/** What is never stored anywhere on the server. */
export const NEVER_STORED: string[] = [
  "Your Anthropic key: it travels in one request header to the API, goes to Anthropic and is dropped. Never in the database, never in a log, never in an error message.",
  "Your Linear key: used for the call you confirmed, then dropped.",
  "The workspace token: the server keeps only its SHA-256 hash, so not even the database can reveal it.",
  "A pilot invite code: like the workspace token, the server keeps only its SHA-256 hash.",
  "Your IP address: used in memory for the rate limits, never written to the database.",
  "Nothing goes to analytics, error-tracking or advertising services: the site loads no tracking script and sets no tracking cookie. Usage is counted only in the project's own database, as numbers (ADR-002).",
];

export type HowToStep = { title: string; text: string };

export const HOW_TO_DELETE: HowToStep[] = [
  {
    title: "Download your data first (optional)",
    text: "On RAG context, click “Download my data (JSON)”: one file with everything in the workspace, documents with their full text included. Only the token hash and the search vectors are left out.",
  },
  {
    title: "Delete the workspace now",
    text: "On RAG context, click “Delete this workspace now” and confirm. Everything in it is deleted at once, and the screen tells you how many documents, passages, stories and other records were removed. You do not have to wait for the 7 days.",
  },
  {
    title: "Clear this browser",
    text: "Stories kept in this browser stay until you click Delete next to each one in the history on the User Story page, or clear the site data in your browser settings. Clear next to the key field removes a saved Anthropic key; Disconnect removes the Linear key.",
  },
];
