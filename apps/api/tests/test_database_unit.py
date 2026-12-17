"""O que vale sem banco (US-048, US-049): a API sobe, o gerador nao depende
dele, as rotas de workspace respondem 503 e o feedback continua indo ao log."""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import workspaces
from app.db import Database
from app.main import app, get_feedback_rate_limit, get_optional_database
from app.migrations import MIGRATIONS_DIR, discover
from app.rate_limit import RateLimiter

WORKSPACE_ID = "0b6f1c1e-4a39-4f7e-9d8a-2a8f5e0c9b11"


@pytest.fixture
def no_db_client() -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: None
    app.dependency_overrides[get_feedback_rate_limit] = lambda: RateLimiter(3, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_says_database_not_configured(no_db_client: TestClient) -> None:
    body = no_db_client.get("/health").json()

    assert body["status"] == "ok"
    assert body["database"] == "not_configured"


def test_health_says_pending_before_migrations_without_querying() -> None:
    # Uma URL que nem resolve: se o /health tentasse conectar, o teste travaria
    # ou falharia. Ele so le o estado.
    db = Database("postgresql://nobody@invalid.invalid/none", connect_timeout=1)
    app.dependency_overrides[get_optional_database] = lambda: db
    try:
        body = TestClient(app).get("/health").json()
    finally:
        app.dependency_overrides.clear()

    assert body["database"] == "pending"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/workspaces"),
        ("get", f"/api/workspaces/{WORKSPACE_ID}"),
        ("delete", f"/api/workspaces/{WORKSPACE_ID}"),
    ],
)
def test_workspace_routes_answer_503_without_database(
    no_db_client: TestClient, method: str, path: str
) -> None:
    response = no_db_client.request(method, path, headers={"X-Workspace-Token": "x"})

    assert response.status_code == 503
    assert "not available" in response.json()["detail"]


def test_unreachable_database_is_503_without_leaking_the_host() -> None:
    db = Database("postgresql://nobody:secret@invalid.invalid/none", connect_timeout=1)
    app.dependency_overrides[get_optional_database] = lambda: db
    try:
        response = TestClient(app).post("/api/workspaces")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert "invalid.invalid" not in response.text
    assert "secret" not in response.text


def test_feedback_still_logged_without_database(
    no_db_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    body = {
        "generation_id": "0123456789abcdef0123456789abcdef",
        "vote": "useful",
        "reasons": [],
        "prompt_version": "user_story_v2_1",
    }
    with caplog.at_level(logging.INFO, logger="app.main"):
        response = no_db_client.post("/api/feedback", json=body)

    assert response.status_code == 204
    assert any(r.getMessage().startswith("feedback ") for r in caplog.records)


def test_feedback_vote_survives_a_database_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    db = Database("postgresql://nobody@invalid.invalid/none", connect_timeout=1)
    app.dependency_overrides[get_optional_database] = lambda: db
    app.dependency_overrides[get_feedback_rate_limit] = lambda: RateLimiter(3, 3600)
    body = {
        "generation_id": "0123456789abcdef0123456789abcdef",
        "vote": "useful",
        "reasons": [],
        "prompt_version": "user_story_v2_1",
    }
    try:
        with caplog.at_level(logging.INFO, logger="app.main"):
            response = TestClient(app).post("/api/feedback", json=body)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 204
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("feedback {") for m in messages)
    assert any("not stored in the database" in m for m in messages)


def test_token_hash_is_sha256_hex_and_not_the_token() -> None:
    digest = workspaces.hash_token("abc")

    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert "abc" not in digest


def test_migrations_are_discovered_in_order() -> None:
    names = [m.name for m in discover(MIGRATIONS_DIR)]

    assert names[0] == "001_init"
    assert names == sorted(names)


def test_migration_with_a_bad_file_name_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "001_init.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "2_forgotten.sql").write_text("SELECT 1;", encoding="utf-8")

    with pytest.raises(ValueError, match="001_name.sql"):
        discover(tmp_path)


def test_two_migrations_with_the_same_number_are_an_error(tmp_path: Path) -> None:
    (tmp_path / "001_init.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "001_other.sql").write_text("SELECT 1;", encoding="utf-8")

    with pytest.raises(ValueError, match="share a version"):
        discover(tmp_path)


def test_document_over_the_limit_is_refused_before_touching_the_database() -> None:
    # conn=None: se a funcao tocasse o banco antes de conferir o tamanho, quebraria.
    with pytest.raises(workspaces.DocumentTooLargeError):
        workspaces.insert_document(
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            title="big",
            source_format="txt",
            content="x" * (workspaces.MAX_DOCUMENT_BYTES + 1),
        )
