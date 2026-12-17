"""Importacao de feedback com Postgres (F3, US-061).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector/pgvector:pg18); sem
ela, sao pulados. Nenhum teste chama API externa: a importacao nao usa.
"""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import feedback_items
from app.db import Database
from app.main import (
    FEEDBACK_FULL_DETAIL,
    app,
    get_feedback_import_rate_limit,
    get_optional_database,
    get_workspace_create_rate_limit,
)
from app.rate_limit import RateLimiter

DATASET = (
    Path(__file__).resolve().parents[3]
    / "evals"
    / "fixtures"
    / "feedback"
    / "saas_feedback_synthetic.csv"
)
FULL_MAPPING = {
    "text": "text",
    "id": "id",
    "date": "date",
    "source": "source",
    "segment": "segment",
}


@pytest.fixture
def client(pg: Database) -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_feedback_import_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def create(client: TestClient) -> tuple[str, dict[str, str]]:
    body = client.post("/api/workspaces").json()
    return body["workspace_id"], {"X-Workspace-Token": body["workspace_token"]}


def import_csv(client: TestClient, workspace_id: str, token: dict[str, str], content: str, **kw):
    return client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "csv", "content": content, "mapping": kw.get("mapping", FULL_MAPPING)},
        headers=token,
    )


def test_synthetic_dataset_imports_with_noise_and_duplicates_flagged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    caplog.set_level(logging.INFO, logger="po_copilot")

    response = import_csv(client, workspace_id, token, DATASET.read_text(encoding="utf-8"))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["imported"] == 300
    assert body["noise"] == 30
    assert body["summary"] == {
        "total": 300,
        "noise": 30,
        "duplicate_groups": 13,
        "rows_in_duplicate_groups": 26,
        "imports": 1,
    }
    assert body["personal_data"] == {}
    assert body["personal_data_warning"] is None
    assert body["limits"]["max_rows_per_import"] == 2000
    # O texto do feedback nunca vai para o log.
    assert "The export ignores the filters" not in caplog.text
    assert "feedback imported" in caplog.text


def test_gherkin_duplicates_are_grouped_not_deleted(client: TestClient) -> None:
    # Given two rows with identical text / When the file is imported
    workspace_id, token = create(client)
    content = (
        "id,text\n"
        "A-1,The export to PDF fails every time.\n"
        "A-2,The export to PDF fails every time.\n"
        "A-3,Billing page shows the wrong currency.\n"
    )
    import_csv(client, workspace_id, token, content, mapping={"text": "text", "id": "id"})

    listed = client.get(
        f"/api/workspaces/{workspace_id}/feedback?filter=duplicates", headers=token
    ).json()

    # Then they are grouped as duplicates with a count of 2
    assert listed["summary"]["total"] == 3
    assert listed["summary"]["duplicate_groups"] == 1
    items = listed["items"]
    assert [i["original_id"] for i in items] == ["A-1", "A-2"]
    canonical, copy = items
    assert canonical["duplicate_of"] is None
    assert canonical["duplicate_count"] == 2
    assert copy["duplicate_of"] == canonical["item_id"]
    assert copy["duplicate_kind"] == "exact"
    # And both original ids remain traceable
    assert canonical["row_number"] == 1 and copy["row_number"] == 2
    assert copy["duplicate_of_original_id"] == "A-1"
    assert copy["duplicate_of_row_number"] == 1


def test_duplicates_list_puts_each_copy_after_its_first_row(client: TestClient) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token, DATASET.read_text(encoding="utf-8"))

    listed = client.get(
        f"/api/workspaces/{workspace_id}/feedback?filter=duplicates", headers=token
    ).json()

    ids = [i["original_id"] for i in listed["items"]]
    assert listed["filtered_total"] == 26
    assert ids[:4] == ["FB-0014", "FB-0018", "FB-0026", "FB-0032"]
    for first, copy in zip(listed["items"][::2], listed["items"][1::2], strict=True):
        assert copy["duplicate_of"] == first["item_id"]


