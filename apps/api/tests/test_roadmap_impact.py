"""Dependencias e impacto antes de confirmar, sem banco (F5-S2, US-072)."""

import uuid

import pytest
from pydantic import ValidationError

from app.roadmap import RoadmapItem, build_view
from app.roadmap_impact import (
    ChangeError,
    CycleError,
    GraphItem,
    RoadmapChange,
    blockers,
    cycle_message,
    dependents_of,
    preview,
    summary_lines,
)

OBJ = uuid.uuid4()
MET = uuid.uuid4()


def item(
    title: str,
    horizon: str | None = "now",
    *,
    deps: tuple[uuid.UUID, ...] = (),
    status: str = "new",
    objective: uuid.UUID | None = None,
    metric: uuid.UUID | None = None,
) -> GraphItem:
    return GraphItem(
        id=uuid.uuid4(),
        title=title,
        status=status,
        horizon=horizon,
        dependencies=deps,
        objective_id=objective,
        metric_id=metric,
    )


def run(items: list[GraphItem], target: GraphItem, **change: object) -> dict:
    return preview(
        items,
        target.id,
        RoadmapChange(**change),
        {OBJ: "Churn below 3%"},
        {MET: "Monthly churn"},
    )


# --- Gherkin da US-072 -------------------------------------------------------


def test_gherkin_moving_an_item_with_dependents_previews_the_block() -> None:
    # Given item C in Now depends on item A
    a = item("A", "now")
    c = item("C", "now", deps=(a.id,))
    items = [a, c]
    assert blockers(items) == {}

    # When the user moves A to Later
    impact = run(items, a, horizon="later")

    # Then a preview shows that C becomes blocked
    assert [s["title"] for s in impact["newly_blocked"]] == ["C"]
    assert impact["newly_blocked"][0]["blocked_after"] == ["blocked by “A” (Later)"]
    assert [d["title"] for d in impact["dependents"]] == ["C"]
    assert impact["changes"][0]["before_label"] == "Now"
    assert impact["changes"][0]["after_label"] == "Later"
    # And nothing changes until the user confirms: the input is untouched.
    assert a.horizon == "now" and blockers(items) == {}


def test_gherkin_a_dependency_cycle_is_rejected_with_a_clear_message() -> None:
    a = item("A")
    c = item("C", deps=(a.id,))
    # When the user makes A depend on C while C depends on A
    with pytest.raises(CycleError) as error:
        run([a, c], a, dependencies=[c.id])
    # Then the change is rejected with a cycle message
    message = str(error.value)
    assert "dependency cycle" in message
    assert "“A” → “C” → “A”" in message
    assert "Nothing was changed" in message


def test_cycle_message_starts_at_the_changed_item() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    titles = {a: "A", b: "B", c: "C"}
    # find_cycle pode comecar em qualquer no: a mensagem comeca no item mudado.
    message = cycle_message([b, c, a, b], titles, a)
    assert "“A” → “B” → “C” → “A”" in message
    assert "“B” → “C” → “A” → “B”" in cycle_message([b, c, a, b], titles)


# --- Bloqueio -----------------------------------------------------------------


def test_blocked_rules() -> None:
    later = item("Later dep", "later")
    nxt = item("Next dep", "next")
    unplanned = item("Unplanned dep", None)
    dropped = item("Dropped dep", "now", status="dropped")
    done = item("Done dep", None, status="done")
    same = item("Same column", "now")
    now = item("Now", "now", deps=(later.id, nxt.id, unplanned.id, dropped.id, done.id, same.id))
    next_item = item("Next", "next", deps=(nxt.id, later.id))
    finished = item("Finished", "now", status="done", deps=(later.id,))
    off = item("Off roadmap", None, deps=(later.id,))
    found = blockers([later, nxt, unplanned, dropped, done, same, now, next_item, finished, off])

    reasons = {b["title"]: b["reason"] for b in found[now.id]}
    assert reasons == {
        "Later dep": "later",
        "Next dep": "later",
        "Unplanned dep": "unplanned",
        "Dropped dep": "dropped",
    }
    # Next depende de Next: nao bloqueia; de Later: bloqueia.
    assert [b["title"] for b in found[next_item.id]] == ["Later dep"]
    # Item feito e item fora do roadmap nao sao "bloqueados".
    assert finished.id not in found and off.id not in found


