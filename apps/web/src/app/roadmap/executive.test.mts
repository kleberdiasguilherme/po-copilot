// F5-S3 (US-073): riscos, visao executiva (Markdown) e visao do time.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  EMPTY_RISK,
  evidenceLines,
  executiveMarkdown,
  parseSummary,
  riskBody,
  risksFor,
  statusLabel,
  unknownItems,
} from "./executive.ts";
import { parseRoadmap, type RoadmapView } from "./roadmap.ts";

const card = (id: string, title: string, horizon: string | null, extra: Record<string, unknown> = {}) => ({
  item_id: id,
  title,
  status: "new",
  horizon,
  objective: null,
  metric: null,
  alerts: ["not linked to an objective", "no metric"],
  depends_on: [],
  blocked_by: [],
  ...extra,
});

const PAYLOAD = {
  columns: [
    {
      horizon: "now",
      cards: [
        card("a", "SSO for enterprise", "now", {
          objective: { objective_id: "o1", title: "Enterprise churn below 3%" },
          metric: { metric_id: "m1", name: "Monthly churn" },
          alerts: [],
          evidence: {
            story: "Sign in with the company IdP",
            opportunity: { title: "Faster login", theme_name: "Login", row_count: 42, strength: "strong" },
            feedback_rows: 3,
            other_links: 0,
          },
        }),
        card("b", "Audit log export", "now", {
          blocked_by: [{ item_id: "c", title: "Retention", text: "blocked by “Retention” (Later)" }],
        }),
      ],
    },
    { horizon: "next", cards: [] },
    { horizon: "later", cards: [card("c", "Retention", "later")] },
  ],
  unplanned: [card("d", "Dark mode", null)],
  dropped: 0,
  objectives: [{ objective_id: "o1", title: "Enterprise churn below 3%", description: "", period: "Q1 2027" }],
  metrics: [{ metric_id: "m1", objective_id: "o1", name: "Monthly churn", baseline: "4.1%", target: "3%", how_to_measure: "" }],
  risks: [
    { risk_id: "k1", kind: "blocker", title: "Legal review pending", owner: null, status: "open", item_id: "b", item_title: "Audit log export", note: "" },
    { risk_id: "k2", kind: "decision", title: "Pick the IdP", owner: "Ana", status: "closed", item_id: "a", item_title: "SSO for enterprise", note: "" },
  ],
  recent_decisions: [
    { decision_id: "d1", item_title: "Dark mode", action: "reject", text: "rejected", reason: "Out of scope", decided_by: "Anonymous", created_at: "2026-12-17T10:00:00Z" },
  ],
  limits: { max_objectives: 50, max_metrics: 100, max_risks: 100 },
};

const view = (): RoadmapView => {
  const parsed = parseRoadmap(PAYLOAD);
  assert.ok(parsed);
  return parsed;
};

test("the roadmap response carries risks, recent decisions and each card's evidence", () => {
  const v = view();
  assert.equal(v.risks.length, 2);
  assert.equal(v.risks[0].kind, "blocker");
  assert.equal(v.recent_decisions[0].text, "rejected");
  assert.equal(v.limits.max_risks, 100);
  assert.deepEqual(v.columns[0].cards[1].evidence, { story: null, opportunity: null, feedback_rows: 0, other_links: 0 });
});

test("team view: evidence lines and the open risks of a card", () => {
  const v = view();
  assert.deepEqual(evidenceLines(v.columns[0].cards[0].evidence), [
    "Opportunity “Faster login” — theme “Login”, 42 rows, strong evidence",
    "Story “Sign in with the company IdP”",
    "3 feedback rows",
  ]);
  assert.deepEqual(evidenceLines(v.columns[0].cards[1].evidence), []);
  assert.deepEqual(risksFor(v.columns[0].cards[1], v.risks).map((r) => r.title), ["Legal review pending"]);
  // O risco fechado nao aparece no cartao.
  assert.deepEqual(risksFor(v.columns[0].cards[0], v.risks), []);
});

