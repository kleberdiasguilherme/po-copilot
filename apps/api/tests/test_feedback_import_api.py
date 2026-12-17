"""Importacao de feedback: o que falha antes de abrir o banco (F3, US-061).

O banco aqui e um objeto que falha se for usado. Os caminhos que gravam
estao em test_feedback_items_db.py.
"""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import (
    FEEDBACK_RATE_LIMIT_DETAIL,
    MAX_FEEDBACK_REQUEST_BYTES,
    app,
    get_database,
    get_feedback_import_rate_limit,
)
from app.rate_limit import RateLimiter

URL = f"/api/workspaces/{uuid.uuid4()}/feedback/import"
TOKEN = {"X-Workspace-Token": "some-token"}


class UnusableDatabase:
    def connect(self, **_: object) -> None:
        raise AssertionError("the database must not be used")


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_database] = UnusableDatabase
    app.dependency_overrides[get_feedback_import_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_without_token_is_the_workspace_404(client: TestClient) -> None:
    response = client.post(URL, json={"format": "paste", "content": "abc"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Workspace not found."}


def test_list_and_delete_without_token_are_404(client: TestClient) -> None:
    base = URL.removesuffix("/import")

    assert client.get(base).status_code == 404
    assert client.delete(base).status_code == 404


def test_non_json_is_415(client: TestClient) -> None:
    response = client.post(URL, content=b"text\nabc", headers={**TOKEN, "content-type": "text/csv"})

    assert response.status_code == 415


def test_malformed_body_is_422_and_never_echoes_the_content(client: TestClient) -> None:
    response = client.post(
        URL, json={"format": "xlsx", "content": "secret customer complaint"}, headers=TOKEN
    )

    assert response.status_code == 422
    assert "secret" not in response.text


def test_csv_mapped_to_a_missing_column_is_422_without_content(client: TestClient) -> None:
    response = client.post(
        URL,
        json={
            "format": "csv",
            "content": "comment\nsecret customer complaint\n",
            "mapping": {"text": "text"},
        },
        headers=TOKEN,
    )

    assert response.status_code == 422
    assert "secret" not in response.text


def test_too_many_rows_is_413_before_the_database(client: TestClient) -> None:
    content = "text\n" + "".join(f"row {i} has text\n" for i in range(2001))

    response = client.post(
        URL, json={"format": "csv", "content": content, "mapping": {"text": "text"}}, headers=TOKEN
    )

    assert response.status_code == 413
    assert "2000 rows" in response.json()["detail"]


def test_huge_body_is_413(client: TestClient) -> None:
    response = client.post(
        URL,
        content=b"x" * (MAX_FEEDBACK_REQUEST_BYTES + 1),
        headers={**TOKEN, "content-type": "application/json"},
    )

    assert response.status_code == 413


def test_imports_are_rate_limited_per_ip(client: TestClient) -> None:
    limiter = RateLimiter(1, 3600)
    limiter.enforce("testclient", "x")
    app.dependency_overrides[get_feedback_import_rate_limit] = lambda: limiter

    response = client.post(URL, json={"format": "paste", "content": "abc def ghi"}, headers=TOKEN)

    assert response.status_code == 429
    assert response.json()["detail"] == FEEDBACK_RATE_LIMIT_DETAIL
