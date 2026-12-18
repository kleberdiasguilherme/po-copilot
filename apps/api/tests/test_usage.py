"""Usage events (F8-S1, US-084): every model call becomes one row of numbers.

The provider is the real AnthropicProvider with a fake SDK client, so the
recording path is the one production runs; only the network is fake.
"""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import usage
from app.db import Database
from app.main import (
    app,
    get_byok_provider_factory,
    get_daily_quota,
    get_optional_database,
    get_provider,
    get_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider
from app.rate_limit import RateLimiter

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_valid.json"
DESCRIPTION = "Users cannot export the report of their secret project Falcon."
USER_KEY = "sk-ant-test-usage-key-123"


def message(text: str, *, model: str = "claude-haiku-5-5", stop: str = "end_turn") -> object:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        model=model,
        usage=SimpleNamespace(input_tokens=1000, output_tokens=400),
        stop_reason=stop,
    )


def fake_client(text: str, **kwargs: str) -> MagicMock:
    client = MagicMock()
    client.messages.create.return_value = message(text, **kwargs)
    stream = MagicMock()
    stream.text_stream = iter([text[:10], text[10:]])
    stream.get_final_message.return_value = message(text, **kwargs)
    client.messages.stream.return_value.__enter__.return_value = stream
    return client


def status_error(cls: type[anthropic.APIStatusError], code: int, msg: str = "x") -> Exception:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(msg, response=httpx.Response(code, request=request), body=None)


@pytest.fixture
def buffer() -> Iterator[usage._Buffer]:
    buf = usage._Buffer(module="story")
    token = usage._current.set(buf)
    yield buf
    usage._current.reset(token)


# --- sem banco ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("/api/user-story", "story"),
        ("/api/user-story/stream", "story"),
        ("/api/user-story/refine", "story"),
        ("/api/workspaces/abc/ask", "rag"),
        ("/api/workspaces/abc/feedback/themes", "feedback"),
        ("/api/workspaces/abc/backlog/ranking/rationale", "backlog"),
        ("/api/workspaces/abc/backlog/x/suggest", "backlog"),
        ("/api/workspaces/abc/roadmap/summary", "roadmap"),
        ("/api/workspaces/abc/workflows/r/story", "workflow"),
        ("/api/metrics", None),
        ("/api/quota", None),
        ("/health", None),
    ],
)
def test_module_comes_from_the_path(path: str, module: str | None) -> None:
    assert usage.module_for_path(path) == module


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (status_error(anthropic.AuthenticationError, 401), "auth"),
        (status_error(anthropic.PermissionDeniedError, 403), "auth"),
        (status_error(anthropic.RateLimitError, 429), "rate_limit"),
        (status_error(anthropic.InternalServerError, 529), "provider_unavailable"),
        (status_error(anthropic.BadRequestError, 400), "bad_request"),
        (status_error(anthropic.BadRequestError, 400, "Your credit balance is too low"), "credit"),
        (status_error(anthropic.APIStatusError, 402), "credit"),
        (
            anthropic.APITimeoutError(httpx.Request("POST", "https://api.anthropic.com")),
            "timeout",
        ),
        (
            anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")),
            "connection",
        ),
        (ValueError("boom"), "other"),
    ],
)
def test_error_kind(exc: Exception, kind: str) -> None:
    assert usage.error_kind(exc) == kind


def test_a_call_outside_a_request_records_nothing() -> None:
    provider = AnthropicProvider(client=fake_client("{}"))

    provider.complete("s", [{"role": "user", "content": "hi"}])  # no buffer: no error

    assert usage._current.get() is None


def test_complete_records_model_tokens_cost_and_latency(buffer: usage._Buffer) -> None:
    AnthropicProvider(client=fake_client("{}")).complete("s", [{"role": "user", "content": "hi"}])

    [event] = buffer.events
    assert event.mode == "demo"
    assert event.model == "claude-haiku-5-5"
    assert (event.input_tokens, event.output_tokens) == (1000, 400)
    assert event.cost_usd == pytest.approx((1000 * 0.10 + 400 * 0.50) / 1_000_000)
    assert event.latency_ms is not None and event.first_token_ms is None
    assert event.stop_reason == "end_turn" and event.error_kind is None


def test_stream_records_time_to_first_token(buffer: usage._Buffer) -> None:
    list(AnthropicProvider(client=fake_client('{"ok": true}')).stream("s", []))

    [event] = buffer.events
    assert event.first_token_ms is not None
    assert event.output_tokens == 400


def test_user_key_calls_are_byok(buffer: usage._Buffer, monkeypatch: pytest.MonkeyPatch) -> None:
    client = fake_client("{}")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: client)

    AnthropicProvider.for_user_key(USER_KEY, "claude-sonnet-5").complete("s", [])

    assert buffer.events[0].mode == "byok"


def test_a_failed_call_records_the_error_kind_without_tokens(buffer: usage._Buffer) -> None:
    client = MagicMock()
    client.messages.create.side_effect = status_error(anthropic.RateLimitError, 429)

    with pytest.raises(anthropic.RateLimitError):
        AnthropicProvider(client=client, model="claude-haiku-5-5").complete("s", [])

    [event] = buffer.events
    assert event.error_kind == "rate_limit"
    assert event.model == "claude-haiku-5-5"
    assert event.input_tokens is None and event.cost_usd is None


