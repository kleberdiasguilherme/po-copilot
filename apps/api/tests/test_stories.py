"""F2-S3: stories guardadas no workspace, com edicao e proveniencia (US-056).

A primeira parte roda sem banco. A segunda precisa de TEST_DATABASE_URL (na
CI, o container pgvector). Nada aqui chama modelo nem Voyage.
"""

import copy
import json
import logging
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import stories
from app.db import Database
from app.main import (
    STORY_LIMIT_DETAIL,
    STORY_NOT_FOUND_DETAIL,
    app,
    get_database,
    get_optional_database,
    get_story_save_rate_limit,
    get_workspace_create_rate_limit,
)
from app.rate_limit import RateLimiter
from tests.test_ask import UnusableDatabase

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"
GENERATION = "a" * 32


def story() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def body(**overrides: object) -> dict:
    data: dict[str, object] = {
        "prompt_version": "user_story_v3",
        "input": "Shoppers abandon checkout when asked to create an account.",
        "story": story(),
        "sources": None,
        "edited_sections": [],
    }
    data.update(overrides)
    return data


# --- sem banco ---------------------------------------------------------------


@pytest.fixture
def bare_client() -> Iterator[TestClient]:
    app.dependency_overrides[get_database] = UnusableDatabase
    app.dependency_overrides[get_story_save_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_story_routes_without_token_are_the_workspace_404(bare_client: TestClient) -> None:
    base = f"/api/workspaces/{uuid.uuid4()}/stories"
    responses = [
        bare_client.put(f"{base}/{GENERATION}", json=body()),
        bare_client.get(base),
        bare_client.delete(f"{base}/{GENERATION}"),
    ]
    for response in responses:
        assert response.status_code == 404
        assert response.json() == {"detail": "Workspace not found."}


@pytest.mark.parametrize(
    "generation_id", ["local-1734450000000", "A" * 32, "a" * 31, "../" + "a" * 29]
)
def test_generation_id_must_be_the_api_format(bare_client: TestClient, generation_id: str) -> None:
    # So stories com id da API vao ao banco: um id local fica so no navegador.
    response = bare_client.put(
        f"/api/workspaces/{uuid.uuid4()}/stories/{generation_id}",
        json=body(),
        headers={"X-Workspace-Token": "t"},
    )
    assert response.status_code in (404, 422)


def _broken_story() -> dict:
    data = story()
    del data["acceptance_criteria"]
    return data


@pytest.mark.parametrize(
    "overrides",
    [
        {"story": _broken_story()},
        {"edited_sections": ["problem_and_evidence"]},
        {"edited_sections": ["everything"]},
        {"input": ""},
        {"input": "x" * 4001},
        {"prompt_version": ""},
        {"owner": "someone"},
        {"story": {**story(), "title": "x" * (stories.MAX_STORY_JSON_BYTES + 1)}},
        {"sources": [{"text": "x" * (stories.MAX_SOURCES_JSON_BYTES + 1)}]},
    ],
)
def test_body_is_checked_before_the_database(bare_client: TestClient, overrides: dict) -> None:
    response = bare_client.put(
        f"/api/workspaces/{uuid.uuid4()}/stories/{GENERATION}",
        json=body(**overrides),
        headers={"X-Workspace-Token": "t"},
    )
    assert response.status_code == 422


def test_edited_story_looser_than_the_model_schema_is_accepted() -> None:
    # O usuario pode deixar 2 criterios ou apagar as perguntas: a tela mostra
    # igual, e o schema do modelo (3 a 5 criterios) nao vale para edicao.
    data = story()
    data["acceptance_criteria"] = data["acceptance_criteria"][:2]
    data["open_questions"] = []
    record = stories.StoryRecordIn.model_validate(body(story=data))
    assert len(record.story.acceptance_criteria) == 2
    # Os campos do v3 passam como vieram.
    assert record.story.model_dump()["problem_and_evidence"] == story()["problem_and_evidence"]


def test_edited_sections_become_a_set_in_screen_order() -> None:
    record = stories.StoryRecordIn.model_validate(
        body(edited_sections=["success_metric", "story", "success_metric"])
    )
    assert record.edited_sections == ["story", "success_metric"]


# Gherkin US-056, "IA nao sobrescreve edicao": o usuario editou os criterios e
# pediu para encurtar. Sem confirmar, os criterios dele ficam.
def test_ai_refinement_keeps_the_edited_criteria_unless_confirmed() -> None:
    current = story()
    current["acceptance_criteria"][0]["scenario"] = "Written by the PO"
    shortened = copy.deepcopy(story())
    shortened["title"] = "Shorter title"
    shortened["acceptance_criteria"] = shortened["acceptance_criteria"][:3]
    shortened["definition_of_done"] = ["Shipped"]

    merged, kept = stories.protect_edits(current, shortened, ["acceptance_criteria"])
    assert kept == ["acceptance_criteria"]
    assert merged["acceptance_criteria"] == current["acceptance_criteria"]
    # O resto vem do refinamento.
    assert merged["title"] == "Shorter title"
    assert merged["definition_of_done"] == ["Shipped"]

    replaced, kept = stories.protect_edits(
        current, shortened, ["acceptance_criteria"], replace=["acceptance_criteria"]
    )
    assert kept == []
    assert replaced["acceptance_criteria"] == shortened["acceptance_criteria"]


def test_protect_edits_keeps_every_field_of_the_story_section() -> None:
    current = story()
    current["as_a"] = "returning shopper"
    incoming = {**story(), "title": "New", "as_a": "anyone", "so_that": "new benefit"}
    merged, kept = stories.protect_edits(current, incoming, ["story"])
    assert kept == ["story"]
    for field in ("title", "as_a", "i_want", "so_that"):
        assert merged[field] == current[field]


# --- com banco ---------------------------------------------------------------


@pytest.fixture
def client(pg: Database) -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_story_save_rate_limit] = lambda: RateLimiter(1000, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def create(client: TestClient) -> tuple[str, dict[str, str]]:
    created = client.post("/api/workspaces").json()
    return created["workspace_id"], {"X-Workspace-Token": created["workspace_token"]}


def save(client: TestClient, workspace_id: str, token: dict, generation: str = GENERATION, **kw):
    return client.put(
        f"/api/workspaces/{workspace_id}/stories/{generation}", json=body(**kw), headers=token
    )


def listed(client: TestClient, workspace_id: str, token: dict) -> list[dict]:
    response = client.get(f"/api/workspaces/{workspace_id}/stories", headers=token)
    assert response.status_code == 200
    return response.json()["stories"]


# Gherkin US-056, "Editar uma secao": so o DoD muda, e fica marcado.
def test_editing_one_section_changes_only_it_and_records_provenance(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    first = save(client, workspace_id, token)
    assert first.status_code == 200
    assert first.json()["edited_sections"] == []

    edited = story()
    edited["definition_of_done"] = ["Reviewed by the PO", "Deployed behind a flag"]
    caplog.set_level(logging.INFO, logger="app.main")
    second = save(client, workspace_id, token, story=edited, edited_sections=["definition_of_done"])
    assert second.status_code == 200

    [stored] = listed(client, workspace_id, token)
    assert stored["edited_sections"] == ["definition_of_done"]
    assert stored["story"]["definition_of_done"] == edited["definition_of_done"]
    original = story()
    for key in original:
        if key != "definition_of_done":
            assert stored["story"][key] == original[key], key
    assert stored["updated_at"] >= stored["created_at"]
    # O texto da story nao vai para o log; so ids e as secoes.
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "story saved" in logged
    assert "Reviewed by the PO" not in logged
    assert original["title"] not in logged


def test_sources_are_stored_with_the_story(client: TestClient) -> None:
    workspace_id, token = create(client)
    sources = [
        {
            "chunk_id": str(uuid.uuid4()),
            "document_id": str(uuid.uuid4()),
            "document_title": "Checkout study",
            "text": "7 of 12 participants stopped at the account step.",
            "similarity": 0.61,
        }
    ]
    assert save(client, workspace_id, token, sources=sources).status_code == 200
    [stored] = listed(client, workspace_id, token)
    assert stored["sources"] == sources


def test_list_is_newest_first_and_scoped_to_the_workspace(client: TestClient) -> None:
    workspace_id, token = create(client)
    other_id, other_token = create(client)
    save(client, workspace_id, token, generation="1" * 32)
    save(client, workspace_id, token, generation="2" * 32)
    save(client, other_id, other_token, generation="3" * 32)
    assert [s["generation_id"] for s in listed(client, workspace_id, token)] == [
        "2" * 32,
        "1" * 32,
    ]
    assert [s["generation_id"] for s in listed(client, other_id, other_token)] == ["3" * 32]


def test_wrong_token_cannot_read_write_or_delete(client: TestClient) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token)
    wrong = {"X-Workspace-Token": "not-the-token"}
    assert save(client, workspace_id, wrong).status_code == 404
    assert client.get(f"/api/workspaces/{workspace_id}/stories", headers=wrong).status_code == 404
    assert (
        client.delete(
            f"/api/workspaces/{workspace_id}/stories/{GENERATION}", headers=wrong
        ).status_code
        == 404
    )
    assert len(listed(client, workspace_id, token)) == 1


def test_delete_story_and_unknown_story(client: TestClient) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token)
    url = f"/api/workspaces/{workspace_id}/stories/{GENERATION}"
    assert client.delete(url, headers=token).status_code == 204
    assert listed(client, workspace_id, token) == []
    again = client.delete(url, headers=token)
    assert again.status_code == 404
    assert again.json() == {"detail": STORY_NOT_FOUND_DETAIL}


