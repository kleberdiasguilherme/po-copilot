// F5-S1 (US-070, US-071): visao Now / Next / Later, alertas e formularios.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  ALERT_NO_METRIC,
  ALERT_NO_OBJECTIVE,
  EMPTY_METRIC,
  EMPTY_OBJECTIVE,
  alertSummary,
  alertsFor,
  dropHorizon,
  findCard,
  linkBody,
  metricBody,
  metricFormOf,
  metricLabel,
  metricsFor,
  moveCard,
  objectiveBody,
  parseRoadmap,
  relinkCard,
  usage,
  type RoadmapView,
} from "./roadmap.ts";

const OBJ = { objective_id: "o1", title: "Churn below 3%" };
const MET = { metric_id: "m1", name: "Monthly churn" };

const RESPONSE = {
  columns: [
    {
      horizon: "now",
      label: "Now",
      cards: [
        { item_id: "a", title: "Faster login", status: "in_progress", horizon: "now", objective: null, metric: null, alerts: [ALERT_NO_OBJECTIVE, ALERT_NO_METRIC] },
        { item_id: "b", title: "Cancel survey", status: "ready", horizon: "now", objective: OBJ, metric: MET, alerts: [] },
      ],
    },
    { horizon: "next", label: "Next", cards: [] },
    {
      horizon: "later",
      label: "Later",
      cards: [{ item_id: "c", title: "SSO", status: "new", horizon: "later", objective: OBJ, metric: null, alerts: [ALERT_NO_METRIC] }],
    },
  ],
  unplanned: [{ item_id: "d", title: "Dark mode", status: "new", horizon: null, objective: null, metric: null, alerts: [ALERT_NO_OBJECTIVE, ALERT_NO_METRIC] }],
  dropped: 2,
  summary: {},
  objectives: [{ objective_id: "o1", title: "Churn below 3%", description: "", period: "Q1" }],
  metrics: [
    { metric_id: "m2", objective_id: null, name: "NPS", baseline: null, target: "40", how_to_measure: "" },
    { metric_id: "m1", objective_id: "o1", name: "Monthly churn", baseline: "4.1%", target: "3%", how_to_measure: "x" },
  ],
  limits: { max_objectives: 50, max_metrics: 100 },
};

function view(): RoadmapView {
  const parsed = parseRoadmap(RESPONSE);
  assert.ok(parsed);
  return parsed;
}

test("US-071 Gherkin: a Now item with no objective shows 'not linked to an objective'", () => {
  // Given a Now item with no objective / When the roadmap is opened
  const now = view().columns[0];
  assert.equal(now.label, "Now");
  // Then the item shows "not linked to an objective"
  assert.ok(now.cards[0].alerts.includes("not linked to an objective"));
  assert.deepEqual(now.cards[1].alerts, []);
});

test("the parser keeps column order and refuses a malformed response", () => {
  const v = view();
  assert.deepEqual(v.columns.map((c) => c.horizon), ["now", "next", "later"]);
  assert.equal(v.dropped, 2);
  assert.equal(v.unplanned[0].title, "Dark mode");
  assert.equal(parseRoadmap({ ...RESPONSE, columns: RESPONSE.columns.slice(0, 2) }), null);
  assert.equal(parseRoadmap({ ...RESPONSE, unplanned: "x" }), null);
  assert.equal(parseRoadmap(null), null);
});

test("alerts follow the same rule as the API", () => {
  assert.deepEqual(alertsFor({ objective: null, metric: null }), [ALERT_NO_OBJECTIVE, ALERT_NO_METRIC]);
  assert.deepEqual(alertsFor({ objective: OBJ, metric: null }), [ALERT_NO_METRIC]);
  assert.deepEqual(alertsFor({ objective: OBJ, metric: MET }), []);
});

