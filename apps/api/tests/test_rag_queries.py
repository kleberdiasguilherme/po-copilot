"""F1-S5: registro das perguntas (US-053), voto, remover e reindexar (US-052).

A primeira parte roda sem banco. A segunda precisa de TEST_DATABASE_URL (na CI,
o container pgvector), com a Voyage e o modelo falsos de test_ask: nada sai
para a rede.
"""

import logging
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import workspaces
from app.chunking import chunk_text
from app.db import Database
from app.main import (
    DOCUMENT_NOT_REBUILDABLE_DETAIL,
    EMBEDDINGS_UNAVAILABLE_DETAIL,
    QUERY_NOT_FOUND_DETAIL,
    app,
    get_database,
    get_embedder,
    get_query_vote_rate_limit,
)
from app.rate_limit import RateLimiter
from tests.test_ask import (  # noqa: F401 (fixtures)
    LOGIN_DOC,
    QUESTION,
    REFUND_DOC,
    Fixtures,
    UnusableDatabase,
    add,
    ask,
    client,
    create,
    env,
)
from tests.voyage_fake import FakeVoyage, fake_embedder

# Um documento com varios trechos: a reindexacao tem o que remontar.
LONG_REFUND_DOC = "\n\n".join(
    f"Refund rule {i}. Customers can ask for a refund within 30 days of delivery, "
    "provided the item is unused and in its original packaging. " * 6
    for i in range(1, 9)
)


# --- sem banco ---------------------------------------------------------------


