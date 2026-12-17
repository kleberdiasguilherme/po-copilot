"""Upload de documento, o que falha antes de qualquer custo (US-050).

Sem banco: o banco aqui e um objeto que falha se for usado, e a Voyage e
falsa. Cada teste confere que nenhuma chamada de embedding aconteceu. Os
caminhos que gravam estao em test_documents_db.py.
"""

import json
import uuid
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ingestion import MAX_REQUEST_BYTES, personal_data_summary, personal_data_warning
from app.main import (
    EMBEDDINGS_NOT_CONFIGURED_DETAIL,
    app,
    get_database,
    get_document_upload_rate_limit,
    get_embedder,
)
from app.rate_limit import RateLimiter
from tests.voyage_fake import FakeVoyage, fake_embedder

URL = f"/api/workspaces/{uuid.uuid4()}/documents"
TOKEN = {"X-Workspace-Token": "some-token"}


class UnusableDatabase:
    def connect(self, **_: object) -> None:
        raise AssertionError("the database must not be used")


@pytest.fixture
def voyage() -> FakeVoyage:
    return FakeVoyage()


@pytest.fixture
def client(voyage: FakeVoyage) -> Iterator[TestClient]:
    app.dependency_overrides[get_database] = UnusableDatabase
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(voyage)
    app.dependency_overrides[get_document_upload_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def upload(client: TestClient, name: str, data: bytes) -> httpx.Response:
    return client.post(URL, files={"file": (name, data, "application/octet-stream")}, headers=TOKEN)


def test_without_token_is_the_workspace_404(client: TestClient, voyage: FakeVoyage) -> None:
    response = client.post(URL, json={"title": "t", "text": "hello"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Workspace not found."}
    assert voyage.requests == []


@pytest.mark.parametrize("name", ["report.pdf", "notes.docx", "data.json", "noextension"])
def test_other_formats_are_refused_with_415(
    client: TestClient, voyage: FakeVoyage, name: str
) -> None:
    response = upload(client, name, b"hello world")

    assert response.status_code == 415
    assert "PDF is not supported yet" in response.json()["detail"]
    assert voyage.requests == []


def test_file_over_100_kb_is_refused_with_413(client: TestClient, voyage: FakeVoyage) -> None:
    response = upload(client, "big.txt", b"a" * (100 * 1024 + 1))

    assert response.status_code == 413
    assert response.json()["detail"] == "Documents are limited to 100 KB of text."
    assert voyage.requests == []


def test_file_of_exactly_100_kb_passes_validation(client: TestClient) -> None:
    # Passa da validacao e chega ao banco, que aqui falha de proposito.
    with pytest.raises(AssertionError, match="database must not be used"):
        upload(client, "full.txt", b"a" * (100 * 1024))


def test_pasted_text_over_100_kb_is_refused_with_413(
    client: TestClient, voyage: FakeVoyage
) -> None:
    # 2 bytes por caractere em UTF-8: 60 mil caracteres passam de 100 KB.
    response = client.post(URL, json={"title": "t", "text": "é" * 60_000}, headers=TOKEN)

    assert response.status_code == 413
    assert voyage.requests == []


def test_huge_body_is_cut_before_being_read_whole(client: TestClient, voyage: FakeVoyage) -> None:
    body = json.dumps({"title": "t", "text": "a" * (MAX_REQUEST_BYTES + 10)})

    response = client.post(URL, content=body, headers={**TOKEN, "Content-Type": "application/json"})

    assert response.status_code == 413
    assert voyage.requests == []


def test_non_utf8_file_is_refused(client: TestClient, voyage: FakeVoyage) -> None:
    response = upload(client, "latin1.txt", "ação".encode("latin-1"))

    assert response.status_code == 422
    assert response.json()["detail"] == "The file must be UTF-8 text."
    assert voyage.requests == []


def test_binary_renamed_to_txt_is_refused(client: TestClient, voyage: FakeVoyage) -> None:
    response = upload(client, "image.txt", b"\x89PNG\x00\x00\x00binary")

    assert response.status_code == 422
    assert voyage.requests == []


@pytest.mark.parametrize("text", ["", "   \n\t  "])
def test_empty_document_is_refused(client: TestClient, voyage: FakeVoyage, text: str) -> None:
    response = client.post(URL, json={"title": "t", "text": text}, headers=TOKEN)

    assert response.status_code == 422
    assert response.json()["detail"] == "The document is empty."
    assert voyage.requests == []


@pytest.mark.parametrize("title", ["", "   ", "x" * 201])
def test_bad_title_is_refused(client: TestClient, voyage: FakeVoyage, title: str) -> None:
    response = client.post(URL, json={"title": title, "text": "hello"}, headers=TOKEN)

    assert response.status_code == 422
    assert voyage.requests == []


def test_malformed_paste_never_echoes_the_text(client: TestClient) -> None:
    secret_text = "confidential roadmap " * 50

    response = client.post(URL, json={"text": secret_text, "extra": "field"}, headers=TOKEN)

    assert response.status_code == 422
    assert "confidential" not in response.text


def test_other_content_types_are_refused(client: TestClient, voyage: FakeVoyage) -> None:
    response = client.post(URL, content=b"hello", headers={**TOKEN, "Content-Type": "text/plain"})

    assert response.status_code == 415
    assert voyage.requests == []


def test_multipart_without_a_file_is_refused(client: TestClient) -> None:
    response = client.post(
        URL,
        data={"title": "a title"},
        files={"attachment": ("a.txt", b"hello", "text/plain")},
        headers=TOKEN,
    )

    assert response.status_code == 422


def test_without_voyage_key_answers_503_before_the_database(client: TestClient) -> None:
    app.dependency_overrides[get_embedder] = lambda: None

    response = client.post(URL, json={"title": "t", "text": "hello"}, headers=TOKEN)

    assert response.status_code == 503
    assert response.json()["detail"] == EMBEDDINGS_NOT_CONFIGURED_DETAIL


def test_uploads_are_rate_limited_per_ip(client: TestClient) -> None:
    app.dependency_overrides[get_document_upload_rate_limit] = lambda: RateLimiter(0, 3600)

    response = client.post(URL, json={"title": "t", "text": "hello"}, headers=TOKEN)

    assert response.status_code == 429


def test_personal_data_warning_names_kinds_and_counts_only() -> None:
    warning = personal_data_warning({"email": 2, "cpf": 1})

    assert warning is not None
    assert "2 e-mail addresses" in warning
    assert "1 CPF number" in warning
    assert personal_data_warning({}) is None
    assert personal_data_summary({"email": 2, "phone": 1}) == "email:2,phone:1"
    assert personal_data_summary({}) == "none"
