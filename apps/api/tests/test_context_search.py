"""POST /api/workspaces/{id}/context/search (F7-S4, US-083).

The retrieval-only endpoint behind the read-only MCP server: the closest
passages, never a model call, never the demo quota, never the query in a log.
The first part runs without a database; the second needs TEST_DATABASE_URL and
uses the fake Voyage of the ask tests (vectors by topic). Nothing leaves for
the network.
"""

import logging
import uuid
from collections.abc import Iterator
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import (
    EMBEDDINGS_NOT_CONFIGURED_DETAIL,
    app,
    get_ask_rate_limit,
    get_daily_quota,
    get_database,
    get_document_upload_rate_limit,
    get_embedder,
    get_optional_database,
    get_provider,
    get_rag_min_similarity,
    get_workspace_create_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider
from app.rate_limit import RateLimiter
from tests.voyage_fake import FakeVoyage, fake_embedder, topic_vector

REFUND_DOC = (
    "Refund policy. Customers can ask for a refund within 30 days of delivery. "
    "After that, only store credit is offered."
)
LOGIN_DOC = "Release notes. The login page now remembers the last e-mail used."
QUERY = "What is the refund window?"


class UnusableDatabase:
    def connect(self, **_: object) -> None:
        raise AssertionError("the database must not be used")


# --- without a database --------------------------------------------------------


@pytest.fixture
def bare_client() -> Iterator[TestClient]:
    voyage = FakeVoyage()
    app.dependency_overrides[get_database] = UnusableDatabase
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(voyage)
    app.dependency_overrides[get_ask_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


URL = f"/api/workspaces/{uuid.uuid4()}/context/search"
TOKEN = {"X-Workspace-Token": "some-token"}


def test_search_without_token_is_the_workspace_404(bare_client: TestClient) -> None:
    response = bare_client.post(URL, json={"query": QUERY})
    assert response.status_code == 404
    assert response.json() == {"detail": "Workspace not found."}


@pytest.mark.parametrize(
    "body",
    [
        {"query": "hi"},
        {"query": "x" * 501},
        {"query": QUERY, "limit": 0},
        {"query": QUERY, "limit": 11},
        {"query": QUERY, "extra": True},
    ],
)
def test_body_is_checked_before_anything(bare_client: TestClient, body: dict) -> None:
    assert bare_client.post(URL, json=body, headers=TOKEN).status_code == 422


def test_search_without_embeddings_key_is_503(bare_client: TestClient) -> None:
    app.dependency_overrides[get_embedder] = lambda: None
    response = bare_client.post(URL, json={"query": QUERY}, headers=TOKEN)
    assert response.status_code == 503
    assert response.json()["detail"] == EMBEDDINGS_NOT_CONFIGURED_DETAIL


def test_search_is_rate_limited_with_the_questions(bare_client: TestClient) -> None:
    app.dependency_overrides[get_ask_rate_limit] = lambda: RateLimiter(0, 3600)
    response = bare_client.post(URL, json={"query": QUERY}, headers=TOKEN)
    assert response.status_code == 429


# --- with a database -----------------------------------------------------------


class Fixtures:
    def __init__(self) -> None:
        self.voyage = FakeVoyage()
        self.voyage.embed = topic_vector
        self.provider = create_autospec(AnthropicProvider, instance=True)
        self.quota = RateLimiter(20, 24 * 3600)


@pytest.fixture
def env(pg: Database) -> Iterator[Fixtures]:
    f = Fixtures()
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_document_upload_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_ask_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(f.voyage)
    app.dependency_overrides[get_provider] = lambda: f.provider
    app.dependency_overrides[get_daily_quota] = lambda: f.quota
    app.dependency_overrides[get_rag_min_similarity] = lambda: 0.35
    yield f
    app.dependency_overrides.clear()


@pytest.fixture
def client(env: Fixtures) -> TestClient:
    return TestClient(app)


def create(client: TestClient) -> tuple[str, dict[str, str]]:
    body = client.post("/api/workspaces").json()
    return body["workspace_id"], {"X-Workspace-Token": body["workspace_token"]}


def add(client: TestClient, workspace_id: str, token: dict, title: str, text: str) -> str:
    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": title, "text": text},
        headers=token,
    )
    assert response.status_code == 201, response.text
    return response.json()["document_id"]


def search(client: TestClient, workspace_id: str, token: dict, **body: object):
    return client.post(
        f"/api/workspaces/{workspace_id}/context/search",
        json={"query": QUERY, **body},
        headers=token,
    )


def test_returns_the_closest_passages_without_any_model_call(
    client: TestClient, env: Fixtures, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    refund_id = add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    add(client, workspace_id, token, "Release notes", LOGIN_DOC)

    with caplog.at_level(logging.INFO):
        response = search(client, workspace_id, token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["model"] is None
    assert body["threshold"] == 0.35
    assert body["retrieval"] == "semantic"
    first, last = body["passages"][0], body["passages"][-1]
    assert first["document_id"] == refund_id
    assert first["document_title"] == "Refund policy"
    assert "refund within 30 days" in first["text"]
    assert first["above_threshold"] is True
    assert last["above_threshold"] is False and last["similarity"] < 0.35
    # The query was embedded as a query; no model, no quota.
    assert env.voyage.requests[-1]["input_type"] == "query"
    env.provider.complete.assert_not_called()
    assert env.quota.remaining("all-visitors") == 20
    # The log has numbers, never the query nor the passages.
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "context searched" in logged and "model_called=False" in logged
    assert QUERY not in logged
    assert "30 days" not in logged


def test_limit_caps_the_passages(client: TestClient, env: Fixtures) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    add(client, workspace_id, token, "Release notes", LOGIN_DOC)

    body = search(client, workspace_id, token, limit=1).json()

    assert len(body["passages"]) == 1


def test_workspace_without_documents_returns_nothing_without_embedding(
    client: TestClient, env: Fixtures
) -> None:
    workspace_id, token = create(client)

    body = search(client, workspace_id, token).json()

    assert body["passages"] == []
    assert env.voyage.requests == []


def test_wrong_token_is_404_and_embeds_nothing(client: TestClient, env: Fixtures) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    calls = len(env.voyage.requests)

    response = search(client, workspace_id, {"X-Workspace-Token": "wrong"})

    assert response.status_code == 404
    assert len(env.voyage.requests) == calls


def test_other_workspace_documents_are_never_returned(client: TestClient, env: Fixtures) -> None:
    other_id, other_token = create(client)
    add(client, other_id, other_token, "Refund policy", REFUND_DOC)
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Release notes", LOGIN_DOC)

    body = search(client, workspace_id, token).json()

    assert [p["document_title"] for p in body["passages"]] == ["Release notes"]