def test_story_limit_counts_new_stories_only(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stories, "MAX_STORIES", 2)
    workspace_id, token = create(client)
    assert save(client, workspace_id, token, generation="1" * 32).status_code == 200
    assert save(client, workspace_id, token, generation="2" * 32).status_code == 200
    full = save(client, workspace_id, token, generation="3" * 32)
    assert full.status_code == 409
    assert full.json() == {"detail": STORY_LIMIT_DETAIL}
    # Trocar uma que ja existe continua valendo.
    assert save(client, workspace_id, token, generation="1" * 32).status_code == 200


def test_deleting_the_workspace_deletes_its_stories(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token)
    assert client.delete(f"/api/workspaces/{workspace_id}", headers=token).status_code == 200
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT count(*) FROM stories WHERE workspace_id = %s", (workspace_id,)
        ).fetchone()
    assert row is not None and row[0] == 0


# --- versoes (US-058) ----------------------------------------------------------


def versions_of(client: TestClient, workspace_id: str, token: dict) -> list[dict]:
    [stored] = listed(client, workspace_id, token)
    return stored["versions"]


# Gherkin US-057, "Gerar so criterios": uma versao nova com o nome da acao.
def test_each_save_with_a_version_records_author_action_and_section(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token, version={"author": "ai", "action": "generate"})
    edited = story()
    edited["definition_of_done"] = ["Reviewed by the PO"]
    save(
        client,
        workspace_id,
        token,
        story=edited,
        edited_sections=["definition_of_done"],
        version={"author": "user", "action": "edit", "section": "definition_of_done"},
    )
    refined = copy.deepcopy(edited)
    refined["acceptance_criteria"] = refined["acceptance_criteria"][:1]
    caplog.set_level(logging.INFO, logger="app.main")
    response = save(
        client,
        workspace_id,
        token,
        story=refined,
        edited_sections=["definition_of_done"],
        version={"author": "ai", "action": "criteria_only", "section": "acceptance_criteria"},
    )
    assert response.status_code == 200
    assert [v["number"] for v in response.json()["versions"]] == [1, 2, 3]

    versions = versions_of(client, workspace_id, token)
    assert [(v["number"], v["author"], v["action"], v["section"]) for v in versions] == [
        (1, "ai", "generate", None),
        (2, "user", "edit", "definition_of_done"),
        (3, "ai", "criteria_only", "acceptance_criteria"),
    ]
    assert versions[0]["story"] == story()
    assert versions[1]["story"]["definition_of_done"] == ["Reviewed by the PO"]
    assert len(versions[2]["story"]["acceptance_criteria"]) == 1
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "version=ai:criteria_only:acceptance_criteria" in logged
    assert "Reviewed by the PO" not in logged


