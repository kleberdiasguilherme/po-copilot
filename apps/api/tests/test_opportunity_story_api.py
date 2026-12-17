"""Da oportunidade a story, com banco (F3-S4, US-064).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. A Voyage e o modelo sao falsos: nada sai para a rede.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import (
    OPPORTUNITY_NOT_FOUND_DETAIL,
    app,
    get_ask_rate_limit,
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
from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.rate_limit import RateLimiter
from tests.test_feedback_themes_api import create, generate, import_csv, theme_reply
from tests.voyage_fake import FakeVoyage, fake_embedder, topic_vector

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"
SOURCE = re.compile(r'<source id="(S\d+)" title="[^"]*">\n(.*?)\n</source>', re.DOTALL)


def story_stream(**kwargs: Any) -> Iterator[str | Completion]:
    """O modelo falso da story: cita as 4 primeiras palavras de S1 (confere) e
    inventa uma citacao de S2 (nao confere)."""
    message = kwargs["messages"][0]["content"]
    found = SOURCE.findall(message)
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["title"] = "Faster refunds"
    data["problem_and_evidence"] = [
        {
            "claim": "Refunds are slow.",
            "kind": "evidence",
            "citation": {"source_id": found[0][0], "quote": " ".join(found[0][1].split()[:4])},
        },
        {
            "claim": "Everyone churns.",
            "kind": "evidence",
            "citation": {"source_id": "S2", "quote": "everyone churns over refunds"},
        },
    ]
    text = json.dumps(data)
    yield text[:40]
    yield text[40:]
    yield Completion(
        text=text,
        model="claude-haiku-5-5",
        input_tokens=1500,
        output_tokens=900,
        latency_ms=5000,
        stop_reason="end_turn",
    )


class Env:
    def __init__(self) -> None:
        self.voyage = FakeVoyage()
        self.voyage.embed = topic_vector
        self.provider = create_autospec(AnthropicProvider, instance=True)
        self.provider.complete.side_effect = theme_reply
        self.provider.stream.side_effect = story_stream
        self.rate_limit = RateLimiter(10, 3600)


@pytest.fixture
def env(pg: Database) -> Iterator[Env]:
    e = Env()
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_feedback_import_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_ask_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(e.voyage)
    app.dependency_overrides[get_provider] = lambda: e.provider
    app.dependency_overrides[get_theme_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_theme_daily_quota] = lambda: RateLimiter(100, 24 * 3600)
    app.dependency_overrides[get_rate_limit] = lambda: e.rate_limit
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(20, 24 * 3600)
    app.dependency_overrides[get_byok_rate_limit] = lambda: RateLimiter(100, 3600)
    yield e
    app.dependency_overrides.clear()


@pytest.fixture
def client(env: Env) -> TestClient:
    return TestClient(app)


def themes_with_opportunity(client: TestClient) -> tuple[str, dict[str, str], dict, dict]:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    theme = generate(client, workspace_id, token).json()["run"]["themes"][0]
    return workspace_id, token, theme, theme["opportunities"][0]


def stream_from(
    client: TestClient, workspace_id: str, token: dict[str, str], opportunity: dict
) -> Any:
    body = {
        "description": opportunity["story_description"],
        "sources": {"workspace_id": workspace_id, "opportunity_id": opportunity["opportunity_id"]},
    }
    return client.post("/api/user-story/stream", json=body, headers=token)


def done_event(text: str) -> dict:
    block = next(b for b in text.split("\n\n") if b.startswith("event: done"))
    return json.loads(block.split("data: ", 1)[1])


def test_gherkin_from_the_story_back_to_the_original_feedback_rows(
    client: TestClient, env: Env
) -> None:
    # Given a story created from an opportunity
    workspace_id, token, theme, opportunity = themes_with_opportunity(client)
    assert opportunity["story_description"].startswith("Opportunity from customer feedback:")
    assert opportunity["stories"] == []
    voyage_calls = len(env.voyage.requests)

    response = stream_from(client, workspace_id, token, opportunity)

    assert response.status_code == 200, response.text
    done = done_event(response.text)
    # As linhas do tema foram ao modelo como fontes, sem busca na Voyage.
    message = env.provider.stream.call_args.kwargs["messages"][0]["content"]
    assert "rows of customer feedback" in message
    assert "refund" in message.lower()
    assert len(env.voyage.requests) == voyage_calls
    sources = done["sources"]
    assert sources and all(s["kind"] == "feedback" for s in sources)
    assert all(s["document_id"] == theme["theme_id"] for s in sources)
    assert done["opportunity"]["opportunity_id"] == opportunity["opportunity_id"]
    assert done["opportunity"]["theme_name"] == theme["name"]
    # A citacao da linha confere; a inventada vira premissa.
    claims = done["story"]["problem_and_evidence"]
    assert [c["kind"] for c in claims] == ["evidence", "assumption"]
    assert claims[0]["citation"]["source_id"] == "S1"

    saved = client.put(
        f"/api/workspaces/{workspace_id}/stories/{done['generation_id']}",
        json={
            "prompt_version": done["prompt_version"],
            "input": opportunity["story_description"],
            "story": done["story"],
            "sources": sources,
            "version": {"author": "ai", "action": "generate"},
            "opportunity": done["opportunity"],
        },
        headers=token,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["opportunity_linked"] is True

    # When the user opens the story's evidence
    # Then they can navigate story -> opportunity -> theme -> original feedback rows
    stored = client.get(f"/api/workspaces/{workspace_id}/stories", headers=token).json()
    story = stored["stories"][0]
    assert story["opportunity"]["opportunity_id"] == opportunity["opportunity_id"]
    themes = client.get(f"/api/workspaces/{workspace_id}/feedback/themes", headers=token).json()
    linked = themes["run"]["themes"][0]["opportunities"][0]
    assert linked["stories"][0]["generation_id"] == done["generation_id"]
    assert linked["stories"][0]["title"] == "Faster refunds"
    rows = client.get(
        f"/api/workspaces/{workspace_id}/feedback/themes/{story['opportunity']['theme_id']}/rows",
        headers=token,
    ).json()["rows"]
    cited = sources[0]["chunk_id"]
    assert cited in {r["item_id"] for r in rows}
    assert next(r for r in rows if r["item_id"] == cited)["original_id"].startswith("R-")


def test_an_edit_keeps_the_link_and_regenerating_themes_keeps_the_snapshot(
    client: TestClient,
) -> None:
    workspace_id, token, _, opportunity = themes_with_opportunity(client)
    done = done_event(stream_from(client, workspace_id, token, opportunity).text)
    url = f"/api/workspaces/{workspace_id}/stories/{done['generation_id']}"
    record = {
        "prompt_version": done["prompt_version"],
        "input": opportunity["story_description"],
        "story": done["story"],
        "sources": done["sources"],
    }
    client.put(url, json={**record, "opportunity": done["opportunity"]}, headers=token)
    # Uma edicao, sem a oportunidade no corpo: a ligacao fica.
    edited = client.put(
        url, json={**record, "edited_sections": ["assumptions"]}, headers=token
    ).json()
    assert edited["opportunity_linked"] is True
    assert edited["opportunity"]["title"] == opportunity["title"]

    # Gerar os temas de novo apaga a oportunidade: a story fica, com o retrato.
    generate(client, workspace_id, token)
    story = client.get(f"/api/workspaces/{workspace_id}/stories", headers=token).json()["stories"][
        0
    ]
    assert story["opportunity_linked"] is False
    assert story["opportunity"]["opportunity_id"] == opportunity["opportunity_id"]
    assert story["sources"][0]["kind"] == "feedback"


def test_an_old_opportunity_is_404_and_spends_nothing(client: TestClient, env: Env) -> None:
    workspace_id, token, _, opportunity = themes_with_opportunity(client)
    generate(client, workspace_id, token)
    response = stream_from(client, workspace_id, token, opportunity)
    assert response.status_code == 404
    assert response.json()["detail"] == OPPORTUNITY_NOT_FOUND_DETAIL
    env.provider.stream.assert_not_called()
    assert env.rate_limit.remaining("testclient") == 10


def test_an_opportunity_of_another_workspace_is_404(client: TestClient, env: Env) -> None:
    _, _, _, opportunity = themes_with_opportunity(client)
    other_id, other_token = create(client)
    response = stream_from(client, other_id, other_token, opportunity)
    assert response.status_code == 404
    env.provider.stream.assert_not_called()


def test_a_link_to_another_workspace_opportunity_is_kept_only_as_snapshot(
    client: TestClient,
) -> None:
    _, _, theme, opportunity = themes_with_opportunity(client)
    other_id, other_token = create(client)
    link = {
        "opportunity_id": opportunity["opportunity_id"],
        "title": opportunity["title"],
        "theme_id": theme["theme_id"],
        "theme_name": theme["name"],
    }
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    response = client.put(
        f"/api/workspaces/{other_id}/stories/{'a' * 32}",
        json={"prompt_version": "user_story_v3", "input": "x", "story": data, "opportunity": link},
        headers=other_token,
    )
    assert response.status_code == 200, response.text
    assert response.json()["opportunity_linked"] is False


def test_opportunity_without_embeddings_key_still_generates(client: TestClient) -> None:
    workspace_id, token, _, opportunity = themes_with_opportunity(client)
    app.dependency_overrides[get_embedder] = lambda: None
    response = stream_from(client, workspace_id, token, opportunity)
    assert response.status_code == 200, response.text
    assert done_event(response.text)["sources"][0]["kind"] == "feedback"
