"""Exportar o pacote para o Linear, com banco (F7-S3, US-081).

Rodam com TEST_DATABASE_URL (na CI); sem ela, sao pulados. O Linear e
simulado (httpx.MockTransport) e conta cada requisicao que chegaria nele.
"""

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app import linear
from app.main import (
    LINEAR_CHANGED_DETAIL,
    LINEAR_KEY_FORMAT_DETAIL,
    LINEAR_KEY_REQUIRED_DETAIL,
    LINEAR_NOT_FINISHED_DETAIL,
    app,
    get_linear_client_factory,
    get_linear_rate_limit,
)
from app.rate_limit import RateLimiter
from tests.test_linear import TOKEN, FakeLinear
from tests.test_workflow_api import (  # noqa: F401  (fixtures)
    VALUES,
    Env,
    client,
    env,
    start,
    step,
    url,
    workspace,
)

TEAM = {"id": "team-1", "key": "ENG", "name": "Engineering"}


@pytest.fixture
def fake(env: Env) -> FakeLinear:  # noqa: F811
    f = FakeLinear()
    app.dependency_overrides[get_linear_client_factory] = lambda: (
        lambda key: linear.LinearClient(key, transport=httpx.MockTransport(f.handler))
    )
    app.dependency_overrides[get_linear_rate_limit] = lambda: RateLimiter(100, 3600)
    return f


def finished_run(client: TestClient, edit: bool = False) -> tuple[str, dict[str, str], str, dict]:  # noqa: F811
    workspace_id, token = workspace(client)
    started = start(client, workspace_id, token)
    run_id = started["run_id"]
    passages = [p["chunk_id"] for p in started["passages"]]
    story = step(client, workspace_id, token, run_id, "story", {"passage_ids": passages}).json()
    approved = json.loads(json.dumps(story["story"]))
    sections = []
    if edit:
        approved["title"] = "EDITED TITLE before approving"
        sections = ["story"]
    body = {"story": approved, "edited_sections": sections}
    assert step(client, workspace_id, token, run_id, "priority", body).status_code == 200
    assert (
        step(client, workspace_id, token, run_id, "horizon", {"values": VALUES}).status_code == 200
    )
    assert (
        step(client, workspace_id, token, run_id, "finish", {"horizon": "now"}).status_code == 200
    )
    # O que a confirmacao deve mostrar: a story APROVADA com os trechos mantidos.
    approved["_passages"] = started["passages"]
    return workspace_id, token, run_id, approved


def preview(client: TestClient, workspace_id: str, token: dict, run_id: str):  # noqa: F811
    return client.post(
        url(workspace_id, f"/{run_id}/linear/preview"), json={"team": TEAM}, headers=token
    )


def create(client: TestClient, workspace_id: str, token: dict, run_id: str, body: dict, key=TOKEN):  # noqa: F811
    headers = {**token, **({"X-Linear-Api-Key": key} if key else {})}
    return client.post(url(workspace_id, f"/{run_id}/linear"), json=body, headers=headers)


def test_connect_lists_teams_with_the_users_key(client: TestClient, fake: FakeLinear) -> None:  # noqa: F811
    response = client.post("/api/linear/teams", headers={"X-Linear-Api-Key": TOKEN})
    assert response.status_code == 200, response.text
    assert response.json() == {"teams": [TEAM]}
    assert fake.requests[0].headers["Authorization"] == TOKEN

    missing = client.post("/api/linear/teams")
    assert missing.status_code == 401
    assert missing.json()["detail"] == LINEAR_KEY_REQUIRED_DETAIL
    wrong = client.post("/api/linear/teams", headers={"X-Linear-Api-Key": "sk-ant-nope-123"})
    assert wrong.status_code == 422
    assert wrong.json()["detail"] == LINEAR_KEY_FORMAT_DETAIL
    assert len(fake.requests) == 1