test("executive Markdown: objectives with metrics, Now/Next/Later, open risks and recent decisions", () => {
  const markdown = executiveMarkdown(view(), null, "2026-12-17");
  assert.equal(
    markdown,
    [
      "# Roadmap — executive view",
      "",
      "_2026-12-17_",
      "",
      "## Objectives",
      "",
      "- **Enterprise churn below 3%** (Q1 2027)",
      "  - Monthly churn — baseline 4.1%, target 3%",
      "",
      "## Now (2)",
      "",
      "- **SSO for enterprise** · objective: Enterprise churn below 3% · metric: Monthly churn",
      "- **Audit log export** · _not linked to an objective_ · _no metric_ · blocked by “Retention” (Later)",
      "",
      "## Next (0)",
      "",
      "_Nothing planned._",
      "",
      "## Later (1)",
      "",
      "- **Retention** · _not linked to an objective_ · _no metric_",
      "",
      "## Risks, blockers and pending decisions (1 open)",
      "",
      "- Blocker: Legal review pending · _no owner_ · on **Audit log export**",
      "",
      "## Recent decisions",
      "",
      "- 2026-12-17: **Dark mode** rejected — “Out of scope”",
      "",
    ].join("\n"),
  );
  // "Dark mode" nao esta no roadmap: so aparece nas decisoes.
  assert.equal(markdown.split("Dark mode").length, 2);
});

test("Gherkin US-073: the summary shown names only items on the roadmap", () => {
  const summary = parseSummary({
    bullets: [
      { text: "“SSO for enterprise” is being built Now.", items: ["SSO for enterprise"] },
      { text: "“Audit log export” is blocked by “Retention”.", items: ["Audit log export", "Retention"] },
    ],
    source: "model",
    discarded: 1,
    retried: true,
    model: "claude-haiku-5-5",
    generated_at: "2026-12-17T10:00:00Z",
  });
  assert.ok(summary);
  assert.deepEqual(unknownItems(summary, view()), []);
  const markdown = executiveMarkdown(view(), summary, "2026-12-17");
  assert.match(markdown, /## Summary\n\n- “SSO for enterprise” is being built Now\.\n/);
  assert.match(markdown, /every item it names was checked to exist/);

  // A tela confere de novo: um item fora do roadmap e pego.
  const invented = parseSummary({ bullets: [{ text: "x", items: ["Dark mode", "Mobile app"] }], source: "model" });
  assert.ok(invented);
  assert.deepEqual(unknownItems(invented, view()), ["Dark mode", "Mobile app"]);
});

test("code summary is labelled as written without AI", () => {
  const summary = parseSummary({ bullets: [{ text: "Now: 2 item(s).", items: [] }], source: "code" });
  assert.ok(summary);
  assert.match(executiveMarkdown(view(), summary, "2026-12-17"), /_Written from the roadmap data \(no AI\)\._/);
  assert.equal(parseSummary({ bullets: [], source: "other" }), null);
});

test("Markdown escapes what users typed", () => {
  const payload = structuredClone(PAYLOAD);
  payload.columns[2].cards[0].title = "Retention *now* [link](x)";
  const parsed = parseRoadmap(payload);
  assert.ok(parsed);
  assert.match(executiveMarkdown(parsed, null, "2026-12-17"), /\*\*Retention \\\*now\\\* \\\[link\\\]\(x\)\*\*/);
});

test("risk form: title required, owner optional, labels by kind", () => {
  assert.equal(riskBody(EMPTY_RISK), "Describe the risk, blocker or decision.");
  assert.deepEqual(riskBody({ ...EMPTY_RISK, kind: "decision", title: "  Pick   the IdP ", owner: " " }), {
    kind: "decision",
    title: "Pick the IdP",
    owner: null,
    item_id: null,
    note: "",
  });
  assert.equal(statusLabel("decision", "open"), "Pending");
  assert.equal(statusLabel("decision", "closed"), "Decided");
  assert.equal(statusLabel("risk", "closed"), "Closed");
});
