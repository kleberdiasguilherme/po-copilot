"""O fluxo "Pacote de refinamento" com banco (F7-S1, US-080).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. A Voyage e o modelo sao falsos: nada sai para a rede.
"""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app import backlog_suggest
from app.db import Database
from app.main import (
    DAILY_QUOTA_KEY,
    WORKFLOW_CALL_CAP_DETAIL,
    WORKFLOW_FINISHED_DETAIL,
    WORKFLOW_MODE_BYOK_DETAIL,
    WORKFLOW_ORDER_DETAIL,
    WORKFLOW_UNKNOWN_PASSAGE_DETAIL,
    app,
    get_ask_rate_limit,
    get_backlog_write_rate_limit,
    get_byok_provider_factory,
    get_byok_rate_limit,
    get_daily_quota,
    get_embedder,
    get_optional_database,
    get_provider,
    get_rag_min_similarity,
    get_rate_limit,
    get_workspace_create_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.rate_limit import RateLimiter
from tests.voyage_fake import FakeVoyage, fake_embedder, topic_vector

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"
DESCRIPTION = "Customers wait weeks for a refund after cancelling and open tickets about it."
REFUND_DOC = (
    "Refund policy. Customers can ask for a refund within 30 days of delivery. "
    "Support analysis: refund questions are 30% of all tickets."
)
LOGIN_DOC = "Release notes. The login page now supports two factor codes."
USER_KEY = "sk-ant-workflow-test-123"
SUGGESTION = {
    "reach_reason": "Refund questions are 30% of tickets.",
    "reach": 800,
    "impact_reason": "Customers are blocked while they wait.",
    "impact": "high",
    "confidence_reason": "One internal analysis backs it.",
    "confidence": 80,
}


def reply(**kwargs: Any) -> Completion:
    """O modelo falso: a sugestao de valores ou a story, pelo schema pedido."""
    if kwargs["output_schema"] == backlog_suggest.SUGGEST_SCHEMA:
        text = json.dumps(SUGGESTION)
    else:
        text = FIXTURE.read_text(encoding="utf-8")
    return Completion(
        text=text,
        model="claude-haiku-5-5",
        input_tokens=1000,
        output_tokens=500,
        latency_ms=900,
        stop_reason="end_turn",
    )


class Env:
    def __init__(self) -> None:
        self.voyage = FakeVoyage()
        self.voyage.embed = topic_vector
        self.provider = create_autospec(AnthropicProvider, instance=True)
        self.provider.complete.side_effect = reply
        self.rate_limit = RateLimiter(10, 3600)
        self.quota = RateLimiter(20, 24 * 3600)
        self.byok_keys: list[str] = []

    def byok_factory(self, key: str, model: str) -> AnthropicProvider:
        self.byok_keys.append(key)
        return self.provider

    def messages(self) -> list[str]:
        return [c.kwargs["messages"][0]["content"] for c in self.provider.complete.call_args_list]


@pytest.fixture
def env(pg: Database) -> Iterator[Env]:
    e = Env()
    app.dependency_overrides.update(
        {
            get_optional_database: lambda: pg,
            get_workspace_create_rate_limit: lambda: RateLimiter(100, 3600),
            get_ask_rate_limit: lambda: RateLimiter(100, 3600),
            get_backlog_write_rate_limit: lambda: RateLimiter(1000, 3600),
            get_embedder: lambda: fake_embedder(e.voyage),
            get_provider: lambda: e.provider,
            get_rate_limit: lambda: e.rate_limit,
            get_daily_quota: lambda: e.quota,
            get_byok_rate_limit: lambda: RateLimiter(100, 3600),
            get_byok_provider_factory: lambda: e.byok_factory,
            get_rag_min_similarity: lambda: 0.35,
        }
    )
    yield e
    app.dependency_overrides.clear()


@pytest.fixture
def client(env: Env) -> TestClient:
    return TestClient(app)


def workspace(client: TestClient) -> tuple[str, dict[str, str]]:
    body = client.post("/api/workspaces").json()
    workspace_id, token = body["workspace_id"], {"X-Workspace-Token": body["workspace_token"]}
    for title, text in (("Refund policy", REFUND_DOC), ("Release notes", LOGIN_DOC)):
        response = client.post(
            f"/api/workspaces/{workspace_id}/documents",
            json={"title": title, "text": text},
            headers=token,
        )
        assert response.status_code == 201, response.text
    return workspace_id, token


def url(workspace_id: str, rest: str = "") -> str:
    return f"/api/workspaces/{workspace_id}/workflows{rest}"


def start(client: TestClient, workspace_id: str, headers: dict[str, str], **body: Any) -> dict:
    response = client.post(
        url(workspace_id), json={"description": DESCRIPTION, **body}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def step(
    client: TestClient, workspace_id: str, headers: dict[str, str], run_id: str, name: str, body
):
    return client.post(url(workspace_id, f"/{run_id}/{name}"), json=body, headers=headers)


VALUES = {"reach": 800, "impact": 2, "confidence": 80, "effort": 3}


def test_gherkin_next_step_uses_the_approved_version(
    client: TestClient, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    workspace_id, token = workspace(client)

    # Passo 1: o contexto, sem chamar o modelo.
    started = start(client, workspace_id, token)
    run_id = started["run_id"]
    assert started["searched"] is True
    assert [p["document_title"] for p in started["passages"]] == ["Refund policy"]
    assert started["usage"]["model_calls"] == 0
    assert env.provider.complete.call_count == 0

    # Passo 2: aprova o contexto inteiro e gera a story.
    story_step = step(
        client,
        workspace_id,
        token,
        run_id,
        "story",
        {"passage_ids": [p["chunk_id"] for p in started["passages"]]},
    )
    assert story_step.status_code == 200, story_step.text
    generated = story_step.json()
    assert '<source id="S1"' in env.messages()[0]
    assert generated["usage"]["model_calls"] == 1
    assert generated["usage"]["input_tokens"] == 1000

    # Given the workflow generated a story / When the user edits two criteria and approves
    edited = json.loads(json.dumps(generated["story"]))
    edited["acceptance_criteria"][0]["then"] = ["the customer sees EDITED-CRITERION-ONE"]
    edited["acceptance_criteria"][1]["when"] = ["the customer types EDITED-CRITERION-TWO"]
    priority = step(
        client,
        workspace_id,
        token,
        run_id,
        "priority",
        {"story": edited, "edited_sections": ["acceptance_criteria"]},
    )
    assert priority.status_code == 200, priority.text

    # Then the prioritization step receives the edited story, not the generated one
    sent = env.messages()[1]
    assert "EDITED-CRITERION-ONE" in sent
    assert "EDITED-CRITERION-TWO" in sent
    original_then = generated["story"]["acceptance_criteria"][0]["then"][0]
    assert original_then not in sent
    assert "Document: Refund policy" in sent
    body = priority.json()
    assert body["impact"] == {
        "value": 2.0,
        "reason": "Customers are blocked while they wait.",
        "valid": True,
    }
    assert body["usage"]["model_calls"] == 2
    assert body["usage"]["estimated_cost_usd"] > 0

    # Passo 4: aprova os valores (Effort do usuario) e recebe o horizonte, sem modelo.
    horizon = step(
        client,
        workspace_id,
        token,
        run_id,
        "horizon",
        {"values": VALUES, "edited_fields": ["effort"]},
    )
    assert horizon.status_code == 200, horizon.text
    assert horizon.json()["horizon"] == "now"
    assert env.provider.complete.call_count == 2

    # Aprova o horizonte: a story editada e o item ficam no workspace.
    finished = step(client, workspace_id, token, run_id, "finish", {"horizon": "next"})
    assert finished.status_code == 200, finished.text
    item = finished.json()["item"]
    assert (item["reach"], item["impact"], item["confidence"], item["effort"]) == (800, 2, 80, 3)
    assert item["horizon"] == "next"
    assert item["provenance"]["reach"] == "human"
    assert item["story"]["generation_id"] == generated["generation_id"]
    assert item["story_linked"] is True

    saved = client.get(f"/api/workspaces/{workspace_id}/stories", headers=token).json()
    assert len(saved["stories"]) == 1
    stored = saved["stories"][0]
    assert stored["story"]["acceptance_criteria"][0]["then"] == [
        "the customer sees EDITED-CRITERION-ONE"
    ]
    assert stored["edited_sections"] == ["acceptance_criteria"]
    assert stored["sources"][0]["document_title"] == "Refund policy"
    assert [v["author"] for v in stored["versions"]] == ["user"]

    # O run acabou: nada roda de novo.
    again = step(client, workspace_id, token, run_id, "finish", {"horizon": "now"})
    assert again.status_code == 409
    assert again.json()["detail"] == WORKFLOW_FINISHED_DETAIL

    # O log leva ids, contagens e custo, nunca o texto do visitante.
    logged = caplog.text
    assert "workflow step=finish" in logged
    assert DESCRIPTION not in logged
    assert "EDITED-CRITERION-ONE" not in logged


def test_gherkin_nothing_advances_without_approval(client: TestClient, env: Env) -> None:
    workspace_id, token = workspace(client)
    # Given the context step finished
    run_id = start(client, workspace_id, token)["run_id"]
    story = json.loads(FIXTURE.read_text(encoding="utf-8"))

    # Then the story step does not start until the user approves or edits the context:
    # every later step is refused, and no model is called.
    for name, body in (
        ("priority", {"story": story}),
        ("horizon", {"values": VALUES}),
        ("finish", {"horizon": "now"}),
    ):
        response = step(client, workspace_id, token, run_id, name, body)
        assert response.status_code == 409, name
        assert response.json()["detail"] == WORKFLOW_ORDER_DETAIL
    # A passage the context step never showed cannot be approved.
    bad = step(
        client,
        workspace_id,
        token,
        run_id,
        "story",
        {"passage_ids": ["00000000-0000-0000-0000-000000000001"]},
    )
    assert bad.status_code == 422
    assert bad.json()["detail"] == WORKFLOW_UNKNOWN_PASSAGE_DETAIL
    assert env.provider.complete.call_count == 0
    assert env.quota.remaining(DAILY_QUOTA_KEY) == 20


def test_discarded_context_generates_from_the_description_only(
    client: TestClient, env: Env
) -> None:
    workspace_id, token = workspace(client)
    run_id = start(client, workspace_id, token)["run_id"]

    response = step(client, workspace_id, token, run_id, "story", {"passage_ids": []})

    assert response.status_code == 200, response.text
    assert response.json()["sources"] == []
    assert "<source" not in env.messages()[0]


def test_without_documents_the_context_step_does_not_search(client: TestClient, env: Env) -> None:
    workspace_id, token = workspace(client)
    started = start(client, workspace_id, token, use_documents=False)
    assert started["searched"] is False
    assert started["passages"] == []
    assert env.voyage.requests[-1]["input_type"] == "document"  # so a ingestao


def test_gherkin_one_workflow_is_one_demo_generation_with_a_call_cap(
    client: TestClient, env: Env
) -> None:
    workspace_id, token = workspace(client)
    run_id = start(client, workspace_id, token)["run_id"]

    # Gerar a story de novo e permitido, ate o teto de chamadas.
    for n in range(1, 5):
        response = step(client, workspace_id, token, run_id, "story", {"passage_ids": []})
        assert response.status_code == 200, response.text
        assert response.json()["usage"]["model_calls"] == n
        assert response.json()["usage"]["counted_in_demo_quota"] is True

    fifth = step(client, workspace_id, token, run_id, "story", {"passage_ids": []})

    assert fifth.status_code == 429
    assert fifth.json()["detail"] == WORKFLOW_CALL_CAP_DETAIL
    assert env.provider.complete.call_count == 4
    # 4 chamadas ao modelo, 1 geracao do demo: na cota do dia e no limite do IP.
    assert env.quota.remaining(DAILY_QUOTA_KEY) == 19
    assert env.rate_limit.remaining("testclient") == 9


def test_byok_workflow_needs_the_key_and_leaves_the_demo_quota_alone(
    client: TestClient, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    workspace_id, token = workspace(client)
    with_key = {**token, "X-User-Api-Key": USER_KEY}
    started = start(client, workspace_id, with_key)
    assert started["usage"]["mode"] == "byok"
    run_id = started["run_id"]

    without = step(client, workspace_id, token, run_id, "story", {"passage_ids": []})
    assert without.status_code == 409
    assert without.json()["detail"] == WORKFLOW_MODE_BYOK_DETAIL

    response = step(client, workspace_id, with_key, run_id, "story", {"passage_ids": []})

    assert response.status_code == 200, response.text
    assert response.json()["usage"]["counted_in_demo_quota"] is False
    assert env.byok_keys == [USER_KEY]
    assert env.quota.remaining(DAILY_QUOTA_KEY) == 20
    assert USER_KEY not in caplog.text


def test_gherkin_completed_workflow_is_auditable(
    client: TestClient, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    workspace_id, token = workspace(client)
    # Given a completed workflow: context kept, two criteria edited, Effort and
    # Reach changed, and the horizon moved from the suggestion.
    started = start(client, workspace_id, token)
    run_id = started["run_id"]
    kept = [p["chunk_id"] for p in started["passages"]]
    generated = step(
        client, workspace_id, token, run_id, "story", {"passage_ids": kept, "approved_by": "Ana"}
    ).json()
    edited = json.loads(json.dumps(generated["story"]))
    edited["acceptance_criteria"][0]["then"] = ["the customer sees EDITED-CRITERION-ONE"]
    priority = step(
        client,
        workspace_id,
        token,
        run_id,
        "priority",
        {"story": edited, "edited_sections": ["acceptance_criteria"], "approved_by": "Ana"},
    )
    assert priority.status_code == 200, priority.text
    horizon = step(
        client,
        workspace_id,
        token,
        run_id,
        "horizon",
        {"values": {**VALUES, "reach": 500}, "edited_fields": ["reach", "effort"]},
    )
    assert horizon.status_code == 200, horizon.text
    finished = step(client, workspace_id, token, run_id, "finish", {"horizon": "later"})
    assert finished.status_code == 200, finished.text

    # When the user opens its audit trail
    listed = client.get(url(workspace_id), headers=token)
    assert listed.status_code == 200, listed.text
    [summary] = listed.json()["runs"]
    assert summary["run_id"] == run_id
    assert summary["stage"] == "done"
    assert summary["events"] == 9
    response = client.get(url(workspace_id, f"/{run_id}/audit"), headers=token)
    assert response.status_code == 200, response.text
    trail = response.json()

    # Then each step shows sources, model, cost, approver and edits made before approval
    events = [(e["step"], e["action"]) for e in trail["entries"]]
    assert events == [
        ("context", "found"),
        ("context", "approved"),
        ("story", "generated"),
        ("story", "edited"),
        ("priority", "suggested"),
        ("priority", "edited"),
        ("horizon", "suggested"),
        ("horizon", "edited"),
        ("package", "saved"),
    ]
    by_event = {(e["step"], e["action"]): e for e in trail["entries"]}

    found = by_event[("context", "found")]
    assert [s["document_title"] for s in found["sources"]] == ["Refund policy"]
    assert found["sources"][0]["chunk_id"] == kept[0]
    assert "30% of all tickets" in found["sources"][0]["text"]
    assert found["model"] is None and found["approver"] is None

    story_generated = by_event[("story", "generated")]
    assert story_generated["model"] == "claude-haiku-5-5"
    assert (story_generated["input_tokens"], story_generated["output_tokens"]) == (1000, 500)
    assert story_generated["estimated_cost_usd"] > 0
    assert story_generated["outputs"]["generation_id"] == generated["generation_id"]
    assert [s["chunk_id"] for s in story_generated["sources"]] == kept
    priority_suggested = by_event[("priority", "suggested")]
    assert priority_suggested["model"] == "claude-haiku-5-5"
    assert priority_suggested["outputs"]["suggested"]["reach"] == 800

    # Approvals: who, when and what changed. The name given is kept; without
    # one, the anonymous workspace.
    approvals = [e for e in trail["entries"] if e["approver"] is not None]
    assert [e["approver"] for e in approvals] == [
        "Ana",
        "Ana",
        "Anonymous (this workspace)",
        "Anonymous (this workspace)",
    ]
    assert all(e["approved_at"] for e in approvals)
    assert by_event[("story", "edited")]["edits"] == {"sections": ["acceptance_criteria"]}
    assert by_event[("priority", "edited")]["edits"] == {
        "fields": {
            "reach": {"suggested": 800.0, "approved": 500.0},
            "effort": {"suggested": None, "approved": 3.0},
        }
    }
    suggested_horizon = by_event[("horizon", "suggested")]["outputs"]["horizon"]
    assert by_event[("horizon", "edited")]["edits"] == {"from": suggested_horizon, "to": "later"}
    saved = by_event[("package", "saved")]
    assert saved["outputs"]["item_id"] == finished.json()["item"]["item_id"]

    # The story edit, before (generated) and after (approved).
    [change] = trail["story_changes"]
    assert change["section"] == "acceptance_criteria"
    assert "EDITED-CRITERION-ONE" in change["after"]
    assert "EDITED-CRITERION-ONE" not in change["before"]
    run = trail["run"]
    assert run["model_calls"] == 2
    assert run["estimated_cost_usd"] == pytest.approx(
        story_generated["estimated_cost_usd"] + priority_suggested["estimated_cost_usd"]
    )

    # The trail keeps ids and numbers, never the visitor's text, and the app
    # log never sees the approver's name.
    assert "Ana" not in caplog.text
    assert DESCRIPTION not in json.dumps([e["inputs"] for e in trail["entries"]])


def test_discarded_steps_are_audited_with_what_was_removed(client: TestClient, env: Env) -> None:
    workspace_id, token = workspace(client)
    started = start(client, workspace_id, token)
    run_id = started["run_id"]

    step(client, workspace_id, token, run_id, "story", {"passage_ids": []})

    trail = client.get(url(workspace_id, f"/{run_id}/audit"), headers=token).json()
    discarded = trail["entries"][1]
    assert (discarded["step"], discarded["action"]) == ("context", "discarded")
    assert discarded["sources"] == []
    assert discarded["edits"]["removed_passage_ids"] == [p["chunk_id"] for p in started["passages"]]
    assert trail["story_changes"] == []


def test_audit_routes_need_the_workspace_token(client: TestClient) -> None:
    workspace_id, token = workspace(client)
    run_id = start(client, workspace_id, token)["run_id"]

    assert client.get(url(workspace_id)).status_code == 404
    assert client.get(url(workspace_id, f"/{run_id}/audit")).status_code == 404
    wrong = {"X-Workspace-Token": "wrong"}
    assert client.get(url(workspace_id, f"/{run_id}/audit"), headers=wrong).status_code == 404
    other_id, other_token = workspace(client)
    response = client.get(url(other_id, f"/{run_id}/audit"), headers=other_token)
    assert response.status_code == 404
    assert client.get(url(other_id), headers=other_token).json() == {"runs": []}


def test_workflow_routes_need_the_workspace_token(client: TestClient) -> None:
    workspace_id, token = workspace(client)
    run_id = start(client, workspace_id, token)["run_id"]

    assert client.post(url(workspace_id), json={"description": DESCRIPTION}).status_code == 404
    wrong = {"X-Workspace-Token": "wrong"}
    response = step(client, workspace_id, wrong, run_id, "story", {"passage_ids": []})
    assert response.status_code == 404
    other_id, other_token = workspace(client)
    response = step(client, other_id, other_token, run_id, "story", {"passage_ids": []})
    assert response.status_code == 404
