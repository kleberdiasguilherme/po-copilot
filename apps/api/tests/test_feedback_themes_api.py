"""Rotas dos temas de feedback (F3, US-062, US-063).

Os testes sem banco conferem os erros que saem antes de abrir o banco. Os de
banco rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. A Voyage e o modelo sao falsos: nada sai para a rede.
"""

import json
import logging
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import (
    THEME_DAILY_QUOTA_DETAIL,
    THEMES_NOT_CONFIGURED_DETAIL,
    THEMES_TOO_FEW_DETAIL,
    app,
    get_byok_provider_factory,
    get_byok_rate_limit,
    get_database,
    get_embedder,
    get_feedback_import_rate_limit,
    get_optional_database,
    get_provider,
    get_theme_daily_quota,
    get_theme_rate_limit,
    get_workspace_create_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.rate_limit import RateLimiter
from tests.voyage_fake import FakeVoyage, fake_embedder, topic_vector

TOKEN = {"X-Workspace-Token": "some-token"}


@pytest.fixture
def bare_client() -> Iterator[TestClient]:
    # Um banco que nunca e aberto: os erros daqui saem antes dele.
    app.dependency_overrides[get_database] = lambda: object()
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_theme_routes_without_token_are_404(bare_client: TestClient) -> None:
    workspace = uuid.uuid4()
    base = f"/api/workspaces/{workspace}/feedback/themes"
    assert bare_client.post(base).status_code == 404
    assert bare_client.get(base).status_code == 404
    assert bare_client.get(f"{base}/{uuid.uuid4()}/rows").status_code == 404


def test_malformed_user_key_is_422_before_anything(bare_client: TestClient) -> None:
    response = bare_client.post(
        f"/api/workspaces/{uuid.uuid4()}/feedback/themes",
        headers={**TOKEN, "X-User-Api-Key": "not-a-key"},
    )
    assert response.status_code == 422
    assert "not-a-key" not in response.text


def test_without_embeddings_key_is_503(bare_client: TestClient) -> None:
    app.dependency_overrides[get_embedder] = lambda: None
    response = bare_client.post(f"/api/workspaces/{uuid.uuid4()}/feedback/themes", headers=TOKEN)
    assert response.status_code == 503
    assert response.json()["detail"] == THEMES_NOT_CONFIGURED_DETAIL


# --- Com banco ---------------------------------------------------------------

SAMPLE = re.compile(r'<sample id="(F\d+)">\n(.*?)\n</sample>', re.DOTALL)


def theme_reply(**kwargs: Any) -> Completion:
    """O modelo falso: cita as 3 primeiras palavras da primeira amostra (uma
    citacao que confere) e inventa uma segunda (que nao confere)."""
    message = kwargs["messages"][0]["content"]
    first_id, first_text = SAMPLE.findall(message)[0]
    topic = next((t for t in ("refund", "login", "export") if t in message.lower()), "other")
    payload = {
        "coherent": True,
        "name": f"{topic.title()} problems",
        "summary": f"Customers report {topic} problems.",
        "sentiment": "negative",
        "quotes": [
            {"sample_id": first_id, "quote": " ".join(first_text.split()[:3])},
            {"sample_id": first_id, "quote": "words that are not in the row"},
        ],
        "opportunities": [
            {
                "title": f"Fix {topic}",
                "hypothesis": f"If we fix {topic}, then fewer tickets, because rows say so.",
            }
        ],
    }
    return Completion(
        text=json.dumps(payload),
        model="claude-haiku-5-5",
        input_tokens=1200,
        output_tokens=300,
        latency_ms=2000,
        stop_reason="end_turn",
    )


@dataclass
class Env:
    voyage: FakeVoyage
    provider: AnthropicProvider
    rate_limit: RateLimiter
    quota: RateLimiter


@pytest.fixture
def env(pg: Database) -> Iterator[Env]:
    voyage = FakeVoyage()
    voyage.embed = topic_vector
    provider = create_autospec(AnthropicProvider, instance=True)
    provider.complete.side_effect = theme_reply
    e = Env(voyage, provider, RateLimiter(100, 3600), RateLimiter(100, 24 * 3600))
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_feedback_import_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(voyage)
    app.dependency_overrides[get_provider] = lambda: provider
    app.dependency_overrides[get_theme_rate_limit] = lambda: e.rate_limit
    app.dependency_overrides[get_theme_daily_quota] = lambda: e.quota
    app.dependency_overrides[get_byok_rate_limit] = lambda: RateLimiter(100, 3600)
    yield e
    app.dependency_overrides.clear()


@pytest.fixture
def client(env: Env) -> TestClient:
    return TestClient(app)


def create(client: TestClient) -> tuple[str, dict[str, str]]:
    body = client.post("/api/workspaces").json()
    return body["workspace_id"], {"X-Workspace-Token": body["workspace_token"]}


# 3 temas (refund 5 linhas com 1 copia, login 4, export 3), 2 avulsas e ruido.
CSV = "\n".join(
    [
        "id,date,source,segment,text",
        "R-1,2026-11-02,ticket,smb,The refund took three weeks to arrive.",
        "R-2,2026-11-03,nps,smb,Still waiting for my refund after cancelling.",
        "R-3,2026-11-04,review,smb,No refund was issued for the double charge.",
        "R-4,2026-10-05,ticket,enterprise,Asked twice for a refund and nothing happened.",
        "R-5,2026-11-06,ticket,smb,The refund took three weeks to arrive.",
        "R-6,2026-11-07,ticket,smb,Refund policy is unclear on the pricing page.",
        "L-1,2026-11-02,review,enterprise,The login page loops after SSO.",
        "L-2,2026-11-03,review,enterprise,Cannot login with two factor codes.",
        "L-3,2026-10-04,review,mid-market,Login fails every Monday morning.",
        "L-4,2026-11-05,review,enterprise,Login session expires too fast.",
        "E-1,2026-11-02,ticket,mid-market,The export to CSV drops columns.",
        "E-2,2026-11-03,nps,mid-market,Export takes forever for big projects.",
        "E-3,2026-11-04,review,mid-market,Excel opens the export with broken accents.",
        "O-1,2026-11-05,nps,smb,Love the new kanban colors a lot.",
        "N-1,2026-11-06,nps,smb,ok",
    ]
)
MAPPING = {"text": "text", "id": "id", "date": "date", "source": "source", "segment": "segment"}


def import_csv(client: TestClient, workspace_id: str, token: dict[str, str], content: str = CSV):
    response = client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "csv", "content": content, "mapping": MAPPING},
        headers=token,
    )
    assert response.status_code == 201, response.text


