"""Previa de impacto e confirmacao com motivo, com banco (F5-S2, US-072).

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


def roadmap_url(workspace_id: str, rest: str) -> str:
    return f"/api/workspaces/{workspace_id}/roadmap{rest}"


def preview(client: TestClient, workspace_id: str, token: dict, item_id: str, **change: object):
    return client.post(
        roadmap_url(workspace_id, "/preview"),
        json={"item_id": item_id, "change": change},
        headers=token,
    )


def confirm(
    client: TestClient,
    workspace_id: str,
    token: dict,
    item_id: str,
    digest: str,
    reason: str,
    **change: object,
):
    return client.post(
        roadmap_url(workspace_id, "/changes"),
        json={"item_id": item_id, "change": change, "digest": digest, "reason": reason},
        headers=token,
    )


def horizon_of(client: TestClient, workspace_id: str, token: dict, item_id: str) -> str | None:
    items = client.get(url(workspace_id), headers=token).json()["items"]
    return next(i["horizon"] for i in items if i["item_id"] == item_id)


def decisions(client: TestClient, workspace_id: str, token: dict) -> dict:
    return client.get(url(workspace_id, "/decisions"), headers=token).json()


def test_gherkin_moving_an_item_with_dependents(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    objective = client.post(
        f"/api/workspaces/{workspace_id}/objectives",
        json={"title": "Churn below 3%"},
        headers=token,
    ).json()
    # Given item C in Now depends on item A
    a = add(
        client,
        workspace_id,
        token,
        title="A",
        horizon="now",
        objective_id=objective["objective_id"],
    )
    c = add(client, workspace_id, token, title="C", horizon="now", dependencies=[a["item_id"]])

    # When the user moves A to Later
    response = preview(client, workspace_id, token, a["item_id"], horizon="later")
    assert response.status_code == 200, response.text
    impact = response.json()["impact"]

    # Then a preview shows that C becomes blocked
    assert [s["title"] for s in impact["newly_blocked"]] == ["C"]
    assert impact["newly_blocked"][0]["blocked_after"] == ["blocked by “A” (Later)"]
    assert impact["objectives_without_now"][0]["title"] == "Churn below 3%"
    # And nothing changes until the user confirms
    assert horizon_of(client, workspace_id, token, a["item_id"]) == "now"
    assert decisions(client, workspace_id, token)["log"] == []

    # Cancelar = nao confirmar; sem motivo, nada e gravado.
    empty = confirm(
        client, workspace_id, token, a["item_id"], impact["digest"], " ", horizon="later"
    )
    assert empty.status_code == 422
    assert horizon_of(client, workspace_id, token, a["item_id"]) == "now"

    # Confirmado com motivo: muda e fica registrado, com a previa.
    done = confirm(
        client,
        workspace_id,
        token,
        a["item_id"],
        impact["digest"],
        "Waiting for the vendor contract",
        horizon="later",
    )
    assert done.status_code == 201, done.text
    assert done.json()["item"]["horizon"] == "later"
    assert done.json()["item"]["provenance"]["horizon"] == "human"
    roadmap = client.get(f"/api/workspaces/{workspace_id}/roadmap", headers=token).json()
    now = roadmap["columns"][0]["cards"]
    assert now[0]["title"] == "C"
    assert now[0]["blocked_by"][0]["text"] == "blocked by “A” (Later)"
    assert roadmap["summary"]["now"]["blocked"] == 1

    log = decisions(client, workspace_id, token)
    # A mudanca de roadmap nao fixa posicao no ranking.
    assert log["current"] == []
    entry = log["log"][0]
    assert entry["action"] == "roadmap"
    assert entry["reason"] == "Waiting for the vendor contract"
    assert entry["before"] == {"horizon": "now"}
    assert entry["after"]["horizon"] == "later"
    assert "“C” becomes blocked by “A” (Later)" in entry["after"]["summary"]
    assert entry["after"]["impact"]["newly_blocked"][0]["item_id"] == c["item_id"]
    env.provider.complete.assert_not_called()


def test_gherkin_a_dependency_cycle_is_rejected(client: TestClient) -> None:
    workspace_id, token = create(client)
    a = add(client, workspace_id, token, title="A", horizon="now")
    c = add(client, workspace_id, token, title="C", horizon="now", dependencies=[a["item_id"]])

    # When the user makes A depend on C while C depends on A
    response = preview(client, workspace_id, token, a["item_id"], dependencies=[c["item_id"]])

    # Then the change is rejected with a cycle message
    assert response.status_code == 422
    assert "dependency cycle: “A” → “C” → “A”" in response.json()["detail"]
    # A rota do backlog recusa com a mesma mensagem.
    patch = client.patch(
        url(workspace_id, f"/{a['item_id']}"), json={"dependencies": [c["item_id"]]}, headers=token
    )
    assert patch.status_code == 422 and "“A” → “C” → “A”" in patch.json()["detail"]


def test_a_stale_preview_saves_nothing(client: TestClient) -> None:
    workspace_id, token = create(client)
    a = add(client, workspace_id, token, title="A", horizon="now")
    c = add(client, workspace_id, token, title="C", horizon="now", dependencies=[a["item_id"]])
    impact = preview(client, workspace_id, token, a["item_id"], horizon="later").json()["impact"]

    # Outra aba tira C do roadmap: a previa que o usuario viu nao vale mais.
    client.patch(url(workspace_id, f"/{c['item_id']}"), json={"horizon": None}, headers=token)
    stale = confirm(
        client, workspace_id, token, a["item_id"], impact["digest"], "Reason", horizon="later"
    )
    assert stale.status_code == 409
    assert "Nothing was saved" in stale.json()["detail"]
    assert horizon_of(client, workspace_id, token, a["item_id"]) == "now"


def test_scope_and_dependency_changes_and_no_change(client: TestClient) -> None:
    workspace_id, token = create(client)
    metric = client.post(
        f"/api/workspaces/{workspace_id}/metrics", json={"name": "Monthly churn"}, headers=token
    ).json()
    a = add(client, workspace_id, token, title="A", horizon="next", metric_id=metric["metric_id"])
    b = add(client, workspace_id, token, title="B", horizon="later")

    dropped = preview(client, workspace_id, token, a["item_id"], status="dropped").json()["impact"]
    assert dropped["metrics_without_initiative"][0]["name"] == "Monthly churn"

    depends = preview(client, workspace_id, token, a["item_id"], dependencies=[b["item_id"]])
    impact = depends.json()["impact"]
    assert [s["title"] for s in impact["newly_blocked"]] == ["A"]
    saved = confirm(
        client,
        workspace_id,
        token,
        a["item_id"],
        impact["digest"],
        "A needs B's API",
        dependencies=[b["item_id"]],
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["item"]["dependencies"] == [b["item_id"]]

    same = preview(client, workspace_id, token, a["item_id"], horizon="next").json()["impact"]
    assert same["no_change"] is True
    nothing = confirm(
        client, workspace_id, token, a["item_id"], same["digest"], "Reason", horizon="next"
    )
    assert nothing.status_code == 422


def test_other_workspace_and_missing_item(client: TestClient) -> None:
    workspace_id, token = create(client)
    other_id, other_token = create(client)
    a = add(client, workspace_id, token, title="A", horizon="now")
    b = add(client, other_id, other_token, title="B", horizon="now")
    assert preview(client, other_id, other_token, a["item_id"], horizon="later").status_code == 404
    cross = preview(client, workspace_id, token, a["item_id"], dependencies=[b["item_id"]])
    assert cross.status_code == 422
    assert preview(client, workspace_id, {}, a["item_id"], horizon="later").status_code == 404


def test_reason_and_name_stay_out_of_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    a = add(client, workspace_id, token, title="SECRET-TITLE", horizon="now")
    with caplog.at_level(logging.INFO):
        impact = preview(client, workspace_id, token, a["item_id"], horizon="later").json()
        client.post(
            roadmap_url(workspace_id, "/changes"),
            json={
                "item_id": a["item_id"],
                "change": {"horizon": "later"},
                "digest": impact["impact"]["digest"],
                "reason": "SECRET-REASON",
                "decided_by": "SECRET-NAME",
            },
            headers=token,
        )
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "roadmap change confirmed" in text
    for secret in ("SECRET-REASON", "SECRET-NAME", "SECRET-TITLE"):
        assert secret not in text
