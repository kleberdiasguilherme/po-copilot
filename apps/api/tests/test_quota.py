"""Cota visivel (US-047): GET /api/quota.

Escritos antes do codigo. O que defendem: ler a cota nunca a consome, nunca
chama o modelo, e o numero bate com o que os limites do demo vao fazer na
proxima geracao.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import (
    DAILY_QUOTA_KEY,
    app,
    get_daily_quota,
    get_provider,
    get_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.rate_limit import RateLimiter

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_valid.json"


@pytest.fixture
def provider() -> AnthropicProvider:
    mock = create_autospec(AnthropicProvider, instance=True)
    mock.complete.return_value = Completion(
        text=FIXTURE.read_text(encoding="utf-8"),
        model="claude-sonnet-5",
        input_tokens=812,
        output_tokens=433,
        latency_ms=5210,
        stop_reason="end_turn",
    )
    return mock


@pytest.fixture
def limiter() -> RateLimiter:
    return RateLimiter(limit=3, window_seconds=3600)


@pytest.fixture
def quota() -> RateLimiter:
    return RateLimiter(limit=10, window_seconds=24 * 3600)


@pytest.fixture
def client(
    provider: AnthropicProvider, limiter: RateLimiter, quota: RateLimiter
) -> Iterator[TestClient]:
    app.dependency_overrides[get_provider] = lambda: provider
    app.dependency_overrides[get_rate_limit] = lambda: limiter
    app.dependency_overrides[get_daily_quota] = lambda: quota
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_fresh_quota_shows_every_generation_left(client: TestClient) -> None:
    response = client.get("/api/quota")

    assert response.status_code == 200
    body = response.json()
    assert body["demo_available"] is True
    assert body["demo_model"] == settings.demo_model
    assert body["daily_limit"] == 10
    assert body["remaining_today"] == 10
    assert body["per_ip_limit"] == 3
    assert body["per_ip_window_minutes"] == 60
    assert body["remaining_for_you"] == 3
    # O que a tela mostra: o menor dos dois, porque os dois barram.
    assert body["remaining"] == 3


def test_reading_the_quota_five_times_does_not_change_it(
    client: TestClient, provider: AnthropicProvider
) -> None:
    bodies = [client.get("/api/quota").json() for _ in range(5)]

    assert all(body == bodies[0] for body in bodies)
    provider.complete.assert_not_called()
    # E a proxima geracao ainda tem as 3 vezes do IP.
    for _ in range(3):
        assert client.post("/api/user-story", json={"description": "x" * 20}).status_code == 200


def test_a_demo_generation_lowers_both_counts(client: TestClient) -> None:
    client.post("/api/user-story", json={"description": "Users cannot export the report."})

    body = client.get("/api/quota").json()
    assert body["remaining_for_you"] == 2
    assert body["remaining_today"] == 9
    assert body["remaining"] == 2


def test_the_day_can_run_out_before_the_ip(client: TestClient, quota: RateLimiter) -> None:
    for _ in range(9):
        quota.check(DAILY_QUOTA_KEY)

    body = client.get("/api/quota").json()
    assert body["remaining_today"] == 1
    assert body["remaining_for_you"] == 3
    assert body["remaining"] == 1


def test_exhausted_quota_reports_zero_and_when_it_frees(
    client: TestClient, limiter: RateLimiter
) -> None:
    for _ in range(3):
        client.post("/api/user-story", json={"description": "Users cannot export the report."})

    body = client.get("/api/quota").json()
    assert body["remaining"] == 0
    assert 0 < body["retry_after_seconds"] <= 3600


def test_retry_after_is_null_while_there_is_quota(client: TestClient) -> None:
    assert client.get("/api/quota").json()["retry_after_seconds"] is None


def test_byok_generations_do_not_change_the_demo_quota(
    client: TestClient, provider: AnthropicProvider
) -> None:
    from app.main import get_byok_provider_factory

    app.dependency_overrides[get_byok_provider_factory] = lambda: lambda key, model: provider
    client.post(
        "/api/user-story",
        json={"description": "Users cannot export the report."},
        headers={"X-User-Api-Key": "sk-ant-test-123"},
    )

    body = client.get("/api/quota").json()
    assert body["remaining_today"] == 10
    assert body["remaining_for_you"] == 3


def test_without_a_server_key_the_demo_is_reported_unavailable(client: TestClient) -> None:
    app.dependency_overrides[get_provider] = lambda: None

    body = client.get("/api/quota").json()
    assert body["demo_available"] is False
    assert body["remaining"] == 0


def test_lists_the_models_a_visitor_can_use_with_their_key(client: TestClient) -> None:
    body = client.get("/api/quota").json()

    assert body["byok_models"] == settings.byok_allowed_model_list
    assert body["byok_default_model"] == settings.byok_default_model


def test_quota_is_per_ip(client: TestClient) -> None:
    other = {"CF-Connecting-IP": "203.0.113.9"}
    client.post(
        "/api/user-story",
        json={"description": "Users cannot export the report."},
        headers=other,
    )

    mine = client.get("/api/quota").json()
    theirs = client.get("/api/quota", headers=other).json()
    assert mine["remaining_for_you"] == 3
    assert theirs["remaining_for_you"] == 2
    # A cota do dia e de todos.
    assert mine["remaining_today"] == theirs["remaining_today"] == 9


def test_demo_limits_offer_the_users_own_key_as_a_way_out(
    client: TestClient, quota: RateLimiter
) -> None:
    payload = {"description": "Users cannot export the report."}
    for _ in range(3):
        client.post("/api/user-story", json=payload)
    per_ip = client.post("/api/user-story", json=payload)
    assert per_ip.status_code == 429
    assert "your own Anthropic key" in per_ip.json()["detail"]

    for _ in range(10):
        quota.check(DAILY_QUOTA_KEY)
    daily = client.post(
        "/api/user-story", json=payload, headers={"CF-Connecting-IP": "198.51.100.1"}
    )
    assert daily.status_code == 429
    assert "tomorrow" in daily.json()["detail"]
    assert "your own Anthropic key" in daily.json()["detail"]


def test_rate_limiter_remaining_does_not_register() -> None:
    clock = [0.0]
    limiter = RateLimiter(limit=2, window_seconds=60, clock=lambda: clock[0])

    assert limiter.remaining("a") == 2
    assert limiter.remaining("a") == 2
    limiter.check("a")
    assert limiter.remaining("a") == 1
    limiter.check("a")
    assert limiter.remaining("a") == 0
    assert limiter.retry_after("a") == 60
    clock[0] = 61
    assert limiter.remaining("a") == 2
    assert limiter.retry_after("a") is None
