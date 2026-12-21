"""Integracao com Postgres + pgvector (US-048, US-049).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector/pgvector:pg18);
sem ela, sao pulados. Nenhum chama a Voyage nem a Anthropic.
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import workspace_data, workspaces
from app.db import Database
from app.main import (
    app,
    get_feedback_rate_limit,
    get_max_workspaces,
    get_optional_database,
    get_workspace_create_rate_limit,
)
from app.migrations import apply_migrations
from app.rate_limit import RateLimiter

EXPECTED_TABLES = {"workspaces", "documents", "chunks", "rag_queries", "feedback"}


@pytest.fixture
def client(pg: Database) -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_feedback_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def create(client: TestClient) -> tuple[str, str]:
    response = client.post("/api/workspaces")
    assert response.status_code == 201, response.text
    body = response.json()
    return body["workspace_id"], body["workspace_token"]


def age_workspace(pg: Database, workspace_id: str, days: int) -> None:
    with pg.connect() as conn:
        conn.execute(
            "UPDATE workspaces SET last_used_at = now() - make_interval(days => %s) WHERE id = %s",
            (days, workspace_id),
        )


def add_document(pg: Database, workspace_id: str, title: str = "doc") -> uuid.UUID:
    with pg.connect() as conn:
        return workspaces.insert_document(
            conn,
            uuid.UUID(workspace_id),
            title=title,
            source_format="txt",
            content="The refund window is 30 days.",
        )


def add_chunk_and_query(pg: Database, workspace_id: str, document_id: uuid.UUID) -> None:
    with pg.connect() as conn:
        conn.execute(
            "INSERT INTO chunks (id, document_id, workspace_id, position, text, source_title,"
            " token_count, embedding, char_start, char_end) VALUES (%s, %s, %s, 0,"
            " 'The refund window is 30 days.', 'doc', 8, %s::vector, 0, 29)",
            (uuid.uuid4(), document_id, workspace_id, "[" + ",".join(["0.1"] * 1024) + "]"),
        )
        conn.execute(
            "INSERT INTO rag_queries (id, workspace_id, question, not_found)"
            " VALUES (%s, %s, 'refund?', false)",
            (uuid.uuid4(), workspace_id),
        )


def count(pg: Database, table: str) -> int:
    with pg.connect() as conn:
        row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()  # noqa: S608
    assert row is not None
    return int(row[0])


# --- Migracoes (US-048) ---------------------------------------------------


def test_migrations_create_every_table(pg: Database) -> None:
    with pg.connect() as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        ).fetchall()

    assert EXPECTED_TABLES | {"schema_migrations"} <= {r[0] for r in rows}


def test_applying_migrations_twice_changes_nothing(pg: Database) -> None:
    assert apply_migrations(pg) == []
    with pg.connect() as conn:
        versions = conn.execute("SELECT version FROM schema_migrations").fetchall()

    assert sorted(versions) == [
        ("001",),
        ("002",),
        ("003",),
        ("004",),
        ("005",),
        ("006",),
        ("007",),
        ("008",),
        ("009",),
        ("010",),
        ("011",),
        ("012",),
        ("013",),
        ("014",),
        ("015",),
        ("016",),
        ("017",),
        ("018",),
        ("019",),
        ("020",),
        ("021",),
    ]


def test_chunk_embedding_is_a_1024_vector(pg: Database) -> None:
    # ADR-001: voyage-4-lite devolve 1024 dimensoes.
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute"
            " WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
        ).fetchone()

    assert row == ("vector(1024)",)


def test_cosine_distance_works_on_stored_chunks(client: TestClient, pg: Database) -> None:
    workspace_id, _ = create(client)
    add_chunk_and_query(pg, workspace_id, add_document(pg, workspace_id))
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT embedding <=> %s::vector FROM chunks",
            ("[" + ",".join(["0.1"] * 1024) + "]",),
        ).fetchone()

    assert row is not None
    assert row[0] == pytest.approx(0.0, abs=1e-6)


# --- Workspace (US-049) -----------------------------------------------------


def test_create_returns_id_and_token_and_stores_only_the_hash(
    client: TestClient, pg: Database
) -> None:
    response = client.post("/api/workspaces")

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["limits"] == {
        "max_documents": 10,
        "max_document_bytes": 102400,
        "formats": ["paste", "txt", "md", "csv"],
        "retention_days": 7,
    }
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT token_hash FROM workspaces WHERE id = %s", (body["workspace_id"],)
        ).fetchone()
    assert row == (workspaces.hash_token(body["workspace_token"]),)
    assert body["workspace_token"] not in row[0]


def test_open_with_token_shows_the_workspace(client: TestClient) -> None:
    workspace_id, token = create(client)

    response = client.get(f"/api/workspaces/{workspace_id}", headers={"X-Workspace-Token": token})

    assert response.status_code == 200
    body = response.json()
    assert body["workspace_id"] == workspace_id
    assert body["document_count"] == 0
    assert "workspace_token" not in body


@pytest.mark.parametrize("headers", [{}, {"X-Workspace-Token": "wrong-token"}])
def test_without_the_right_token_the_answer_is_the_same_404_as_missing(
    client: TestClient, headers: dict[str, str]
) -> None:
    workspace_id, _ = create(client)

    existing = client.get(f"/api/workspaces/{workspace_id}", headers=headers)
    missing = client.get(f"/api/workspaces/{uuid.uuid4()}", headers={"X-Workspace-Token": "x"})

    assert existing.status_code == 404
    assert existing.json() == missing.json()


def test_opening_resets_the_retention_clock(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    age_workspace(pg, workspace_id, days=6)

    client.get(f"/api/workspaces/{workspace_id}", headers={"X-Workspace-Token": token})
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT last_used_at > now() - interval '1 minute' FROM workspaces WHERE id = %s",
            (workspace_id,),
        ).fetchone()

    assert row == (True,)


def test_workspace_unused_for_7_days_is_deleted_with_everything_on_any_db_request(
    client: TestClient, pg: Database
) -> None:
    old_id, old_token = create(client)
    add_chunk_and_query(pg, old_id, add_document(pg, old_id))
    kept_id, _ = create(client)
    age_workspace(pg, old_id, days=8)
    age_workspace(pg, kept_id, days=6)

    # Uma requisicao qualquer que usa o banco, sem relacao com o workspace velho.
    client.post("/api/workspaces")

    assert (
        client.get(
            f"/api/workspaces/{old_id}", headers={"X-Workspace-Token": old_token}
        ).status_code
        == 404
    )
    with pg.connect() as conn:
        ids = {r[0] for r in conn.execute("SELECT id::text FROM workspaces").fetchall()}
    assert old_id not in ids
    assert kept_id in ids
    assert count(pg, "documents") == 0
    assert count(pg, "chunks") == 0
    assert count(pg, "rag_queries") == 0


def test_feedback_request_also_runs_retention(client: TestClient, pg: Database) -> None:
    old_id, _ = create(client)
    age_workspace(pg, old_id, days=8)

    client.post(
        "/api/feedback",
        json={
            "generation_id": "0123456789abcdef0123456789abcdef",
            "vote": "useful",
            "reasons": [],
            "prompt_version": "user_story_v2_1",
        },
    )

    assert count(pg, "workspaces") == 0


def test_delete_removes_the_workspace_and_everything_in_it(
    client: TestClient, pg: Database
) -> None:
    workspace_id, token = create(client)
    add_chunk_and_query(pg, workspace_id, add_document(pg, workspace_id))

    wrong = client.delete(f"/api/workspaces/{workspace_id}", headers={"X-Workspace-Token": "no"})
    right = client.delete(f"/api/workspaces/{workspace_id}", headers={"X-Workspace-Token": token})

    assert wrong.status_code == 404
    assert right.status_code == 200
    assert count(pg, "workspaces") == 0
    assert count(pg, "chunks") == 0
    assert count(pg, "rag_queries") == 0


# --- Controle de dados (F8-S3, US-086) --------------------------------------


def test_every_table_with_workspace_data_is_exported_and_counted(pg: Database) -> None:
    """A new table with a workspace_id column must enter workspace_data, or the
    export and the delete confirmation would silently miss it."""
    with pg.connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT table_name FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND column_name = 'workspace_id'"
        ).fetchall()
    listed = {table.name for table in workspace_data.WORKSPACE_TABLES}

    assert {r[0] for r in rows} <= listed
    assert "feedback_theme_items" in listed


def test_delete_confirms_what_was_deleted_and_spares_other_workspaces(
    client: TestClient, pg: Database
) -> None:
    workspace_id, token = create(client)
    other_id, _ = create(client)
    add_chunk_and_query(pg, workspace_id, add_document(pg, workspace_id))
    add_chunk_and_query(pg, other_id, add_document(pg, other_id))

    response = client.delete(
        f"/api/workspaces/{workspace_id}", headers={"X-Workspace-Token": token}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["workspace_id"] == workspace_id
    assert body["deleted"]["documents"] == 1
    assert body["deleted"]["passages"] == 1
    assert body["deleted"]["questions"] == 1
    assert body["total"] == 3
    with pg.connect() as conn:
        for table in workspace_data.WORKSPACE_TABLES:
            row = conn.execute(
                f"SELECT count(*) FROM {table.name} WHERE {table.where}",  # noqa: S608
                (workspace_id,),
            ).fetchone()
            assert row == (0,), table.name
    assert count(pg, "documents") == 1
    assert count(pg, "chunks") == 1


def test_export_has_everything_but_the_token_and_the_vectors(
    client: TestClient, pg: Database
) -> None:
    workspace_id, token = create(client)
    add_chunk_and_query(pg, workspace_id, add_document(pg, workspace_id, title="Refunds"))

    wrong = client.get(
        f"/api/workspaces/{workspace_id}/export", headers={"X-Workspace-Token": "no"}
    )
    response = client.get(
        f"/api/workspaces/{workspace_id}/export", headers={"X-Workspace-Token": token}
    )

    assert wrong.status_code == 404
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["format"] == "po-copilot-workspace-export"
    assert body["workspace"]["id"] == workspace_id
    assert set(body["tables"]) == {t.name for t in workspace_data.WORKSPACE_TABLES}
    [document] = body["tables"]["documents"]
    assert document["title"] == "Refunds"
    assert document["text"] == "The refund window is 30 days."
    [chunk] = body["tables"]["chunks"]
    assert "embedding" not in chunk
    assert body["tables"]["rag_queries"][0]["question"] == "refund?"
    assert body["counts"]["documents"] == 1
    assert token not in response.text
    assert workspaces.hash_token(token) not in response.text
    assert "token_hash" not in response.text


def test_eleventh_document_is_refused(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    for i in range(workspaces.MAX_DOCUMENTS):
        add_document(pg, workspace_id, title=f"doc {i}")

    with pytest.raises(workspaces.WorkspaceFullError):
        add_document(pg, workspace_id, title="one too many")

    body = client.get(
        f"/api/workspaces/{workspace_id}", headers={"X-Workspace-Token": token}
    ).json()
    assert body["document_count"] == workspaces.MAX_DOCUMENTS


def test_document_size_limit_is_also_enforced_by_the_database(
    client: TestClient, pg: Database
) -> None:
    workspace_id, _ = create(client)
    with pytest.raises(Exception, match="size_bytes"), pg.connect() as conn:
        conn.execute(
            "INSERT INTO documents (id, workspace_id, title, source_format, size_bytes,"
            " content_sha256) VALUES (%s, %s, 'big', 'txt', 102401, %s)",
            (uuid.uuid4(), workspace_id, "0" * 64),
        )


def test_global_workspace_cap_answers_503(client: TestClient) -> None:
    app.dependency_overrides[get_max_workspaces] = lambda: 1
    create(client)

    response = client.post("/api/workspaces")

    assert response.status_code == 503
    assert "limit of active workspaces" in response.json()["detail"]


def test_creation_is_rate_limited_per_ip(client: TestClient) -> None:
    limiter = RateLimiter(2, 3600)
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: limiter
    create(client)
    create(client)

    assert client.post("/api/workspaces").status_code == 429


# --- Feedback na tabela (US-048) --------------------------------------------


def test_feedback_vote_is_stored_with_metadata_only(client: TestClient, pg: Database) -> None:
    response = client.post(
        "/api/feedback",
        json={
            "generation_id": "0123456789abcdef0123456789abcdef",
            "vote": "not_useful",
            "reasons": ["too_big", "too_big", "vague_criteria"],
            "prompt_version": "user_story_v2_1",
        },
    )

    assert response.status_code == 204
    with pg.connect() as conn:
        rows = conn.execute(
            "SELECT generation_id, prompt_version, vote, reasons FROM feedback"
        ).fetchall()
        columns = {
            r[0]
            for r in conn.execute(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = current_schema() AND table_name = 'feedback'"
            ).fetchall()
        }
    assert rows == [
        (
            "0123456789abcdef0123456789abcdef",
            "user_story_v2_1",
            "not_useful",
            ["too_big", "vague_criteria"],
        )
    ]
    # Nem IP: so estas colunas existem. O texto (F6-S4, US-079) so com
    # consentimento explicito; sem ele, a coluna fica vazia.
    assert columns == {
        "id",
        "generation_id",
        "prompt_version",
        "vote",
        "reasons",
        "created_at",
        "example_consent",
        "example_text",
    }
    with pg.connect() as conn:
        assert conn.execute("SELECT example_consent, example_text FROM feedback").fetchall() == [
            (False, None)
        ]