def test_gherkin_confirmation_shows_exactly_what_will_be_created(
    client: TestClient,  # noqa: F811
    fake: FakeLinear,
) -> None:
    workspace_id, token, run_id, approved = finished_run(client, edit=True)

    # When the user clicks "Send to Linear"
    shown = preview(client, workspace_id, token, run_id)
    assert shown.status_code == 200, shown.text
    body = shown.json()
    # Then a confirmation lists team, title, description and labels
    assert body["team"] == TEAM
    assert body["title"] == "EDITED TITLE before approving"
    passages = approved.pop("_passages")
    assert body["description"] == linear.issue_draft(approved, passages).description
    assert "[confirm]" in body["description"]
    assert "## Acceptance criteria" in body["description"]
    assert body["labels"] == ["po-copilot", "user-story"]
    assert body["previous_exports"] == []
    # And no request reaches Linear until the user confirms
    assert fake.requests == []

    not_confirmed = create(
        client,
        workspace_id,
        token,
        run_id,
        {"team_id": TEAM["id"], "draft_hash": body["draft_hash"], "confirmed": False},
    )
    assert not_confirmed.status_code == 422
    other_team = create(
        client,
        workspace_id,
        token,
        run_id,
        {"team_id": "team-2", "draft_hash": body["draft_hash"], "confirmed": True},
    )
    assert other_team.status_code == 409
    assert other_team.json()["detail"] == LINEAR_CHANGED_DETAIL
    assert fake.requests == []

    created = create(
        client,
        workspace_id,
        token,
        run_id,
        {
            "team_id": TEAM["id"],
            "draft_hash": body["draft_hash"],
            "confirmed": True,
            "approved_by": "Kleber",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["identifier"] == "ENG-42"
    assert created.json()["url"] == "https://linear.app/test/issue/ENG-42"
    sent = json.loads(fake.requests[-1].content)["variables"]["input"]
    assert sent["title"] == body["title"]
    assert sent["description"] == body["description"]
    assert sent["teamId"] == TEAM["id"]

    # O link vai para a trilha, com quem confirmou.
    trail = client.get(url(workspace_id, f"/{run_id}/audit"), headers=token).json()
    export = [e for e in trail["entries"] if e["step"] == "export"]
    assert [e["action"] for e in export] == ["approved", "exported"]
    assert export[0]["approver"] == "Kleber"
    assert export[0]["approved_at"] is not None
    assert export[1]["outputs"]["identifier"] == "ENG-42"
    assert export[1]["outputs"]["url"] == "https://linear.app/test/issue/ENG-42"
    assert TOKEN not in json.dumps(trail)

    again = preview(client, workspace_id, token, run_id).json()
    assert [p["identifier"] for p in again["previous_exports"]] == ["ENG-42"]


def test_gherkin_linear_token_never_in_log(
    client: TestClient,  # noqa: F811
    fake: FakeLinear,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    workspace_id, token, run_id, _ = finished_run(client)
    digest = preview(client, workspace_id, token, run_id).json()["draft_hash"]
    body = {"team_id": TEAM["id"], "draft_hash": digest, "confirmed": True}

    # Given a Linear token "lin_api_test123" / When any request using it fails
    cases = [
        ("Team", 401, {"errors": [{"message": f"bad key {TOKEN}"}]}, 401),
        (
            "Team",
            200,
            {"errors": [{"message": "Forbidden", "extensions": {"code": "FORBIDDEN"}}]},
            403,
        ),
        ("Team", 200, {"data": {"team": None}}, 404),
        ("IssueCreate", 500, {}, 502),
    ]
    for operation, status, payload, expected in cases:
        fake.reply = {operation: (status, payload)}
        response = create(client, workspace_id, token, run_id, body)
        assert response.status_code == expected, response.text
        assert TOKEN not in response.text
    fake.reply = {"Teams": (500, {})}
    teams = client.post("/api/linear/teams", headers={"X-Linear-Api-Key": TOKEN})
    assert teams.status_code == 502
    assert TOKEN not in teams.text

    # Then no log line contains "lin_api_test123"
    assert TOKEN not in caplog.text
    assert "linear export failed" in caplog.text
    trail = client.get(url(workspace_id, f"/{run_id}/audit"), headers=token).json()
    assert not [e for e in trail["entries"] if e["step"] == "export"]


def test_only_a_finished_package_can_be_sent(client: TestClient, fake: FakeLinear) -> None:  # noqa: F811
    workspace_id, token = workspace(client)
    run_id = start(client, workspace_id, token)["run_id"]
    response = preview(client, workspace_id, token, run_id)
    assert response.status_code == 409
    assert response.json()["detail"] == LINEAR_NOT_FINISHED_DETAIL
    no_token = client.post(url(workspace_id, f"/{run_id}/linear/preview"), json={"team": TEAM})
    assert no_token.status_code == 404
    missing_key = create(
        client,
        workspace_id,
        token,
        run_id,
        {"team_id": "team-1", "draft_hash": "0" * 64, "confirmed": True},
        key=None,
    )
    assert missing_key.status_code == 401
    assert fake.requests == []
