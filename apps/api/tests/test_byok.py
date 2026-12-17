"""Traga sua IA (US-045): geracao com a chave do proprio visitante.

Escritos antes do codigo. O que estes testes defendem, em ordem de gravidade:
1. a chave do visitante nunca aparece em log, resposta ou mensagem de erro;
2. a chave do visitante nunca gasta a cota do demo nem usa o provider do servidor;
3. os erros da conta do visitante nao se confundem com os do servidor.

A Anthropic e simulada por um transporte falso do httpx2, o cliente HTTP do
SDK: o SDK real roda, monta a requisicao e levanta as proprias excecoes, e nada
sai para a rede.
"""

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import create_autospec

import anthropic
import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient

from app.log_redaction import redact
from app.main import (
    BYOK_KEY_FORMAT_DETAIL,
    BYOK_KEY_REJECTED_DETAIL,
    BYOK_NO_CREDIT_DETAIL,
    BYOK_RATE_LIMITED_DETAIL,
    CREDIT_EXHAUSTED_DETAIL,
    DAILY_QUOTA_KEY,
    app,
    get_byok_provider_factory,
    get_byok_rate_limit,
    get_daily_quota,
    get_provider,
    get_rate_limit,
)
from app.providers.anthropic_provider import DEFAULT_MAX_TOKENS, AnthropicProvider, Completion
from app.rate_limit import RateLimiter
from app.user_story import UserStoryV21

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_valid.json"
DESCRIPTION = "Users cannot export the report."
USER_KEY = "sk-ant-test-123"


def message_json(text: str, model: str = "claude-haiku-5-5") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 812, "output_tokens": 433},
    }


def error_json(error_type: str, message: str) -> dict[str, Any]:
    return {"type": "error", "error": {"type": error_type, "message": message}}


