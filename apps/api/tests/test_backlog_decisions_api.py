"""Decisao humana sobre o ranking e o objetivo do item, com banco (F4-S4,
US-068, US-069).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. Nenhuma chamada a modelo: o provider falso nao pode ser chamado."""

import logging

import pytest
from fastapi.testclient import TestClient

from tests import test_backlog_api as base
from tests.test_backlog_api import add, url
from tests.test_feedback_themes_api import create
from tests.test_opportunity_story_api import Env

env = base.env
client = base.client

PLAIN = {"model": "rice", "risk_penalty": False, "dependencies_block": False}


def six_items(client: TestClient, workspace_id: str, token: dict[str, str]) -> dict[str, str]:
    """Scores RICE (Confidence 100, Effort 1, Impact 1): A 600, B 500, C 400,
    D 300, E 200, F 100."""
    ids: dict[str, str] = {}
    for name, reach in zip("ABCDEF", (600, 500, 400, 300, 200, 100), strict=True):
        item = add(
            client,
            workspace_id,
            token,
            title=f"Item {name}",
            reach=reach,
            impact=1,
            confidence=100,
            effort=1,
        )
        ids[name] = item["item_id"]
    return ids


def ranking(client: TestClient, workspace_id: str, token: dict[str, str]) -> dict[str, dict]:
    response = client.get(
        url(workspace_id, "/ranking?model=rice&risk_penalty=false&dependencies_block=false"),
        headers=token,
    )
    assert response.status_code == 200, response.text
    return {r["item_id"]: r for r in response.json()["rows"]}


def decide(
    client: TestClient,
    workspace_id: str,
    token: dict[str, str],
    item_id: str,
    **body: object,
):
    return client.post(
        url(workspace_id, f"/{item_id}/decision"), json={"config": PLAIN, **body}, headers=token
    )


def test_gherkin_rejecting_without_a_reason_is_not_saved(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)

    # When the user rejects a recommendation without a reason
    for reason in ("", "   \n "):
        response = decide(client, workspace_id, token, ids["B"], action="reject", reason=reason)

        # Then the decision is not saved
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "A reason is required for every decision. Nothing was saved."
        )
    log = client.get(url(workspace_id, "/decisions"), headers=token).json()
    assert log == {"current": [], "log": []}
    assert ranking(client, workspace_id, token)[ids["B"]]["final_position"] == 2
    env.provider.complete.assert_not_called()


def test_gherkin_the_recalculation_does_not_overwrite_a_decision(
    client: TestClient, env: Env
) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)

    # Given the user placed item B at #5 with a reason
    response = decide(
        client,
        workspace_id,
        token,
        ids["B"],
        action="change",
        position=5,
        reason="Waiting for the legal review",
    )
    assert response.status_code == 201, response.text
    decision = response.json()["decision"]
    assert decision["before"] == {"computed_position": 2, "position": 2, "decision": None}
    assert decision["after"] == {"position": 5}

    # When the ranking is recalculated (B's input changes: computed #1 now)
    patch = client.patch(url(workspace_id, f"/{ids['B']}"), json={"reach": 5000}, headers=token)
    assert patch.status_code == 200
    rows = ranking(client, workspace_id, token)

    # Then B stays at #5
    assert rows[ids["B"]]["final_position"] == 5
    # And the computed (alternative) position is shown with the user's reason
    assert rows[ids["B"]]["position"] == 1
    assert rows[ids["B"]]["decision"]["reason"] == "Waiting for the legal review"
    order = sorted(
        (r for r in rows.values() if r["final_position"]), key=lambda r: r["final_position"]
    )
    assert [r["title"] for r in order] == [
        "Item A",
        "Item C",
        "Item D",
        "Item E",
        "Item B",
        "Item F",
    ]
    env.provider.complete.assert_not_called()