def test_invalid_output_marks_the_last_call(buffer: usage._Buffer) -> None:
    AnthropicProvider(client=fake_client("{}")).complete("s", [])

    usage.mark_invalid_output()

    assert buffer.events[0].error_kind == "invalid_output"
    assert buffer.events[0].cost_usd is not None  # the tokens were still billed


# --- middleware, com a escrita capturada (sem banco) -------------------------


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, list]]:
    flushed: list[usage._Buffer] = []
    monkeypatch.setattr(usage, "_flush", lambda _db, buf: flushed.append(buf))
    server = AnthropicProvider(client=fake_client(FIXTURE.read_text(encoding="utf-8")))
    app.dependency_overrides[get_optional_database] = lambda: SimpleNamespace(ready=True)
    app.dependency_overrides[get_provider] = lambda: server
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(100, 3600)
    yield TestClient(app), flushed
    app.dependency_overrides.clear()


def test_middleware_writes_the_buffer_after_a_generation(captured: tuple) -> None:
    client, flushed = captured

    assert client.post("/api/user-story", json={"description": DESCRIPTION}).status_code == 200

    [buf] = flushed
    assert buf.module == "story" and len(buf.events) == 1


def test_middleware_sees_calls_made_inside_the_stream(captured: tuple) -> None:
    client, flushed = captured

    with client.stream("POST", "/api/user-story/stream", json={"description": DESCRIPTION}) as r:
        body = "".join(r.iter_text())

    assert "event: done" in body
    [buf] = flushed
    assert buf.events[0].first_token_ms is not None


def test_middleware_skips_requests_without_calls(captured: tuple) -> None:
    client, flushed = captured

    client.get("/api/quota")
    client.post("/api/user-story", json={"description": "short"})

    assert flushed == []


# --- com banco ---------------------------------------------------------------


@pytest.fixture
def api(pg: Database) -> Iterator[TestClient]:
    server = AnthropicProvider(client=fake_client(FIXTURE.read_text(encoding="utf-8")))
    byok_client = fake_client(FIXTURE.read_text(encoding="utf-8"), model="claude-sonnet-5")

    def byok(key: str, model: str) -> AnthropicProvider:
        return AnthropicProvider(client=byok_client, model=model, mode="byok")

    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_provider] = lambda: server
    app.dependency_overrides[get_byok_provider_factory] = lambda: byok
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def rows(pg: Database) -> list[dict]:
    with pg.connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM usage_events ORDER BY id")
        return cur.fetchall()


def test_a_generation_becomes_one_row_of_numbers(api: TestClient, pg: Database) -> None:
    response = api.post("/api/user-story", json={"description": DESCRIPTION})

    assert response.status_code == 200
    [row] = rows(pg)
    assert row["module"] == "story" and row["mode"] == "demo"
    assert row["model"] == "claude-haiku-5-5"
    assert row["input_tokens"] == 1000 and row["output_tokens"] == 400
    assert float(row["estimated_cost_usd"]) == pytest.approx(0.0003)
    assert len(row["request_id"]) == 32
    # Nothing the visitor typed or the model wrote.
    stored = json.dumps(row, default=str)
    assert "Falcon" not in stored and "sales manager" not in stored


def test_the_stream_row_has_the_time_to_first_token(api: TestClient, pg: Database) -> None:
    with api.stream("POST", "/api/user-story/stream", json={"description": DESCRIPTION}) as r:
        body = "".join(r.iter_text())

    assert "event: done" in body
    [row] = rows(pg)
    assert row["first_token_ms"] is not None


def test_byok_rows_are_marked_and_never_hold_the_key(api: TestClient, pg: Database) -> None:
    response = api.post(
        "/api/user-story",
        json={"description": DESCRIPTION},
        headers={"X-User-Api-Key": USER_KEY, "X-User-Model": "claude-sonnet-5"},
    )

    assert response.status_code == 200
    [row] = rows(pg)
    assert row["mode"] == "byok" and row["model"] == "claude-sonnet-5"
    assert USER_KEY not in json.dumps(row, default=str)


def test_requests_without_a_model_call_write_nothing(api: TestClient, pg: Database) -> None:
    assert api.get("/api/quota").status_code == 200
    assert api.post("/api/user-story", json={"description": "short"}).status_code == 422

    assert rows(pg) == []


def test_a_failed_write_never_fails_the_request(
    api: TestClient, pg: Database, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: object) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(usage, "_flush", broken)

    with caplog.at_level(logging.WARNING, logger="app.usage"):
        response = api.post("/api/user-story", json={"description": DESCRIPTION})

    assert response.status_code == 200
    assert "usage events not recorded module=story events=1 error=RuntimeError" in caplog.text
    assert rows(pg) == []


def test_old_rows_are_purged(pg: Database) -> None:
    with pg.connect() as conn:
        conn.execute(
            "INSERT INTO usage_events (request_id, module, mode, model, created_at) VALUES"
            " (%s, 'story', 'demo', 'claude-haiku-5-5', now() - interval '91 days'),"
            " (%s, 'story', 'demo', 'claude-haiku-5-5', now() - interval '89 days')",
            ("a" * 32, "b" * 32),
        )
        assert usage.purge_expired(conn) == 1
