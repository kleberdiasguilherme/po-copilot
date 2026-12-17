"""Ponto de entrada da API do PO Copilot."""

import json
import logging
import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

import anthropic
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.log_redaction import KEY_PATTERN, install_key_redaction
from app.providers.anthropic_provider import AnthropicProvider
from app.rate_limit import RateLimiter, client_ip
from app.user_story import (
    CompletedUserStory,
    GenerationMode,
    InvalidUserStoryError,
    UserStory,
    UserStoryV21,
    generate_user_story,
    stream_user_story,
)

VERSION = "0.1.0"

# Antes de qualquer log: com o "Traga sua IA", a chave do visitante passa por
# aqui, e nenhum registro de log, de nenhum logger, pode carrega-la (ADR-009).
install_key_redaction()

# Os loggers do uvicorn nao cobrem os do app: sem isto, o log de cada geracao
# (versao do prompt, modelo, tokens, latencia) nao sairia em lugar nenhum.
_app_logger = logging.getLogger("app")
if not _app_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s %(message)s"))
    _app_logger.addHandler(_handler)
    _app_logger.setLevel(logging.INFO)

logger = logging.getLogger(__name__)

app = FastAPI(title="PO Copilot API", version=VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Um limite so para os dois endpoints de geracao: usar o de streaming nao
# dobra a cota de ninguem.
user_story_rate_limit = RateLimiter(
    limit=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window_seconds,
)


def get_rate_limit() -> RateLimiter:
    """O limite por IP como dependencia, para os testes trocarem por um novo."""
    return user_story_rate_limit


# A cota global (ADR-007): uma chave so para todos os visitantes, numa janela
# de 24 h. Zera se o processo reiniciar; o saldo pre-pago e o teto atras dela.
daily_quota = RateLimiter(limit=settings.daily_generation_quota, window_seconds=24 * 3600)
DAILY_QUOTA_KEY = "all-visitors"


def get_daily_quota() -> RateLimiter:
    """A cota como dependencia, para os testes trocarem por uma nova."""
    return daily_quota


class UserStoryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    # O teto limita tambem o custo de uma chamada: o texto vai inteiro ao modelo.
    description: str = Field(min_length=10, max_length=4000)


@lru_cache
def get_provider() -> AnthropicProvider | None:
    """O provider do demo, um por processo. Os testes trocam por um mock via
    dependency_overrides.

    None quando o servidor nao tem chave: o demo responde 503, mas quem traz a
    propria chave continua gerando.
    """
    if not settings.anthropic_api_key:
        return None
    return AnthropicProvider()


SERVER_KEY_MISSING_DETAIL = "ANTHROPIC_API_KEY is not configured on the server."

# "Traga sua IA" (ADR-009): a chave do visitante cria um provider por
# requisicao. Uma fabrica como dependencia, para os testes trocarem por uma
# que fala com uma Anthropic falsa.
ByokProviderFactory = Callable[[str, str], AnthropicProvider]


def get_byok_provider_factory() -> ByokProviderFactory:
    """Como criar o provider com a chave do visitante."""
    return AnthropicProvider.for_user_key


# Limite proprio do modo BYOK, compartilhado pelos dois endpoints: protege o
# servidor gratuito, nao o dinheiro, por isso generoso e separado do demo.
byok_rate_limit = RateLimiter(
    limit=settings.byok_rate_limit_requests,
    window_seconds=settings.byok_rate_limit_window_seconds,
)


def get_byok_rate_limit() -> RateLimiter:
    """O limite do BYOK como dependencia, para os testes trocarem por um novo."""
    return byok_rate_limit


# As mensagens de erro sao as mesmas nos dois endpoints de geracao.
INVALID_STORY_DETAIL = (
    "The model returned a response that is not a valid user story. Generating again usually works."
)
PROVIDER_ERROR_DETAIL = "The model provider could not be reached. Try again in a moment."
DAILY_QUOTA_DETAIL = (
    "Demo quota reached for today. This is a portfolio prototype running on a small "
    "prepaid balance, so it allows {limit} generations per day across all visitors. "
    "Try again tomorrow, or use your own Anthropic key: it is not limited by the demo quota."
)
# O estado em que o demo acaba um dia: o credito pre-pago da Anthropic zerou.
CREDIT_EXHAUSTED_DETAIL = (
    "The demo has used up its prepaid API credit, so generation is paused. "
    "This is a portfolio prototype; the rest of the site still works."
)


RATE_LIMIT_DETAIL = (
    "Rate limit reached: {limit} generations per {minutes} minutes. Try again later."
)
# O limite do demo oferece a saida do "Traga sua IA" (US-046); o do BYOK nao,
# porque quem o atinge ja esta usando a propria chave.
DEMO_RATE_LIMIT_DETAIL = (
    "Free demo limit reached: {limit} generations per {minutes} minutes. Try again later, "
    "or use your own Anthropic key: it is not limited by the demo quota."
)

# Erros da conta do visitante: falam da chave DELE, nunca do credito ou da chave
# do servidor. Quem le precisa saber que o problema esta no Console da
# Anthropic dele, e nao neste site.
BYOK_KEY_FORMAT_DETAIL = (
    "X-User-Api-Key does not look like an Anthropic API key (they start with sk-ant-)."
)
BYOK_MODEL_DETAIL = "X-User-Model must be one of: {models}."
BYOK_KEY_REJECTED_DETAIL = "Your API key was rejected by Anthropic."
BYOK_NO_CREDIT_DETAIL = "Your Anthropic account has no credit left."
BYOK_RATE_LIMITED_DETAIL = "Your Anthropic account hit its rate limit."


@dataclass(frozen=True)
class Generation:
    """Quem gera esta requisicao, e quem paga por ela."""

    provider: AnthropicProvider
    mode: GenerationMode


def _resolve_generation(
    *,
    user_key: str | None,
    user_model: str | None,
    ip: str,
    server_provider: AnthropicProvider | None,
    byok_factory: ByokProviderFactory,
    rate_limit: RateLimiter,
    quota: RateLimiter,
    byok_limit: RateLimiter,
) -> Generation:
    """Demo ou "Traga sua IA", com os limites de cada modo.

    Chamada dentro do endpoint, depois de a entrada validar (veja
    _enforce_limits). Com a chave do visitante, a cota do dia e o limite do demo
    nao sao tocados: o credito nao e do projeto.
    """
    key = (user_key or "").strip()
    if not key:
        if server_provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
            )
        _enforce_limits(rate_limit, quota, ip)
        return Generation(server_provider, "demo")

    # 422 com mensagem fixa: o valor recebido nunca volta na resposta.
    if not KEY_PATTERN.fullmatch(key):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=BYOK_KEY_FORMAT_DETAIL
        )
    allowed = settings.byok_allowed_model_list
    model = (user_model or "").strip() or settings.byok_default_model
    if model not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=BYOK_MODEL_DETAIL.format(models=", ".join(allowed)),
        )
    byok_limit.enforce(
        ip,
        RATE_LIMIT_DETAIL.format(
            limit=byok_limit.limit, minutes=round(byok_limit.window_seconds / 60)
        ),
    )
    return Generation(byok_factory(key, model), "byok")


