"""OpenAI and Gemini in "bring your own key" (F8-S5, US-088, ADR-015).

Both APIs are simulated with an httpx MockTransport: the real providers build
the real requests, read the real response shapes and raise their own errors,
and nothing leaves the machine. No paid call: the Kleber has no OpenAI or
Gemini key, and these models are "not evaluated" until a mini-eval runs.

What these tests defend, in order of severity:
1. the visitor's key never appears in a URL, a log line, a response or an error;
2. a story from OpenAI or Gemini validates against the same UserStory schema;
3. errors of the visitor's account name the right provider;
4. the eval gate still decides which models are offered.
"""

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import usage
from app.config import settings
from app.log_redaction import redact
from app.main import (
    BYOK_KEY_FORMAT_DETAIL,
    BYOK_MODEL_DETAIL,
    app,
    get_byok_provider_factory,
    get_byok_rate_limit,
    get_daily_quota,
    get_provider,
    get_rate_limit,
)
from app.pricing import price_for
from app.providers import registry
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import Completion, Provider, ProviderError
from app.providers.gemini_provider import GeminiProvider
from app.providers.openai_provider import OpenAIProvider, strict_compatible
from app.rate_limit import RateLimiter
from app.user_story import PROMPT_NAME, UserStoryV3, schema_for

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_valid.json"
STORY = FIXTURE.read_text(encoding="utf-8")
OPENAI_KEY = "sk-proj-Test0penAIkey_1234567890abcdef"
GEMINI_KEY = "AIzaSyTestGeminiKey_1234567890abcdef"
ANTHROPIC_KEY = "sk-ant-test-123"
MESSAGES = [{"role": "user", "content": "Users cannot export the report."}]
SCHEMA = schema_for(PROMPT_NAME)


# --- Fake upstreams ---------------------------------------------------------------


class Upstream:
    """An httpx transport that answers like a provider and keeps the requests."""

    def __init__(self, status: int = 200, body: Any = None, sse: list[Any] | None = None):
        self.requests: list[httpx.Request] = []
        self.status = status
        self.body = body
        self.sse = sse
        self.error: Exception | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.sse is not None and self.status == 200:
            text = "".join(
                f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in self.sse
            )
            return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
        return httpx.Response(self.status, json=self.body)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))

    def sent(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


def openai_json(text: str = STORY, finish: str = "stop", **message: Any) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": "gpt-5.4-mini-2026-11-01",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text, "refusal": None, **message},
                "finish_reason": finish,
            }
        ],
        "usage": {"prompt_tokens": 900, "completion_tokens": 450, "total_tokens": 1350},
    }


def openai_chunks(text: str = STORY) -> list[Any]:
    half = len(text) // 2
    return [
        {"model": "gpt-5.4-mini", "choices": [{"index": 0, "delta": {"role": "assistant"}}]},
        {"model": "gpt-5.4-mini", "choices": [{"index": 0, "delta": {"content": text[:half]}}]},
        {"model": "gpt-5.4-mini", "choices": [{"index": 0, "delta": {"content": text[half:]}}]},
        {"model": "gpt-5.4-mini", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {
            "model": "gpt-5.4-mini",
            "choices": [],
            "usage": {"prompt_tokens": 900, "completion_tokens": 450},
        },
        "[DONE]",
    ]


def gemini_json(text: str = STORY, finish: str = "STOP") -> dict[str, Any]:
    return {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [{"text": "planning the story", "thought": True}, {"text": text}],
                },
                "finishReason": finish,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 880,
            "candidatesTokenCount": 430,
            "thoughtsTokenCount": 20,
        },
        "modelVersion": "gemini-3.5-flash-lite",
    }


def gemini_chunks(text: str = STORY) -> list[Any]:
    half = len(text) // 2
    return [
        {"candidates": [{"content": {"role": "model", "parts": [{"text": text[:half]}]}}]},
        {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": text[half:]}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 880, "candidatesTokenCount": 430},
            "modelVersion": "gemini-3.5-flash-lite",
        },
    ]


def openai(upstream: Upstream, model: str = "gpt-5.4-mini") -> OpenAIProvider:
    return OpenAIProvider(OPENAI_KEY, model, client=upstream.client())


def gemini(upstream: Upstream, model: str = "gemini-3.5-flash-lite") -> GeminiProvider:
    return GeminiProvider(GEMINI_KEY, model, client=upstream.client())


# --- OpenAI -----------------------------------------------------------------------


