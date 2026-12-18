"""Itens de backlog com banco (F4-S1, US-065).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. A Voyage e o modelo sao falsos: nada sai para a rede, e nenhuma rota
do backlog chama modelo.
"""

import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import (
    BACKLOG_OPPORTUNITY_NOT_FOUND_DETAIL,
    BACKLOG_STORY_NOT_FOUND_DETAIL,
    app,
    get_ask_rate_limit,
    get_backlog_write_rate_limit,
    get_byok_rate_limit,
    get_daily_quota,
    get_embedder,
    get_feedback_import_rate_limit,
    get_optional_database,
    get_provider,
    get_rate_limit,
    get_theme_daily_quota,
    get_theme_rate_limit,
    get_workspace_create_rate_limit,
)
from app.rate_limit import RateLimiter
from tests.test_feedback_themes_api import create, generate, import_csv
from tests.test_opportunity_story_api import Env, done_event, stream_from
from tests.voyage_fake import fake_embedder

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"
GEN_ID = "c" * 32


@pytest.fixture
def env(pg: Database) -> Iterator[Env]:
    e = Env()
    overrides = {
        get_optional_database: lambda: pg,
        get_workspace_create_rate_limit: lambda: RateLimiter(100, 3600),
        get_feedback_import_rate_limit: lambda: RateLimiter(100, 3600),
        get_ask_rate_limit: lambda: RateLimiter(100, 3600),
        get_embedder: lambda: fake_embedder(e.voyage),
        get_provider: lambda: e.provider,
        get_theme_rate_limit: lambda: RateLimiter(100, 3600),
        get_theme_daily_quota: lambda: RateLimiter(100, 24 * 3600),
        get_rate_limit: lambda: e.rate_limit,
        get_daily_quota: lambda: RateLimiter(20, 24 * 3600),
        get_byok_rate_limit: lambda: RateLimiter(100, 3600),
        get_backlog_write_rate_limit: lambda: RateLimiter(1000, 3600),
    }
    app.dependency_overrides.update(overrides)
    yield e
    app.dependency_overrides.clear()


@pytest.fixture
def client(env: Env) -> TestClient:
    return TestClient(app)


def url(workspace_id: str, rest: str = "") -> str:
    return f"/api/workspaces/{workspace_id}/backlog{rest}"


def add(client: TestClient, workspace_id: str, token: dict[str, str], **fields: object) -> dict:
    response = client.post(url(workspace_id), json=fields, headers=token)
    assert response.status_code == 201, response.text
    return response.json()["item"]


def test_gherkin_every_field_records_where_its_value_came_from(client: TestClient) -> None:
    workspace_id, token = create(client)

    # When the user creates an item with Reach 800 and Effort 2
    item = add(client, workspace_id, token, title="Faster login", reach=800, effort=2)

    # Then reach and effort have provenance "human"; empty fields have none
    assert item["provenance"] == {"title": "human", "reach": "human", "effort": "human"}
    assert item["status"] == "new" and item["impact"] is None
    listed = client.get(url(workspace_id), headers=token).json()
    assert [i["item_id"] for i in listed["items"]] == [item["item_id"]]
    assert listed["scales"]["impact_steps"] == [0.25, 0.5, 1.0, 2.0, 3.0]


def test_edit_marks_only_changed_fields_human_and_clearing_drops_provenance(
    client: TestClient,
) -> None:
    workspace_id, token = create(client)
    client.post(
        url(workspace_id, "/import"),
        json={"content": "title,reach,impact,effort\nDark mode,300,1,2\n"},
        headers=token,
    )
    item = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert item["provenance"]["reach"] == "imported"

    # A tela reenvia reach igual, muda effort e apaga impact.
    response = client.patch(
        url(workspace_id, f"/{item['item_id']}"),
        json={"reach": 300, "effort": 3, "impact": None},
        headers=token,
    )

    assert response.status_code == 200, response.text
    updated = response.json()["item"]
    assert updated["effort"] == 3 and updated["impact"] is None
    assert updated["provenance"] == {"title": "imported", "reach": "imported", "effort": "human"}


def test_invalid_values_and_required_fields_are_rejected(client: TestClient) -> None:
    workspace_id, token = create(client)
    item = add(client, workspace_id, token, title="x")

    assert client.post(url(workspace_id), json={"reach": 1}, headers=token).status_code == 422
    assert (
        client.post(
            url(workspace_id), json={"title": "x", "impact": 1.5}, headers=token
        ).status_code
        == 422
    )
    patched = client.patch(
        url(workspace_id, f"/{item['item_id']}"), json={"title": None}, headers=token
    )
    assert patched.status_code == 422


