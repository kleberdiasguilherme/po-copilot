"""Ingestao com Postgres + pgvector (US-050).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector/pgvector:pg18); sem
ela, sao pulados. A Voyage e falsa: nenhum teste chama a de verdade.
"""

import logging
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import workspaces
from app.chunking import Chunk, rebuild_text
from app.db import Database
from app.main import (
    EMBEDDINGS_UNAVAILABLE_DETAIL,
    WORKSPACE_FULL_DETAIL,
    app,
    get_document_upload_rate_limit,
    get_embedder,
    get_optional_database,
    get_workspace_create_rate_limit,
)
from app.rate_limit import RateLimiter
from tests.voyage_fake import KEY, FakeVoyage, fake_embedder

LONG_TEXT = "\n\n".join(
    f"Section {i}. The refund window for plan {i} is {i + 10} days after delivery. "
    "Customers ask support through the help center and get an answer within two days. " * 4
    for i in range(40)
)


@pytest.fixture
def voyage() -> FakeVoyage:
    return FakeVoyage()


@pytest.fixture
def client(pg: Database, voyage: FakeVoyage) -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_document_upload_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(voyage)
    yield TestClient(app)
    app.dependency_overrides.clear()


def create(client: TestClient) -> tuple[str, dict[str, str]]:
    body = client.post("/api/workspaces").json()
    return body["workspace_id"], {"X-Workspace-Token": body["workspace_token"]}


def stored_chunks(pg: Database, document_id: str) -> list[tuple]:
    with pg.connect() as conn:
        return conn.execute(
            "SELECT position, text, char_start, char_end, source_title, token_count,"
            " embedding IS NOT NULL, vector_dims(embedding), workspace_id::text, created_at"
            " FROM chunks WHERE document_id = %s ORDER BY position",
            (document_id,),
        ).fetchall()


def count(pg: Database, table: str) -> int:
    with pg.connect() as conn:
        row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()  # noqa: S608
    assert row is not None
    return int(row[0])


def test_pasted_text_is_chunked_embedded_and_stored(
    client: TestClient, pg: Database, voyage: FakeVoyage
) -> None:
    workspace_id, token = create(client)

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "  Refund   policy ", "text": LONG_TEXT},
        headers=token,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["title"] == "Refund policy"
    assert body["source_format"] == "paste"
    assert body["size_bytes"] == len(LONG_TEXT.encode("utf-8"))
    assert body["chunk_count"] > 3
    assert body["embedding_model"] == "voyage-4-lite"
    assert body["embedding_tokens"] > 0
    assert body["document_count"] == 1
    assert body["notice"] == (
        "Demo workspace — do not upload confidential data. Deleted after 7 days of inactivity."
    )
    assert body["personal_data"] == {}
    assert body["personal_data_warning"] is None

    rows = stored_chunks(pg, body["document_id"])
    assert len(rows) == body["chunk_count"]
    assert [r[0] for r in rows] == list(range(len(rows)))
    for _, text, start, end, title, tokens, has_vector, dims, ws, created in rows:
        assert title == "Refund policy"
        assert has_vector and dims == 1024
        assert ws == workspace_id
        assert created is not None
        assert end - start == len(text)
        assert 0 < tokens <= 800
    # O documento sai inteiro dos trechos (para a reindexacao da sessao 5).
    chunks = [Chunk(r[0], r[1], r[2], r[3]) for r in rows]
    assert rebuild_text(chunks) == LONG_TEXT
    # Tudo como documento, em lotes, e cada trecho embedado uma vez.
    assert {r["input_type"] for r in voyage.requests} == {"document"}
    assert voyage.texts == [r[1] for r in rows]


def test_file_upload_keeps_the_format_and_uses_the_file_name_as_title(
    client: TestClient, pg: Database
) -> None:
    workspace_id, token = create(client)
    csv = "﻿id,feedback\r\n1,Export is slow\r\n2,Login fails on mobile\r\n"

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        files={"file": ("feedback.CSV", csv.encode("utf-8"), "text/csv")},
        headers=token,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source_format"] == "csv"
    assert body["title"] == "feedback.CSV"
    rows = stored_chunks(pg, body["document_id"])
    # Sem BOM e com \n: o mesmo arquivo do Windows e do Mac vira o mesmo texto.
    assert rows[0][1] == "id,feedback\n1,Export is slow\n2,Login fails on mobile\n"


def test_markdown_upload_with_an_explicit_title(client: TestClient) -> None:
    workspace_id, token = create(client)

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        data={"title": "Pricing notes"},
        files={"file": ("notes.md", b"# Pricing\n\nThe Pro plan costs $10.", "text/markdown")},
        headers=token,
    )

    assert response.status_code == 201, response.text
    assert response.json()["title"] == "Pricing notes"
    assert response.json()["source_format"] == "md"