def _byok_error(exc: anthropic.APIError) -> tuple[int, str] | None:
    """O erro da Anthropic que e da conta do visitante, com status e mensagem."""
    if not isinstance(exc, anthropic.APIStatusError):
        return None
    if exc.status_code == 401:
        return status.HTTP_401_UNAUTHORIZED, BYOK_KEY_REJECTED_DETAIL
    if _is_credit_exhausted(exc):
        return status.HTTP_402_PAYMENT_REQUIRED, BYOK_NO_CREDIT_DETAIL
    if exc.status_code == 429:
        return status.HTTP_429_TOO_MANY_REQUESTS, BYOK_RATE_LIMITED_DETAIL
    return None


def _enforce_limits(rate_limit: RateLimiter, quota: RateLimiter, ip: str) -> None:
    # Chamada dentro do endpoint, e nao como dependencia: so roda depois de a
    # entrada validar e de a chave existir. Os limites existem para limitar
    # gasto, e uma requisicao que nunca chegaria ao modelo nao gasta nada — nem
    # a cota do IP, nem a do dia.
    rate_limit.enforce(
        ip,
        DEMO_RATE_LIMIT_DETAIL.format(
            limit=rate_limit.limit, minutes=round(rate_limit.window_seconds / 60)
        ),
    )
    try:
        quota.enforce(DAILY_QUOTA_KEY, DAILY_QUOTA_DETAIL.format(limit=quota.limit))
    except HTTPException:
        # Barrada pela cota do dia, a geracao nao acontece: devolve a vez do IP.
        rate_limit.release(ip)
        raise


def _is_credit_exhausted(exc: anthropic.APIError) -> bool:
    """Saldo da Anthropic zerado.

    A API responde 402 `billing_error`. Versoes anteriores respondiam 400 com
    "credit balance is too low" na mensagem; os dois casos contam.
    """
    if not isinstance(exc, anthropic.APIStatusError):
        return False
    if exc.status_code == 402 or getattr(exc, "type", None) == "billing_error":
        return True
    return exc.status_code == 400 and "credit balance" in str(exc).lower()