def test_dependents_are_transitive_and_in_backlog_order() -> None:
    a = item("A")
    b = item("B", deps=(a.id,))
    c = item("C", deps=(b.id,))
    d = item("D")
    assert dependents_of([a, b, c, d], a.id) == [b.id, c.id]


# --- Previa ---------------------------------------------------------------------


def test_objective_left_without_now_item_and_metric_without_initiative() -> None:
    a = item("A", "now", objective=OBJ, metric=MET)
    other = item("Other", "later", objective=OBJ)
    impact = run([a, other], a, status="dropped")
    assert impact["objectives_without_now"] == [{"objective_id": OBJ, "title": "Churn below 3%"}]
    assert impact["metrics_without_initiative"] == [{"metric_id": MET, "name": "Monthly churn"}]
    lines = summary_lines(impact)
    assert "status: New → Dropped" in lines
    assert "objective “Churn below 3%” has no Now item" in lines
    assert "metric “Monthly churn” has no initiative on the roadmap" in lines


def test_moving_to_next_keeps_the_metric_initiative() -> None:
    a = item("A", "now", objective=OBJ, metric=MET)
    impact = run([a], a, horizon="next")
    assert impact["objectives_without_now"] != []
    assert impact["metrics_without_initiative"] == []
    # Tirar do roadmap tira a iniciativa.
    assert run([a], a, horizon=None)["metrics_without_initiative"] != []


def test_moving_the_blocker_earlier_unblocks() -> None:
    a = item("A", "later")
    c = item("C", "now", deps=(a.id,))
    impact = run([a, c], a, horizon="now")
    assert [s["title"] for s in impact["unblocked"]] == ["C"]
    assert impact["newly_blocked"] == []
    assert "“C” is no longer blocked" in summary_lines(impact)


def test_adding_a_dependency_can_block_the_item_itself() -> None:
    a = item("A", "later")
    c = item("C", "now")
    impact = run([a, c], c, dependencies=[a.id])
    assert [s["title"] for s in impact["newly_blocked"]] == ["C"]
    assert impact["changes"][0]["after_label"] == "“A”"


def test_an_already_blocked_item_is_not_newly_blocked_again() -> None:
    a = item("A", "later")
    c = item("C", "now", deps=(a.id,))
    impact = run([a, c], a, horizon=None)
    assert impact["newly_blocked"] == []
    assert impact["dependents"][0]["blocked_before"] == ["blocked by “A” (Later)"]
    assert impact["dependents"][0]["blocked_after"] == ["blocked by “A” (not on the roadmap)"]


def test_no_change_and_digest() -> None:
    a = item("A", "now")
    c = item("C", "now", deps=(a.id,))
    same = run([a, c], a, horizon="now")
    assert same["no_change"] is True and same["changes"] == []
    first = run([a, c], a, horizon="later")
    assert first["digest"] == run([a, c], a, horizon="later")["digest"]
    # O backlog mudou no meio (C saiu do roadmap): a previa e outra.
    c_off = GraphItem(**{**c.__dict__, "horizon": None})
    assert run([a, c_off], a, horizon="later")["digest"] != first["digest"]


def test_invalid_changes() -> None:
    a = item("A")
    with pytest.raises(ChangeError):
        run([a], a, dependencies=[a.id])
    with pytest.raises(ChangeError):
        run([a], a, dependencies=[uuid.uuid4()])
    with pytest.raises(ValidationError):
        RoadmapChange()
    with pytest.raises(ValidationError):
        RoadmapChange(status=None)
    with pytest.raises(ValidationError):
        RoadmapChange(horizon="soon")
    # horizon null e valido: tira do roadmap.
    assert RoadmapChange(horizon=None).model_fields_set == {"horizon"}


# --- Visao ------------------------------------------------------------------------


def test_view_cards_show_blocked_by_and_depends_on() -> None:
    a = RoadmapItem(uuid.uuid4(), "A", "new", "later", None, None)
    c = RoadmapItem(uuid.uuid4(), "C", "new", "now", None, None, (a.id,))
    view = build_view([a, c], {}, {})
    now = view["columns"][0]["cards"]
    assert now[0]["depends_on"] == [{"item_id": a.id, "title": "A"}]
    assert now[0]["blocked_by"][0]["text"] == "blocked by “A” (Later)"
    assert view["summary"]["now"]["blocked"] == 1
    assert view["columns"][2]["cards"][0]["blocked_by"] == []