def test_personal_data_asks_before_indexing_and_stores_nothing(
    client: TestClient, pg: Database, voyage: FakeVoyage, caplog: pytest.LogCaptureFixture
) -> None:
    """F8-S2 (US-085): "this looks like personal data — index anyway?"."""
    workspace_id, token = create(client)
    text = "Customer ana.souza@example.com, CPF 529.982.247-25, asked for a refund."

    with caplog.at_level(logging.INFO):
        response = client.post(
            f"/api/workspaces/{workspace_id}/documents",
            json={"title": "Ticket 42", "text": text},
            headers=token,
        )

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "personal_data_confirmation_required"
    assert body["personal_data"] == {"email": 1, "cpf": 1}
    assert "Index it anyway?" in body["detail"]
    assert "Nothing was stored" in body["detail"]
    assert "ana.souza" not in response.text
    assert "529.982.247-25" not in response.text
    # Nothing stored, nothing embedded.
    assert count(pg, "documents") == 0
    assert count(pg, "chunks") == 0
    assert voyage.requests == []
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "personal_data=email:1,cpf:1" in logged
    assert "ana.souza" not in logged


def test_personal_data_is_flagged_but_stored_when_confirmed(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    text = "Customer ana.souza@example.com, CPF 529.982.247-25, asked for a refund."

    with caplog.at_level(logging.INFO):
        response = client.post(
            f"/api/workspaces/{workspace_id}/documents?confirm_personal_data=true",
            json={"title": "Ticket 42", "text": text},
            headers=token,
        )

    assert response.status_code == 201
    body = response.json()
    assert body["personal_data"] == {"email": 1, "cpf": 1}
    assert "1 e-mail address" in body["personal_data_warning"]
    assert "ana.souza" not in response.text
    assert "529.982.247-25" not in body["personal_data_warning"]
    # O log tem os tipos e o custo, nunca o titulo, o texto ou o dado achado.
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "document ingested" in logged
    assert "personal_data=email:1,cpf:1" in logged
    assert "estimated_cost_usd=" in logged
    assert "ana.souza" not in logged
    assert "529.982.247-25" not in logged
    assert "Ticket 42" not in logged
    assert KEY not in logged


def test_wrong_token_is_404_and_costs_nothing(
    client: TestClient, pg: Database, voyage: FakeVoyage
) -> None:
    workspace_id, _ = create(client)

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "t", "text": "hello"},
        headers={"X-Workspace-Token": "wrong"},
    )

    assert response.status_code == 404
    assert voyage.requests == []
    assert count(pg, "documents") == 0


def test_eleventh_document_is_409_and_costs_nothing(
    client: TestClient, pg: Database, voyage: FakeVoyage
) -> None:
    workspace_id, token = create(client)
    for i in range(workspaces.MAX_DOCUMENTS):
        with pg.connect() as conn:
            workspaces.insert_document(
                conn, uuid.UUID(workspace_id), title=f"d{i}", source_format="txt", content="x"
            )

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "one too many", "text": "hello"},
        headers=token,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == WORKSPACE_FULL_DETAIL
    assert voyage.requests == []
    assert count(pg, "documents") == workspaces.MAX_DOCUMENTS


def test_voyage_failure_stores_nothing_and_hides_the_provider_error(
    client: TestClient, pg: Database, voyage: FakeVoyage, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    voyage.failures = [(401, {})]

    with caplog.at_level(logging.INFO):
        response = client.post(
            f"/api/workspaces/{workspace_id}/documents",
            json={"title": "t", "text": LONG_TEXT},
            headers=token,
        )

    assert response.status_code == 503
    assert response.json()["detail"] == EMBEDDINGS_UNAVAILABLE_DETAIL
    assert KEY not in response.text
    assert count(pg, "documents") == 0
    assert count(pg, "chunks") == 0
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "HTTP 401" in logged
    assert KEY not in logged


def test_voyage_429_is_retried_and_the_upload_succeeds(
    client: TestClient, pg: Database, voyage: FakeVoyage
) -> None:
    workspace_id, token = create(client)
    voyage.failures = [(429, {"retry-after": "1"})]

    response = client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "t", "text": "The refund window is 30 days."},
        headers=token,
    )

    assert response.status_code == 201
    assert len(voyage.requests) == 2
    assert count(pg, "chunks") == 1


def test_upload_counts_as_use_and_shows_in_the_workspace(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    with pg.connect() as conn:
        conn.execute(
            "UPDATE workspaces SET last_used_at = now() - interval '6 days' WHERE id = %s",
            (workspace_id,),
        )

    client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "t", "text": "The refund window is 30 days."},
        headers=token,
    )
    body = client.get(f"/api/workspaces/{workspace_id}", headers=token).json()

    assert body["document_count"] == 1
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT last_used_at > now() - interval '1 minute' FROM workspaces WHERE id = %s",
            (workspace_id,),
        ).fetchone()
    assert row == (True,)


def test_deleting_the_workspace_removes_the_ingested_chunks(
    client: TestClient, pg: Database
) -> None:
    workspace_id, token = create(client)
    client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "t", "text": LONG_TEXT},
        headers=token,
    )
    assert count(pg, "chunks") > 0

    client.delete(f"/api/workspaces/{workspace_id}", headers=token)

    assert count(pg, "documents") == 0
    assert count(pg, "chunks") == 0