test("moving a card puts it at the end of the new column, or off the roadmap", () => {
  const v = view();
  const moved = moveCard(v, "a", "later");
  assert.deepEqual(moved.columns[0].cards.map((c) => c.item_id), ["b"]);
  assert.deepEqual(moved.columns[2].cards.map((c) => c.item_id), ["c", "a"]);
  assert.equal(findCard(moved, "a")?.horizon, "later");
  const off = moveCard(moved, "a", null);
  assert.deepEqual(off.unplanned.map((c) => c.item_id), ["d", "a"]);
  const back = moveCard(off, "d", "next");
  assert.deepEqual(back.columns[1].cards.map((c) => c.item_id), ["d"]);
  // Same column or unknown item: nothing changes.
  assert.equal(moveCard(v, "a", "now"), v);
  assert.equal(moveCard(v, "zzz", "now"), v);
  // The original view is not mutated.
  assert.deepEqual(v.columns[0].cards.map((c) => c.item_id), ["a", "b"]);
});

test("relinking a card recalculates its alerts and sends only what changed", () => {
  const v = view();
  const card = findCard(v, "a")!;
  assert.deepEqual(linkBody(card, "o1", null), { objective_id: "o1" });
  assert.deepEqual(linkBody(card, null, null), {});
  const linked = relinkCard(v, "a", "o1", "m1");
  assert.deepEqual(findCard(linked, "a")?.alerts, []);
  assert.equal(findCard(linked, "a")?.objective?.title, "Churn below 3%");
  assert.deepEqual(linkBody(findCard(linked, "a")!, "o1", null), { metric_id: null });
});

test("the summary counts the missing links per column", () => {
  assert.deepEqual(alertSummary(view()), [
    "1 Now item is not linked to an objective.",
    "1 Now item is without a metric.",
    "1 Later item is without a metric.",
  ]);
  const all = relinkCard(relinkCard(view(), "a", "o1", "m1"), "c", "o1", "m1");
  assert.deepEqual(alertSummary(all), []);
});

test("metrics: label, the objective's own metrics first, and usage", () => {
  const v = view();
  assert.equal(metricLabel(v.metrics[1]), "Monthly churn — 4.1% → 3%");
  assert.equal(metricLabel(v.metrics[0]), "NPS — target 40");
  assert.equal(metricLabel({ ...v.metrics[0], target: null }), "NPS");
  assert.deepEqual(metricsFor(v, "o1").map((m) => m.metric_id), ["m1", "m2"]);
  assert.deepEqual(metricsFor(v, null).map((m) => m.metric_id), ["m2", "m1"]);
  assert.equal(usage(v, "objective", "o1"), 2);
  assert.equal(usage(v, "metric", "m1"), 1);
});

test("US-070: objective and metric forms are checked before sending", () => {
  assert.equal(objectiveBody(EMPTY_OBJECTIVE), "Give the objective a title.");
  assert.deepEqual(objectiveBody({ title: "  Churn   below 3% ", description: " why ", period: "  " }), {
    title: "Churn below 3%",
    description: "why",
    period: null,
  });
  assert.match(String(objectiveBody({ ...EMPTY_OBJECTIVE, title: "x".repeat(201) })), /under 200/);
  assert.match(String(objectiveBody({ ...EMPTY_OBJECTIVE, title: "x", period: "x".repeat(41) })), /period/);
  assert.equal(metricBody(EMPTY_METRIC), "Give the metric a name.");
  assert.deepEqual(metricBody({ ...EMPTY_METRIC, name: "Churn", target: " 3% ", objective_id: "o1" }), {
    name: "Churn",
    baseline: null,
    target: "3%",
    how_to_measure: "",
    objective_id: "o1",
  });
  assert.match(String(metricBody({ ...EMPTY_METRIC, name: "x", baseline: "x".repeat(61) })), /under 60/);
  assert.deepEqual(metricFormOf(view().metrics[0]).objective_id, "");
});

test("drop targets", () => {
  assert.equal(dropHorizon("now"), "now");
  assert.equal(dropHorizon("unplanned"), null);
  assert.equal(dropHorizon("soon"), undefined);
});