def test_openai_request_uses_structured_outputs_and_low_reasoning() -> None:
    upstream = Upstream(body=openai_json())

    result = openai(upstream).complete("the prompt", MESSAGES, output_schema=SCHEMA)

    request = upstream.requests[0]
    assert str(request.url) == "https://api.openai.com/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {OPENAI_KEY}"
    body = upstream.sent()
    assert body["model"] == "gpt-5.4-mini"
    assert body["messages"][0] == {"role": "developer", "content": "the prompt"}
    assert body["messages"][1] == MESSAGES[0]
    assert body["max_completion_tokens"] == 3000
    assert body["reasoning_effort"] == "low"
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "output", "schema": SCHEMA, "strict": True},
    }
    assert "stream" not in body
    assert result == Completion(
        text=STORY,
        model="gpt-5.4-mini-2026-11-01",
        input_tokens=900,
        output_tokens=450,
        latency_ms=result.latency_ms,
        stop_reason="end_turn",
    )


def test_openai_finish_reasons_use_anthropics_words() -> None:
    assert openai(Upstream(body=openai_json(finish="length"))).complete(
        "s", MESSAGES
    ).stop_reason == ("max_tokens")
    refused = openai(Upstream(body=openai_json(text="", refusal="I can't help"))).complete(
        "s", MESSAGES
    )
    assert (refused.stop_reason, refused.text) == ("refusal", "")


def test_openai_stream_yields_text_then_the_completion() -> None:
    upstream = Upstream(sse=openai_chunks())

    chunks = list(openai(upstream).stream("s", MESSAGES, output_schema=SCHEMA))

    body = upstream.sent()
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    *texts, completion = chunks
    assert "".join(texts) == STORY
    assert isinstance(completion, Completion)
    assert completion.text == STORY
    assert (completion.input_tokens, completion.output_tokens) == (900, 450)
    assert completion.stop_reason == "end_turn"
    assert completion.first_token_ms is not None


def test_strict_mode_only_when_every_object_is_closed_and_fully_required() -> None:
    assert strict_compatible(SCHEMA)
    assert not strict_compatible({"type": "object", "properties": {"a": {"type": "string"}}})
    assert not strict_compatible(
        {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "required": ["a"],
            "additionalProperties": False,
        }
    )


@pytest.mark.parametrize(
    ("status", "error", "kind"),
    [
        (
            401,
            {"message": f"Incorrect API key provided: {OPENAI_KEY}", "code": "invalid_api_key"},
            "auth",
        ),
        (429, {"message": "You exceeded your quota", "code": "insufficient_quota"}, "credit"),
        (429, {"message": "Rate limit reached", "code": "rate_limit_exceeded"}, "rate_limit"),
        (500, {"message": "server error"}, "provider_unavailable"),
        (400, {"message": "bad schema"}, "bad_request"),
    ],
)
def test_openai_errors_have_the_panels_kinds(status: int, error: dict, kind: str) -> None:
    upstream = Upstream(status=status, body={"error": error})

    with pytest.raises(ProviderError) as raised:
        openai(upstream).complete("s", MESSAGES)

    assert raised.value.kind == kind
    assert raised.value.provider == "OpenAI"
    assert raised.value.status_code == status
    assert usage.error_kind(raised.value) == kind


def test_openai_errors_in_the_stream_are_provider_errors() -> None:
    upstream = Upstream(status=401, body={"error": {"message": "bad key"}}, sse=[])

    with pytest.raises(ProviderError) as raised:
        list(openai(upstream).stream("s", MESSAGES))

    assert raised.value.kind == "auth"


@pytest.mark.parametrize(
    ("error", "kind"),
    [(httpx.ConnectError("refused"), "connection"), (httpx.ReadTimeout("slow"), "timeout")],
)
def test_network_failures_have_their_kinds(error: Exception, kind: str) -> None:
    upstream = Upstream()
    upstream.error = error

    with pytest.raises(ProviderError) as raised:
        openai(upstream).complete("s", MESSAGES)

    assert raised.value.kind == kind


# --- Gemini -----------------------------------------------------------------------


