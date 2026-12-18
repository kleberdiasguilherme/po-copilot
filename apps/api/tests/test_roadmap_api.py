"""Objetivos, metricas e a visao Now / Next / Later, com banco (F5-S1,
US-070, US-071).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. Nenhuma rota do roadmap chama modelo."""

import logging
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.migrations import MIGRATIONS_DIR
from tests import test_backlog_api as base
from tests.test_backlog_api import add, url
from tests.test_feedback_themes_api import create
from tests.test_opportunity_story_api import Env

env = base.env
client = base.client


def objectives_url(workspace_id: str, rest: str = "") -> str:
    return f"/api/workspaces/{workspace_id}/objectives{rest}"


def metrics_url(workspace_id: str, rest: str = "") -> str:
    return f"/api/workspaces/{workspace_id}/metrics{rest}"


def new_objective(client: TestClient, workspace_id: str, token: dict, **body: object) -> dict:
    response = client.post(objectives_url(workspace_id), json=body, headers=token)
    assert response.status_code == 201, response.text
    return response.json()


def new_metric(client: TestClient, workspace_id: str, token: dict, **body: object) -> dict:
    response = client.post(metrics_url(workspace_id), json=body, headers=token)
    assert response.status_code == 201, response.text
    return response.json()


def view(client: TestClient, workspace_id: str, token: dict) -> dict:
    response = client.get(f"/api/workspaces/{workspace_id}/roadmap", headers=token)
    assert response.status_code == 200, response.text
    return response.json()


def cards(roadmap: dict, horizon: str) -> list[dict]:
    return next(c["cards"] for c in roadmap["columns"] if c["horizon"] == horizon)


