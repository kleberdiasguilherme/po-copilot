"""Testes do POST /api/feedback (US-042): o voto vira uma linha de log, sem texto."""

import json
import logging
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app, get_feedback_rate_limit
from app.rate_limit import RateLimiter

GENERATION_ID = "0123456789abcdef0123456789abcdef"
STORY_TEXT = "As a support agent, I want to export the queue"


@pytest.fixture
def limiter() -> RateLimiter:
    return RateLimiter(limit=3, window_seconds=3600)


@pytest.fixture
def client(limiter: RateLimiter) -> Iterator[TestClient]:
    app.dependency_overrides[get_feedback_rate_limit] = lambda: limiter
    yield TestClient(app)
    app.dependency_overrides.clear()


def vote(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "generation_id": GENERATION_ID,
        "vote": "not_useful",
        "reasons": ["invented_requirement"],
        "prompt_version": "user_story_v2",
    }
    body.update(overrides)
    return body


def feedback_lines(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    lines = [r.getMessage() for r in caplog.records if r.name == "app.main"]
    return [json.loads(line.removeprefix("feedback ")) for line in lines]


def test_not_useful_vote_is_logged_with_reason_version_and_id(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        response = client.post("/api/feedback", json=vote())

    assert response.status_code == 204
    assert feedback_lines(caplog) == [
        {
            "generation_id": GENERATION_ID,
            "prompt_version": "user_story_v2",
            "reasons": ["invented_requirement"],
            "vote": "not_useful",
            "example_consent": False,
            "example_text_stored": False,
            "example_personal_data": {},
        }
    ]


@pytest.mark.parametrize("version", ["user_story_v2_1", "user_story_v10"])
def test_point_versions_of_the_prompt_are_accepted(client: TestClient, version: str) -> None:
    assert client.post("/api/feedback", json=vote(prompt_version=version)).status_code == 204


@pytest.mark.parametrize("version", ["user_story_v2_", "user_story_v2.1", "other_v2"])
def test_malformed_prompt_versions_are_rejected(client: TestClient, version: str) -> None:
    assert client.post("/api/feedback", json=vote(prompt_version=version)).status_code == 422


def test_log_line_starts_with_the_feedback_prefix(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        client.post("/api/feedback", json=vote())

    (line,) = [r.getMessage() for r in caplog.records if r.name == "app.main"]
    assert line.startswith("feedback {")


@pytest.mark.parametrize("field", ["story", "description", "text"])
def test_story_text_is_refused_and_nothing_is_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture, field: str
) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        response = client.post("/api/feedback", json=vote(**{field: STORY_TEXT}))

    assert response.status_code == 422
    assert STORY_TEXT not in caplog.text
    assert feedback_lines(caplog) == []


def test_useful_vote_drops_reasons(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        client.post("/api/feedback", json=vote(vote="useful"))

    assert feedback_lines(caplog)[0]["reasons"] == []


def test_repeated_reasons_count_once(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        client.post("/api/feedback", json=vote(reasons=["too_big", "other", "too_big"]))

    assert feedback_lines(caplog)[0]["reasons"] == ["too_big", "other"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"vote": "meh"},
        {"reasons": ["boring"]},
        {"generation_id": "not-an-id"},
        {"prompt_version": "../secret"},
        {"reasons": ["other"] * 6},
    ],
    ids=["vote", "reason", "generation_id", "prompt_version", "too_many_reasons"],
)
def test_invalid_feedback_is_rejected(client: TestClient, overrides: dict[str, object]) -> None:
    assert client.post("/api/feedback", json=vote(**overrides)).status_code == 422


def test_feedback_is_rate_limited_per_ip(client: TestClient, limiter: RateLimiter) -> None:
    for _ in range(limiter.limit):
        assert client.post("/api/feedback", json=vote()).status_code == 204

    response = client.post("/api/feedback", json=vote())

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