def test_list_filters_noise_and_pages(client: TestClient) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token, DATASET.read_text(encoding="utf-8"))
    url = f"/api/workspaces/{workspace_id}/feedback"

    noise = client.get(f"{url}?filter=noise&limit=500", headers=token).json()
    page = client.get(f"{url}?limit=10&offset=290", headers=token).json()

    assert noise["filtered_total"] == 30
    assert all(i["noise_reason"] in ("too_short", "placeholder") for i in noise["items"])
    assert page["filtered_total"] == 300
    assert [i["original_id"] for i in page["items"]][0] == "FB-0291"
    assert page["items"][0]["date"] is not None


def test_second_import_recomputes_duplicates_across_imports(client: TestClient) -> None:
    workspace_id, token = create(client)
    client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "paste", "content": "Reports take ages to load every morning\n"},
        headers=token,
    )

    response = client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "paste", "content": "reports take ages to load every morning\nok\n"},
        headers=token,
    )

    summary = response.json()["summary"]
    assert summary == {
        "total": 3,
        "noise": 1,
        "duplicate_groups": 1,
        "rows_in_duplicate_groups": 2,
        "imports": 2,
    }


def test_personal_data_is_warned_by_type_and_count_only(client: TestClient) -> None:
    workspace_id, token = create(client)

    response = client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={
            "format": "paste",
            "content": "Please call me at +55 11 91234-5678 about the invoice\n"
            "My email is ana.souza@example.com and login fails\n",
        },
        headers=token,
    )

    body = response.json()
    assert body["personal_data"] == {"email": 1, "phone": 1}
    assert body["personal_data_warning"].startswith("This feedback seems to contain")
    assert "example.com" not in body["personal_data_warning"]


def test_workspace_row_cap_answers_409_and_stores_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(feedback_items, "MAX_ITEMS_PER_WORKSPACE", 3)
    workspace_id, token = create(client)
    lines = "first feedback row here\nsecond feedback row here\n"
    client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "paste", "content": lines},
        headers=token,
    )

    response = client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "paste", "content": lines},
        headers=token,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == FEEDBACK_FULL_DETAIL
    listed = client.get(f"/api/workspaces/{workspace_id}/feedback", headers=token).json()
    assert listed["summary"]["total"] == 2


def test_wrong_token_is_404_for_import_list_and_delete(client: TestClient) -> None:
    workspace_id, _ = create(client)
    bad = {"X-Workspace-Token": "nope"}
    url = f"/api/workspaces/{workspace_id}/feedback"

    assert (
        client.post(
            f"{url}/import", json={"format": "paste", "content": "abc def ghi"}, headers=bad
        ).status_code
        == 404
    )
    assert client.get(url, headers=bad).status_code == 404
    assert client.delete(url, headers=bad).status_code == 404


def test_clear_feedback_and_delete_workspace_cascade(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token, DATASET.read_text(encoding="utf-8"))

    assert (
        client.delete(f"/api/workspaces/{workspace_id}/feedback", headers=token).status_code == 204
    )
    with pg.connect() as conn:
        assert conn.execute("SELECT count(*) FROM feedback_items").fetchone() == (0,)

    import_csv(client, workspace_id, token, DATASET.read_text(encoding="utf-8"))
    client.delete(f"/api/workspaces/{workspace_id}", headers=token)
    with pg.connect() as conn:
        assert conn.execute("SELECT count(*) FROM feedback_items").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM feedback_imports").fetchone() == (0,)


def test_expired_workspace_takes_its_feedback(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token, DATASET.read_text(encoding="utf-8"))
    with pg.connect() as conn:
        conn.execute(
            "UPDATE workspaces SET last_used_at = now() - interval '8 days' WHERE id = %s",
            (workspace_id,),
        )

    client.post("/api/workspaces")  # qualquer uso do banco roda a limpeza

    with pg.connect() as conn:
        assert conn.execute("SELECT count(*) FROM feedback_items").fetchone() == (0,)