@pytest.fixture
def bare_client() -> Iterator[TestClient]:
    app.dependency_overrides[get_database] = UnusableDatabase
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(FakeVoyage())
    app.dependency_overrides[get_query_vote_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_vote_and_reindex_without_token_are_the_workspace_404(bare_client: TestClient) -> None:
    workspace, item = uuid.uuid4(), uuid.uuid4()
    vote = bare_client.put(
        f"/api/workspaces/{workspace}/queries/{item}/vote", json={"vote": "useful"}
    )
    reindex = bare_client.post(f"/api/workspaces/{workspace}/documents/{item}/reindex")
    assert vote.status_code == 404
    assert reindex.status_code == 404
    assert reindex.json() == {"detail": "Workspace not found."}


@pytest.mark.parametrize("body", [{"vote": "great"}, {}, {"vote": "useful", "question": "x"}])
def test_vote_body_is_checked_before_the_database(bare_client: TestClient, body: dict) -> None:
    response = bare_client.put(
        f"/api/workspaces/{uuid.uuid4()}/queries/{uuid.uuid4()}/vote",
        json=body,
        headers={"X-Workspace-Token": "t"},
    )
    assert response.status_code == 422


def test_reindex_without_embeddings_key_is_503(bare_client: TestClient) -> None:
    app.dependency_overrides[get_embedder] = lambda: None
    response = bare_client.post(
        f"/api/workspaces/{uuid.uuid4()}/documents/{uuid.uuid4()}/reindex",
        headers={"X-Workspace-Token": "t"},
    )
    assert response.status_code == 503


def test_stored_document_rebuilds_and_checks_the_original_text() -> None:
    import hashlib

    digest = hashlib.sha256(LONG_REFUND_DOC.encode()).hexdigest()
    chunks = chunk_text(LONG_REFUND_DOC)
    assert len(chunks) > 1
    stored = workspaces.StoredDocument(uuid.uuid4(), "Refund", digest, chunks)
    assert stored.text == LONG_REFUND_DOC
    assert stored.intact
    tampered = workspaces.StoredDocument(uuid.uuid4(), "Refund", "0" * 64, chunks)
    assert not tampered.intact


# --- com banco: rag_queries (US-053) ----------------------------------------


@pytest.fixture
def vote_limit(env: Fixtures) -> None:  # noqa: F811
    app.dependency_overrides[get_query_vote_rate_limit] = lambda: RateLimiter(100, 3600)


def query_row(pg: Database, query_id: str) -> dict:
    with pg.connect() as conn:
        cur = conn.execute(
            "SELECT workspace_id, question, chunk_ids, model, mode, input_tokens, output_tokens,"
            " latency_ms, estimated_cost_usd, not_found, not_found_reason, citations_removed,"
            " top_similarity, vote FROM rag_queries WHERE id = %s",
            (query_id,),
        )
        row = cur.fetchone()
        assert row is not None
        names = [d.name for d in cur.description]
    return dict(zip(names, row, strict=True))


def test_answered_question_is_recorded(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
    caplog: pytest.LogCaptureFixture,
) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    add(client, workspace_id, token, "Release notes", LOGIN_DOC)

    with caplog.at_level(logging.INFO):
        body = ask(client, workspace_id, token).json()

    row = query_row(pg, body["query_id"])
    assert str(row["workspace_id"]) == workspace_id
    assert row["question"] == QUESTION
    # So o trecho que foi ao modelo (o de reembolso), nao o top-k inteiro.
    [cited] = body["citations"]
    assert [str(c) for c in row["chunk_ids"]] == [cited["chunk_id"]]
    assert row["model"] == "claude-haiku-5-5"
    assert row["mode"] == "demo"
    assert (row["input_tokens"], row["output_tokens"]) == (900, 120)
    assert row["latency_ms"] >= 0
    assert float(row["estimated_cost_usd"]) == pytest.approx(0.00015)
    assert row["not_found"] is False
    assert row["not_found_reason"] is None
    assert row["citations_removed"] == 0
    assert row["top_similarity"] > 0.9
    assert row["vote"] is None
    # A pergunta fica na tabela, nunca no log.
    assert QUESTION not in caplog.text


def test_question_below_threshold_is_recorded_without_a_model(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)

    body = ask(client, workspace_id, token, question="How much does the Pro pricing cost?").json()

    row = query_row(pg, body["query_id"])
    assert row["not_found"] is True
    assert row["not_found_reason"] == "below_threshold"
    assert row["model"] is None and row["mode"] is None
    assert row["input_tokens"] is None
    assert float(row["estimated_cost_usd"]) == 0
    # Sem modelo, os ids sao os "closest, not sufficient".
    assert [str(c) for c in row["chunk_ids"]] == [p["chunk_id"] for p in body["passages"]]
    assert row["top_similarity"] < 0.35


def test_own_key_question_is_recorded_without_the_key(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)

    body = ask(client, workspace_id, token, **{"X-User-Api-Key": "sk-ant-secret-999"}).json()

    row = query_row(pg, body["query_id"])
    assert row["mode"] == "byok"
    assert "sk-ant" not in repr(row)
    with pg.connect() as conn:
        found = conn.execute(
            "SELECT count(*) FROM rag_queries WHERE rag_queries::text LIKE '%sk-ant%'"
        ).fetchone()
    assert found == (0,)


def test_vote_is_stored_and_a_second_vote_replaces_it(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
    vote_limit: None,
) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    query_id = ask(client, workspace_id, token).json()["query_id"]
    url = f"/api/workspaces/{workspace_id}/queries/{query_id}/vote"

    assert client.put(url, json={"vote": "useful"}, headers=token).status_code == 204
    assert query_row(pg, query_id)["vote"] == "useful"
    assert client.put(url, json={"vote": "not_useful"}, headers=token).status_code == 204
    assert query_row(pg, query_id)["vote"] == "not_useful"


def test_vote_needs_the_right_workspace(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
    vote_limit: None,
) -> None:
    other_id, other_token = create(client)
    add(client, other_id, other_token, "Refund policy", REFUND_DOC)
    other_query = ask(client, other_id, other_token).json()["query_id"]
    workspace_id, token = create(client)

    wrong_token = client.put(
        f"/api/workspaces/{other_id}/queries/{other_query}/vote",
        json={"vote": "useful"},
        headers={"X-Workspace-Token": "wrong"},
    )
    other_workspace = client.put(
        f"/api/workspaces/{workspace_id}/queries/{other_query}/vote",
        json={"vote": "useful"},
        headers=token,
    )

    assert wrong_token.status_code == 404
    assert wrong_token.json() == {"detail": "Workspace not found."}
    assert other_workspace.status_code == 404
    assert other_workspace.json() == {"detail": QUERY_NOT_FOUND_DETAIL}
    assert query_row(pg, other_query)["vote"] is None


def test_questions_go_with_the_workspace(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    ask(client, workspace_id, token)

    assert client.delete(f"/api/workspaces/{workspace_id}", headers=token).status_code == 204

    with pg.connect() as conn:
        row = conn.execute(
            "SELECT count(*) FROM rag_queries WHERE workspace_id = %s", (workspace_id,)
        ).fetchone()
    assert row == (0,)


# --- com banco: remover e reindexar (US-052) --------------------------------


def test_removed_document_is_no_longer_cited(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
) -> None:
    """Gherkin US-052: a pergunta que citava o documento A, depois de A ser
    removido, nao aponta mais para A."""
    workspace_id, token = create(client)
    doc_a = add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    add(client, workspace_id, token, "Release notes", LOGIN_DOC)

    before = ask(client, workspace_id, token).json()
    assert [c["document_id"] for c in before["citations"]] == [doc_a]

    client.delete(f"/api/workspaces/{workspace_id}/documents/{doc_a}", headers=token)
    after = ask(client, workspace_id, token).json()

    assert after["not_found"] is True
    assert all(c["document_id"] != doc_a for c in after["citations"])
    assert all(p["document_id"] != doc_a for p in after["passages"])
    # O modelo so foi chamado na primeira vez.
    assert env.provider.complete.call_count == 1


def chunks_of(pg: Database, document_id: str) -> list[tuple]:
    with pg.connect() as conn:
        return conn.execute(
            "SELECT id, position, text, char_start, char_end, source_title,"
            " embedding IS NOT NULL FROM chunks WHERE document_id = %s ORDER BY position",
            (document_id,),
        ).fetchall()


def test_reindex_rebuilds_chunks_and_embeddings(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
    caplog: pytest.LogCaptureFixture,
) -> None:
    workspace_id, token = create(client)
    doc = add(client, workspace_id, token, "Refund policy", LONG_REFUND_DOC)
    before = chunks_of(pg, doc)
    assert len(before) > 1
    requests_before = len(env.voyage.requests)

    with caplog.at_level(logging.INFO):
        response = client.post(
            f"/api/workspaces/{workspace_id}/documents/{doc}/reindex", headers=token
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"] == doc
    assert body["chunk_count"] == len(before)
    assert body["embedding_model"] == "voyage-4-lite"
    assert body["embedding_tokens"] > 0
    after = chunks_of(pg, doc)
    # Trechos novos (ids novos), mesmo texto, mesmas posicoes, com vetor.
    assert {r[0] for r in after}.isdisjoint({r[0] for r in before})
    assert [r[1:] for r in after] == [r[1:] for r in before]
    # A Voyage recebeu os trechos como documento.
    new_requests = env.voyage.requests[requests_before:]
    assert new_requests and all(r["input_type"] == "document" for r in new_requests)
    assert "document reindexed" in caplog.text
    assert "Refund rule" not in caplog.text
    # E a pergunta continua respondida, citando o documento.
    answer = ask(client, workspace_id, token).json()
    assert answer["citations"][0]["document_id"] == doc


def test_reindex_failure_keeps_the_old_chunks(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
) -> None:
    workspace_id, token = create(client)
    doc = add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    before = chunks_of(pg, doc)
    env.voyage.failures = [(401, {})]

    response = client.post(f"/api/workspaces/{workspace_id}/documents/{doc}/reindex", headers=token)

    assert response.status_code == 503
    assert response.json()["detail"] == EMBEDDINGS_UNAVAILABLE_DETAIL
    assert chunks_of(pg, doc) == before


def test_reindex_refuses_a_document_that_does_not_rebuild(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
) -> None:
    workspace_id, token = create(client)
    doc = add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    with pg.connect() as conn:
        conn.execute("UPDATE chunks SET text = 'tampered' WHERE document_id = %s", (doc,))
    calls = len(env.voyage.requests)

    response = client.post(f"/api/workspaces/{workspace_id}/documents/{doc}/reindex", headers=token)

    assert response.status_code == 409
    assert response.json()["detail"] == DOCUMENT_NOT_REBUILDABLE_DETAIL
    assert len(env.voyage.requests) == calls


def test_reindex_of_another_workspace_document_is_404(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
) -> None:
    other_id, other_token = create(client)
    other_doc = add(client, other_id, other_token, "Refund policy", REFUND_DOC)
    workspace_id, token = create(client)
    calls = len(env.voyage.requests)

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents/{other_doc}/reindex", headers=token
    )
    wrong_token = client.post(
        f"/api/workspaces/{other_id}/documents/{other_doc}/reindex",
        headers={"X-Workspace-Token": "wrong"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found."
    assert wrong_token.status_code == 404
    assert wrong_token.json()["detail"] == "Workspace not found."
    assert len(env.voyage.requests) == calls
