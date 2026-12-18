"""A visao Now / Next / Later e os alertas, no codigo (F5-S1, US-071). Sem banco."""

import uuid

import pytest
from pydantic import ValidationError

from app.roadmap import (
    ALERT_NO_METRIC,
    ALERT_NO_OBJECTIVE,
    MetricCreate,
    MetricPatch,
    ObjectiveCreate,
    ObjectivePatch,
    RoadmapItem,
    alerts_for,
    build_view,
)

OBJ = uuid.uuid4()
MET = uuid.uuid4()


def item(title: str, horizon: str | None, *, status: str = "new", obj=None, met=None):
    return RoadmapItem(uuid.uuid4(), title, status, horizon, obj, met)


def test_gherkin_now_item_without_objective_is_flagged() -> None:
    # Given a Now item with no objective
    a = item("A", "now", met=MET)
    # When the roadmap is opened
    view = build_view([a], {}, {MET: "Weekly active teams"})
    # Then the item shows "not linked to an objective"
    now = view["columns"][0]
    assert now["horizon"] == "now"
    assert now["cards"][0]["alerts"] == ["not linked to an objective"]
    assert ALERT_NO_OBJECTIVE == "not linked to an objective"


def test_alerts_for_each_missing_link() -> None:
    assert alerts_for(item("A", "now")) == [ALERT_NO_OBJECTIVE, ALERT_NO_METRIC]
    assert alerts_for(item("A", "now", obj=OBJ)) == [ALERT_NO_METRIC]
    assert alerts_for(item("A", "now", obj=OBJ, met=MET)) == []


def test_columns_keep_backlog_order_and_unplanned_and_dropped_are_apart() -> None:
    items = [
        item("A", "later", obj=OBJ, met=MET),
        item("B", "now", obj=OBJ),
        item("C", None),
        item("D", "now", status="done", obj=OBJ, met=MET),
        item("E", "next", status="dropped"),
    ]
    view = build_view(items, {OBJ: "Churn below 3%"}, {MET: "Churn rate"})
    cols = {c["horizon"]: [card["title"] for card in c["cards"]] for c in view["columns"]}
    assert cols == {"now": ["B", "D"], "next": [], "later": ["A"]}
    assert [c["label"] for c in view["columns"]] == ["Now", "Next", "Later"]
    assert [c["title"] for c in view["unplanned"]] == ["C"]
    assert view["dropped"] == 1
    assert view["summary"]["now"] == {"items": 2, "no_objective": 0, "no_metric": 1, "blocked": 0}
    b = view["columns"][0]["cards"][0]
    assert b["objective"] == {"objective_id": OBJ, "title": "Churn below 3%"}
    assert b["metric"] is None
    assert b["status"] == "new"


def test_link_to_an_unknown_objective_shows_no_title_but_no_crash() -> None:
    view = build_view([item("A", "now", obj=uuid.uuid4())], {}, {})
    assert view["columns"][0]["cards"][0]["objective"] is None


def test_objective_and_metric_validation() -> None:
    assert ObjectiveCreate(title="  Churn   below 3% ", period="  ").model_dump() == {
        "title": "Churn below 3%",
        "description": None,
        "period": None,
    }
    with pytest.raises(ValidationError):
        ObjectiveCreate(title="")
    with pytest.raises(ValidationError):
        ObjectiveCreate.model_validate({"title": "x" * 201})
    with pytest.raises(ValidationError):
        ObjectivePatch.model_validate({"title": None})
    assert ObjectivePatch.model_validate({"period": None}).model_fields_set == {"period"}
    metric = MetricCreate(name="Churn rate", baseline=" 4.1% ", target="3%")
    assert (metric.baseline, metric.target) == ("4.1%", "3%")
    with pytest.raises(ValidationError):
        MetricPatch.model_validate({"name": None})
    with pytest.raises(ValidationError):
        MetricCreate.model_validate({"name": "x", "unknown": 1})