@app.get("/health")
def health() -> dict[str, str]:
    """Checagem de vida: usada pelo dev.ps1, pela CI, pelo healthcheck do
    Render e pelo indicador de status na landing page — que, no plano gratuito,
    e tambem quem acorda o servidor (ADR-007)."""
    return {
        "status": "ok",
        "version": VERSION,
        "environment": settings.environment,
    }


class QuotaResponse(BaseModel):
    """O que resta do demo gratis para quem pergunta (US-047)."""

    demo_available: bool
    demo_model: str
    # O que a tela mostra: o menor dos dois, porque os dois barram a geracao.
    remaining: int
    remaining_for_you: int
    per_ip_limit: int
    per_ip_window_minutes: int
    remaining_today: int
    daily_limit: int
    # Com remaining 0: segundos ate a proxima geracao gratis; senao, null.
    retry_after_seconds: int | None
    # Para o painel "Use your own Anthropic key".
    byok_models: list[str]
    byok_default_model: str


@app.get("/api/quota", response_model=QuotaResponse)
def get_quota(
    ip: str = Depends(client_ip),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
) -> QuotaResponse:
    """Quantas geracoes gratis restam para este IP e no dia.

    So le os limites: nao registra nada, nao consome cota e nao chama o
    modelo. Sem limite proprio pelo mesmo motivo, como o /health.
    """
    demo_available = provider is not None
    for_you = rate_limit.remaining(ip)
    today = quota.remaining(DAILY_QUOTA_KEY)
    remaining = min(for_you, today) if demo_available else 0
    waits = [
        wait
        for wait in (rate_limit.retry_after(ip), quota.retry_after(DAILY_QUOTA_KEY))
        if wait is not None
    ]
    retry_after = math.ceil(max(waits)) if demo_available and waits else None
    return QuotaResponse(
        demo_available=demo_available,
        demo_model=settings.demo_model,
        remaining=remaining,
        remaining_for_you=for_you,
        per_ip_limit=rate_limit.limit,
        per_ip_window_minutes=round(rate_limit.window_seconds / 60),
        remaining_today=today,
        daily_limit=quota.limit,
        retry_after_seconds=retry_after,
        byok_models=settings.byok_allowed_model_list,
        byok_default_model=settings.byok_default_model,
    )


def _provider_error(exc: anthropic.APIError, mode: GenerationMode) -> tuple[int, str]:
    """Status e mensagem de um erro da Anthropic, iguais nos dois endpoints.

    No modo BYOK, os erros da conta do visitante tem mensagem propria; o saldo
    zerado dele nunca vira "o demo ficou sem credito". O log mascara a chave
    (log_redaction), mesmo que o SDK a repita na mensagem.
    """
    if mode == "byok":
        mapped = _byok_error(exc)
        if mapped is not None:
            logger.warning("user_story byok account error: %s", exc)
            return mapped
    elif _is_credit_exhausted(exc):
        logger.error("user_story provider credit exhausted: %s", exc)
        return status.HTTP_503_SERVICE_UNAVAILABLE, CREDIT_EXHAUSTED_DETAIL
    logger.warning("user_story provider error mode=%s: %s", mode, exc)
    return status.HTTP_502_BAD_GATEWAY, PROVIDER_ERROR_DETAIL