def test_approve_reject_and_clear_are_logged_with_before_and_after(client: TestClient) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)

    approved = decide(
        client, workspace_id, token, ids["C"], action="approve", reason="Matches the plan"
    ).json()["decision"]
    assert approved["position"] == 3
    assert approved["decided_by"] == "Anonymous (this workspace)"
    assert approved["config"]["model"] == "rice"

    rejected = decide(
        client,
        workspace_id,
        token,
        ids["A"],
        action="reject",
        reason="Out of scope this quarter",
        decided_by="  Ana   (PO) ",
    ).json()["decision"]
    assert rejected["decided_by"] == "Ana (PO)"
    assert rejected["before"]["position"] == 1
    assert rejected["after"] == {"position": None}

    rows = ranking(client, workspace_id, token)
    assert rows[ids["A"]]["final_position"] is None
    assert rows[ids["A"]]["position"] == 1  # the computed position is still shown
    # C was approved at #3 and stays there; B moves up to #1.
    assert rows[ids["C"]]["final_position"] == 3
    assert rows[ids["B"]]["final_position"] == 1

    # Clearing needs a reason too, and is logged.
    assert (
        decide(client, workspace_id, token, ids["A"], action="clear", reason="").status_code == 422
    )
    cleared = decide(
        client, workspace_id, token, ids["A"], action="clear", reason="Scope changed"
    ).json()["decision"]
    assert cleared["before"]["decision"] == {"action": "reject", "position": None}
    assert cleared["after"] == {"position": 1}
    nothing = decide(client, workspace_id, token, ids["A"], action="clear", reason="again")
    assert nothing.status_code == 422

    log = client.get(url(workspace_id, "/decisions"), headers=token).json()
    assert [d["action"] for d in log["log"]] == ["clear", "reject", "approve"]
    assert [d["item_title"] for d in log["current"]] == ["Item C"]


def test_a_decision_needs_a_ranked_item_and_a_valid_position(client: TestClient) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)
    unranked = add(client, workspace_id, token, title="No inputs yet")

    response = decide(
        client, workspace_id, token, unranked["item_id"], action="approve", reason="x"
    )
    assert response.status_code == 422
    assert "not in the computed ranking" in response.json()["detail"]

    for position in (None, 7):
        response = decide(
            client, workspace_id, token, ids["A"], action="change", position=position, reason="x"
        )
        assert response.status_code == 422
        assert response.json()["detail"] == "Pick a position from 1 to 6."


def test_another_workspace_cannot_decide_or_read_the_log(client: TestClient) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)
    other_id, other_token = create(client)

    assert (
        decide(client, other_id, other_token, ids["A"], action="approve", reason="x").status_code
        == 404
    )
    assert (
        decide(
            client, workspace_id, other_token, ids["A"], action="approve", reason="x"
        ).status_code
        == 404
    )
    assert client.get(url(workspace_id, "/decisions"), headers=other_token).status_code == 404


def test_the_log_outlives_a_deleted_item(client: TestClient) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)
    decide(client, workspace_id, token, ids["F"], action="change", position=1, reason="CEO ask")

    assert client.delete(url(workspace_id, f"/{ids['F']}"), headers=token).status_code == 204
    log = client.get(url(workspace_id, "/decisions"), headers=token).json()
    assert log["current"] == []
    assert log["log"][0]["item_id"] is None
    assert log["log"][0]["item_title"] == "Item F"
    assert log["log"][0]["reason"] == "CEO ask"


def test_reason_and_name_stay_out_of_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    ids = six_items(client, workspace_id, token)
    with caplog.at_level(logging.INFO):
        decide(
            client,
            workspace_id,
            token,
            ids["B"],
            action="change",
            position=4,
            reason="SECRET-REASON",
            decided_by="SECRET-NAME",
        )
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "backlog decision" in text
    assert "SECRET-REASON" not in text
    assert "SECRET-NAME" not in text


def test_gherkin_objective_is_a_tracked_field(client: TestClient) -> None:
    # F5-S1: o texto livre da F4 virou ligacao a um objetivo (US-070); a regra
    # da US-069 (proveniencia como os outros campos) continua.
    workspace_id, token = create(client)
    objective = client.post(
        f"/api/workspaces/{workspace_id}/objectives",
        json={"title": "Cut churn to 3%"},
        headers=token,
    ).json()

    # When the user links an objective on an item
    item = add(
        client, workspace_id, token, title="Faster login", objective_id=objective["objective_id"]
    )

    # Then the item stores it with provenance "human"
    assert item["objective_title"] == "Cut churn to 3%"
    assert item["provenance"]["objective_id"] == "human"

    # And an imported objective keeps provenance "imported"
    csv = "id,title,objective\nB-1,Exports,Activation +10% in Q1\n"
    imported = client.post(url(workspace_id, "/import"), json={"content": csv}, headers=token)
    assert imported.status_code == 201, imported.text
    row = imported.json()["items"][0]
    assert row["objective_title"] == "Activation +10% in Q1"
    assert row["provenance"]["objective_id"] == "imported"

    # Clearing it removes the link and its provenance.
    cleared = client.patch(
        url(workspace_id, f"/{item['item_id']}"), json={"objective_id": None}, headers=token
    ).json()["item"]
    assert cleared["objective_id"] is None
    assert cleared["objective_title"] is None
    assert "objective_id" not in cleared["provenance"]
