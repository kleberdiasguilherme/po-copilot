"""Riscos, visao executiva com resumo conferido e progresso, com banco
(F5-S3, US-073, US-074).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. O modelo e falso: nada sai para a rede."""

import logging

import pytest
from fastapi.testclient import TestClient

from tests import test_backlog_api as base
from tests.test_backlog_ai import completion
from tests.test_backlog_api import add, url
from tests.test_backlog_decisions_api import PLAIN
from tests.test_feedback_themes_api import create
from tests.test_opportunity_story_api import Env

env = base.env
client = base.client


def rurl(workspace_id: str, rest: str = "") -> str:
    return f"/api/workspaces/{workspace_id}/roadmap{rest}"


def objective(client: TestClient, workspace_id: str, token: dict, title: str) -> str:
    response = client.post(
        f"/api/workspaces/{workspace_id}/objectives", json={"title": title}, headers=token
    )
    assert response.status_code == 201, response.text
    return response.json()["objective_id"]


def bullets(*texts: str):
    return completion({"bullets": [{"text": t} for t in texts]})


def test_risks_are_listed_with_owner_status_and_item(client: TestClient) -> None:
    workspace_id, token = create(client)
    a = add(client, workspace_id, token, title="SSO", horizon="now")
    created = client.post(
        rurl(workspace_id, "/risks"),
        json={"kind": "blocker", "title": "Waiting for the IdP contract", "item_id": a["item_id"]},
        headers=token,
    )
    assert created.status_code == 201, created.text
    risk = created.json()
    assert risk["status"] == "open" and risk["owner"] is None
    assert risk["item_title"] == "SSO"

    patched = client.patch(
        rurl(workspace_id, f"/risks/{risk['risk_id']}"),
        json={"owner": "Ana", "status": "closed"},
        headers=token,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["owner"] == "Ana" and patched.json()["status"] == "closed"

    view = client.get(rurl(workspace_id), headers=token).json()
    assert [r["title"] for r in view["risks"]] == ["Waiting for the IdP contract"]
    assert view["limits"]["max_risks"] == 100

    # Apagar o item so esvazia a ligacao.
    assert client.delete(url(workspace_id, f"/{a['item_id']}"), headers=token).status_code == 204
    view = client.get(rurl(workspace_id), headers=token).json()
    assert view["risks"][0]["item_id"] is None and view["risks"][0]["item_title"] is None

    assert (
        client.delete(rurl(workspace_id, f"/risks/{risk['risk_id']}"), headers=token).status_code
        == 204
    )
    missing = client.delete(rurl(workspace_id, f"/risks/{risk['risk_id']}"), headers=token)
    assert missing.status_code == 404


def test_risk_cannot_point_to_another_workspace_item(client: TestClient) -> None:
    workspace_id, token = create(client)
    other_id, other_token = create(client)
    foreign = add(client, other_id, other_token, title="Not yours")
    response = client.post(
        rurl(workspace_id, "/risks"),
        json={"title": "x", "item_id": foreign["item_id"]},
        headers=token,
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "That backlog item is not in this workspace."
    empty = client.post(rurl(workspace_id, "/risks"), json={"title": " "}, headers=token)
    assert empty.status_code == 422
    # Outro workspace nao ve nem muda o risco.
    risk = client.post(rurl(workspace_id, "/risks"), json={"title": "Mine"}, headers=token).json()
    sneaky = client.patch(
        rurl(other_id, f"/risks/{risk['risk_id']}"), json={"status": "closed"}, headers=other_token
    )
    assert sneaky.status_code == 404


def test_cards_carry_evidence_and_view_has_recent_decisions(client: TestClient) -> None:
    workspace_id, token = create(client)
    a = add(
        client,
        workspace_id,
        token,
        title="A",
        horizon="now",
        reach=100,
        impact=1,
        confidence=100,
        effort=1,
    )
    decided = client.post(
        url(workspace_id, f"/{a['item_id']}/decision"),
        json={"action": "reject", "reason": "Out of scope", "config": PLAIN},
        headers=token,
    )
    assert decided.status_code == 201, decided.text
    view = client.get(rurl(workspace_id), headers=token).json()
    card = view["columns"][0]["cards"][0]
    assert card["evidence"] == {
        "story": None,
        "opportunity": None,
        "feedback_rows": 0,
        "other_links": 0,
    }
    assert view["recent_decisions"][0]["text"] == "rejected"
    assert view["recent_decisions"][0]["reason"] == "Out of scope"
    assert view["recent_decisions"][0]["item_title"] == "A"


def test_gherkin_summary_names_only_existing_items(
    client: TestClient, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    goal = objective(client, workspace_id, token, "Enterprise churn below 3%")
    add(client, workspace_id, token, title="SSO for enterprise", horizon="now", objective_id=goal)
    add(client, workspace_id, token, title="Audit log export", horizon="later")
    env.provider.complete.side_effect = [
        bullets("[I1] is being built Now for [O1].", "[I5] ships soon."),
        bullets("[I2] comes Later."),
    ]
    caplog.set_level(logging.INFO)

    # When the executive summary is generated
    response = client.post(rurl(workspace_id, "/summary"), headers=token)
    assert response.status_code == 200, response.text
    body = response.json()

    # Then every item named in the summary exists in the roadmap
    titles = {"SSO for enterprise", "Audit log export"}
    assert body["source"] == "model"
    assert all(set(b["items"]) <= titles for b in body["bullets"])
    assert [b["text"] for b in body["bullets"]] == [
        "“SSO for enterprise” is being built Now for “Enterprise churn below 3%”.",
        "“Audit log export” comes Later.",
    ]
    assert body["retried"] is True and body["prompt_version"] == "roadmap_summary_v1"
    assert env.provider.complete.call_count == 2
    # So contagens no log, nunca titulos.
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "roadmap summary" in logged and "SSO" not in logged


def test_summary_needs_something_on_the_roadmap(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, title="Unplanned")
    env.provider.complete.reset_mock()
    response = client.post(rurl(workspace_id, "/summary"), headers=token)
    assert response.status_code == 422
    assert "Nothing is on the roadmap yet" in response.json()["detail"]
    env.provider.complete.assert_not_called()


def test_gherkin_progress_three_now_items_without_a_metric(client: TestClient) -> None:
    """Feature: You are here (US-074) — Given three Now items without a
    metric, o progresso do workspace os lista (a tela sugere ligar metricas)."""
    workspace_id, token = create(client)
    for title in ("One", "Two", "Three"):
        add(client, workspace_id, token, title=title, horizon="now")
    client.post(rurl(workspace_id, "/risks"), json={"title": "Vendor delay"}, headers=token)
    response = client.get(f"/api/workspaces/{workspace_id}/progress", headers=token)
    assert response.status_code == 200, response.text
    progress = response.json()
    assert progress["now_without_metric"] == ["One", "Two", "Three"]
    assert progress["backlog_items"] == 3 and progress["now_items"] == 3
    assert progress["open_risks"] == 1 and progress["open_risks_without_owner"] == 1
    assert progress["documents"] == 0 and progress["stories"] == 0


def test_progress_needs_the_token(client: TestClient) -> None:
    workspace_id, _ = create(client)
    assert client.get(f"/api/workspaces/{workspace_id}/progress").status_code == 404
    wrong = client.get(
        f"/api/workspaces/{workspace_id}/progress", headers={"X-Workspace-Token": "nope"}
    )
    assert wrong.status_code == 404