def generate(client: TestClient, workspace_id: str, token: dict[str, str], **headers: str):
    return client.post(
        f"/api/workspaces/{workspace_id}/feedback/themes", headers={**token, **headers}
    )


def test_gherkin_every_theme_shows_count_and_a_quote_that_opens_the_row(
    client: TestClient, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    # Given the feedback is imported
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    caplog.set_level(logging.INFO, logger="app")

    # When themes are generated
    response = generate(client, workspace_id, token)

    assert response.status_code == 200, response.text
    body = response.json()
    run = body["run"]
    assert body["stale"] is False
    assert run["prompt_version"] == "feedback_theme_v1"
    assert run["mode"] == "demo"
    assert run["current_period"] == "2026-11" and run["previous_period"] == "2026-10"
    names = [t["name"] for t in run["themes"]]
    assert names[:3] == ["Refund problems", "Login problems", "Export problems"]
    refund = run["themes"][0]
    # Then every theme shows its item count (a copia de R-1 conta) ...
    assert refund["row_count"] == 6 and refund["unique_count"] == 5
    assert refund["sources"] == {"ticket": 4, "nps": 1, "review": 1}
    assert refund["strength"] == "medium"
    login = run["themes"][1]
    assert login["strength"] == "weak" and login["strength_reason"] == "4 rows, 1 source"
    for theme in run["themes"]:
        # ... and at least one representative quote, checked against the row
        assert theme["quotes"], theme
        quote = theme["quotes"][0]
        assert quote["origin"] == "model"
        assert quote["quote"] in quote["row"]["text"]
        # the invented quote was removed
        assert theme["quotes_removed"] == 1
    # And clicking a quote opens the original row with its id
    assert refund["quotes"][0]["row"]["original_id"].startswith("R-")
    assert refund["opportunities"][0]["strength"] == "medium"
    # Uma chamada por tema, so com amostras; o ruido nao vai a lugar nenhum.
    assert env.provider.complete.call_count == len(run["themes"])
    assert "ok" not in env.voyage.texts
    # A copia de duplicata nao vira vetor.
    assert env.voyage.texts.count("The refund took three weeks to arrive.") == 1
    # O texto do feedback nunca vai para o log.
    assert "three weeks" not in caplog.text
    assert "feedback themes" in caplog.text


def test_theme_rows_lists_every_original_row(client: TestClient) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    refund = generate(client, workspace_id, token).json()["run"]["themes"][0]

    rows = client.get(
        f"/api/workspaces/{workspace_id}/feedback/themes/{refund['theme_id']}/rows",
        headers=token,
    ).json()["rows"]

    assert sorted(r["original_id"] for r in rows) == ["R-1", "R-2", "R-3", "R-4", "R-5", "R-6"]
    copy = next(r for r in rows if r["original_id"] == "R-5")
    assert copy["duplicate_of"] is not None


def test_themes_are_stored_and_marked_stale_after_a_new_import(client: TestClient) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    url = f"/api/workspaces/{workspace_id}/feedback/themes"
    assert client.get(url, headers=token).json()["run"] is None
    first = generate(client, workspace_id, token).json()["run"]

    stored = client.get(url, headers=token).json()
    assert stored["run"]["run_id"] == first["run_id"]
    assert stored["stale"] is False

    import_csv(
        client,
        workspace_id,
        token,
        "id,date,source,segment,text\nX-1,2026-11-09,ticket,smb,Another refund complaint here.",
    )
    after = client.get(url, headers=token).json()
    assert after["stale"] is True
    assert after["current_total_rows"] == after["run"]["total_rows"] + 1

    # Gerar de novo troca a geracao.
    second = generate(client, workspace_id, token).json()
    assert second["run"]["run_id"] != first["run_id"]
    assert second["stale"] is False


def test_clearing_feedback_deletes_the_themes(client: TestClient) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    generate(client, workspace_id, token)
    client.delete(f"/api/workspaces/{workspace_id}/feedback", headers=token)
    body = client.get(f"/api/workspaces/{workspace_id}/feedback/themes", headers=token).json()
    assert body["run"] is None


def test_too_few_rows_is_422_without_spending(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    import_csv(
        client,
        workspace_id,
        token,
        "id,date,source,segment,text\nA,,,,ok\nB,,,,The refund is late again.",
    )
    response = generate(client, workspace_id, token)
    assert response.status_code == 422
    assert response.json()["detail"] == THEMES_TOO_FEW_DETAIL
    assert env.voyage.requests == []
    assert env.provider.complete.call_count == 0
    assert env.rate_limit.remaining("testclient") == 100


def test_daily_quota_blocks_and_returns_the_ip_slot(client: TestClient, env: Env) -> None:
    env.quota = RateLimiter(0, 24 * 3600)
    app.dependency_overrides[get_theme_daily_quota] = lambda: env.quota
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    response = generate(client, workspace_id, token)
    assert response.status_code == 429
    assert response.json()["detail"] == THEME_DAILY_QUOTA_DETAIL.format(limit=0)
    assert env.provider.complete.call_count == 0
    assert env.rate_limit.remaining("testclient") == 100


def test_user_key_skips_the_demo_limits(client: TestClient, env: Env) -> None:
    env.quota = RateLimiter(0, 24 * 3600)
    app.dependency_overrides[get_theme_daily_quota] = lambda: env.quota
    seen: list[tuple[str, str]] = []

    def factory(key: str, model: str) -> AnthropicProvider:
        seen.append((key, model))
        return env.provider

    app.dependency_overrides[get_byok_provider_factory] = lambda: factory
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    key = "sk-ant-api03-" + "x" * 40
    response = generate(client, workspace_id, token, **{"X-User-Api-Key": key})
    assert response.status_code == 200, response.text
    assert response.json()["run"]["mode"] == "byok"
    assert seen == [(key, "claude-haiku-5-5")]


def test_rows_of_another_workspace_theme_are_404(client: TestClient) -> None:
    workspace_id, token = create(client)
    import_csv(client, workspace_id, token)
    theme_id = generate(client, workspace_id, token).json()["run"]["themes"][0]["theme_id"]
    other_id, other_token = create(client)
    response = client.get(
        f"/api/workspaces/{other_id}/feedback/themes/{theme_id}/rows", headers=other_token
    )
    assert response.status_code == 404