@app.post(
    "/api/user-story",
    # As duas: com o v2_1 no ar, um response_model so de UserStory descartaria
    # os campos novos (suggested_splits) na serializacao.
    response_model=UserStoryV21 | UserStory,
)
def create_user_story(
    request: UserStoryRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> UserStory:
    """Gera uma user story a partir da descricao de um problema.

    Com `X-User-Api-Key`, gera com a chave do visitante ("Traga sua IA",
    ADR-009), no modelo de `X-User-Model` ou no padrao do BYOK.

    Sincrono de proposito: o SDK e sincrono, e o FastAPI roda endpoints `def`
    num pool de threads, sem travar o event loop.
    """
    generation = _resolve_generation(
        user_key=x_user_api_key,
        user_model=x_user_model,
        ip=ip,
        server_provider=provider,
        byok_factory=byok_factory,
        rate_limit=rate_limit,
        quota=quota,
        byok_limit=byok_limit,
    )
    try:
        return generate_user_story(
            request.description, generation.provider, mode=generation.mode
        ).story
    except InvalidUserStoryError as exc:
        # Resposta do modelo fora do schema (ADR-005): erro do upstream, nao do
        # cliente, e quase sempre resolvido gerando de novo.
        logger.warning("user_story invalid response: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=INVALID_STORY_DETAIL
        ) from exc
    except anthropic.APIError as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc


@app.post(
    "/api/user-story/stream",
    response_class=StreamingResponse,
)
def stream_user_story_endpoint(
    request: UserStoryRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> StreamingResponse:
    """A mesma geracao, em Server-Sent Events (ADR-006).

    Eventos, nesta ordem: `partial` (o objeto ate onde chegou, nao validado),
    repetido; depois `done` (a story validada) ou `error` (`detail`).

    Rate limit, cota diaria, validacao da entrada, da chave do visitante e do
    modelo, e falta de chave no servidor respondem 429/422/503 antes do stream
    abrir: rodam antes de o primeiro byte sair. Dali em diante o status ja e
    200, e erro so pode viajar como evento.
    """
    generation = _resolve_generation(
        user_key=x_user_api_key,
        user_model=x_user_model,
        ip=ip,
        server_provider=provider,
        byok_factory=byok_factory,
        rate_limit=rate_limit,
        quota=quota,
        byok_limit=byok_limit,
    )
    return StreamingResponse(
        _user_story_events(request.description, generation),
        media_type="text/event-stream",
        # Sem isto, um proxy no caminho (o do Render, ADR-007) pode segurar os
        # eventos e entregar tudo de uma vez no fim.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _user_story_events(description: str, generation: Generation) -> Iterator[str]:
    # Gerador sincrono: o Starlette o consome num pool de threads. Se o cliente
    # desconecta, ele e fechado, e o provider fecha a conexao com a API.
    try:
        for event in stream_user_story(description, generation.provider, mode=generation.mode):
            if isinstance(event, CompletedUserStory):
                completed = event.generation
                yield _sse(
                    "done",
                    {
                        "story": completed.story.model_dump(),
                        # O que o voto de feedback (US-042) manda de volta.
                        "generation_id": completed.generation_id,
                        "prompt_version": completed.prompt_version,
                    },
                )
            else:
                yield _sse("partial", event.data)
    except InvalidUserStoryError as exc:
        logger.warning("user_story invalid response: %s", exc)
        yield _sse("error", {"detail": INVALID_STORY_DETAIL})
    except anthropic.APIError as exc:
        _, detail = _provider_error(exc, generation.mode)
        yield _sse("error", {"detail": detail})
    except Exception:
        # Qualquer outra falha tambem precisa chegar a tela como erro, e nao
        # como um stream que simplesmente para.
        logger.exception("user_story stream failed")
        yield _sse("error", {"detail": "The generation failed unexpectedly. Try again."})


FeedbackReason = Literal[
    "invented_requirement", "vague_criteria", "too_big", "wrong_language", "other"
]


class FeedbackRequest(BaseModel):
    """O voto sobre uma story (US-042). So metadados.

    `extra="forbid"` e a garantia de privacidade, e nao so arrumacao: um cliente
    que mande o texto da story ou a descricao recebe 422, e nada e logado.
    """

    model_config = ConfigDict(extra="forbid")

    # uuid4().hex, como _finish gera.
    generation_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    vote: Literal["useful", "not_useful"]
    reasons: list[FeedbackReason] = Field(default_factory=list, max_length=5)
    # O nome do arquivo do prompt, que e a versao (US-008): user_story_v2,
    # user_story_v2_1...
    prompt_version: str = Field(pattern=r"^user_story_v\d+(_\d+)?$")


# Feedback nao gasta API, mas cada voto vira uma linha de log: o limite so
# impede que um script encha o log do Render.
feedback_rate_limit = RateLimiter(limit=30, window_seconds=3600)


def get_feedback_rate_limit() -> RateLimiter:
    """O limite do feedback como dependencia, para os testes trocarem."""
    return feedback_rate_limit


@app.post("/api/feedback", status_code=status.HTTP_204_NO_CONTENT)
def create_feedback(
    feedback: FeedbackRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_feedback_rate_limit),  # noqa: B008
) -> None:
    """Grava o voto numa linha JSON do log, com o prefixo `feedback`.

    Sem banco nesta fase: na F1 vira tabela. O IP conta para o limite, mas nao
    vai para o log.
    """
    rate_limit.enforce(ip, "Too much feedback from this address. Try again later.")
    record = feedback.model_dump()
    # Motivo so faz sentido no voto negativo; repetido, conta uma vez.
    record["reasons"] = (
        list(dict.fromkeys(feedback.reasons)) if feedback.vote == "not_useful" else []
    )
    logger.info("feedback %s", json.dumps(record, sort_keys=True))


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