def test_dependencies_must_exist_and_cannot_make_a_cycle(client: TestClient) -> None:
    workspace_id, token = create(client)
    a = add(client, workspace_id, token, title="A")
    b = add(client, workspace_id, token, title="B", dependencies=[a["item_id"]])
    assert b["dependencies"] == [a["item_id"]]

    cycle = client.patch(
        url(workspace_id, f"/{a['item_id']}"), json={"dependencies": [b["item_id"]]}, headers=token
    )
    assert cycle.status_code == 422 and "cycle" in cycle.json()["detail"]
    self_dep = client.patch(
        url(workspace_id, f"/{a['item_id']}"), json={"dependencies": [a["item_id"]]}, headers=token
    )
    assert self_dep.status_code == 422

    # Apagar A tira A das dependencias de B.
    assert client.delete(url(workspace_id, f"/{a['item_id']}"), headers=token).status_code == 204
    left = client.get(url(workspace_id), headers=token).json()["items"]
    assert [i["title"] for i in left] == ["B"] and left[0]["dependencies"] == []


def test_dependency_from_another_workspace_is_rejected(client: TestClient) -> None:
    other_id, other_token = create(client)
    foreign = add(client, other_id, other_token, title="Foreign")
    workspace_id, token = create(client)

    response = client.post(
        url(workspace_id), json={"title": "x", "dependencies": [foreign["item_id"]]}, headers=token
    )

    assert response.status_code == 422
    # E o item de um workspace nao se edita com o token de outro.
    patch = client.patch(url(other_id, f"/{foreign['item_id']}"), json={"reach": 1}, headers=token)
    assert patch.status_code == 404