def test_gherkin_now_item_without_objective_is_flagged(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    objective = new_objective(client, workspace_id, token, title="Churn below 3%", period="Q1")
    metric = new_metric(
        client,
        workspace_id,
        token,
        name="Monthly churn",
        baseline="4.1%",
        target="3%",
        how_to_measure="Cancelled accounts / active accounts, monthly",
        objective_id=objective["objective_id"],
    )
    assert metric["objective_id"] == objective["objective_id"]

    # Given a Now item with no objective
    add(client, workspace_id, token, title="Faster login", horizon="now")
    add(
        client,
        workspace_id,
        token,
        title="Cancel flow survey",
        horizon="now",
        objective_id=objective["objective_id"],
        metric_id=metric["metric_id"],
    )

    # When the roadmap is opened
    roadmap = view(client, workspace_id, token)

    # Then the item shows "not linked to an objective"
    now = {c["title"]: c for c in cards(roadmap, "now")}
    assert now["Faster login"]["alerts"] == ["not linked to an objective", "no metric"]
    assert now["Cancel flow survey"]["alerts"] == []
    assert now["Cancel flow survey"]["objective"]["title"] == "Churn below 3%"
    assert now["Cancel flow survey"]["metric"]["name"] == "Monthly churn"
    assert roadmap["summary"]["now"] == {
        "items": 2,
        "no_objective": 1,
        "no_metric": 1,
        "blocked": 0,
    }
    assert [o["title"] for o in roadmap["objectives"]] == ["Churn below 3%"]
    assert roadmap["metrics"][0]["target"] == "3%"
    env.provider.complete.assert_not_called()


def test_moving_a_card_is_a_patch_of_the_item_horizon(client: TestClient) -> None:
    workspace_id, token = create(client)
    item = add(client, workspace_id, token, title="Exports")
    assert view(client, workspace_id, token)["unplanned"][0]["title"] == "Exports"

    moved = client.patch(
        url(workspace_id, f"/{item['item_id']}"), json={"horizon": "next"}, headers=token
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["item"]["horizon"] == "next"
    assert moved.json()["item"]["provenance"]["horizon"] == "human"
    roadmap = view(client, workspace_id, token)
    assert [c["title"] for c in cards(roadmap, "next")] == ["Exports"]
    assert roadmap["unplanned"] == []

    # null takes it off the roadmap; an unknown horizon is refused.
    off = client.patch(
        url(workspace_id, f"/{item['item_id']}"), json={"horizon": None}, headers=token
    ).json()["item"]
    assert off["horizon"] is None and "horizon" not in off["provenance"]
    bad = client.patch(
        url(workspace_id, f"/{item['item_id']}"), json={"horizon": "someday"}, headers=token
    )
    assert bad.status_code == 422

    # Dropped items are not direction: counted, not shown.
    client.patch(
        url(workspace_id, f"/{item['item_id']}"),
        json={"horizon": "now", "status": "dropped"},
        headers=token,
    )
    roadmap = view(client, workspace_id, token)
    assert cards(roadmap, "now") == [] and roadmap["dropped"] == 1


def test_gherkin_a_link_must_belong_to_the_same_workspace(client: TestClient) -> None:
    workspace_id, token = create(client)
    other_id, other_token = create(client)
    foreign_objective = new_objective(client, other_id, other_token, title="Not yours")
    foreign_metric = new_metric(client, other_id, other_token, name="Not yours either")
    item = add(client, workspace_id, token, title="Exports")

    # When the user links an item to an objective of another workspace
    for body, message in (
        ({"objective_id": foreign_objective["objective_id"]}, "objective"),
        ({"metric_id": foreign_metric["metric_id"]}, "metric"),
        ({"objective_id": str(uuid.uuid4())}, "objective"),
    ):
        response = client.patch(url(workspace_id, f"/{item['item_id']}"), json=body, headers=token)
        # Then the change is rejected and nothing is saved
        assert response.status_code == 422
        assert response.json()["detail"] == f"That {message} is not in this workspace."
    created = client.post(
        url(workspace_id),
        json={"title": "B", "objective_id": foreign_objective["objective_id"]},
        headers=token,
    )
    assert created.status_code == 422
    metric = client.post(
        metrics_url(workspace_id),
        json={"name": "m", "objective_id": foreign_objective["objective_id"]},
        headers=token,
    )
    assert metric.status_code == 422
    items = client.get(url(workspace_id), headers=token).json()["items"]
    assert [(i["title"], i["objective_id"], i["metric_id"]) for i in items] == [
        ("Exports", None, None)
    ]
    # And another workspace cannot edit or delete them.
    oid = foreign_objective["objective_id"]
    assert (
        client.patch(objectives_url(workspace_id, f"/{oid}"), json={"title": "x"}, headers=token)
    ).status_code == 404
    assert client.delete(objectives_url(workspace_id, f"/{oid}"), headers=token).status_code == 404
    mid = foreign_metric["metric_id"]
    assert client.delete(metrics_url(workspace_id, f"/{mid}"), headers=token).status_code == 404


def test_editing_and_deleting_objectives_and_metrics(client: TestClient) -> None:
    workspace_id, token = create(client)
    objective = new_objective(client, workspace_id, token, title="Activation")
    metric = new_metric(
        client, workspace_id, token, name="Teams active", objective_id=objective["objective_id"]
    )
    oid, mid = objective["objective_id"], metric["metric_id"]
    item = add(client, workspace_id, token, title="A", objective_id=oid, metric_id=mid)

    edited = client.patch(
        objectives_url(workspace_id, f"/{oid}"),
        json={"title": "Activation +10%", "period": "H1"},
        headers=token,
    ).json()
    assert (edited["title"], edited["period"]) == ("Activation +10%", "H1")
    refreshed = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert refreshed["objective_title"] == "Activation +10%"
    assert (
        client.patch(objectives_url(workspace_id, f"/{oid}"), json={"title": None}, headers=token)
    ).status_code == 422
    edited_metric = client.patch(
        metrics_url(workspace_id, f"/{mid}"), json={"target": "60"}, headers=token
    ).json()
    assert edited_metric["target"] == "60"

    # Deleting the objective keeps the item and the metric, without the link.
    assert client.delete(objectives_url(workspace_id, f"/{oid}"), headers=token).status_code == 204
    after = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert after["item_id"] == item["item_id"]
    assert after["objective_id"] is None and "objective_id" not in after["provenance"]
    assert after["metric_id"] == mid
    roadmap = view(client, workspace_id, token)
    assert roadmap["metrics"][0]["objective_id"] is None
    assert client.delete(metrics_url(workspace_id, f"/{mid}"), headers=token).status_code == 204
    after = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert after["metric_id"] is None and "metric_id" not in after["provenance"]


def test_csv_links_objectives_and_metrics_by_title(client: TestClient) -> None:
    workspace_id, token = create(client)
    existing = new_objective(client, workspace_id, token, title="Churn below 3%")
    csv = (
        "id,title,objective,metric,horizon\n"
        "B-1,Exports,Activation +10%,Teams active,now\n"
        "B-2,Imports,activation +10%,teams ACTIVE,next\n"
        "B-3,Cancel survey,churn below 3%,,later\n"
        "B-4,Nothing linked,,,\n"
    )
    response = client.post(url(workspace_id, "/import"), json={"content": csv}, headers=token)
    assert response.status_code == 201, response.text
    rows = {r["title"]: r for r in response.json()["items"]}
    assert rows["Exports"]["objective_id"] == rows["Imports"]["objective_id"]
    assert rows["Exports"]["metric_id"] == rows["Imports"]["metric_id"]
    assert rows["Cancel survey"]["objective_id"] == existing["objective_id"]
    assert rows["Exports"]["provenance"]["metric_id"] == "imported"
    assert rows["Exports"]["horizon"] == "now"
    assert rows["Nothing linked"]["objective_id"] is None
    roadmap = view(client, workspace_id, token)
    assert sorted(o["title"] for o in roadmap["objectives"]) == [
        "Activation +10%",
        "Churn below 3%",
    ]
    # The new metric hangs from the objective of the row that created it.
    assert roadmap["metrics"][0]["objective_id"] == rows["Exports"]["objective_id"]
    assert [c["title"] for c in roadmap["unplanned"]] == ["Nothing linked"]


def test_objective_limit_refuses_the_whole_import(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import roadmap_store

    monkeypatch.setattr(roadmap_store, "MAX_OBJECTIVES_PER_WORKSPACE", 1)
    workspace_id, token = create(client)
    csv = "title,objective\nA,One\nB,Two\n"
    response = client.post(url(workspace_id, "/import"), json={"content": csv}, headers=token)
    assert response.status_code == 409
    assert "Nothing was imported." in response.json()["detail"]
    assert client.get(url(workspace_id), headers=token).json()["items"] == []
    assert view(client, workspace_id, token)["objectives"] == []


def test_gherkin_free_text_objective_becomes_an_objective_record(
    client: TestClient, pg: Database
) -> None:
    """Roda de novo a parte de dados da migracao 012 sobre itens com o texto
    livre da F4 (a coluna antiga continua no banco)."""
    workspace_id, token = create(client)
    other_id, other_token = create(client)
    a = add(client, workspace_id, token, title="A")
    b = add(client, workspace_id, token, title="B")
    c = add(client, other_id, other_token, title="C")
    with pg.connect() as conn:
        # Given an item whose free-text objective is "Churn below 3%"
        for item_id, text, source in (
            (a["item_id"], "Churn below 3%", "human"),
            (b["item_id"], "  Churn below 3% ", "imported"),
            (c["item_id"], "Churn below 3%", "human"),
        ):
            conn.execute(
                "UPDATE backlog_items SET objective = %s,"
                " provenance = provenance || jsonb_build_object('objective', %s::text)"
                " WHERE id = %s",
                (text, source, item_id),
            )
        # When the migration runs
        sql = (MIGRATIONS_DIR / "012_objectives_metrics_horizon.sql").read_text(encoding="utf-8")
        data_part = sql[sql.index("-- The free-text objectives become records") :]
        conn.execute(data_part)  # type: ignore[arg-type]

    # Then the workspace has an objective titled "Churn below 3%"
    roadmap = view(client, workspace_id, token)
    assert [o["title"] for o in roadmap["objectives"]] == ["Churn below 3%"]
    oid = roadmap["objectives"][0]["objective_id"]
    # And the item is linked to it with the same provenance
    items = {i["title"]: i for i in client.get(url(workspace_id), headers=token).json()["items"]}
    assert items["A"]["objective_id"] == oid and items["B"]["objective_id"] == oid
    assert items["A"]["provenance"]["objective_id"] == "human"
    assert items["B"]["provenance"]["objective_id"] == "imported"
    assert "objective" not in items["A"]["provenance"]
    # Each workspace gets its own objective.
    other = view(client, other_id, other_token)
    assert [o["title"] for o in other["objectives"]] == ["Churn below 3%"]
    assert other["objectives"][0]["objective_id"] != oid


def test_delete_workspace_takes_objectives_and_metrics(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    objective = new_objective(client, workspace_id, token, title="X")
    new_metric(client, workspace_id, token, name="Y", objective_id=objective["objective_id"])
    add(client, workspace_id, token, title="A", objective_id=objective["objective_id"])
    assert client.delete(f"/api/workspaces/{workspace_id}", headers=token).status_code == 204
    with pg.connect() as conn:
        for table in ("objectives", "metrics"):
            row = conn.execute(
                f"SELECT count(*) FROM {table} WHERE workspace_id = %s",  # noqa: S608
                (workspace_id,),
            ).fetchone()
            assert row is not None and row[0] == 0


def test_no_objective_text_in_the_log(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    workspace_id, token = create(client)
    with caplog.at_level(logging.INFO):
        objective = new_objective(client, workspace_id, token, title="SECRET-OBJECTIVE")
        new_metric(
            client,
            workspace_id,
            token,
            name="SECRET-METRIC",
            objective_id=objective["objective_id"],
        )
        view(client, workspace_id, token)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "objective created" in text
    assert "SECRET-OBJECTIVE" not in text and "SECRET-METRIC" not in text


def test_roadmap_needs_the_workspace_token(client: TestClient) -> None:
    workspace_id, _ = create(client)
    assert client.get(f"/api/workspaces/{workspace_id}/roadmap").status_code == 404
    bad = {"X-Workspace-Token": "nope"}
    assert client.get(f"/api/workspaces/{workspace_id}/roadmap", headers=bad).status_code == 404
    assert Path(MIGRATIONS_DIR / "012_objectives_metrics_horizon.sql").exists()