def test_save_without_version_adds_none(client: TestClient) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token, version={"author": "ai", "action": "generate"})
    save(client, workspace_id, token)
    assert len(versions_of(client, workspace_id, token)) == 1


@pytest.mark.parametrize(
    "version",
    [
        {"author": "robot", "action": "edit"},
        {"author": "user", "action": "rewrite_everything"},
        {"author": "user", "action": "edit", "section": "problem_and_evidence"},
        {"author": "user", "action": "edit", "note": "x"},
    ],
)
def test_version_is_checked_before_the_database(bare_client: TestClient, version: dict) -> None:
    response = bare_client.put(
        f"/api/workspaces/{uuid.uuid4()}/stories/{GENERATION}",
        json=body(version=version),
        headers={"X-Workspace-Token": "t"},
    )
    assert response.status_code == 422


def test_only_the_newest_versions_of_a_story_are_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stories, "MAX_VERSIONS_PER_STORY", 3)
    workspace_id, token = create(client)
    for _ in range(5):
        save(client, workspace_id, token, version={"author": "user", "action": "edit"})
    assert [v["number"] for v in versions_of(client, workspace_id, token)] == [3, 4, 5]


def test_workspace_version_cap_drops_the_oldest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, pg: Database
) -> None:
    monkeypatch.setattr(stories, "MAX_VERSIONS_PER_WORKSPACE", 3)
    workspace_id, token = create(client)
    for generation in ("1" * 32, "2" * 32):
        for _ in range(2):
            save(
                client,
                workspace_id,
                token,
                generation=generation,
                version={"author": "user", "action": "edit"},
            )
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT count(*) FROM story_versions WHERE workspace_id = %s", (workspace_id,)
        ).fetchone()
    assert row is not None and row[0] == 3
    by_story = {s["generation_id"]: s["versions"] for s in listed(client, workspace_id, token)}
    assert [v["number"] for v in by_story["2" * 32]] == [1, 2]
    assert [v["number"] for v in by_story["1" * 32]] == [2]


def test_deleting_a_story_deletes_its_versions(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token, version={"author": "ai", "action": "generate"})
    url = f"/api/workspaces/{workspace_id}/stories/{GENERATION}"
    assert client.delete(url, headers=token).status_code == 204
    with pg.connect() as conn:
        row = conn.execute("SELECT count(*) FROM story_versions").fetchone()
    assert row is not None and row[0] == 0


def test_expired_workspace_takes_its_stories_with_it(client: TestClient, pg: Database) -> None:
    workspace_id, token = create(client)
    save(client, workspace_id, token, version={"author": "ai", "action": "generate"})
    with pg.connect() as conn:
        conn.execute(
            "UPDATE workspaces SET last_used_at = now() - interval '8 days' WHERE id = %s",
            (workspace_id,),
        )
    assert client.get(f"/api/workspaces/{workspace_id}/stories", headers=token).status_code == 404
    with pg.connect() as conn:
        row = conn.execute("SELECT count(*) FROM stories").fetchone()
        versions = conn.execute("SELECT count(*) FROM story_versions").fetchone()
    assert row is not None and row[0] == 0
    assert versions is not None and versions[0] == 0