def test_gherkin_csv_import(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    workspace_id, token = create(client)
    caplog.set_level(logging.INFO, logger="app")
    content = "\n".join(
        [
            "id,title,reach,impact,confidence,effort,risk,depends_on,owner",
            "A-1,Secret login revamp,800,high,80%,2,low,,Ana",
            "A-2,SSO for teams,120,3,50,5,high,A-1,Bea",
        ]
    )

    response = client.post(url(workspace_id, "/import"), json={"content": content}, headers=token)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["imported"] == 2 and body["ignored_columns"] == ["owner"]
    first, second = body["items"]
    assert first["external_id"] == "A-1" and first["impact"] == 2.0
    assert set(first["provenance"].values()) == {"imported"}
    assert second["dependencies"] == [first["item_id"]]
    # O texto do visitante nao vai para o log.
    assert "Secret login" not in caplog.text


def test_csv_with_an_invalid_row_imports_nothing(client: TestClient) -> None:
    workspace_id, token = create(client)

    response = client.post(
        url(workspace_id, "/import"),
        json={"content": "title,effort\nOk,1\n,2\nBad,zero\n"},
        headers=token,
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["errors"] == [
        "Row 2: title is empty",
        "Row 3: effort must be a number (got 'zero')",
    ]
    assert client.get(url(workspace_id), headers=token).json()["items"] == []


def test_gherkin_item_from_an_opportunity(client: TestClient) -> None:
    # Given a feedback opportunity from the themes
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    theme = generate(client, workspace_id, token).json()["run"]["themes"][0]
    opportunity = theme["opportunities"][0]

    # When the user adds it to the backlog
    response = client.post(
        url(workspace_id, f"/from-opportunity/{opportunity['opportunity_id']}"), headers=token
    )

    # Then the item has the opportunity title and hypothesis
    assert response.status_code == 201, response.text
    item = response.json()["item"]
    assert item["title"] == opportunity["title"]
    assert item["description"] == opportunity["hypothesis"]
    assert item["provenance"] == {
        "title": "imported",
        "description": "imported",
        "evidence": "imported",
    }
    # And its evidence links back to the opportunity and its theme row count
    link = item["evidence"][0]
    assert link["kind"] == "opportunity" and link["ref"] == opportunity["opportunity_id"]
    assert f"{theme['row_count']} feedback rows" in link["label"]
    rows = {e["ref"] for e in item["evidence"] if e["kind"] == "feedback"}
    theme_rows = client.get(
        f"/api/workspaces/{workspace_id}/feedback/themes/{theme['theme_id']}/rows", headers=token
    ).json()["rows"]
    assert rows and rows <= {r["item_id"] for r in theme_rows}
    assert item["opportunity_linked"] is True

    # A segunda vez devolve o mesmo item.
    again = client.post(
        url(workspace_id, f"/from-opportunity/{opportunity['opportunity_id']}"), headers=token
    )
    assert again.status_code == 200 and again.json()["created"] is False
    assert again.json()["item"]["item_id"] == item["item_id"]

    # Gerar os temas de novo solta a ligacao, mas o retrato fica.
    generate(client, workspace_id, token)
    kept = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert kept["opportunity_linked"] is False
    assert kept["opportunity"]["title"] == opportunity["title"]
    gone = client.post(
        url(workspace_id, f"/from-opportunity/{opportunity['opportunity_id']}"), headers=token
    )
    assert gone.status_code == 404
    assert gone.json()["detail"] == BACKLOG_OPPORTUNITY_NOT_FOUND_DETAIL


def test_gherkin_item_from_a_story_links_the_cited_feedback_rows(client: TestClient) -> None:
    # Given a story created from an opportunity and saved in the workspace
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    opportunity = generate(client, workspace_id, token).json()["run"]["themes"][0]["opportunities"][
        0
    ]
    done = done_event(stream_from(client, workspace_id, token, opportunity).text)
    saved = client.put(
        f"/api/workspaces/{workspace_id}/stories/{done['generation_id']}",
        json={
            "prompt_version": done["prompt_version"],
            "input": opportunity["story_description"],
            "story": done["story"],
            "sources": done["sources"],
            "version": {"author": "ai", "action": "generate"},
            "opportunity": done["opportunity"],
        },
        headers=token,
    )
    assert saved.status_code == 200, saved.text

    # When the user adds it to the backlog
    response = client.post(url(workspace_id, f"/from-story/{done['generation_id']}"), headers=token)

    # Then the item links to the story and to the feedback rows it cited
    assert response.status_code == 201, response.text
    item = response.json()["item"]
    assert item["title"] == "Faster refunds"
    assert item["story"] == {"generation_id": done["generation_id"], "title": "Faster refunds"}
    assert item["story_linked"] is True and item["opportunity_linked"] is True
    kinds = [e["kind"] for e in item["evidence"]]
    assert kinds[:2] == ["story", "opportunity"]
    cited = {s["chunk_id"] for s in done["sources"]}
    assert {e["ref"] for e in item["evidence"] if e["kind"] == "feedback"} == cited

    # Apagar a story solta a ligacao; o item e o retrato ficam.
    deleted = client.delete(
        f"/api/workspaces/{workspace_id}/stories/{done['generation_id']}", headers=token
    )
    assert deleted.status_code == 204
    kept = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert kept["story_linked"] is False and kept["story"]["title"] == "Faster refunds"


def test_story_not_in_the_workspace(client: TestClient) -> None:
    workspace_id, token = create(client)

    response = client.post(url(workspace_id, f"/from-story/{GEN_ID}"), headers=token)

    assert response.status_code == 404
    assert response.json()["detail"] == BACKLOG_STORY_NOT_FOUND_DETAIL


def test_plain_story_becomes_an_item(client: TestClient) -> None:
    workspace_id, token = create(client)
    story = json.loads(FIXTURE.read_text(encoding="utf-8"))
    saved = client.put(
        f"/api/workspaces/{workspace_id}/stories/{GEN_ID}",
        json={"prompt_version": "user_story_v3", "input": "x", "story": story},
        headers=token,
    )
    assert saved.status_code == 200, saved.text

    item = client.post(url(workspace_id, f"/from-story/{GEN_ID}"), headers=token).json()["item"]

    assert item["title"] == story["title"]
    assert [e["kind"] for e in item["evidence"]] == ["story"]
    assert item["opportunity"] is None


def test_without_token_or_with_a_wrong_one_everything_is_404(client: TestClient) -> None:
    workspace_id, _ = create(client)
    wrong = {"X-Workspace-Token": "wrong"}

    assert client.get(url(workspace_id)).status_code == 404
    assert client.get(url(workspace_id), headers=wrong).status_code == 404
    assert client.post(url(workspace_id), json={"title": "x"}, headers=wrong).status_code == 404


def test_deleting_the_workspace_deletes_the_backlog(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, title="x")

    assert client.delete(f"/api/workspaces/{workspace_id}", headers=token).status_code == 200

    with pg.connect() as conn:
        row = conn.execute("SELECT count(*) FROM backlog_items").fetchone()
    assert row is not None and row[0] == 0