def test_gemini_request_uses_the_json_schema_and_minimal_thinking() -> None:
    upstream = Upstream(body=gemini_json())

    result = gemini(upstream).complete("the prompt", MESSAGES, output_schema=SCHEMA)

    request = upstream.requests[0]
    assert str(request.url) == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-3.5-flash-lite:generateContent"
    )
    # The key goes in a header, never in the URL that logs and errors repeat.
    assert request.headers["x-goog-api-key"] == GEMINI_KEY
    assert GEMINI_KEY not in str(request.url)
    body = upstream.sent()
    assert body["systemInstruction"] == {"parts": [{"text": "the prompt"}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": MESSAGES[0]["content"]}]}]
    assert body["generationConfig"] == {
        "maxOutputTokens": 3000,
        "thinkingConfig": {"thinkingLevel": "MINIMAL"},
        "responseMimeType": "application/json",
        "responseJsonSchema": SCHEMA,
    }
    # Thought parts are not the answer; thought tokens are billed as output.
    assert result.text == STORY
    assert (result.input_tokens, result.output_tokens) == (880, 450)
    assert result.model == "gemini-3.5-flash-lite"
    assert result.stop_reason == "end_turn"


def test_gemini_truncation_and_blocks_use_anthropics_words() -> None:
    cut = gemini(Upstream(body=gemini_json(finish="MAX_TOKENS"))).complete("s", MESSAGES)
    assert cut.stop_reason == "max_tokens"
    blocked = gemini(
        Upstream(body={"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {}})
    ).complete("s", MESSAGES)
    assert (blocked.text, blocked.stop_reason) == ("", "refusal")


def test_gemini_stream_uses_sse_and_ends_with_the_completion() -> None:
    upstream = Upstream(sse=gemini_chunks())

    *texts, completion = list(gemini(upstream).stream("s", MESSAGES, output_schema=SCHEMA))

    assert str(upstream.requests[0].url).endswith(
        "gemini-3.5-flash-lite:streamGenerateContent?alt=sse"
    )
    assert "".join(texts) == STORY
    assert isinstance(completion, Completion)
    assert (completion.text, completion.stop_reason) == (STORY, "end_turn")
    assert (completion.input_tokens, completion.output_tokens) == (880, 430)


def test_gemini_invalid_key_is_an_auth_error_even_as_a_400() -> None:
    upstream = Upstream(
        status=400,
        body={
            "error": {
                "code": 400,
                "message": "API key not valid. Please pass a valid API key.",
                "status": "INVALID_ARGUMENT",
                "details": [{"reason": "API_KEY_INVALID"}],
            }
        },
    )

    with pytest.raises(ProviderError) as raised:
        gemini(upstream).complete("s", MESSAGES)

    assert (raised.value.kind, raised.value.provider) == ("auth", "Gemini")


def test_gemini_rate_limit() -> None:
    upstream = Upstream(status=429, body={"error": {"status": "RESOURCE_EXHAUSTED"}})

    with pytest.raises(ProviderError) as raised:
        gemini(upstream).complete("s", MESSAGES)

    assert raised.value.kind == "rate_limit"


# --- Registry ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "provider"),
    [
        (ANTHROPIC_KEY, "anthropic"),
        ("sk-ant-api03-abc_DEF-123", "anthropic"),
        (OPENAI_KEY, "openai"),
        ("sk-abcdefghijklmnopqrstuvwx", "openai"),
        (GEMINI_KEY, "gemini"),
        ("sk-short", None),
        ("lin_api_abc", None),
        ("not a key", None),
    ],
)
def test_provider_for_key(key: str, provider: str | None) -> None:
    assert registry.provider_for_key(key) == provider


def test_the_model_decides_the_provider() -> None:
    assert registry.provider_for_model("claude-haiku-5-5") == "anthropic"
    assert registry.provider_for_model("gpt-5.4-mini") == "openai"
    assert registry.provider_for_model("gemini-3.5-flash-lite") == "gemini"
    assert isinstance(registry.for_user_key(OPENAI_KEY, "gpt-5.4-mini"), OpenAIProvider)
    assert isinstance(registry.for_user_key(GEMINI_KEY, "gemini-3.5-flash-lite"), GeminiProvider)
    anthropic_provider = registry.for_user_key(ANTHROPIC_KEY, "claude-haiku-5-5")
    assert isinstance(anthropic_provider, AnthropicProvider)
    assert anthropic_provider.mode == "byok"


def test_every_supported_model_has_a_price() -> None:
    for model in registry.NOT_EVALUATED_MODELS:
        assert price_for(model) is not None, model


def test_not_evaluated_models_are_not_offered_by_default() -> None:
    # The eval gate (ADR-013) watches byok_allowed_models: a model enters it
    # only with an eval report. These have none yet.
    for model in registry.NOT_EVALUATED_MODELS:
        assert model not in settings.byok_allowed_model_list


# --- Through the API --------------------------------------------------------------


@pytest.fixture
def upstreams() -> dict[str, Upstream]:
    return {
        "openai": Upstream(body=openai_json(), sse=None),
        "gemini": Upstream(body=gemini_json(), sse=None),
    }


@pytest.fixture
def client(upstreams: dict[str, Upstream], monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # As if a mini-eval had passed and the models were offered.
    monkeypatch.setattr(
        settings,
        "byok_allowed_models",
        "claude-haiku-5-5,claude-sonnet-5,gpt-5.4-mini,gemini-3.5-flash-lite",
    )

    def factory(api_key: str, model: str) -> Provider:
        if registry.provider_for_model(model) == "openai":
            return OpenAIProvider(api_key, model, client=upstreams["openai"].client())
        if registry.provider_for_model(model) == "gemini":
            return GeminiProvider(api_key, model, client=upstreams["gemini"].client())
        raise AssertionError("no Anthropic call in these tests")

    byok_factory: Callable[[str, str], Provider] = factory
    app.dependency_overrides[get_provider] = lambda: None
    app.dependency_overrides[get_byok_provider_factory] = lambda: byok_factory
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(limit=3, window_seconds=3600)
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(limit=20, window_seconds=86400)
    app.dependency_overrides[get_byok_rate_limit] = lambda: RateLimiter(
        limit=30, window_seconds=3600
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def post(client: TestClient, key: str, model: str, path: str = "/api/user-story") -> httpx.Response:
    return client.post(
        path,
        json={"description": "Users cannot export the report."},
        headers={"X-User-Api-Key": key, "X-User-Model": model},
    )


@pytest.mark.parametrize(
    ("provider", "key", "model"),
    [("openai", OPENAI_KEY, "gpt-5.4-mini"), ("gemini", GEMINI_KEY, "gemini-3.5-flash-lite")],
)
def test_same_structured_output_from_every_provider(
    client: TestClient, upstreams: dict[str, Upstream], provider: str, key: str, model: str
) -> None:
    # Scenario (US-088): the result validates against the same UserStory
    # schema as Anthropic's.
    response = post(client, key, model)

    assert response.status_code == 200, response.text
    UserStoryV3.model_validate(response.json())
    assert len(upstreams[provider].requests) == 1


def test_stream_works_with_gemini(client: TestClient, upstreams: dict[str, Upstream]) -> None:
    upstreams["gemini"].sse = gemini_chunks()

    response = post(client, GEMINI_KEY, "gemini-3.5-flash-lite", path="/api/user-story/stream")

    assert response.status_code == 200
    assert "event: error" not in response.text
    done = response.text.split("event: done\ndata: ", 1)[1]
    UserStoryV3.model_validate(json.loads(done.strip())["story"])


def test_key_of_one_provider_with_a_model_of_another_is_422_without_calling(
    client: TestClient, upstreams: dict[str, Upstream]
) -> None:
    response = post(client, OPENAI_KEY, "gemini-3.5-flash-lite")

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "OpenAI" in detail and "Gemini" in detail
    assert OPENAI_KEY not in response.text
    assert upstreams["openai"].requests == upstreams["gemini"].requests == []


def test_unknown_key_format_keeps_the_old_message(client: TestClient) -> None:
    response = post(client, "not-a-key", "gpt-5.4-mini")

    assert (response.status_code, response.json()["detail"]) == (422, BYOK_KEY_FORMAT_DETAIL)


@pytest.mark.parametrize(
    ("status", "error", "expected_status", "expected"),
    [
        (401, {"message": f"Incorrect API key provided: {OPENAI_KEY}"}, 401, "rejected by OpenAI"),
        (429, {"code": "insufficient_quota"}, 402, "Your OpenAI account has no credit left."),
        (429, {"code": "rate_limit_exceeded"}, 429, "Your OpenAI account hit its rate limit."),
    ],
)
def test_account_errors_name_the_provider_and_never_echo_the_key(
    client: TestClient,
    upstreams: dict[str, Upstream],
    caplog: pytest.LogCaptureFixture,
    status: int,
    error: dict,
    expected_status: int,
    expected: str,
) -> None:
    upstreams["openai"].status = status
    upstreams["openai"].body = {"error": error}

    with caplog.at_level(logging.INFO):
        response = post(client, OPENAI_KEY, "gpt-5.4-mini")

    assert response.status_code == expected_status
    assert expected in response.json()["detail"]
    assert OPENAI_KEY not in response.text
    assert all(OPENAI_KEY not in redact(r.getMessage()) for r in caplog.records)


def test_provider_outage_is_502_with_the_generic_message(
    client: TestClient, upstreams: dict[str, Upstream]
) -> None:
    upstreams["gemini"].status = 503
    upstreams["gemini"].body = {"error": {"message": "overloaded"}}

    response = post(client, GEMINI_KEY, "gemini-3.5-flash-lite")

    assert response.status_code == 502


def test_quota_lists_not_evaluated_models_apart_from_the_offered_ones() -> None:
    app.dependency_overrides[get_provider] = lambda: None
    try:
        body = TestClient(app).get("/api/quota").json()
    finally:
        app.dependency_overrides.clear()

    assert body["byok_not_evaluated_models"] == list(registry.NOT_EVALUATED_MODELS)
    assert not set(body["byok_not_evaluated_models"]) & set(body["byok_models"])


def test_a_not_evaluated_model_is_refused_by_default() -> None:
    app.dependency_overrides[get_provider] = lambda: None
    try:
        response = post(TestClient(app), OPENAI_KEY, "gpt-5.4-mini")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["detail"] == BYOK_MODEL_DETAIL.format(
        models=", ".join(settings.byok_allowed_model_list)
    )