class FakeAnthropic:
    """Um transporte httpx que responde como a API da Anthropic e guarda o que recebeu."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.status = 200
        self.body: dict[str, Any] = message_json(FIXTURE.read_text(encoding="utf-8"))

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status, json=self.body)

    def respond(self, status: int, body: dict[str, Any]) -> None:
        self.status, self.body = status, body


@pytest.fixture
def upstream() -> FakeAnthropic:
    return FakeAnthropic()


@pytest.fixture
def made_providers() -> list[tuple[str, str]]:
    return []


@pytest.fixture
def byok_factory(
    upstream: FakeAnthropic, made_providers: list[tuple[str, str]]
) -> Callable[[str, str], AnthropicProvider]:
    def factory(api_key: str, model: str) -> AnthropicProvider:
        made_providers.append((api_key, model))
        client = anthropic.Anthropic(
            api_key=api_key,
            http_client=httpx2.Client(transport=httpx2.MockTransport(upstream)),
            max_retries=0,
        )
        return AnthropicProvider(client=client, model=model)

    return factory


@pytest.fixture
def server_provider() -> AnthropicProvider:
    # O provider do demo: se for chamado no modo BYOK, o teste falha pelo assert.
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
    return RateLimiter(limit=20, window_seconds=24 * 3600)


@pytest.fixture
def byok_limiter() -> RateLimiter:
    return RateLimiter(limit=30, window_seconds=3600)


@pytest.fixture
def client(
    server_provider: AnthropicProvider,
    byok_factory: Callable[[str, str], AnthropicProvider],
    limiter: RateLimiter,
    quota: RateLimiter,
    byok_limiter: RateLimiter,
) -> Iterator[TestClient]:
    app.dependency_overrides[get_provider] = lambda: server_provider
    app.dependency_overrides[get_byok_provider_factory] = lambda: byok_factory
    app.dependency_overrides[get_rate_limit] = lambda: limiter
    app.dependency_overrides[get_daily_quota] = lambda: quota
    app.dependency_overrides[get_byok_rate_limit] = lambda: byok_limiter
    yield TestClient(app)
    app.dependency_overrides.clear()


def post(
    client: TestClient,
    key: str | None = USER_KEY,
    model: str | None = None,
    path: str = "/api/user-story",
) -> httpx.Response:
    headers = {}
    if key is not None:
        headers["X-User-Api-Key"] = key
    if model is not None:
        headers["X-User-Model"] = model
    return client.post(path, json={"description": DESCRIPTION}, headers=headers)


def sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


# --- a chave do visitante e quem paga ---------------------------------------------


def test_generates_with_the_users_key_and_the_default_byok_model(
    client: TestClient, upstream: FakeAnthropic, server_provider: AnthropicProvider
) -> None:
    response = post(client)

    assert response.status_code == 200
    UserStoryV21.model_validate(response.json())
    sent = upstream.requests[0]
    assert sent.headers["x-api-key"] == USER_KEY
    body = json.loads(sent.content)
    assert body["model"] == "claude-haiku-5-5"
    assert body["max_tokens"] == DEFAULT_MAX_TOKENS == 3000
    # O SDK real serializa o parametro: prova de que ele existe nesta versao.
    assert body["thinking"] == {"type": "disabled"}
    server_provider.complete.assert_not_called()


def test_user_can_pick_an_allowed_model(client: TestClient, upstream: FakeAnthropic) -> None:
    response = post(client, model="claude-sonnet-5")

    assert response.status_code == 200
    assert json.loads(upstream.requests[0].content)["model"] == "claude-sonnet-5"


def test_a_new_provider_is_made_for_each_request(
    client: TestClient, made_providers: list[tuple[str, str]]
) -> None:
    post(client, key="sk-ant-first-visitor")
    post(client, key="sk-ant-second-visitor")

    assert [key for key, _ in made_providers] == ["sk-ant-first-visitor", "sk-ant-second-visitor"]


def test_the_real_factory_builds_a_provider_with_the_users_key_not_the_servers() -> None:
    factory = get_byok_provider_factory()

    first = factory(USER_KEY, "claude-haiku-5-5")
    second = factory(USER_KEY, "claude-haiku-5-5")

    assert first is not second, "nunca o provider em cache do servidor"
    assert first._client.api_key == USER_KEY
    assert first.model == "claude-haiku-5-5"


def test_users_key_does_not_consume_the_daily_demo_quota(
    client: TestClient, quota: RateLimiter, server_provider: AnthropicProvider
) -> None:
    # Given the daily demo quota is exhausted
    quota.limit = 0

    response = post(client)

    assert response.status_code == 200
    server_provider.complete.assert_not_called()
    # e a cota, se voltasse a ter vaga, continuaria intacta
    quota.limit = 1
    assert quota.check(DAILY_QUOTA_KEY) is None


def test_users_key_does_not_consume_the_demo_ip_limit(
    client: TestClient, limiter: RateLimiter
) -> None:
    for _ in range(limiter.limit + 2):
        assert post(client).status_code == 200

    # o demo do mesmo IP continua com as vagas dele
    assert limiter.check("testclient") is None


def test_byok_has_its_own_generous_ip_limit(
    client: TestClient, byok_limiter: RateLimiter, upstream: FakeAnthropic
) -> None:
    byok_limiter.limit = 2
    for _ in range(2):
        assert post(client).status_code == 200

    response = post(client)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert len(upstream.requests) == 2


def test_default_byok_limit_is_30_per_hour() -> None:
    limiter = get_byok_rate_limit()

    assert (limiter.limit, limiter.window_seconds) == (30, 3600)


def test_byok_works_without_a_server_key(
    upstream: FakeAnthropic, byok_factory: Callable[[str, str], AnthropicProvider]
) -> None:
    # Sem ANTHROPIC_API_KEY no servidor o demo responde 503, mas quem traz a
    # propria chave nao depende dela.
    app.dependency_overrides[get_provider] = lambda: None
    app.dependency_overrides[get_byok_provider_factory] = lambda: byok_factory
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(3, 3600)
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(20, 24 * 3600)
    app.dependency_overrides[get_byok_rate_limit] = lambda: RateLimiter(30, 3600)
    try:
        client = TestClient(app)
        assert post(client, key=None).status_code == 503
        assert post(client).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_empty_key_header_means_demo_mode(
    client: TestClient, server_provider: AnthropicProvider, upstream: FakeAnthropic
) -> None:
    response = post(client, key="")

    assert response.status_code == 200
    server_provider.complete.assert_called_once()
    assert upstream.requests == []


# --- validacao da entrada, antes de chamar o modelo -------------------------------


@pytest.mark.parametrize(
    "bad_key", ["not-a-key-secret-value", "sk-proj-abc123", "sk-ant-has spaces!"]
)
def test_key_with_the_wrong_format_is_rejected_without_echoing_it(
    client: TestClient, upstream: FakeAnthropic, bad_key: str
) -> None:
    response = post(client, key=bad_key)

    assert response.status_code == 422
    assert response.json()["detail"] == BYOK_KEY_FORMAT_DETAIL
    assert bad_key not in response.text
    assert upstream.requests == []


def test_model_outside_the_allowed_list_is_422_without_calling_the_model(
    client: TestClient, upstream: FakeAnthropic, made_providers: list[tuple[str, str]]
) -> None:
    response = post(client, model="claude-opus-5-5")

    assert response.status_code == 422
    assert "claude-haiku-5-5" in response.json()["detail"], "diz quais modelos valem"
    assert upstream.requests == []
    assert made_providers == []


def test_model_header_without_a_key_is_ignored_in_demo_mode(
    client: TestClient, server_provider: AnthropicProvider
) -> None:
    # O demo usa o modelo do servidor; X-User-Model sozinho nao troca nada.
    response = post(client, key=None, model="claude-opus-5-5")

    assert response.status_code == 200
    server_provider.complete.assert_called_once()


def test_invalid_key_does_not_spend_the_byok_limit(
    client: TestClient, byok_limiter: RateLimiter
) -> None:
    byok_limiter.limit = 1
    for _ in range(3):
        assert post(client, key="wrong").status_code == 422

    assert post(client).status_code == 200


# --- erros da conta do visitante, com mensagens proprias --------------------------


@pytest.mark.parametrize(
    ("status", "error_type", "expected_status", "expected_detail"),
    [
        (401, "authentication_error", 401, BYOK_KEY_REJECTED_DETAIL),
        (402, "billing_error", 402, BYOK_NO_CREDIT_DETAIL),
        (400, "invalid_request_error", 402, BYOK_NO_CREDIT_DETAIL),
        (429, "rate_limit_error", 429, BYOK_RATE_LIMITED_DETAIL),
    ],
    ids=["401", "402-billing", "400-credit-balance", "429"],
)
def test_upstream_errors_get_the_users_own_message(
    client: TestClient,
    upstream: FakeAnthropic,
    status: int,
    error_type: str,
    expected_status: int,
    expected_detail: str,
) -> None:
    message = (
        "Your credit balance is too low to access the Anthropic API."
        if status == 400
        else f"{error_type} for this key"
    )
    upstream.respond(status, error_json(error_type, message))

    response = post(client)

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail


def test_rejected_key_message_does_not_mention_the_servers_key_or_credit() -> None:
    for detail in (BYOK_KEY_REJECTED_DETAIL, BYOK_NO_CREDIT_DETAIL, BYOK_RATE_LIMITED_DETAIL):
        assert "Your" in detail
        assert detail != CREDIT_EXHAUSTED_DETAIL
        assert "demo" not in detail.lower()
        assert "prepaid" not in detail.lower()


def test_upstream_errors_in_the_stream_arrive_as_the_users_own_message(
    client: TestClient, upstream: FakeAnthropic
) -> None:
    upstream.respond(401, error_json("authentication_error", "invalid x-api-key"))

    response = post(client, path="/api/user-story/stream")

    assert response.status_code == 200
    assert sse_events(response.text) == [("error", {"detail": BYOK_KEY_REJECTED_DETAIL})]


def test_stream_with_the_users_key_skips_the_demo_quota(
    client: TestClient, quota: RateLimiter, made_providers: list[tuple[str, str]]
) -> None:
    quota.limit = 0
    # O fake responde JSON, nao SSE, e o stream termina em erro: basta para
    # provar que a requisicao passou da cota e foi feita com a chave do visitante.
    response = post(client, path="/api/user-story/stream")

    assert response.status_code == 200
    assert made_providers == [(USER_KEY, "claude-haiku-5-5")]


def test_stream_rejects_a_bad_key_before_the_stream_opens(
    client: TestClient, upstream: FakeAnthropic
) -> None:
    response = post(client, key="bad", path="/api/user-story/stream")

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/json")
    assert upstream.requests == []


# --- a chave nunca vai para o log --------------------------------------------------


def test_key_never_appears_in_any_log_line_when_upstream_fails(
    client: TestClient, upstream: FakeAnthropic, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a request with key "sk-ant-test-123" that fails upstream — e o
    # upstream ainda devolve a chave na mensagem de erro, o pior caso.
    upstream.respond(401, error_json("authentication_error", f"invalid x-api-key {USER_KEY}"))

    with caplog.at_level(logging.DEBUG):
        response = post(client)
        post(client, path="/api/user-story/stream")

    assert response.status_code == 401
    assert USER_KEY not in caplog.text
    assert all(USER_KEY not in record.getMessage() for record in caplog.records)
    assert USER_KEY not in response.text


def test_key_is_masked_in_messages_args_and_exceptions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = logging.getLogger("app.test_byok")
    with caplog.at_level(logging.INFO, logger="app.test_byok"):
        log.warning("key in args: %s", USER_KEY)
        log.warning(f"key in message: {USER_KEY}")
        try:
            raise RuntimeError(f"boom with {USER_KEY}")
        except RuntimeError:
            log.exception("failed")

    assert len(caplog.records) == 3
    assert USER_KEY not in caplog.text
    assert "sk-ant-***" in caplog.text


def test_masking_also_covers_loggers_outside_the_app(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        logging.getLogger("uvicorn.error").error("Exception in ASGI app: %s", USER_KEY)

    assert USER_KEY not in caplog.text


def test_masking_keeps_the_uvicorn_access_log_working() -> None:
    # O formatter de acesso do uvicorn desempacota record.args: a mascara nao
    # pode trocar a tupla por outra coisa, nem o status (int) por texto.
    from uvicorn.logging import AccessFormatter

    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "POST", f"/api/user-story?k={USER_KEY}", "1.1", 200),
        None,
    )

    line = AccessFormatter("%(message)s", use_colors=False).format(record)

    assert line == '1.2.3.4:5 - "POST /api/user-story?k=sk-ant-*** HTTP/1.1" 200'


@pytest.mark.parametrize(
    "secret",
    ["sk-ant-api03-AbC_123-xyz", "sk-ant-test-123", "sk-ant-admin01-QQ__--zz"],
)
def test_redact_masks_every_anthropic_key_shape(secret: str) -> None:
    assert redact(f"before {secret} after") == "before sk-ant-*** after"


def test_generation_log_records_the_mode_and_never_the_key(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.user_story"):
        post(client)

    line = next(r.getMessage() for r in caplog.records if r.name == "app.user_story")
    assert "mode=byok" in line
    assert "model=claude-haiku-5-5" in line
    assert "input_tokens=812" in line
    assert USER_KEY not in line


# --- CORS -------------------------------------------------------------------------


def test_preflight_allows_the_byok_headers() -> None:
    response = TestClient(app).options(
        "/api/user-story/stream",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-user-api-key,x-user-model",
        },
    )

    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-user-api-key" in allowed
    assert "x-user-model" in allowed
