"""Ponto de entrada da API do PO Copilot."""

import json
import logging
import math
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal

import anthropic
import numpy as np
import psycopg
from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool

from app import (
    audit,
    backlog,
    backlog_rationale,
    backlog_store,
    backlog_suggest,
    feedback_import,
    feedback_items,
    feedback_story,
    feedback_theme_store,
    feedback_themes,
    ingestion,
    injection,
    limits,
    linear,
    metrics,
    pilot,
    prioritization,
    rag,
    rag_queries,
    refine,
    roadmap,
    roadmap_impact,
    roadmap_store,
    roadmap_summary,
    stories,
    usage,
    workflow,
    workspace_data,
    workspaces,
)
from app.chunking import chunk_text, estimate_tokens
from app.config import settings
from app.db import Database
from app.embeddings import EmbeddingError, VoyageEmbedder, estimated_cost_usd
from app.feedback_store import insert_feedback, purge_expired_examples
from app.log_redaction import install_key_redaction
from app.migrations import ensure_migrated
from app.personal_data import anonymize_personal_data, detect_personal_data
from app.pricing import PRICES
from app.providers import registry
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.anthropic_provider import estimated_cost_usd as model_cost_usd
from app.providers.base import PROVIDER_ERRORS, Provider, ProviderError
from app.rate_limit import RateLimiter, client_ip
from app.story_context import (
    Retrieval,
    SourceSelection,
    StoryContext,
    build_user_message,
    facts_text,
    log_summary,
)
from app.usage import UsageMiddleware
from app.user_story import (
    AnyUserStory,
    CompletedUserStory,
    EvidenceBase,
    GenerationMode,
    InvalidUserStoryError,
    UserStory,
    UserStoryV3,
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

# O banco da F1 (ADR-001, ADR-011). None sem DATABASE_URL: a API sobe igual, e
# so as rotas que precisam do banco respondem 503.
database: Database | None = Database(settings.database_url) if settings.database_url else None


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # O startup mostra se o banco chegou (dica da F1-S1: nao da para ver o
    # painel do Render de fora). Falhar aqui nao derruba a API: o gerador de
    # story nao depende do banco, e a proxima requisicao que usar o banco
    # tenta as migracoes de novo.
    if database is None:
        logger.info("database not configured (DATABASE_URL empty)")
    else:
        try:
            ensure_migrated(database)
        except Exception as exc:
            logger.error("database migrations failed at startup: %s", type(exc).__name__)
    yield


app = FastAPI(title="PO Copilot API", version=VERSION, lifespan=lifespan)


@app.exception_handler(psycopg.OperationalError)
async def database_down(_: Request, exc: psycopg.OperationalError) -> JSONResponse:
    # Neon fora do ar ou demorando a acordar: 503 com mensagem fixa, e nao um
    # 500 com o erro do driver (que traz o host do banco).
    logger.error("database unavailable: %s", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": DATABASE_UNAVAILABLE_DETAIL},
    )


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
    description: str = Field(min_length=10, max_length=limits.MAX_DESCRIPTION_CHARS)
    # F2-S1 (US-054): os campos opcionais e as fontes. Ausentes ou vazios, o
    # modelo recebe so a descricao, como antes.
    context: StoryContext | None = None
    sources: SourceSelection | None = None


class StorySource(BaseModel):
    """Um trecho que foi ao modelo como fonte da story.

    `kind` "feedback" (F3-S4): uma linha de feedback de uma oportunidade.
    `chunk_id` e o id da linha (feedback_items), `document_id` o do tema,
    `position` o numero da linha na importacao e `document_title` o rotulo
    ("Feedback FB-0014 · ticket · 2026-11-03")."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    position: int
    text: str
    similarity: float
    kind: Literal["document", "feedback"] = "document"
    # F8-S2 (US-085): text that looks like an instruction to the AI (flag only).
    instruction_like: bool = False


class StoryOpportunityOut(BaseModel):
    """A oportunidade de que a story saiu (F3-S4), no evento done."""

    opportunity_id: uuid.UUID
    title: str
    theme_id: uuid.UUID
    theme_name: str


@dataclass(frozen=True)
class StoryInput:
    """A mensagem ao modelo e o que entrou nela."""

    message: str
    context_log: str
    sources: list[StorySource]
    # O que as citacoes da story v3 podem citar (F2-S2).
    evidence: EvidenceBase
    opportunity: StoryOpportunityOut | None = None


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
# que fala com uma Anthropic falsa. Desde a F8-S5 (ADR-015) o modelo escolhe o
# provedor: Anthropic, OpenAI ou Gemini.
ByokProviderFactory = Callable[[str, str], Provider]


def get_byok_provider_factory() -> ByokProviderFactory:
    """Como criar o provider com a chave do visitante."""
    return registry.for_user_key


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
# A chave de um provedor com o modelo de outro (F8-S5): os nomes, nunca a chave.
BYOK_KEY_PROVIDER_DETAIL = (
    "X-User-Api-Key looks like a key from {key_provider}, but {model} is a model from "
    "{model_provider}. Pick a {key_provider} model or paste a {model_provider} key."
)
BYOK_KEY_REJECTED_DETAIL = "Your API key was rejected by Anthropic."
BYOK_NO_CREDIT_DETAIL = "Your Anthropic account has no credit left."
BYOK_RATE_LIMITED_DETAIL = "Your Anthropic account hit its rate limit."
# As mesmas frases para OpenAI e Gemini, com o nome do provedor.
BYOK_PROVIDER_DETAILS = {
    "auth": "Your API key was rejected by {provider}.",
    "credit": "Your {provider} account has no credit left.",
    "rate_limit": "Your {provider} account hit its rate limit.",
}


@dataclass(frozen=True)
class Generation:
    """Quem gera esta requisicao, e quem paga por ela."""

    provider: Provider
    mode: GenerationMode
    # F9-S1 (US-090): o modelo do demo, pago pela cota e pelo teto de um
    # convite de piloto, e nao pela cota do demo. O modo continua "demo" (o
    # credito e o mesmo); o /metrics separa pelo invite_id.
    pilot: bool = False


# --- Piloto (F9-S1, US-090) ---------------------------------------------------

INVITE_INVALID_DETAIL = (
    "This invite code is not valid or has expired. Remove it on the Pilot page to use "
    "the free demo, or use your own Anthropic key."
)
PILOT_BUDGET_DETAIL = (
    "The pilot budget is used up, so your invite code no longer gives free generations. "
    "Thank you for testing! You can keep going with your own Anthropic key: it is not "
    "limited by the pilot."
)
PILOT_DAILY_DETAIL = (
    "Pilot quota reached: {limit} generations in the last 24 hours. Try again later, "
    "or use your own Anthropic key: it is not limited by the pilot quota."
)


def _current_database() -> Database | None:
    """O banco, resolvido como nas rotas (os testes trocam por um de teste).
    Para quem roda fora de uma dependencia, como os middlewares."""
    return app.dependency_overrides.get(get_optional_database, get_optional_database)()


def _pilot_generation(
    *, server_provider: AnthropicProvider | None, ip: str, byok_limit: RateLimiter
) -> Generation | None:
    """O piloto paga esta requisicao, ou None sem X-Invite-Code (demo normal).

    Confere o convite, o teto do piloto inteiro, o teto do convite e a cota
    dele ANTES de chamar o modelo: uma recusa nunca gasta nada. Com um codigo
    invalido ou vencido, recusa (em vez de cair no demo calado): quem colou o
    codigo precisa saber que ele nao vale.
    """
    code = pilot.current_code()
    if code is None:
        return None
    if server_provider is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
        )
    db = get_database(_current_database())
    with db.connect() as conn:
        invite = pilot.find_invite(conn, code)
        spend = pilot.spend_of(conn, invite.id) if invite else None
    if invite is None or spend is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=INVITE_INVALID_DETAIL)
    refused = pilot.refusal(
        invite,
        spend,
        total_cap=settings.pilot_total_cost_cap_usd,
        margin=settings.pilot_cost_margin_usd,
    )
    if refused is not None:
        # Os numeros, nunca o codigo.
        logger.info(
            "pilot refused reason=%s requests_24h=%d invite_cost_usd=%.4f total_cost_usd=%.4f",
            refused,
            spend.requests_24h,
            spend.invite_cost_usd,
            spend.total_cost_usd,
        )
        detail = (
            PILOT_DAILY_DETAIL.format(limit=invite.daily_quota)
            if refused == "daily_quota"
            else PILOT_BUDGET_DETAIL
        )
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=detail)
    # O servidor gratuito continua protegido: o mesmo limite por IP do BYOK.
    byok_limit.enforce(
        ip,
        RATE_LIMIT_DETAIL.format(
            limit=byok_limit.limit, minutes=round(byok_limit.window_seconds / 60)
        ),
    )
    usage.tag_invite(invite.id)
    return Generation(server_provider, "demo", pilot=True)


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
    byok = _check_byok_headers(user_key, user_model)
    if byok is None:
        piloted = _pilot_generation(server_provider=server_provider, ip=ip, byok_limit=byok_limit)
        if piloted is not None:
            return piloted
        if server_provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
            )
        _enforce_limits(rate_limit, quota, ip)
        return Generation(server_provider, "demo")

    key, model = byok
    byok_limit.enforce(
        ip,
        RATE_LIMIT_DETAIL.format(
            limit=byok_limit.limit, minutes=round(byok_limit.window_seconds / 60)
        ),
    )
    return Generation(byok_factory(key, model), "byok")


def _check_byok_headers(user_key: str | None, user_model: str | None) -> tuple[str, str] | None:
    """A chave e o modelo do visitante, conferidos; None sem chave (demo).

    So confere formato e lista: nao gasta limite nenhum. A pergunta com fontes
    chama isto antes da busca, para uma chave malformada dar 422 mesmo quando o
    modelo nao seria chamado.
    """
    key = (user_key or "").strip()
    if not key:
        return None
    # 422 com mensagem fixa: o valor recebido nunca volta na resposta.
    key_provider = registry.provider_for_key(key)
    if key_provider is None:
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
    # Um modelo sem prefixo conhecido e servido pela Anthropic (registry.for_user_key).
    model_provider = registry.provider_for_model(model) or "anthropic"
    if model_provider != key_provider:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=BYOK_KEY_PROVIDER_DETAIL.format(
                key_provider=registry.PROVIDER_LABELS[key_provider],
                model=model,
                model_provider=registry.PROVIDER_LABELS[model_provider],
            ),
        )
    return key, model


def _byok_error(exc: Exception) -> tuple[int, str] | None:
    """O erro do provedor que e da conta do visitante, com status e mensagem."""
    if isinstance(exc, ProviderError):
        template = BYOK_PROVIDER_DETAILS.get(exc.kind)
        if template is None:
            return None
        code = {
            "auth": status.HTTP_401_UNAUTHORIZED,
            "credit": status.HTTP_402_PAYMENT_REQUIRED,
            "rate_limit": status.HTTP_429_TOO_MANY_REQUESTS,
        }[exc.kind]
        return code, template.format(provider=exc.provider)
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


def _is_credit_exhausted(exc: Exception) -> bool:
    """Saldo da Anthropic zerado.

    A API responde 402 `billing_error`. Versoes anteriores respondiam 400 com
    "credit balance is too low" na mensagem; os dois casos contam.
    """
    if not isinstance(exc, anthropic.APIStatusError):
        return False
    if exc.status_code == 402 or getattr(exc, "type", None) == "billing_error":
        return True
    return exc.status_code == 400 and "credit balance" in str(exc).lower()


def get_optional_database() -> Database | None:
    """O banco, ou None sem DATABASE_URL. Os testes trocam por um de teste."""
    return database


DATABASE_UNAVAILABLE_DETAIL = "The workspace database is not available right now. Try again later."


def get_database(
    db: Database | None = Depends(get_optional_database),  # noqa: B008
) -> Database:
    """O banco com as migracoes aplicadas, ou 503."""
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=DATABASE_UNAVAILABLE_DETAIL
        )
    try:
        ensure_migrated(db)
    except Exception as exc:
        logger.error("database migrations failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=DATABASE_UNAVAILABLE_DETAIL
        ) from exc
    return db


# Cada chamada a modelo vira uma linha de usage_events no fim da requisicao
# (F8-S1, US-084). O banco e resolvido no fim, pela mesma dependencia das
# rotas, para os testes trocarem por um de teste.
app.add_middleware(
    UsageMiddleware,
    get_database=lambda: app.dependency_overrides.get(
        get_optional_database, get_optional_database
    )(),
)
# O X-Invite-Code do piloto (F9-S1). Adicionado depois, fica por fora do
# UsageMiddleware: o codigo ja esta no contexto quando a requisicao roda.
app.add_middleware(
    pilot.PilotMiddleware,
    get_database=lambda: app.dependency_overrides.get(
        get_optional_database, get_optional_database
    )(),
)


# --- Painel /metrics (F8-S1, US-084) -----------------------------------------

# O painel e publico e cada leitura abre o banco: 60 s de cache por processo
# evitam que recarregar a pagina mantenha o Neon acordado (ADR-011).
METRICS_CACHE_SECONDS = 60


class MetricsCache:
    def __init__(self, ttl_seconds: float = METRICS_CACHE_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._value: dict[str, Any] | None = None
        self._at = 0.0

    def get(self) -> dict[str, Any] | None:
        if self._value is not None and time.monotonic() - self._at < self.ttl_seconds:
            return self._value
        return None

    def put(self, value: dict[str, Any]) -> None:
        self._value = value
        self._at = time.monotonic()


metrics_cache = MetricsCache()


def get_metrics_cache() -> MetricsCache:
    return metrics_cache


def get_credit_settings() -> metrics.CreditSettings:
    return metrics.CreditSettings(
        balance_usd=settings.demo_credit_balance_usd,
        as_of=datetime.strptime(settings.demo_credit_balance_as_of, "%Y-%m-%d").date(),
    )


@app.get("/api/metrics")
def get_metrics(
    db: Database = Depends(get_database),  # noqa: B008
    cache: MetricsCache = Depends(get_metrics_cache),  # noqa: B008
    credit: metrics.CreditSettings = Depends(get_credit_settings),  # noqa: B008
) -> dict[str, Any]:
    """Agregados de custo, latencia, erros, adocao e qualidade (US-084).

    So numeros: nenhum texto, id de workspace ou chave sai daqui. Le o banco
    no maximo uma vez por minuto por processo.
    """
    cached = cache.get()
    if cached is not None:
        return cached
    with db.connect() as conn:
        purged = usage.purge_expired(conn)
        snapshot = metrics.snapshot(conn, credit, datetime.now(UTC))
    snapshot["demo_model"] = settings.demo_model
    snapshot["daily_generation_quota"] = settings.daily_generation_quota
    snapshot["prices"] = [
        {
            "model": name,
            "input_per_million_usd": price.input_per_million_usd,
            "output_per_million_usd": price.output_per_million_usd,
            "as_of": price.as_of,
        }
        for name, price in PRICES.items()
    ]
    logger.info(
        "metrics computed modules=%d purged_usage_events=%d", len(snapshot["modules"]), purged
    )
    cache.put(snapshot)
    return snapshot


@app.get("/health")
def health(
    db: Database | None = Depends(get_optional_database),  # noqa: B008
) -> dict[str, str]:
    """Checagem de vida: usada pelo dev.ps1, pela CI, pelo healthcheck do
    Render e pelo indicador de status na landing page — que, no plano gratuito,
    e tambem quem acorda o servidor (ADR-007)."""
    return {
        "status": "ok",
        "version": VERSION,
        "environment": settings.environment,
        # Sem consultar o banco: o /health e chamado a toda hora, e cada
        # consulta acordaria o Neon e gastaria as horas de compute do plano.
        # not_configured | pending (migracoes ainda nao rodaram) | ready
        "database": _database_status(db),
    }


def _database_status(db: Database | None) -> str:
    if db is None:
        return "not_configured"
    return "ready" if db.ready else "pending"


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
    # Supported by the code but not offered: no eval yet (F8-S5, ADR-015).
    byok_not_evaluated_models: list[str]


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
        byok_not_evaluated_models=[
            m for m in registry.NOT_EVALUATED_MODELS if m not in settings.byok_allowed_model_list
        ],
    )


# --- Piloto: estado, formularios e atividade (F9-S1, US-090, US-091) --------

# Nada aqui chama modelo; o limite impede um script de martelar o banco ou de
# testar codigos em sequencia.
pilot_rate_limit = RateLimiter(limit=60, window_seconds=3600)
PILOT_RATE_LIMIT_DETAIL = "Too many pilot requests from this address. Try again later."
PILOT_ENTRY_DONE_DETAIL = "The entry form was already sent for this invite."


def get_pilot_rate_limit() -> RateLimiter:
    return pilot_rate_limit


class PilotStatusResponse(BaseModel):
    """O que a tela mostra no modo Pilot. Nenhum dado de outro piloto."""

    mode: Literal["pilot"] = "pilot"
    label: str
    model: str
    daily_quota: int
    remaining_today: int
    # False: o teto do convite ou do piloto chegou; a tela oferece a chave.
    budget_available: bool
    expires_at: datetime
    entry_form_done: bool
    exit_form_done: bool


class PilotActivityRequest(BaseModel):
    """O que so o navegador ve: a story copiada ou exportada no /user-story
    conta como aprovada (o fim do fluxo do gerador)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["story_approved"]
    module: Literal["story"]


def _pilot_request(conn: psycopg.Connection, code: str | None) -> tuple[pilot.Invite, pilot.Spend]:
    invite = pilot.find_invite(conn, code)
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=INVITE_INVALID_DETAIL)
    return invite, pilot.spend_of(conn, invite.id)


@app.get("/api/pilot", response_model=PilotStatusResponse)
def get_pilot_status(
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_pilot_rate_limit),  # noqa: B008
    x_invite_code: str | None = Header(default=None),  # noqa: B008
) -> PilotStatusResponse:
    """O convite deste codigo: cota, teto e formularios. Nao consome cota."""
    rate_limit.enforce(ip, PILOT_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        pilot.purge_expired(conn)
        invite, spend = _pilot_request(conn, x_invite_code)
        entry_done, exit_done = pilot.forms_done(conn, invite.id)
    refused = pilot.refusal(
        invite,
        spend,
        total_cap=settings.pilot_total_cost_cap_usd,
        margin=settings.pilot_cost_margin_usd,
    )
    budget = refused not in ("total_cap", "invite_cap")
    return PilotStatusResponse(
        label=invite.label,
        model=settings.demo_model,
        daily_quota=invite.daily_quota,
        remaining_today=max(0, invite.daily_quota - spend.requests_24h) if budget else 0,
        budget_available=budget,
        expires_at=invite.expires_at,
        entry_form_done=entry_done,
        exit_form_done=exit_done,
    )


@app.post("/api/pilot/entry", status_code=status.HTTP_201_CREATED)
def pilot_entry_endpoint(
    body: pilot.EntryForm,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_pilot_rate_limit),  # noqa: B008
    x_invite_code: str | None = Header(default=None),  # noqa: B008
) -> dict[str, bool]:
    """O formulario de entrada, uma vez por convite (o "antes" nao muda)."""
    rate_limit.enforce(ip, PILOT_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        invite, _ = _pilot_request(conn, x_invite_code)
        saved = pilot.save_entry(conn, invite.id, body)
    if not saved:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PILOT_ENTRY_DONE_DETAIL)
    logger.info("pilot entry form saved role=%s team_size=%s", body.role, body.team_size)
    return {"saved": True}


@app.post("/api/pilot/exit", status_code=status.HTTP_204_NO_CONTENT)
def pilot_exit_endpoint(
    body: pilot.ExitForm,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_pilot_rate_limit),  # noqa: B008
    x_invite_code: str | None = Header(default=None),  # noqa: B008
) -> None:
    """O formulario de saida. Mandar de novo troca o anterior. O texto livre
    nunca vai para o log."""
    rate_limit.enforce(ip, PILOT_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        invite, _ = _pilot_request(conn, x_invite_code)
        pilot.save_exit(conn, invite.id, body)
    logger.info(
        "pilot exit form saved would_use_again=%s quote_permission=%s",
        body.would_use_again,
        body.quote_permission,
    )


@app.post("/api/pilot/activity", status_code=status.HTTP_204_NO_CONTENT)
def pilot_activity_endpoint(
    body: PilotActivityRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_pilot_rate_limit),  # noqa: B008
    x_invite_code: str | None = Header(default=None),  # noqa: B008
) -> None:
    """Um passo que so o navegador ve. Gravado pelo PilotMiddleware no fim."""
    rate_limit.enforce(ip, PILOT_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _pilot_request(conn, x_invite_code)
    pilot.note(body.kind, body.module)


def _provider_error(exc: Exception, mode: GenerationMode) -> tuple[int, str]:
    """Status e mensagem de um erro do provedor, iguais em todos os endpoints.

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


@lru_cache
def get_embedder() -> VoyageEmbedder | None:
    """O cliente da Voyage, um por processo, ou None sem VOYAGE_API_KEY. Os
    testes trocam por um que fala com uma Voyage falsa."""
    if not settings.voyage_api_key:
        return None
    return VoyageEmbedder(
        settings.voyage_api_key,
        settings.voyage_model,
        batch_max_tokens=settings.voyage_batch_max_tokens,
    )


# Perguntas a um workspace (F1) e buscas de fonte do gerador (F2-S1): as duas
# gastam um embedding da Voyage por chamada, por isso o mesmo limite.
ask_rate_limit = RateLimiter(
    limit=settings.ask_rate_limit_requests,
    window_seconds=settings.ask_rate_limit_window_seconds,
)


def get_ask_rate_limit() -> RateLimiter:
    """O limite de perguntas como dependencia, para os testes trocarem."""
    return ask_rate_limit


def get_rag_min_similarity() -> float:
    """O limiar como dependencia, para os testes trocarem."""
    return settings.rag_min_similarity


SOURCE_SEARCH_RATE_LIMIT_DETAIL = "Too many source searches from this address. Try again later."
OPPORTUNITY_NOT_FOUND_DETAIL = (
    "This opportunity no longer exists: the themes were generated again. "
    "Open Feedback and pick an opportunity from the current themes."
)


def _story_input(
    request: UserStoryRequest,
    *,
    ip: str,
    server_provider: AnthropicProvider | None,
    user_key: str | None,
    user_model: str | None,
    db: Database | None,
    embedder: VoyageEmbedder | None,
    search_limit: RateLimiter,
    threshold: float,
    workspace_token: str | None,
) -> StoryInput:
    """A mensagem ao modelo: a descricao, os campos preenchidos e, com fontes
    escolhidas, os trechos que passam do limiar (US-054).

    Roda antes dos limites do demo: um workspace errado ou a Voyage fora dao
    erro sem gastar a vez de ninguem. Sem fontes, nao toca banco nem Voyage.
    """
    selection = request.sources
    retrieval: Retrieval | None = None
    feedback: list[rag.RetrievedChunk] = []
    opportunity: feedback_story.OpportunitySource | None = None
    if selection is not None:
        # Os erros que nao dependem do banco, antes de abrir conexao: chave do
        # visitante malformada e demo sem chave no servidor.
        if _check_byok_headers(user_key, user_model) is None and server_provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
            )
        if not workspace_token:
            raise _not_found()
        searches = selection.searches_documents()
        if searches and embedder is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=EMBEDDINGS_NOT_CONFIGURED_DETAIL,
            )
        database_ready = get_database(db)
        search_limit.enforce(ip, SOURCE_SEARCH_RATE_LIMIT_DETAIL)
        retrieved: list[rag.RetrievedChunk] = []
        with database_ready.connect(autocommit=True) as conn:
            with conn.transaction():
                workspaces.purge_expired(conn)
                found = workspaces.authenticate(conn, selection.workspace_id, workspace_token)
            if found is None:
                raise _not_found()
            if selection.opportunity_id is not None:
                opportunity = feedback_theme_store.opportunity_source(
                    conn, selection.workspace_id, selection.opportunity_id
                )
                if opportunity is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=OPPORTUNITY_NOT_FOUND_DETAIL,
                    )
                feedback = feedback_story.feedback_passages(opportunity.theme_id, opportunity.rows)
            if (
                searches
                and embedder is not None
                and (workspaces.count_chunks(conn, selection.workspace_id) > 0)
            ):
                try:
                    vector = embedder.embed([request.description], input_type="query").vectors[0]
                except EmbeddingError as exc:
                    logger.warning("story source search failed: %s", exc)
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
                    ) from exc
                retrieved = rag.search_chunks(
                    conn, selection.workspace_id, vector, document_ids=selection.document_ids
                )
        retrieval = Retrieval(
            passages=rag.passes_threshold(retrieved, threshold),
            retrieved=len(retrieved),
            top_similarity=retrieved[0].similarity if retrieved else None,
        )
    documents = retrieval.passages if retrieval else []
    # As linhas de feedback primeiro (S1, S2...), depois os documentos.
    passages = feedback + documents
    return StoryInput(
        message=build_user_message(
            request.description, request.context, passages, feedback_rows=len(feedback)
        ),
        context_log=log_summary(
            request.context, retrieval, len(feedback) if opportunity is not None else None
        ),
        sources=[
            StorySource(**_passage_out(p), kind="feedback" if index < len(feedback) else "document")
            for index, p in enumerate(passages)
        ],
        evidence=EvidenceBase(
            facts=facts_text(request.description, request.context), passages=passages
        ),
        opportunity=(
            StoryOpportunityOut(
                opportunity_id=opportunity.opportunity_id,
                title=opportunity.title,
                theme_id=opportunity.theme_id,
                theme_name=opportunity.theme_name,
            )
            if opportunity is not None
            else None
        ),
    )


@app.post(
    "/api/user-story",
    # Todas as versoes: um response_model so de UserStory descartaria os campos
    # novos (suggested_splits, problem_and_evidence) na serializacao.
    response_model=UserStoryV3 | UserStoryV21 | UserStory,
)
def create_user_story(
    request: UserStoryRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    db: Database | None = Depends(get_optional_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    search_limit: RateLimiter = Depends(get_ask_rate_limit),  # noqa: B008
    threshold: float = Depends(get_rag_min_similarity),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> AnyUserStory:
    """Gera uma user story a partir da descricao de um problema.

    Com `X-User-Api-Key`, gera com a chave do visitante ("Traga sua IA",
    ADR-009), no modelo de `X-User-Model` ou no padrao do BYOK. Com `context`
    e `sources` (e `X-Workspace-Token`), usa os campos opcionais e os trechos
    dos documentos escolhidos (US-054).

    Sincrono de proposito: o SDK e sincrono, e o FastAPI roda endpoints `def`
    num pool de threads, sem travar o event loop.
    """
    story_input = _story_input(
        request,
        ip=ip,
        server_provider=provider,
        user_key=x_user_api_key,
        user_model=x_user_model,
        db=db,
        embedder=embedder,
        search_limit=search_limit,
        threshold=threshold,
        workspace_token=x_workspace_token,
    )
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
            story_input.message,
            generation.provider,
            mode=generation.mode,
            context_log=story_input.context_log,
            evidence=story_input.evidence,
        ).story
    except InvalidUserStoryError as exc:
        # Resposta do modelo fora do schema (ADR-005): erro do upstream, nao do
        # cliente, e quase sempre resolvido gerando de novo.
        usage.mark_invalid_output()
        logger.warning("user_story invalid response: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=INVALID_STORY_DETAIL
        ) from exc
    except PROVIDER_ERRORS as exc:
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
    db: Database | None = Depends(get_optional_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    search_limit: RateLimiter = Depends(get_ask_rate_limit),  # noqa: B008
    threshold: float = Depends(get_rag_min_similarity),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> StreamingResponse:
    """A mesma geracao, em Server-Sent Events (ADR-006).

    Eventos, nesta ordem: `partial` (o objeto ate onde chegou, nao validado),
    repetido; depois `done` (a story validada) ou `error` (`detail`).

    Rate limit, cota diaria, validacao da entrada, da chave do visitante e do
    modelo, e falta de chave no servidor respondem 429/422/503 antes do stream
    abrir: rodam antes de o primeiro byte sair. Dali em diante o status ja e
    200, e erro so pode viajar como evento. A busca nas fontes (US-054)
    tambem: workspace errado e Voyage fora respondem antes do stream.

    O `done` traz `sources`: os trechos que foram ao modelo (lista vazia se
    nenhum passou do limiar), ou null sem fontes escolhidas.
    """
    story_input = _story_input(
        request,
        ip=ip,
        server_provider=provider,
        user_key=x_user_api_key,
        user_model=x_user_model,
        db=db,
        embedder=embedder,
        search_limit=search_limit,
        threshold=threshold,
        workspace_token=x_workspace_token,
    )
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
        _user_story_events(story_input, generation, sources_requested=request.sources is not None),
        media_type="text/event-stream",
        # Sem isto, um proxy no caminho (o do Render, ADR-007) pode segurar os
        # eventos e entregar tudo de uma vez no fim.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _user_story_events(
    story_input: StoryInput, generation: Generation, *, sources_requested: bool = False
) -> Iterator[str]:
    # Gerador sincrono: o Starlette o consome num pool de threads. Se o cliente
    # desconecta, ele e fechado, e o provider fecha a conexao com a API.
    try:
        for event in stream_user_story(
            story_input.message,
            generation.provider,
            mode=generation.mode,
            context_log=story_input.context_log,
            evidence=story_input.evidence,
        ):
            if isinstance(event, CompletedUserStory):
                completed = event.generation
                yield _sse(
                    "done",
                    {
                        "story": completed.story.model_dump(),
                        # O que o voto de feedback (US-042) manda de volta.
                        "generation_id": completed.generation_id,
                        "prompt_version": completed.prompt_version,
                        "sources": (
                            [s.model_dump(mode="json") for s in story_input.sources]
                            if sources_requested
                            else None
                        ),
                        # F3-S4: a oportunidade de origem, ou null.
                        "opportunity": (
                            story_input.opportunity.model_dump(mode="json")
                            if story_input.opportunity is not None
                            else None
                        ),
                    },
                )
            else:
                yield _sse("partial", event.data)
    except InvalidUserStoryError as exc:
        usage.mark_invalid_output()
        logger.warning("user_story invalid response: %s", exc)
        yield _sse("error", {"detail": INVALID_STORY_DETAIL})
    except PROVIDER_ERRORS as exc:
        _, detail = _provider_error(exc, generation.mode)
        yield _sse("error", {"detail": detail})
    except Exception:
        # Qualquer outra falha tambem precisa chegar a tela como erro, e nao
        # como um stream que simplesmente para.
        logger.exception("user_story stream failed")
        yield _sse("error", {"detail": "The generation failed unexpectedly. Try again."})


# --- Refinamento dirigido (US-057) -------------------------------------------

INVALID_REFINEMENT_DETAIL = (
    "The model returned a response that does not fit this section. Trying again usually works."
)


class RefineResponse(BaseModel):
    """O que a acao troca. A tela aplica o patch, sem sobrescrever uma secao
    editada pelo usuario sem ele confirmar (US-056)."""

    refine_id: str
    action: refine.RefineAction
    section: stories.EditableSection
    prompt_version: str
    model: str
    # Os campos da story que mudam, ja no formato da story.
    patch: dict[str, Any]


@app.post("/api/user-story/refine", response_model=RefineResponse)
def refine_user_story(
    request: refine.RefineRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> RefineResponse:
    """Refaz uma secao da story com uma acao: shorten, split, remove_assumptions,
    add_questions ou criteria_only.

    Ao modelo vai so o resumo da story e a secao alvo (refine.refine_message).
    Conta nos mesmos limites da geracao: o limite por IP e a cota do dia do
    demo, ou o limite do "Traga sua IA" com a chave do visitante (ADR-009).
    Corpo invalido (acao que nao vale para a secao, story grande) da 422 sem
    gastar limite nenhum.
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
        result = refine.refine_section(request, generation.provider, mode=generation.mode)
    except refine.InvalidRefinementError as exc:
        usage.mark_invalid_output()
        logger.warning("user_story refine invalid response: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=INVALID_REFINEMENT_DETAIL
        ) from exc
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return RefineResponse(
        refine_id=result.refine_id,
        action=request.action,
        section=request.section,
        prompt_version=result.prompt_version,
        model=result.completion.model,
        patch=result.patch,
    )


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
    # F6-S4 (US-079): a caixa "allow this example to be used to improve
    # quality", desmarcada por padrao. So num voto "not_useful"; com ela, e so
    # com ela, a descricao pode vir junto para virar caso candidato de eval.
    allow_example_use: bool = False
    example_text: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def _example_needs_consent(self) -> "FeedbackRequest":
        if self.allow_example_use and self.vote != "not_useful":
            raise ValueError("allow_example_use only applies to a not_useful vote")
        if self.example_text is not None and not self.allow_example_use:
            raise ValueError("example_text is only accepted with allow_example_use")
        return self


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
    db: Database | None = Depends(get_optional_database),  # noqa: B008
) -> None:
    """Grava o voto na tabela `feedback` (F1) e numa linha JSON do log, com o
    prefixo `feedback`.

    A linha de log continua: e o registro quando o banco nao esta configurado
    ou falha, e o voto nunca falha por causa do banco. O IP conta para o
    limite, mas nao vai nem para o log nem para a tabela.
    """
    rate_limit.enforce(ip, "Too much feedback from this address. Try again later.")
    record = feedback.model_dump(exclude={"allow_example_use", "example_text"})
    # Motivo so faz sentido no voto negativo; repetido, conta uma vez.
    record["reasons"] = (
        list(dict.fromkeys(feedback.reasons)) if feedback.vote == "not_useful" else []
    )
    # O texto do exemplo nunca vai para o log: so o consentimento e o que o
    # detector achou (tipo e contagem, nunca o valor).
    example_text = None
    found: dict[str, int] = {}
    if feedback.example_text is not None:
        example_text, found = anonymize_personal_data(feedback.example_text.strip())
        example_text = example_text or None
    logged = {
        **record,
        "example_consent": feedback.allow_example_use,
        "example_text_stored": example_text is not None,
        "example_personal_data": found,
    }
    logger.info("feedback %s", json.dumps(logged, sort_keys=True))
    if db is None:
        return
    try:
        ensure_migrated(db)
        with db.connect() as conn:
            workspaces.purge_expired(conn)
            purge_expired_examples(conn)
            insert_feedback(
                conn,
                **record,
                example_consent=feedback.allow_example_use,
                example_text=example_text,
            )
    except Exception as exc:
        logger.warning("feedback not stored in the database: %s", type(exc).__name__)


class WorkspaceLimits(BaseModel):
    max_documents: int = workspaces.MAX_DOCUMENTS
    max_document_bytes: int = workspaces.MAX_DOCUMENT_BYTES
    formats: list[str] = list(workspaces.DOCUMENT_FORMATS)
    retention_days: int = workspaces.RETENTION_DAYS


class CreatedWorkspaceResponse(BaseModel):
    """A unica vez em que o token aparece (US-049)."""

    workspace_id: uuid.UUID
    workspace_token: str
    limits: WorkspaceLimits = Field(default_factory=WorkspaceLimits)


class WorkspaceResponse(BaseModel):
    workspace_id: uuid.UUID
    created_at: datetime
    last_used_at: datetime
    # Sem uso ate aqui, o workspace e apagado na primeira requisicao depois.
    expires_at: datetime
    document_count: int
    limits: WorkspaceLimits = Field(default_factory=WorkspaceLimits)


WORKSPACE_NOT_FOUND_DETAIL = "Workspace not found."
WORKSPACES_FULL_DETAIL = (
    "The demo has reached its limit of active workspaces. Workspaces unused for "
    f"{workspaces.RETENTION_DAYS} days are deleted; try again later."
)

workspace_create_rate_limit = RateLimiter(
    limit=settings.workspace_create_rate_limit_requests,
    window_seconds=settings.workspace_create_rate_limit_window_seconds,
)


def get_workspace_create_rate_limit() -> RateLimiter:
    """O limite de criacao como dependencia, para os testes trocarem."""
    return workspace_create_rate_limit


def get_max_workspaces() -> int:
    """O teto global de workspaces como dependencia, para os testes trocarem."""
    return settings.max_workspaces


@app.post(
    "/api/workspaces",
    status_code=status.HTTP_201_CREATED,
    response_model=CreatedWorkspaceResponse,
)
def create_workspace_endpoint(
    response: Response,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_workspace_create_rate_limit),  # noqa: B008
    max_workspaces: int = Depends(get_max_workspaces),  # noqa: B008
) -> CreatedWorkspaceResponse:
    """Cria um workspace anonimo e devolve id + token, uma vez so (ADR-011).

    O navegador guarda o par; o banco, so o hash do token. Quem perde o token
    perde o workspace: nao ha recuperacao, de proposito.
    """
    rate_limit.enforce(ip, "Too many workspaces created from this address. Try again later.")
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        if workspaces.count_workspaces(conn) >= max_workspaces:
            rate_limit.release(ip)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=WORKSPACES_FULL_DETAIL
            )
        created = workspaces.create_workspace(conn)
    # O token nao pode ficar em cache de nada no caminho.
    response.headers["Cache-Control"] = "no-store"
    logger.info("workspace created id=%s", created.id)
    return CreatedWorkspaceResponse(workspace_id=created.id, workspace_token=created.token)


def _not_found() -> HTTPException:
    # O mesmo 404 para "nao existe", "token errado" e "sem token": a resposta
    # nao conta se o id existe.
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=WORKSPACE_NOT_FOUND_DETAIL)


@app.get("/api/workspaces/{workspace_id}", response_model=WorkspaceResponse)
def get_workspace_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> WorkspaceResponse:
    """O workspace, se o token confere. Abrir conta como uso: o prazo de
    retencao recomeca."""
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = (
            workspaces.authenticate(conn, workspace_id, x_workspace_token)
            if x_workspace_token
            else None
        )
    if found is None:
        raise _not_found()
    return WorkspaceResponse(
        workspace_id=found.id,
        created_at=found.created_at,
        last_used_at=found.last_used_at,
        expires_at=found.last_used_at + timedelta(days=workspaces.RETENTION_DAYS),
        document_count=found.document_count,
    )


class DeletedWorkspaceResponse(BaseModel):
    """F8-S3 (US-086): what was deleted, counted before the delete, in the same
    transaction. Only counts: never the content."""

    workspace_id: uuid.UUID
    deleted: dict[str, int]
    total: int


@app.delete("/api/workspaces/{workspace_id}", response_model=DeletedWorkspaceResponse)
def delete_workspace_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> DeletedWorkspaceResponse:
    """Apaga o workspace agora, com tudo o que pende dele (documentos, trechos,
    perguntas, stories, feedback, backlog, roadmap, fluxos e auditoria): o
    visitante nao precisa esperar os 7 dias. A resposta confirma o que saiu."""
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = (
            workspaces.authenticate(conn, workspace_id, x_workspace_token)
            if x_workspace_token
            else None
        )
        if found is not None:
            counts = workspace_data.count_rows(conn, workspace_id)
            workspaces.delete_workspace(conn, workspace_id)
    if found is None:
        raise _not_found()
    logger.info("workspace deleted id=%s rows=%d", workspace_id, sum(counts.values()))
    return DeletedWorkspaceResponse(
        workspace_id=workspace_id,
        deleted=workspace_data.confirmation(counts),
        total=sum(counts.values()),
    )


@app.get("/api/workspaces/{workspace_id}/export")
def export_workspace_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> JSONResponse:
    """F8-S3 (US-086): everything in the workspace as one JSON file, to keep
    before deleting it. Never the token hash or the embedding vectors."""
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = (
            workspaces.authenticate(conn, workspace_id, x_workspace_token)
            if x_workspace_token
            else None
        )
        if found is not None:
            exported = workspace_data.export_workspace(
                conn,
                workspace_id,
                created_at=found.created_at,
                last_used_at=found.last_used_at,
                retention_days=workspaces.RETENTION_DAYS,
                now=datetime.now(UTC),
            )
    if found is None:
        raise _not_found()
    logger.info("workspace exported id=%s rows=%d", workspace_id, sum(exported["counts"].values()))
    filename = f"po-copilot-workspace-{datetime.now(UTC):%Y-%m-%d}.json"
    return JSONResponse(
        content=exported,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


# --- Ingestao (US-050) ------------------------------------------------------


document_upload_rate_limit = RateLimiter(
    limit=settings.document_upload_rate_limit_requests,
    window_seconds=settings.document_upload_rate_limit_window_seconds,
)


def get_document_upload_rate_limit() -> RateLimiter:
    """O limite de uploads como dependencia, para os testes trocarem."""
    return document_upload_rate_limit


EMBEDDINGS_NOT_CONFIGURED_DETAIL = (
    "Document upload is not configured on the server (the embeddings key is missing)."
)
EMBEDDINGS_UNAVAILABLE_DETAIL = (
    "The embedding service is not available right now. Nothing was stored; try again in a moment."
)
WORKSPACE_FULL_DETAIL = (
    f"This workspace already has the maximum of {workspaces.MAX_DOCUMENTS} documents."
)
UPLOAD_RATE_LIMIT_DETAIL = "Too many uploads from this address. Try again later."


class DocumentResponse(BaseModel):
    """O documento gravado, com os avisos que a tela mostra (F1-S4)."""

    document_id: uuid.UUID
    title: str
    source_format: str
    size_bytes: int
    chunk_count: int
    embedding_model: str
    # O que a Voyage contou. Gratis ate 200M por conta, mas medido (ADR-001).
    embedding_tokens: int
    document_count: int
    notice: str = workspaces.UPLOAD_NOTICE
    # Tipo -> quantas vezes. Nunca os valores achados.
    personal_data: dict[str, int]
    personal_data_warning: str | None
    # F8-S2 (US-085): kinds of instruction-like text found, and the note for the
    # screen. The document is stored either way; answers flag the passage.
    instruction_like: list[str] = Field(default_factory=list)
    instruction_like_warning: str | None = None
    limits: WorkspaceLimits = Field(default_factory=WorkspaceLimits)


# F8-S2 (US-085): personal data asks before indexing. The 409 carries the kinds
# and counts (never the values) and a fixed code the screen recognises.
PERSONAL_DATA_CONFIRMATION_CODE = "personal_data_confirmation_required"


def _personal_data_question(found: dict[str, int]) -> JSONResponse:
    parts = [
        f"{count} {ingestion.KIND_NAMES[kind][0 if count == 1 else 1]}"
        for kind, count in found.items()
    ]
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": (
                f"This looks like personal data ({', '.join(parts)}). Nothing was stored. "
                "Index it anyway? If this is real data, replace it with a synthetic version."
            ),
            "code": PERSONAL_DATA_CONFIRMATION_CODE,
            "personal_data": found,
        },
    )


@app.post(
    "/api/workspaces/{workspace_id}/documents",
    status_code=status.HTTP_201_CREATED,
    response_model=DocumentResponse,
)
async def create_document_endpoint(
    workspace_id: uuid.UUID,
    request: Request,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_document_upload_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    confirm_personal_data: bool = False,
) -> DocumentResponse | JSONResponse:
    """Acrescenta um documento ao workspace: texto colado (JSON `title`,
    `text`) ou um arquivo .txt/.md/.csv (multipart `file`, `title` opcional).

    Tamanho, formato, codificacao e o limite de documentos sao conferidos
    antes de chamar a Voyage. O documento e dividido em trechos de ~500-800
    tokens com ~80 de sobreposicao, e cada trecho ganha um embedding. Se a
    Voyage falhar depois dos retries, nada fica gravado.

    F8-S2 (US-085): com cara de dado pessoal e sem `?confirm_personal_data=true`,
    a resposta e 409 com a pergunta "index anyway?" — nada e gravado nem
    embedado. Confirmado, o documento entra com o aviso de sempre.

    Assincrono so para ler o corpo com limite; o trabalho pesado (banco e
    Voyage, ambos sincronos) roda num pool de threads.
    """
    if not x_workspace_token:
        raise _not_found()
    try:
        document = await ingestion.read_document(request)
    except ingestion.IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    if embedder is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=EMBEDDINGS_NOT_CONFIGURED_DETAIL,
        )
    if not confirm_personal_data:
        found = detect_personal_data(document.text)
        if found:
            # Before the rate limit, the database and the Voyage: asking costs nothing.
            logger.info(
                "document upload needs confirmation workspace=%s personal_data=%s",
                workspace_id,
                ingestion.personal_data_summary(found),
            )
            return _personal_data_question(found)
    rate_limit.enforce(ip, UPLOAD_RATE_LIMIT_DETAIL)
    return await run_in_threadpool(
        _ingest_document, db, embedder, workspace_id, x_workspace_token, document
    )


def _ingest_document(
    db: Database,
    embedder: VoyageEmbedder,
    workspace_id: uuid.UUID,
    token: str,
    document: ingestion.DocumentInput,
) -> DocumentResponse:
    started = time.perf_counter()
    found = detect_personal_data(document.text)
    instruction_kinds = injection.instruction_like_kinds(document.text)
    chunks = chunk_text(document.text)
    # Uma conexao, duas transacoes: a limpeza e o "usado agora" ficam gravados
    # mesmo se a segunda falhar (workspace cheio, Voyage fora).
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            workspaces.purge_expired(conn)
            found_workspace = workspaces.authenticate(conn, workspace_id, token)
        if found_workspace is None:
            raise _not_found()
        with conn.transaction():
            try:
                document_id = workspaces.insert_document(
                    conn,
                    workspace_id,
                    title=document.title,
                    source_format=document.source_format,
                    content=document.text,
                )
            except workspaces.WorkspaceFullError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=WORKSPACE_FULL_DETAIL
                ) from exc
            try:
                result = embedder.embed([c.text for c in chunks], input_type="document")
            except EmbeddingError as exc:
                # A mensagem do EmbeddingError e segura (so status e motivo).
                logger.warning("document upload failed: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
                ) from exc
            workspaces.insert_chunks(
                conn,
                workspace_id,
                document_id,
                source_title=document.title,
                chunks=chunks,
                vectors=result.vectors,
            )
    size_bytes = len(document.text.encode("utf-8"))
    # Nem titulo nem texto no log: sao do visitante.
    logger.info(
        "document ingested workspace=%s document=%s format=%s bytes=%d chunks=%d"
        " batches=%d retries=%d estimated_tokens=%d embedding_tokens=%d"
        " estimated_cost_usd=%.6f personal_data=%s instruction_like=%s latency_ms=%d",
        workspace_id,
        document_id,
        document.source_format,
        size_bytes,
        len(chunks),
        result.batches,
        result.retries,
        sum(estimate_tokens(c.text) for c in chunks),
        result.tokens,
        estimated_cost_usd(result.tokens),
        ingestion.personal_data_summary(found),
        injection.summary(instruction_kinds),
        round((time.perf_counter() - started) * 1000),
    )
    return DocumentResponse(
        document_id=document_id,
        title=document.title,
        source_format=document.source_format,
        size_bytes=size_bytes,
        chunk_count=len(chunks),
        embedding_model=embedder.model,
        embedding_tokens=result.tokens,
        document_count=found_workspace.document_count + 1,
        personal_data=found,
        personal_data_warning=ingestion.personal_data_warning(found),
        instruction_like=instruction_kinds,
        instruction_like_warning=injection.upload_warning(instruction_kinds),
    )


class DocumentListItem(BaseModel):
    document_id: uuid.UUID
    title: str
    source_format: str
    size_bytes: int
    chunk_count: int
    created_at: datetime


class DocumentListResponse(BaseModel):
    documents: list[DocumentListItem]
    notice: str = workspaces.UPLOAD_NOTICE
    limits: WorkspaceLimits = Field(default_factory=WorkspaceLimits)


DOCUMENT_NOT_FOUND_DETAIL = "Document not found."


@app.get("/api/workspaces/{workspace_id}/documents", response_model=DocumentListResponse)
def list_documents_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> DocumentListResponse:
    """Os documentos do workspace, para a tela /context. So metadados."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        documents = workspaces.list_documents(conn, workspace_id) if found else []
    if found is None:
        raise _not_found()
    return DocumentListResponse(
        documents=[
            DocumentListItem(
                document_id=d.id,
                title=d.title,
                source_format=d.source_format,
                size_bytes=d.size_bytes,
                chunk_count=d.chunk_count,
                created_at=d.created_at,
            )
            for d in documents
        ]
    )


@app.delete(
    "/api/workspaces/{workspace_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_document_endpoint(
    workspace_id: uuid.UUID,
    document_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    """Remove o documento e os trechos dele: a proxima pergunta ja nao os ve."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        deleted = found is not None and workspaces.delete_document(conn, workspace_id, document_id)
    if found is None:
        raise _not_found()
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=DOCUMENT_NOT_FOUND_DETAIL)
    logger.info("document deleted workspace=%s document=%s", workspace_id, document_id)


# --- Pergunta com fontes (US-051) -----------------------------------------


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # A pergunta vai inteira ao embedding e, acima do limiar, ao modelo.
    question: str = Field(min_length=3, max_length=limits.MAX_QUESTION_CHARS)


class Passage(BaseModel):
    """Um trecho recuperado. O texto vai junto: clicar na citacao o abre."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    position: int
    text: str
    similarity: float
    # F8-S2 (US-085): the passage has text that looks like an instruction to the
    # AI. Shown as is (nothing hidden); the model always reads it as data.
    instruction_like: bool = False


def _passage_out(chunk: rag.RetrievedChunk) -> dict[str, Any]:
    return {
        "chunk_id": chunk.id,
        "document_id": chunk.document_id,
        "document_title": chunk.document_title,
        "position": chunk.position,
        "text": chunk.text,
        "similarity": round(chunk.similarity, 4),
        "instruction_like": injection.is_instruction_like(chunk.text),
    }


class CitationOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    quote: str


class ConflictOut(BaseModel):
    description: str
    chunk_ids: list[uuid.UUID]


class ConfidenceOut(BaseModel):
    level: rag.ConfidenceLevel
    reason: str


class AskResponse(BaseModel):
    # A linha em rag_queries (US-053): o voto util / nao util aponta para ela.
    # Null se o registro falhou (a resposta sai igual).
    query_id: uuid.UUID | None
    not_found: bool
    # no_documents | below_threshold (sem modelo) | model_not_found |
    # unverified (o modelo respondeu, mas nenhuma citacao conferiu).
    not_found_reason: rag.NotFoundReason | None
    answer: str
    citations: list[CitationOut]
    confidence: ConfidenceOut | None
    conflicts: list[ConflictOut]
    # O top-k, do mais proximo ao menos. Num not_found: "closest, not sufficient".
    passages: list[Passage]
    citations_removed: int
    # Quem respondeu. Null quando o modelo nao foi chamado.
    model: str | None
    mode: GenerationMode | None
    threshold: float
    retrieval: Literal["semantic"] = "semantic"
    # F8-S2 (US-085): set when a passage sent to the model looks like an instruction.
    instruction_warning: str | None = None


INVALID_ANSWER_DETAIL = (
    "The model returned a response that is not a valid answer. Asking again usually works."
)
ASK_RATE_LIMIT_DETAIL = "Too many questions from this address. Try again later."


@app.post("/api/workspaces/{workspace_id}/ask", response_model=AskResponse)
def ask_endpoint(
    workspace_id: uuid.UUID,
    body: AskRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    ask_limit: RateLimiter = Depends(get_ask_rate_limit),  # noqa: B008
    threshold: float = Depends(get_rag_min_similarity),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> AskResponse:
    """Responde a pergunta so com os documentos do workspace, citando os trechos.

    Busca os 6 trechos mais proximos. Se o melhor fica abaixo do limiar, a
    resposta e not_found com os mais proximos, **sem chamar o modelo** e sem
    gastar a cota do demo. Acima, o modelo responde (demo ou a chave do
    visitante, com os mesmos limites do gerador) e cada citacao e conferida
    contra o texto do trecho: a que nao confere sai, e sem nenhuma valida a
    resposta vira not_found.
    """
    if not x_workspace_token:
        raise _not_found()
    _check_byok_headers(x_user_api_key, x_user_model)
    if embedder is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=EMBEDDINGS_NOT_CONFIGURED_DETAIL,
        )
    ask_limit.enforce(ip, ASK_RATE_LIMIT_DETAIL)
    started = time.perf_counter()
    result: rag.RagResult | None = None
    retrieved: list[rag.RetrievedChunk] = []
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            workspaces.purge_expired(conn)
            found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is None:
            raise _not_found()
        if workspaces.count_chunks(conn, workspace_id) == 0:
            # Sem documento, nem o embedding da pergunta e preciso.
            result = rag.not_found("no_documents", [])
        else:
            try:
                vector = embedder.embed([body.question], input_type="query").vectors[0]
            except EmbeddingError as exc:
                logger.warning("ask failed: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
                ) from exc
            retrieved = rag.search_chunks(conn, workspace_id, vector)

    generation: Generation | None = None
    sources: list[rag.RetrievedChunk] = []
    if result is None:
        sources = rag.passes_threshold(retrieved, threshold)
        if not sources:
            result = rag.not_found("below_threshold", retrieved)
        else:
            # So aqui o demo gasta: limite por IP e cota do dia, como o gerador.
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
                result = rag.answer_question(body.question, retrieved, sources, generation.provider)
            except rag.InvalidAnswerError as exc:
                logger.warning("rag invalid response: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY, detail=INVALID_ANSWER_DETAIL
                ) from exc
            except PROVIDER_ERRORS as exc:
                status_code, detail = _provider_error(exc, generation.mode)
                raise HTTPException(status_code=status_code, detail=detail) from exc

    latency_ms = round((time.perf_counter() - started) * 1000)
    completion = result.completion
    cost = (
        model_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
        if completion
        else 0.0
    )
    # Only what reached the model counts for the answer's warning; every passage
    # shown still carries its own flag.
    flagged = sum(injection.is_instruction_like(c.text) for c in sources) if completion else 0
    _log_rag(workspace_id, result, generation, retrieved, threshold, cost, latency_ms, flagged)
    query_id = _record_query(
        db,
        rag_queries.QueryRecord(
            workspace_id=workspace_id,
            question=body.question,
            # O que foi ao modelo; sem modelo, o que a busca trouxe.
            chunk_ids=[c.id for c in (sources if completion else retrieved)],
            model=completion.model if completion else None,
            mode=generation.mode if generation else None,
            input_tokens=completion.input_tokens if completion else None,
            output_tokens=completion.output_tokens if completion else None,
            latency_ms=latency_ms,
            estimated_cost_usd=cost,
            not_found=result.not_found,
            not_found_reason=result.not_found_reason,
            citations_removed=result.citations_removed,
            top_similarity=round(retrieved[0].similarity, 4) if retrieved else None,
        ),
    )
    return AskResponse(
        query_id=query_id,
        not_found=result.not_found,
        not_found_reason=result.not_found_reason,
        answer=result.answer,
        citations=[
            CitationOut(
                chunk_id=c.chunk.id,
                document_id=c.chunk.document_id,
                document_title=c.chunk.document_title,
                quote=c.quote,
            )
            for c in result.citations
        ],
        confidence=(
            ConfidenceOut(level=result.confidence.level, reason=result.confidence.reason)
            if result.confidence
            else None
        ),
        conflicts=[
            ConflictOut(description=c.description, chunk_ids=c.chunk_ids) for c in result.conflicts
        ],
        passages=[Passage(**_passage_out(p)) for p in result.passages],
        citations_removed=result.citations_removed,
        model=completion.model if completion else None,
        mode=generation.mode if generation else None,
        threshold=threshold,
        instruction_warning=injection.answer_warning(flagged),
    )


def _log_rag(
    workspace_id: uuid.UUID,
    result: rag.RagResult,
    generation: Generation | None,
    retrieved: list[rag.RetrievedChunk],
    threshold: float,
    cost: float | None,
    latency_ms: int,
    instruction_like: int = 0,
) -> None:
    # Nem a pergunta nem os trechos: sao do visitante. A pergunta fica so na
    # tabela rag_queries, que some com o workspace.
    completion = result.completion
    logger.info(
        "rag answered workspace=%s not_found=%s reason=%s top_similarity=%s threshold=%.2f"
        " passages=%d model_called=%s mode=%s model=%s input_tokens=%s output_tokens=%s"
        " citations=%d citations_removed=%d estimated_cost_usd=%s latency_ms=%d"
        " instruction_like=%d",
        workspace_id,
        result.not_found,
        result.not_found_reason,
        f"{retrieved[0].similarity:.4f}" if retrieved else None,
        threshold,
        len(retrieved),
        completion is not None,
        generation.mode if generation else None,
        completion.model if completion else None,
        completion.input_tokens if completion else None,
        completion.output_tokens if completion else None,
        len(result.citations),
        result.citations_removed,
        f"{cost:.6f}" if cost is not None else "unknown",
        latency_ms,
        instruction_like,
    )


def _record_query(db: Database, record: rag_queries.QueryRecord) -> uuid.UUID | None:
    """Grava a pergunta em rag_queries (US-053) e devolve o id do voto.

    Uma falha aqui nao derruba a resposta, que ja custou a chamada ao modelo:
    o visitante recebe a resposta sem o botao de voto (query_id null), e o log
    registra a falha.
    """
    try:
        with db.connect() as conn:
            return rag_queries.insert_query(conn, record)
    except Exception as exc:
        logger.warning("rag query not stored: %s", type(exc).__name__)
        return None


# --- Context search, no model (F7-S4, US-083) --------------------------------


class ContextSearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # Same bounds as a question: the query goes to the embedding, never to a model.
    query: str = Field(min_length=3, max_length=limits.MAX_QUESTION_CHARS)
    limit: int = Field(default=rag.TOP_K, ge=1, le=10)


class ContextPassage(Passage):
    # Whether this passage would be sent to the model by /ask (similarity >= threshold).
    above_threshold: bool


class ContextSearchResponse(BaseModel):
    passages: list[ContextPassage]
    threshold: float
    retrieval: Literal["semantic"] = "semantic"
    # Always null: this endpoint never calls a model. Kept explicit for clients.
    model: None = None


@app.post("/api/workspaces/{workspace_id}/context/search", response_model=ContextSearchResponse)
def context_search_endpoint(
    workspace_id: uuid.UUID,
    body: ContextSearchRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    ask_limit: RateLimiter = Depends(get_ask_rate_limit),  # noqa: B008
    threshold: float = Depends(get_rag_min_similarity),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ContextSearchResponse:
    """Os trechos do workspace mais proximos da consulta, sem chamar modelo.

    E o que o servidor MCP somente leitura usa (F7-S4): o assistente do
    proprio usuario le os trechos e responde. Gasta so o embedding da consulta
    (Voyage), conta no mesmo limite por IP das perguntas, nao toca a cota do
    demo e nao grava nada. Nem a consulta nem os trechos vao para o log.
    """
    if not x_workspace_token:
        raise _not_found()
    if embedder is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=EMBEDDINGS_NOT_CONFIGURED_DETAIL,
        )
    ask_limit.enforce(ip, ASK_RATE_LIMIT_DETAIL)
    started = time.perf_counter()
    retrieved: list[rag.RetrievedChunk] = []
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            workspaces.purge_expired(conn)
            found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is None:
            raise _not_found()
        if workspaces.count_chunks(conn, workspace_id) > 0:
            try:
                vector = embedder.embed([body.query], input_type="query").vectors[0]
            except EmbeddingError as exc:
                logger.warning("context search failed: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
                ) from exc
            retrieved = rag.search_chunks(conn, workspace_id, vector, k=body.limit)
    logger.info(
        "context searched workspace=%s passages=%d above_threshold=%d top_similarity=%s"
        " threshold=%.2f model_called=False latency_ms=%d",
        workspace_id,
        len(retrieved),
        len(rag.passes_threshold(retrieved, threshold)),
        f"{retrieved[0].similarity:.4f}" if retrieved else None,
        threshold,
        round((time.perf_counter() - started) * 1000),
    )
    return ContextSearchResponse(
        passages=[
            ContextPassage(**_passage_out(p), above_threshold=p.similarity >= threshold)
            for p in retrieved
        ],
        threshold=threshold,
    )


class QueryVoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vote: rag_queries.Vote
    # F6-S4 (US-079): consentimento para a pergunta virar caso candidato de
    # eval. Desmarcado por padrao; so vale num voto "not_useful".
    allow_example_use: bool = False

    @model_validator(mode="after")
    def _example_needs_not_useful(self) -> "QueryVoteRequest":
        if self.allow_example_use and self.vote != "not_useful":
            raise ValueError("allow_example_use only applies to a not_useful vote")
        return self


QUERY_NOT_FOUND_DETAIL = "Question not found."

# O voto nao gasta API; o limite so impede um script de martelar o banco.
query_vote_rate_limit = RateLimiter(limit=60, window_seconds=3600)


def get_query_vote_rate_limit() -> RateLimiter:
    """O limite do voto como dependencia, para os testes trocarem."""
    return query_vote_rate_limit


@app.put(
    "/api/workspaces/{workspace_id}/queries/{query_id}/vote",
    status_code=status.HTTP_204_NO_CONTENT,
)
def vote_query_endpoint(
    workspace_id: uuid.UUID,
    query_id: uuid.UUID,
    body: QueryVoteRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_query_vote_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    """O voto util / nao util numa resposta (US-053). PUT: votar de novo troca
    o voto, nao soma."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, "Too many votes from this address. Try again later.")
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        voted = found is not None and rag_queries.set_vote(
            conn, workspace_id, query_id, body.vote, example_consent=body.allow_example_use
        )
    if found is None:
        raise _not_found()
    if not voted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=QUERY_NOT_FOUND_DETAIL)
    logger.info(
        "rag vote workspace=%s query=%s vote=%s example_consent=%s",
        workspace_id,
        query_id,
        body.vote,
        body.allow_example_use,
    )


# --- Stories guardadas no workspace (US-056) --------------------------------


GENERATION_ID_PATTERN = r"^[0-9a-f]{32}$"
STORY_NOT_FOUND_DETAIL = "Story not found."
STORY_LIMIT_DETAIL = (
    f"This workspace already keeps the maximum of {stories.MAX_STORIES} stories."
    " Delete an old one first."
)

# Gravar nao gasta API: a tela grava a cada edicao salva. O limite so impede um
# script de martelar o banco.
story_save_rate_limit = RateLimiter(limit=300, window_seconds=3600)


def get_story_save_rate_limit() -> RateLimiter:
    """O limite de gravacoes como dependencia, para os testes trocarem."""
    return story_save_rate_limit


class StoryVersionOut(BaseModel):
    number: int
    author: str
    action: str
    section: str | None
    story: dict[str, Any]
    created_at: datetime


class StoredStoryOut(BaseModel):
    generation_id: str
    prompt_version: str
    input: str
    story: dict[str, Any]
    sources: list[dict[str, Any]] | None
    edited_sections: list[str]
    created_at: datetime
    updated_at: datetime
    # US-058: da mais antiga para a mais nova (so as guardadas: as mais novas).
    versions: list[StoryVersionOut] = Field(default_factory=list)
    # F3-S4 (US-064): a oportunidade de origem (o retrato gravado) e se a
    # ligacao ainda vale; false depois de os temas serem gerados de novo.
    opportunity: dict[str, Any] | None = None
    opportunity_linked: bool = False


class StoryListResponse(BaseModel):
    stories: list[StoredStoryOut]
    max_stories: int = stories.MAX_STORIES
    max_versions_per_story: int = stories.MAX_VERSIONS_PER_STORY
    retention_days: int = workspaces.RETENTION_DAYS


def _story_out(record: stories.StoredRecord) -> StoredStoryOut:
    return StoredStoryOut(
        generation_id=record.generation_id,
        prompt_version=record.prompt_version,
        input=record.input,
        story=record.story,
        sources=record.sources,
        edited_sections=record.edited_sections,
        created_at=record.created_at,
        updated_at=record.updated_at,
        versions=[
            StoryVersionOut(
                number=v.number,
                author=v.author,
                action=v.action,
                section=v.section,
                story=v.story,
                created_at=v.created_at,
            )
            for v in record.versions
        ],
        opportunity=record.opportunity,
        opportunity_linked=record.opportunity_linked,
    )


@app.put("/api/workspaces/{workspace_id}/stories/{generation_id}", response_model=StoredStoryOut)
def save_story_endpoint(
    workspace_id: uuid.UUID,
    body: stories.StoryRecordIn,
    generation_id: str = Path(pattern=GENERATION_ID_PATTERN),  # noqa: B008
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_story_save_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> StoredStoryOut:
    """Grava a story como a tela a mostra, edicoes e proveniencia incluidas.
    PUT: gravar de novo a mesma geracao troca a gravada. Com `version`, a
    gravacao tambem vira uma versao nova (US-058)."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, "Too many saves from this address. Try again later.")
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is None:
            raise _not_found()
        try:
            saved = stories.save_story(conn, workspace_id, generation_id, body)
        except stories.StoryLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=STORY_LIMIT_DETAIL
            ) from exc
    # Piloto (F9-S1): quantas secoes a pessoa editou, nunca o texto.
    pilot.note(
        "story_saved",
        "story",
        story_id=generation_id,
        sections_edited=len(saved.edited_sections),
        sections_total=len(stories.EDITABLE_SECTIONS),
    )
    # Nem titulo nem texto no log: sao do visitante.
    version = body.version
    logger.info(
        "story saved workspace=%s generation=%s edited=%s version=%s",
        workspace_id,
        generation_id,
        ",".join(saved.edited_sections) or "-",
        f"{version.author}:{version.action}:{version.section or '-'}" if version else "-",
    )
    return _story_out(saved)


@app.get("/api/workspaces/{workspace_id}/stories", response_model=StoryListResponse)
def list_stories_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> StoryListResponse:
    """As stories guardadas no workspace, da mais recente para a mais antiga."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        records = stories.list_stories(conn, workspace_id) if found else []
    if found is None:
        raise _not_found()
    return StoryListResponse(stories=[_story_out(r) for r in records])


@app.delete(
    "/api/workspaces/{workspace_id}/stories/{generation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_story_endpoint(
    workspace_id: uuid.UUID,
    generation_id: str = Path(pattern=GENERATION_ID_PATTERN),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    """Apaga a story do workspace (o "Delete" do historico da tela)."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        deleted = found is not None and stories.delete_story(conn, workspace_id, generation_id)
    if found is None:
        raise _not_found()
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=STORY_NOT_FOUND_DETAIL)
    logger.info("story deleted workspace=%s generation=%s", workspace_id, generation_id)


# --- Reindexar (US-052) -----------------------------------------------------


class ReindexResponse(BaseModel):
    document_id: uuid.UUID
    chunk_count: int
    embedding_model: str
    embedding_tokens: int


DOCUMENT_NOT_REBUILDABLE_DETAIL = (
    "This document cannot be rebuilt from its passages. Remove it and add it again."
)


@app.post(
    "/api/workspaces/{workspace_id}/documents/{document_id}/reindex",
    response_model=ReindexResponse,
)
def reindex_document_endpoint(
    workspace_id: uuid.UUID,
    document_id: uuid.UUID,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_document_upload_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ReindexResponse:
    """Refaz os trechos e os embeddings de um documento.

    O texto e remontado dos trechos gravados (ADR-011: o banco guarda o texto
    uma vez so) e conferido contra o sha256 do envio. Os trechos novos so
    substituem os antigos se a Voyage responder: falhou, nada muda. Conta no
    mesmo limite dos uploads, porque gasta embeddings como um upload.
    """
    if not x_workspace_token:
        raise _not_found()
    if embedder is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=EMBEDDINGS_NOT_CONFIGURED_DETAIL,
        )
    started = time.perf_counter()
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            workspaces.purge_expired(conn)
            found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is None:
            raise _not_found()
        with conn.transaction():
            stored = workspaces.load_document(conn, workspace_id, document_id)
            if stored is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail=DOCUMENT_NOT_FOUND_DETAIL
                )
            if not stored.chunks or not stored.intact:
                logger.error(
                    "document not rebuildable workspace=%s document=%s", workspace_id, document_id
                )
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=DOCUMENT_NOT_REBUILDABLE_DETAIL
                )
            rate_limit.enforce(ip, UPLOAD_RATE_LIMIT_DETAIL)
            chunks = chunk_text(stored.text)
            try:
                result = embedder.embed([c.text for c in chunks], input_type="document")
            except EmbeddingError as exc:
                logger.warning("document reindex failed: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
                ) from exc
            workspaces.replace_chunks(
                conn,
                workspace_id,
                document_id,
                source_title=stored.title,
                chunks=chunks,
                vectors=result.vectors,
            )
    logger.info(
        "document reindexed workspace=%s document=%s chunks_before=%d chunks=%d"
        " embedding_tokens=%d estimated_cost_usd=%.6f latency_ms=%d",
        workspace_id,
        document_id,
        len(stored.chunks),
        len(chunks),
        result.tokens,
        estimated_cost_usd(result.tokens),
        round((time.perf_counter() - started) * 1000),
    )
    return ReindexResponse(
        document_id=document_id,
        chunk_count=len(chunks),
        embedding_model=embedder.model,
        embedding_tokens=result.tokens,
    )


# --- Feedback: importacao e limpeza (F3, US-061) ------------------------------


feedback_import_rate_limit = RateLimiter(
    limit=settings.document_upload_rate_limit_requests,
    window_seconds=settings.document_upload_rate_limit_window_seconds,
)


def get_feedback_import_rate_limit() -> RateLimiter:
    """O limite de importacoes como dependencia, para os testes trocarem."""
    return feedback_import_rate_limit


# O JSON escapa quebras de linha e acentos: o corpo pode passar do limite do
# texto, que e conferido de novo depois de decodificar.
MAX_FEEDBACK_REQUEST_BYTES = 3 * feedback_import.MAX_CONTENT_BYTES + 16 * 1024
FEEDBACK_TOO_LARGE_DETAIL = (
    f"Feedback imports are limited to {feedback_import.MAX_CONTENT_BYTES // 1024} KB of text."
)
FEEDBACK_REQUEST_DETAIL = (
    'Send JSON {"format": "csv", "content": "...", "mapping": {"text": "<column>", ...}}'
    ' or {"format": "paste", "content": "..."}.'
)
FEEDBACK_FULL_DETAIL = (
    f"This workspace can hold up to {feedback_items.MAX_ITEMS_PER_WORKSPACE} feedback rows and "
    f"{feedback_items.MAX_TEXT_BYTES_PER_WORKSPACE // 1024} KB of feedback text. "
    "Clear the imported feedback first, or import a smaller file."
)
FEEDBACK_RATE_LIMIT_DETAIL = "Too many imports from this address. Try again later."


class FeedbackLimits(BaseModel):
    max_rows_per_import: int = feedback_import.MAX_ROWS_PER_IMPORT
    max_items_per_workspace: int = feedback_items.MAX_ITEMS_PER_WORKSPACE
    max_content_bytes: int = feedback_import.MAX_CONTENT_BYTES
    max_text_chars: int = feedback_import.MAX_TEXT_CHARS
    near_duplicate_threshold: float = feedback_import.NEAR_DUPLICATE_THRESHOLD
    retention_days: int = workspaces.RETENTION_DAYS


class FeedbackSummaryOut(BaseModel):
    total: int
    noise: int
    duplicate_groups: int
    rows_in_duplicate_groups: int
    imports: int


def _summary_out(summary: feedback_items.FeedbackSummary) -> FeedbackSummaryOut:
    return FeedbackSummaryOut(
        total=summary.total,
        noise=summary.noise,
        duplicate_groups=summary.duplicate_groups,
        rows_in_duplicate_groups=summary.rows_in_duplicate_groups,
        imports=summary.imports,
    )


class FeedbackImportResponse(BaseModel):
    import_id: uuid.UUID
    source_format: str
    imported: int
    noise: int
    skipped_empty: int
    invalid_dates: int
    truncated: int
    # O workspace inteiro depois desta importacao (as duplicatas sao
    # recalculadas sobre todas as linhas).
    summary: FeedbackSummaryOut
    notice: str = workspaces.UPLOAD_NOTICE
    personal_data: dict[str, int]
    personal_data_warning: str | None
    limits: FeedbackLimits = Field(default_factory=FeedbackLimits)


async def _read_feedback_body(request: Request) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_FEEDBACK_REQUEST_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=FEEDBACK_TOO_LARGE_DETAIL
        )
    parts: list[bytes] = []
    size = 0
    async for part in request.stream():
        size += len(part)
        if size > MAX_FEEDBACK_REQUEST_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=FEEDBACK_TOO_LARGE_DETAIL
            )
        parts.append(part)
    return b"".join(parts)


@app.post(
    "/api/workspaces/{workspace_id}/feedback/import",
    status_code=status.HTTP_201_CREATED,
    response_model=FeedbackImportResponse,
)
async def import_feedback_endpoint(
    workspace_id: uuid.UUID,
    request: Request,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_feedback_import_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> FeedbackImportResponse:
    """Importa feedback bruto: um CSV com o mapeamento de colunas escolhido na
    tela (`text` obrigatorio; `id`, `date`, `source`, `segment` opcionais) ou
    texto colado, um item por linha. Ate 2.000 linhas.

    Sem custo de API: o ruido e marcado e as duplicatas (texto identico ou
    cosseno lexical >= 0,95) sao agrupadas no codigo. Nada e apagado. O texto
    do feedback nunca vai para o log nem volta numa mensagem de erro.
    """
    if not x_workspace_token:
        raise _not_found()
    if not request.headers.get("content-type", "").lower().startswith("application/json"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=FEEDBACK_REQUEST_DETAIL
        )
    body = await _read_feedback_body(request)
    try:
        parsed_request = feedback_import.ImportRequest.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=FEEDBACK_REQUEST_DETAIL
        ) from exc
    try:
        parsed = feedback_import.parse_request(parsed_request)
    except feedback_import.FeedbackTooLargeError as exc:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except feedback_import.FeedbackImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    rate_limit.enforce(ip, FEEDBACK_RATE_LIMIT_DETAIL)
    return await run_in_threadpool(_store_feedback, db, workspace_id, x_workspace_token, parsed)


def _store_feedback(
    db: Database,
    workspace_id: uuid.UUID,
    token: str,
    parsed: feedback_import.ParsedImport,
) -> FeedbackImportResponse:
    started = time.perf_counter()
    found = detect_personal_data("\n".join(r.text for r in parsed.rows))
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            workspaces.purge_expired(conn)
            found_workspace = workspaces.authenticate(conn, workspace_id, token)
        if found_workspace is None:
            raise _not_found()
        with conn.transaction():
            try:
                result = feedback_items.insert_import(conn, workspace_id, parsed)
            except feedback_items.FeedbackFullError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=FEEDBACK_FULL_DETAIL
                ) from exc
            summary = feedback_items.summarize(conn, workspace_id)
    # So contagens no log: o texto e do visitante.
    logger.info(
        "feedback imported workspace=%s import=%s format=%s rows=%d noise=%d"
        " skipped_empty=%d invalid_dates=%d truncated=%d total=%d duplicate_groups=%d"
        " personal_data=%s latency_ms=%d",
        workspace_id,
        result.import_id,
        parsed.source_format,
        result.imported,
        result.noise,
        parsed.skipped_empty,
        parsed.invalid_dates,
        parsed.truncated,
        summary.total,
        summary.duplicate_groups,
        ingestion.personal_data_summary(found),
        round((time.perf_counter() - started) * 1000),
    )
    return FeedbackImportResponse(
        import_id=result.import_id,
        source_format=parsed.source_format,
        imported=result.imported,
        noise=result.noise,
        skipped_empty=parsed.skipped_empty,
        invalid_dates=parsed.invalid_dates,
        truncated=parsed.truncated,
        summary=_summary_out(summary),
        personal_data=found,
        personal_data_warning=ingestion.personal_data_warning(found, "This feedback"),
    )


class FeedbackItemOut(BaseModel):
    item_id: uuid.UUID
    import_id: uuid.UUID
    row_number: int
    original_id: str | None
    text: str
    date: str | None
    source: str | None
    segment: str | None
    noise_reason: str | None
    duplicate_of: uuid.UUID | None
    duplicate_kind: str | None
    duplicate_count: int
    duplicate_of_original_id: str | None
    duplicate_of_row_number: int | None


class FeedbackListResponse(BaseModel):
    summary: FeedbackSummaryOut
    items: list[FeedbackItemOut]
    filter: str
    filtered_total: int
    limit: int
    offset: int
    notice: str = workspaces.UPLOAD_NOTICE
    limits: FeedbackLimits = Field(default_factory=FeedbackLimits)


@app.get("/api/workspaces/{workspace_id}/feedback", response_model=FeedbackListResponse)
def list_feedback_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    item_filter: Literal["all", "duplicates", "noise"] = Query(default="all", alias="filter"),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=500),  # noqa: B008
    offset: int = Query(default=0, ge=0, le=feedback_items.MAX_ITEMS_PER_WORKSPACE),  # noqa: B008
) -> FeedbackListResponse:
    """O feedback importado, uma pagina por vez, com o resumo da limpeza."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is None:
            raise _not_found()
        summary = feedback_items.summarize(conn, workspace_id)
        items, filtered_total = feedback_items.list_items(
            conn, workspace_id, item_filter=item_filter, limit=limit, offset=offset
        )
    return FeedbackListResponse(
        summary=_summary_out(summary),
        items=[
            FeedbackItemOut(
                item_id=i.id,
                import_id=i.import_id,
                row_number=i.row_number,
                original_id=i.original_id,
                text=i.text,
                date=i.feedback_date.isoformat() if i.feedback_date else None,
                source=i.source,
                segment=i.segment,
                noise_reason=i.noise_reason,
                duplicate_of=i.duplicate_of,
                duplicate_kind=i.duplicate_kind,
                duplicate_count=i.duplicate_count,
                duplicate_of_original_id=i.duplicate_of_original_id,
                duplicate_of_row_number=i.duplicate_of_row_number,
            )
            for i in items
        ],
        filter=item_filter,
        filtered_total=filtered_total,
        limit=limit,
        offset=offset,
    )


@app.delete("/api/workspaces/{workspace_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
def delete_feedback_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    """Apaga todo o feedback importado no workspace (os documentos ficam)."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is not None:
            feedback_items.delete_all(conn, workspace_id)
    if found is None:
        raise _not_found()
    logger.info("feedback cleared workspace=%s", workspace_id)


# --- Feedback: temas e oportunidades (F3, US-062, US-063) --------------------

# Limite proprio do demo para os temas (ADR-012): por IP e por dia, separado do
# gerador de story. Com a chave do visitante vale o limite do BYOK.
theme_rate_limit = RateLimiter(
    limit=settings.theme_rate_limit_requests,
    window_seconds=settings.theme_rate_limit_window_seconds,
)
theme_daily_quota = RateLimiter(limit=settings.daily_theme_quota, window_seconds=24 * 3600)


def get_theme_rate_limit() -> RateLimiter:
    return theme_rate_limit


def get_theme_daily_quota() -> RateLimiter:
    return theme_daily_quota


# Chamadas ao modelo em paralelo numa geracao: ~4 s cada no Haiku, entao 12
# temas levam ~12 s em vez de ~50 s.
THEME_WORKERS = 4

THEME_RATE_LIMIT_DETAIL = (
    "Free demo limit reached: {limit} theme generations per {minutes} minutes. Try again later, "
    "or use your own Anthropic key: it is not limited by the demo quota."
)
THEME_DAILY_QUOTA_DETAIL = (
    "Demo quota for themes reached for today ({limit} theme generations across all visitors). "
    "Try again tomorrow, or use your own Anthropic key."
)
THEMES_NOT_CONFIGURED_DETAIL = (
    "Themes are not configured on the server (the embeddings key is missing)."
)
THEMES_TOO_FEW_DETAIL = (
    f"Import at least {feedback_themes.MIN_THEME_ITEMS} feedback rows that are not noise "
    "before generating themes."
)


class TrendOut(BaseModel):
    current_period: str
    previous_period: str
    current: int
    previous: int
    direction: str


class FeedbackRowOut(BaseModel):
    item_id: uuid.UUID
    original_id: str | None
    row_number: int
    text: str
    date: str | None
    source: str | None
    segment: str | None
    duplicate_of: uuid.UUID | None


class ThemeQuoteOut(BaseModel):
    quote: str
    # model: citacao do modelo, conferida contra a linha; central: o comeco da
    # linha mais central do tema, quando nenhuma citacao do modelo conferiu.
    origin: str
    row: FeedbackRowOut


class LinkedStoryOut(BaseModel):
    generation_id: str
    title: str
    created_at: datetime


class OpportunityOut(BaseModel):
    opportunity_id: uuid.UUID
    title: str
    hypothesis: str
    # A mesma do tema: calculada no codigo a partir das linhas e das fontes.
    strength: str
    strength_reason: str
    # F3-S4 (US-064): a descricao que o gerador recebe preenchida, e as stories
    # ja criadas a partir desta oportunidade.
    story_description: str
    stories: list[LinkedStoryOut] = Field(default_factory=list)


class ThemeOut(BaseModel):
    theme_id: uuid.UUID
    position: int
    name: str
    summary: str
    sentiment: str | None
    named: bool
    coherent: bool
    row_count: int
    unique_count: int
    segments: dict[str, int]
    sources: dict[str, int]
    trend: TrendOut | None
    strength: str
    strength_reason: str
    quotes: list[ThemeQuoteOut]
    quotes_removed: int
    opportunities: list[OpportunityOut]


class ThemeRunOut(BaseModel):
    run_id: uuid.UUID
    created_at: datetime
    prompt_version: str
    model: str | None
    mode: str | None
    cluster_threshold: float
    total_rows: int
    clustered_rows: int
    unclustered_items: int
    current_period: str | None
    previous_period: str | None
    estimated_cost_usd: float | None
    themes: list[ThemeOut]


class ThemesResponse(BaseModel):
    run: ThemeRunOut | None
    # Linhas de feedback no workspace agora. Diferente de run.total_rows: houve
    # importacao depois dos temas, e eles estao desatualizados.
    current_total_rows: int
    stale: bool
    notice: str = workspaces.UPLOAD_NOTICE


def _row_out(row: feedback_theme_store.RowRef) -> FeedbackRowOut:
    return FeedbackRowOut(
        item_id=row.item_id,
        original_id=row.original_id,
        row_number=row.row_number,
        text=row.text,
        date=row.feedback_date.isoformat() if row.feedback_date else None,
        source=row.source,
        segment=row.segment,
        duplicate_of=row.duplicate_of,
    )


def _themes_response(conn: psycopg.Connection, workspace_id: uuid.UUID) -> ThemesResponse:
    run = feedback_theme_store.get_run(conn, workspace_id)
    total = feedback_items.summarize(conn, workspace_id).total
    if run is None:
        return ThemesResponse(run=None, current_total_rows=total, stale=False)
    return ThemesResponse(
        run=ThemeRunOut(
            run_id=run.id,
            created_at=run.created_at,
            prompt_version=run.prompt_version,
            model=run.model,
            mode=run.mode,
            cluster_threshold=run.cluster_threshold,
            total_rows=run.total_rows,
            clustered_rows=run.clustered_rows,
            unclustered_items=run.unclustered_items,
            current_period=run.current_period,
            previous_period=run.previous_period,
            estimated_cost_usd=run.estimated_cost_usd,
            themes=[
                ThemeOut(
                    theme_id=t.id,
                    position=t.position,
                    name=t.name,
                    summary=t.summary,
                    sentiment=t.sentiment,
                    named=t.named,
                    coherent=t.coherent,
                    row_count=t.row_count,
                    unique_count=t.unique_count,
                    segments=t.segments,
                    sources=t.sources,
                    trend=TrendOut(**t.trend) if t.trend else None,
                    strength=t.strength,
                    strength_reason=t.strength_reason,
                    quotes=[
                        ThemeQuoteOut(quote=q.quote, origin=q.origin, row=_row_out(q.row))
                        for q in t.quotes
                    ],
                    quotes_removed=t.quotes_removed,
                    opportunities=[
                        OpportunityOut(
                            opportunity_id=o.id,
                            title=o.title,
                            hypothesis=o.hypothesis,
                            strength=t.strength,
                            strength_reason=t.strength_reason,
                            story_description=feedback_story.story_description(
                                feedback_story.OpportunitySource(
                                    opportunity_id=o.id,
                                    title=o.title,
                                    hypothesis=o.hypothesis,
                                    theme_id=t.id,
                                    theme_name=t.name,
                                    row_count=t.row_count,
                                    strength=t.strength,
                                    strength_reason=t.strength_reason,
                                    rows=[],
                                )
                            ),
                            stories=[
                                LinkedStoryOut(
                                    generation_id=s.generation_id,
                                    title=s.title,
                                    created_at=s.created_at,
                                )
                                for s in o.stories
                            ],
                        )
                        for o in t.opportunities
                    ],
                )
                for t in run.themes
            ],
        ),
        current_total_rows=total,
        stale=total != run.total_rows,
    )


def _theme_generation(
    *,
    user_key: str | None,
    user_model: str | None,
    ip: str,
    server_provider: AnthropicProvider | None,
    byok_factory: ByokProviderFactory,
    rate_limit: RateLimiter,
    byok_limit: RateLimiter,
) -> Generation:
    """Quem paga os temas. O limite por IP conta ja aqui (antes dos vetores,
    que tambem gastam); a cota do dia so quando o modelo vai ser chamado."""
    byok = _check_byok_headers(user_key, user_model)
    if byok is None:
        piloted = _pilot_generation(server_provider=server_provider, ip=ip, byok_limit=byok_limit)
        if piloted is not None:
            return piloted
        if server_provider is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
            )
        rate_limit.enforce(
            ip,
            THEME_RATE_LIMIT_DETAIL.format(
                limit=rate_limit.limit, minutes=round(rate_limit.window_seconds / 60)
            ),
        )
        return Generation(server_provider, "demo")
    key, model = byok
    byok_limit.enforce(
        ip,
        RATE_LIMIT_DETAIL.format(
            limit=byok_limit.limit, minutes=round(byok_limit.window_seconds / 60)
        ),
    )
    return Generation(byok_factory(key, model), "byok")


@app.post("/api/workspaces/{workspace_id}/feedback/themes", response_model=ThemesResponse)
def generate_themes_endpoint(
    workspace_id: uuid.UUID,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_theme_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_theme_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> ThemesResponse:
    """Agrupa o feedback do workspace em temas, com oportunidades.

    Vetores da Voyage para as linhas limpas (sem ruido e sem as copias de
    duplicata), clusterizacao no codigo, e uma chamada ao modelo por tema
    (no maximo 12) com 8 a 12 amostras. As citacoes sao conferidas contra as
    linhas; a forca da evidencia e calculada no codigo. Gerar de novo troca a
    geracao anterior. O texto do feedback nunca vai para o log.
    """
    if not x_workspace_token:
        raise _not_found()
    _check_byok_headers(x_user_api_key, x_user_model)
    if embedder is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=THEMES_NOT_CONFIGURED_DETAIL,
        )
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            workspaces.purge_expired(conn)
            found = workspaces.authenticate(conn, workspace_id, x_workspace_token)
        if found is None:
            raise _not_found()
        rows = feedback_theme_store.load_rows(conn, workspace_id)
        total_rows = feedback_items.summarize(conn, workspace_id).total
    canon, _ = feedback_themes.canonical_rows(rows)
    if len(canon) < feedback_themes.MIN_THEME_ITEMS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=THEMES_TOO_FEW_DETAIL
        )
    generation = _theme_generation(
        user_key=x_user_api_key,
        user_model=x_user_model,
        ip=ip,
        server_provider=provider,
        byok_factory=byok_factory,
        rate_limit=rate_limit,
        byok_limit=byok_limit,
    )
    started = time.perf_counter()
    try:
        embedded = embedder.embed([r.text for r in canon], input_type="document")
    except EmbeddingError as exc:
        logger.warning("feedback themes failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
        ) from exc
    plan = feedback_themes.plan_themes(rows, np.asarray(embedded.vectors, dtype=np.float32))
    del embedded.vectors[:]
    if plan.themes and generation.mode == "demo" and not generation.pilot:
        try:
            quota.enforce(DAILY_QUOTA_KEY, THEME_DAILY_QUOTA_DETAIL.format(limit=quota.limit))
        except HTTPException:
            rate_limit.release(ip)
            raise
    by_key = {r.key: r for r in rows}
    prompt = feedback_themes.load_prompt()
    try:
        with ThreadPoolExecutor(max_workers=THEME_WORKERS) as pool:
            list(
                pool.map(
                    lambda t: feedback_themes.name_theme(t, by_key, generation.provider, prompt),
                    plan.themes,
                )
            )
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    themes = feedback_themes.order_themes(plan.themes)
    completions = [t.completion for t in themes if t.completion is not None]
    costs = [model_cost_usd(c.model, c.input_tokens, c.output_tokens) for c in completions]
    cost = None if any(c is None for c in costs) else sum(c or 0.0 for c in costs)
    latency_ms = round((time.perf_counter() - started) * 1000)
    meta = feedback_theme_store.RunMeta(
        prompt_version=feedback_themes.PROMPT_NAME,
        model=completions[0].model if completions else None,
        mode=generation.mode if completions else None,
        cluster_threshold=feedback_themes.CLUSTER_THRESHOLD,
        total_rows=total_rows,
        clustered_rows=plan.clustered_rows,
        unclustered_items=plan.unclustered,
        current_period=plan.window[0] if plan.window else None,
        previous_period=plan.window[1] if plan.window else None,
        input_tokens=sum(c.input_tokens for c in completions) if completions else None,
        output_tokens=sum(c.output_tokens for c in completions) if completions else None,
        estimated_cost_usd=cost,
        latency_ms=latency_ms,
    )
    with db.connect(autocommit=True) as conn:
        with conn.transaction():
            # O workspace pode ter sumido (Delete workspace noutra aba) durante as chamadas.
            if workspaces.authenticate(conn, workspace_id, x_workspace_token) is None:
                raise _not_found()
            feedback_theme_store.save_run(conn, workspace_id, meta, themes)
        response = _themes_response(conn, workspace_id)
    # So contagens no log: o texto e do visitante.
    logger.info(
        "feedback themes workspace=%s rows=%d canonical=%d themes=%d unclustered=%d"
        " named=%d incoherent=%d quotes_removed=%d mode=%s model=%s input_tokens=%s"
        " output_tokens=%s embedding_tokens=%d estimated_cost_usd=%s latency_ms=%d",
        workspace_id,
        len(rows),
        len(canon),
        len(themes),
        plan.unclustered,
        sum(t.named for t in themes),
        sum(not t.coherent for t in themes),
        sum(t.quotes_removed for t in themes),
        meta.mode,
        meta.model,
        meta.input_tokens,
        meta.output_tokens,
        embedded.tokens,
        f"{cost:.6f}" if cost is not None else "unknown",
        latency_ms,
    )
    return response


@app.get("/api/workspaces/{workspace_id}/feedback/themes", response_model=ThemesResponse)
def get_themes_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ThemesResponse:
    """Os temas gerados por ultimo (sem chamar nada), ou run null."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        if workspaces.authenticate(conn, workspace_id, x_workspace_token) is None:
            raise _not_found()
        return _themes_response(conn, workspace_id)


class ThemeRowsResponse(BaseModel):
    theme_id: uuid.UUID
    rows: list[FeedbackRowOut]


@app.get(
    "/api/workspaces/{workspace_id}/feedback/themes/{theme_id}/rows",
    response_model=ThemeRowsResponse,
)
def theme_rows_endpoint(
    workspace_id: uuid.UUID,
    theme_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ThemeRowsResponse:
    """Todas as linhas originais de um tema (as copias de duplicata inclusas)."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        workspaces.purge_expired(conn)
        if workspaces.authenticate(conn, workspace_id, x_workspace_token) is None:
            raise _not_found()
        rows = feedback_theme_store.theme_rows(conn, workspace_id, theme_id)
    if rows is None:
        raise _not_found()
    return ThemeRowsResponse(theme_id=theme_id, rows=[_row_out(r) for r in rows])


# --- Backlog: itens (F4-S1, US-065) -----------------------------------------

# Gravar nao chama modelo: este limite so impede um script de martelar o banco.
# A sugestao e a justificativa (F4-S2, mais abaixo) usam os limites do gerador.
backlog_write_rate_limit = RateLimiter(limit=300, window_seconds=3600)


def get_backlog_write_rate_limit() -> RateLimiter:
    """O limite de gravacoes do backlog como dependencia, para os testes trocarem."""
    return backlog_write_rate_limit


BACKLOG_ITEM_NOT_FOUND_DETAIL = "Backlog item not found."
BACKLOG_FULL_DETAIL = (
    f"This workspace can hold up to {backlog.MAX_ITEMS_PER_WORKSPACE} backlog items."
    " Delete some first, or import a smaller file."
)
BACKLOG_RATE_LIMIT_DETAIL = "Too many backlog changes from this address. Try again later."
BACKLOG_STORY_NOT_FOUND_DETAIL = (
    "That story is not saved in this workspace. Stories are saved to the workspace when you"
    " generate them with a workspace open; generate it again, then add it to the backlog."
)
BACKLOG_OPPORTUNITY_NOT_FOUND_DETAIL = (
    "That opportunity no longer exists: the themes were generated again. Pick an opportunity"
    " from the current themes."
)
MAX_BACKLOG_REQUEST_BYTES = 3 * backlog.MAX_IMPORT_BYTES + 16 * 1024


class BacklogScales(BaseModel):
    """As escalas que a tela mostra e que a API confere."""

    impact_steps: list[float] = list(backlog.IMPACT_STEPS)
    wsjf_steps: list[float] = list(backlog.WSJF_STEPS)
    impact_words: dict[str, float] = dict(backlog.IMPACT_WORDS)
    confidence: str = "percent, 0 to 100"
    effort: str = "person-months, greater than 0"
    reach: str = "people or events per period (e.g. per quarter)"
    risks: list[str] = list(backlog.RISKS)
    statuses: list[str] = list(backlog.STATUSES)
    horizons: list[str] = list(backlog.HORIZONS)
    max_items: int = backlog.MAX_ITEMS_PER_WORKSPACE
    max_import_rows: int = backlog.MAX_ROWS_PER_IMPORT
    max_import_bytes: int = backlog.MAX_IMPORT_BYTES


class BacklogItemOut(BaseModel):
    item_id: uuid.UUID
    external_id: str | None
    title: str
    description: str
    reach: float | None
    impact: float | None
    confidence: float | None
    effort: float | None
    business_value: float | None
    time_criticality: float | None
    risk_reduction: float | None
    risk: str | None
    dependencies: list[uuid.UUID]
    estimated_cost: float | None
    evidence: list[dict[str, Any]]
    status: str
    # {"reach": "human" | "ai_suggested" | "imported", ...}; campo vazio fica de fora.
    provenance: dict[str, str]
    # F4-S2: {"reach": {"value", "reason", "applied", "kept"?, "confirmed"?}, ...}
    suggestions: dict[str, Any]
    # F5-S1 (US-070, US-071): Now/Next/Later e as ligacoes a objetivo e metrica.
    horizon: str | None = None
    objective_id: uuid.UUID | None = None
    metric_id: uuid.UUID | None = None
    objective_title: str | None = None
    metric_name: str | None = None
    story: dict[str, Any] | None
    story_linked: bool
    opportunity: dict[str, Any] | None
    opportunity_linked: bool
    created_at: datetime
    updated_at: datetime


class BacklogListResponse(BaseModel):
    items: list[BacklogItemOut]
    scales: BacklogScales = Field(default_factory=BacklogScales)


class BacklogItemResponse(BaseModel):
    item: BacklogItemOut
    # False quando a story ou a oportunidade ja tinha virado item: devolve o
    # que existe, sem duplicar.
    created: bool = True


class BacklogImportResponse(BaseModel):
    imported: int
    ignored_columns: list[str]
    skipped_empty: int
    items: list[BacklogItemOut]


def _backlog_out(item: backlog_store.StoredItem) -> BacklogItemOut:
    return BacklogItemOut(
        item_id=item.id,
        external_id=item.external_id,
        title=item.title,
        description=item.description,
        reach=item.reach,
        impact=item.impact,
        confidence=item.confidence,
        effort=item.effort,
        business_value=item.business_value,
        time_criticality=item.time_criticality,
        risk_reduction=item.risk_reduction,
        risk=item.risk,
        dependencies=item.dependencies,
        estimated_cost=item.estimated_cost,
        evidence=item.evidence,
        status=item.status,
        provenance=item.provenance,
        suggestions=item.suggestions,
        horizon=item.horizon,
        objective_id=item.objective_id,
        metric_id=item.metric_id,
        objective_title=item.objective_title,
        metric_name=item.metric_name,
        story=item.story,
        story_linked=item.story_linked,
        opportunity=item.opportunity,
        opportunity_linked=item.opportunity_linked,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _backlog_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, backlog_store.BacklogFullError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=BACKLOG_FULL_DETAIL)
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


def _authenticated(conn: psycopg.Connection, workspace_id: uuid.UUID, token: str | None) -> None:
    workspaces.purge_expired(conn)
    if not token or workspaces.authenticate(conn, workspace_id, token) is None:
        raise _not_found()


@app.get("/api/workspaces/{workspace_id}/backlog", response_model=BacklogListResponse)
def list_backlog_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogListResponse:
    """Os itens do backlog, na ordem em que entraram, com as escalas."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        items = backlog_store.list_items(conn, workspace_id)
    return BacklogListResponse(items=[_backlog_out(i) for i in items])


@app.post(
    "/api/workspaces/{workspace_id}/backlog",
    status_code=status.HTTP_201_CREATED,
    response_model=BacklogItemResponse,
)
def create_backlog_item_endpoint(
    workspace_id: uuid.UUID,
    body: backlog.ItemCreate,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogItemResponse:
    """Um item digitado na tela: os campos preenchidos ficam `human`."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            item = backlog_store.create_item(conn, workspace_id, body, source="human")
        except (
            backlog_store.BacklogFullError,
            backlog_store.DependencyError,
            roadmap_store.LinkError,
        ) as exc:
            raise _backlog_errors(exc) from exc
    logger.info("backlog item created workspace=%s item=%s from=screen", workspace_id, item.id)
    return BacklogItemResponse(item=_backlog_out(item))


@app.patch("/api/workspaces/{workspace_id}/backlog/{item_id}", response_model=BacklogItemResponse)
def update_backlog_item_endpoint(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    body: backlog.ItemPatch,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogItemResponse:
    """Muda so os campos enviados; null apaga um valor opcional. O campo que
    mudou de valor passa a `human`."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            item = backlog_store.update_item(conn, workspace_id, item_id, body)
        except (backlog_store.DependencyError, roadmap_store.LinkError) as exc:
            raise _backlog_errors(exc) from exc
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
        )
    logger.info(
        "backlog item updated workspace=%s item=%s fields=%s",
        workspace_id,
        item_id,
        ",".join(sorted(body.model_fields_set)) or "-",
    )
    return BacklogItemResponse(item=_backlog_out(item), created=False)


@app.delete(
    "/api/workspaces/{workspace_id}/backlog/{item_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_backlog_item_endpoint(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    """Apaga o item e o tira das dependencias dos outros itens."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        deleted = backlog_store.delete_item(conn, workspace_id, item_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
        )
    logger.info("backlog item deleted workspace=%s item=%s", workspace_id, item_id)


@app.post(
    "/api/workspaces/{workspace_id}/backlog/from-story/{generation_id}",
    response_model=BacklogItemResponse,
)
def backlog_from_story_endpoint(
    workspace_id: uuid.UUID,
    response: Response,
    generation_id: str = Path(pattern=GENERATION_ID_PATTERN),  # noqa: B008
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogItemResponse:
    """Um item a partir de uma story guardada no workspace, ligado a ela, a
    oportunidade de origem e as linhas de feedback que ela citou. A mesma
    story duas vezes devolve o item que ja existe (200, created=false)."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        found = backlog_store.story_for_backlog(conn, workspace_id, generation_id)
        if found is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_STORY_NOT_FOUND_DETAIL
            )
        existing = backlog_store.find_linked(conn, workspace_id, story_generation_id=generation_id)
        if existing is not None:
            return BacklogItemResponse(item=_backlog_out(existing), created=False)
        story, sources, opportunity, opportunity_linked = found
        linked = backlog.from_story(generation_id, story, sources, opportunity, opportunity_linked)
        try:
            item = backlog_store.create_item(
                conn, workspace_id, linked.fields, source="imported", linked=linked
            )
        except backlog_store.BacklogFullError as exc:
            raise _backlog_errors(exc) from exc
    response.status_code = status.HTTP_201_CREATED
    logger.info(
        "backlog item created workspace=%s item=%s from=story evidence=%d",
        workspace_id,
        item.id,
        len(item.evidence),
    )
    return BacklogItemResponse(item=_backlog_out(item))


@app.post(
    "/api/workspaces/{workspace_id}/backlog/from-opportunity/{opportunity_id}",
    response_model=BacklogItemResponse,
)
def backlog_from_opportunity_endpoint(
    workspace_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    response: Response,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogItemResponse:
    """Um item a partir de uma oportunidade de feedback, ligado a ela e as
    linhas de amostra do tema. A mesma oportunidade duas vezes devolve o item
    que ja existe (200, created=false)."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        source = feedback_theme_store.opportunity_source(conn, workspace_id, opportunity_id)
        if source is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=BACKLOG_OPPORTUNITY_NOT_FOUND_DETAIL,
            )
        existing = backlog_store.find_linked(conn, workspace_id, opportunity_id=opportunity_id)
        if existing is not None:
            return BacklogItemResponse(item=_backlog_out(existing), created=False)
        linked = backlog.from_opportunity(
            source.opportunity_id,
            source.title,
            source.hypothesis,
            source.theme_id,
            source.theme_name,
            source.row_count,
            source.strength,
            [(r.item_id, feedback_story.row_title(r)) for r in source.rows],
        )
        try:
            item = backlog_store.create_item(
                conn, workspace_id, linked.fields, source="imported", linked=linked
            )
        except backlog_store.BacklogFullError as exc:
            raise _backlog_errors(exc) from exc
    response.status_code = status.HTTP_201_CREATED
    logger.info(
        "backlog item created workspace=%s item=%s from=opportunity evidence=%d",
        workspace_id,
        item.id,
        len(item.evidence),
    )
    return BacklogItemResponse(item=_backlog_out(item))


@app.post(
    "/api/workspaces/{workspace_id}/backlog/import",
    status_code=status.HTTP_201_CREATED,
    response_model=BacklogImportResponse,
)
async def import_backlog_endpoint(
    workspace_id: uuid.UUID,
    request: Request,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogImportResponse:
    """Importa um CSV com o modelo de colunas de docs/backlog-import.md. Tudo
    ou nada: uma linha invalida recusa o arquivo (422), com o numero da linha
    em `detail.errors`. Os campos importados ficam `imported`."""
    if not x_workspace_token:
        raise _not_found()
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BACKLOG_REQUEST_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Backlog imports are limited to {backlog.MAX_IMPORT_BYTES // 1024} KB.",
        )
    body = await request.body()
    if len(body) > MAX_BACKLOG_REQUEST_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Backlog imports are limited to {backlog.MAX_IMPORT_BYTES // 1024} KB.",
        )
    try:
        parsed_request = backlog.ImportRequest.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail='Send JSON {"content": "<the CSV text>"}.',
        ) from exc
    try:
        parsed = backlog.parse_csv(parsed_request.content)
    except backlog.BacklogImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"message": str(exc), "errors": exc.errors},
        ) from exc
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    return await run_in_threadpool(
        _store_backlog_import, db, workspace_id, x_workspace_token, parsed
    )


def _store_backlog_import(
    db: Database, workspace_id: uuid.UUID, token: str, parsed: backlog.ParsedBacklogImport
) -> BacklogImportResponse:
    with db.connect() as conn:
        _authenticated(conn, workspace_id, token)
        try:
            items = backlog_store.import_rows(conn, workspace_id, parsed.rows)
        except backlog_store.BacklogFullError as exc:
            raise _backlog_errors(exc) from exc
        except roadmap_store.RoadmapFullError as exc:
            # A transacao volta inteira: nenhum item nem objetivo fica gravado.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=f"{exc} Nothing was imported."
            ) from exc
    logger.info(
        "backlog imported workspace=%s rows=%d ignored_columns=%d skipped_empty=%d",
        workspace_id,
        len(items),
        len(parsed.ignored_columns),
        parsed.skipped_empty,
    )
    return BacklogImportResponse(
        imported=len(items),
        ignored_columns=parsed.ignored_columns,
        skipped_empty=parsed.skipped_empty,
        items=[_backlog_out(i) for i in items],
    )


# --- Backlog: ranking, sugestao e justificativa (F4-S2, US-066) ---------------
#
# O ranking e calculado no codigo (app/prioritization.py), a cada GET, sem
# modelo. O modelo so (1) sugere Reach/Impact/Confidence, marcados como
# `ai_suggested` ate o usuario confirmar, e (2) escreve a justificativa a
# partir da tabela calculada, conferida contra ela. As duas chamadas usam os
# limites do gerador de story (demo: por IP e cota do dia; BYOK: o do BYOK).

BACKLOG_NOTHING_TO_RANK_DETAIL = (
    "Nothing to explain yet: no open item has all the inputs of this model. Fill in the"
    " inputs of at least one item first."
)
BACKLOG_NOTHING_TO_SUGGEST_DETAIL = (
    "Reach, Impact and Confidence already have values you typed, confirmed or imported."
    " The AI never overwrites them; clear a field first if you want a suggestion for it."
)
BACKLOG_INVALID_SUGGESTION_DETAIL = (
    "The model returned an invalid suggestion. Nothing was changed; try again."
)


class RationaleOut(BaseModel):
    text: str | None
    # True: todos os numeros citados batem com a tabela. False: descartada
    # (depois de uma nova tentativa); a tela mostra so a conta do codigo.
    verified: bool
    problems: list[str] = Field(default_factory=list)


class RankedRowOut(BaseModel):
    item_id: uuid.UUID
    title: str
    position: int | None
    score: float | None
    base_score: float | None
    risk_multiplier: float
    inputs: dict[str, float | None]
    missing: list[str]
    waits_for: list[uuid.UUID]
    held_back: bool
    excluded: str | None
    # A conta escrita pelo codigo: vale sempre.
    explanation: str
    # A da ultima justificativa gerada, se este item estava nela.
    rationale: RationaleOut | None = None
    # F4-S4 (US-068): a posicao depois das decisoes humanas (`position` e a
    # calculada). None para quem nao foi ranqueado ou foi rejeitado.
    final_position: int | None = None
    # A decisao em vigor do item, se houver.
    decision: "DecisionOut | None" = None
    # Fixado, mas outra decisao mais antiga ficou com a posicao pedida.
    decision_shifted: bool = False


class DecisionOut(BaseModel):
    decision_id: uuid.UUID
    # None se o item foi apagado depois (o registro fica, com o titulo).
    item_id: uuid.UUID | None
    item_title: str
    # F5-S2: "roadmap" = mudanca de horizonte/status/dependencias confirmada
    # depois da previa de impacto (nao fixa posicao no ranking).
    action: Literal["approve", "change", "reject", "clear", "roadmap"]
    position: int | None
    reason: str
    decided_by: str
    config: dict[str, Any]
    # {"computed_position", "position", "decision": {"action", "position"} | None}
    # roadmap: {"horizon"?, "status"?, "dependencies"?} (so os que mudaram)
    before: dict[str, Any]
    # {"position"}: a posicao final depois da decisao.
    # roadmap: os mesmos campos depois, mais "impact" (a previa confirmada).
    after: dict[str, Any]
    created_at: datetime


RankedRowOut.model_rebuild()


class RationaleMetaOut(BaseModel):
    created_at: datetime
    prompt_version: str
    model: str | None
    mode: str | None
    estimated_cost_usd: float | None
    discarded: int
    retried: bool
    # A tabela (regra, posicoes ou entradas) mudou depois da justificativa.
    stale: bool
    config: dict[str, Any]


class RankingResponse(BaseModel):
    config: prioritization.PriorityConfig
    rows: list[RankedRowOut]
    rationale: RationaleMetaOut | None
    max_rationale_items: int = backlog_rationale.MAX_RATIONALE_ITEMS


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[Literal["reach", "impact", "confidence"]] = Field(min_length=1, max_length=3)


def ranking_config(
    model: Literal["rice", "wsjf"] = Query(default="rice"),  # noqa: B008
    risk_penalty: bool = Query(default=True),  # noqa: B008
    dependencies_block: bool = Query(default=True),  # noqa: B008
    risk_low: float = Query(default=1.0, ge=0, le=1),  # noqa: B008
    risk_medium: float = Query(default=0.8, ge=0, le=1),  # noqa: B008
    risk_high: float = Query(default=0.6, ge=0, le=1),  # noqa: B008
) -> prioritization.PriorityConfig:
    return prioritization.PriorityConfig(
        model=model,
        risk_penalty=risk_penalty,
        dependencies_block=dependencies_block,
        risk_multipliers=prioritization.RiskMultipliers(
            low=risk_low, medium=risk_medium, high=risk_high
        ),
    )


def _inputs(item: backlog_store.StoredItem) -> prioritization.ItemInputs:
    return prioritization.ItemInputs(
        item_id=str(item.id),
        title=item.title,
        status=item.status,
        reach=item.reach,
        impact=item.impact,
        confidence=item.confidence,
        effort=item.effort,
        risk=item.risk,
        dependencies=[str(d) for d in item.dependencies],
        business_value=item.business_value,
        time_criticality=item.time_criticality,
        risk_reduction=item.risk_reduction,
    )


def _evidence_notes(
    items: list[backlog_store.StoredItem],
) -> dict[str, backlog_rationale.EvidenceNote]:
    notes: dict[str, backlog_rationale.EvidenceNote] = {}
    for item in items:
        opp = item.opportunity or {}
        notes[str(item.id)] = backlog_rationale.EvidenceNote(
            theme_name=opp.get("theme_name"),
            theme_rows=opp.get("row_count"),
            strength=opp.get("strength"),
            feedback_rows=sum(1 for e in item.evidence if e.get("kind") == "feedback"),
            story=item.story is not None,
        )
    return notes


def _decision_out(d: backlog_store.StoredDecision) -> DecisionOut:
    return DecisionOut(
        decision_id=d.id,
        item_id=d.item_id,
        item_title=d.item_title,
        action=d.action,  # type: ignore[arg-type]
        position=d.position,
        reason=d.reason,
        decided_by=d.decided_by,
        config=d.config,
        before=d.before,
        after=d.after,
        created_at=d.created_at,
    )


def _pure_decisions(
    decisions: list[backlog_store.StoredDecision],
) -> list[prioritization.Decision]:
    return [
        prioritization.Decision(
            item_id=str(d.item_id),
            action=d.action,  # type: ignore[arg-type]
            position=d.position,
            order=d.seq,
        )
        for d in decisions
        if d.item_id is not None and d.action != "clear"
    ]


def _decided(
    ranking: prioritization.Ranking, decisions: list[prioritization.Decision]
) -> prioritization.DecidedOrder:
    return prioritization.apply_decisions([r.item_id for r in ranking.ranked], decisions)


def _ranking_response(
    ranking: prioritization.Ranking,
    items: list[backlog_store.StoredItem],
    saved: backlog_store.StoredRanking | None,
    decisions: list[backlog_store.StoredDecision] | None = None,
) -> RankingResponse:
    titles = {str(i.id): i.title for i in items}
    saved_rows = {r["item_id"]: r for r in saved.rows} if saved else {}
    current = {str(d.item_id): d for d in decisions or [] if d.item_id is not None}
    decided = _decided(ranking, _pure_decisions(decisions or []))
    rows: list[RankedRowOut] = []
    for row in ranking.rows:
        stored = saved_rows.get(row.item_id)
        decision = current.get(row.item_id)
        rows.append(
            RankedRowOut(
                item_id=uuid.UUID(row.item_id),
                title=row.title,
                position=row.position,
                score=row.score,
                base_score=row.base_score,
                risk_multiplier=row.risk_multiplier,
                inputs=row.inputs,
                missing=row.missing,
                waits_for=[uuid.UUID(d) for d in row.waits_for],
                held_back=row.held_back,
                excluded=row.excluded,
                explanation=prioritization.explain(row, ranking.config, titles),
                rationale=(
                    RationaleOut(
                        text=stored.get("rationale"),
                        verified=bool(stored.get("verified")),
                        problems=list(stored.get("problems") or []),
                    )
                    if stored
                    else None
                ),
                final_position=decided.position(row.item_id),
                decision=_decision_out(decision) if decision else None,
                decision_shifted=row.item_id in decided.shifted,
            )
        )
    meta = None
    if saved is not None:
        meta = RationaleMetaOut(
            created_at=saved.created_at,
            prompt_version=saved.prompt_version,
            model=saved.model,
            mode=saved.mode,
            estimated_cost_usd=saved.estimated_cost_usd,
            discarded=saved.discarded,
            retried=saved.retried,
            stale=saved.fingerprint != backlog_rationale.fingerprint(ranking),
            config=saved.config,
        )
    return RankingResponse(config=ranking.config, rows=rows, rationale=meta)


@app.get("/api/workspaces/{workspace_id}/backlog/ranking", response_model=RankingResponse)
def backlog_ranking_endpoint(
    workspace_id: uuid.UUID,
    config: prioritization.PriorityConfig = Depends(ranking_config),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> RankingResponse:
    """O ranking calculado no codigo com o modelo e os pesos pedidos, sem
    chamar modelo nenhum, com a ultima justificativa gerada (e se ela ficou
    desatualizada)."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        items = backlog_store.list_items(conn, workspace_id)
        saved = backlog_store.get_ranking(conn, workspace_id)
        decisions = backlog_store.current_decisions(conn, workspace_id)
    ranking = prioritization.rank([_inputs(i) for i in items], config)
    return _ranking_response(ranking, items, saved, decisions)


@app.post(
    "/api/workspaces/{workspace_id}/backlog/ranking/rationale", response_model=RankingResponse
)
def backlog_rationale_endpoint(
    workspace_id: uuid.UUID,
    config: prioritization.PriorityConfig,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> RankingResponse:
    """Escreve a justificativa do ranking: uma chamada com a tabela calculada
    (os primeiros MAX_RATIONALE_ITEMS itens). Cada paragrafo e conferido contra
    a tabela; o que nao bate e pedido de novo uma vez e, se falhar de novo,
    descartado. Gerar de novo troca a justificativa anterior."""
    if not x_workspace_token:
        raise _not_found()
    _check_byok_headers(x_user_api_key, x_user_model)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        items = backlog_store.list_items(conn, workspace_id)
    ranking = prioritization.rank([_inputs(i) for i in items], config)
    if not ranking.ranked:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=BACKLOG_NOTHING_TO_RANK_DETAIL,
        )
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
    titles = {str(i.id): i.title for i in items}
    notes = _evidence_notes(items)
    started = time.perf_counter()
    try:
        result = backlog_rationale.generate(ranking, titles, notes, generation.provider)
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    latency_ms = round((time.perf_counter() - started) * 1000)
    completions = result.completions
    costs = [model_cost_usd(c.model, c.input_tokens, c.output_tokens) for c in completions]
    cost = None if any(c is None for c in costs) else sum(c or 0.0 for c in costs)
    input_tokens = sum(c.input_tokens for c in completions)
    output_tokens = sum(c.output_tokens for c in completions)
    rows = [
        {
            "item_id": r.item_id,
            "position": r.position,
            "rationale": r.text,
            "verified": r.verified,
            "problems": r.problems,
            "attempts": r.attempts,
        }
        for r in result.items
    ]
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        backlog_store.save_ranking(
            conn,
            workspace_id,
            config=config.model_dump(),
            fingerprint=backlog_rationale.fingerprint(ranking),
            rows=rows,
            prompt_version=backlog_rationale.PROMPT_NAME,
            model=completions[0].model if completions else None,
            mode=generation.mode,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=cost,
            discarded=result.discarded,
            retried=result.retried,
        )
        saved = backlog_store.get_ranking(conn, workspace_id)
        decisions = backlog_store.current_decisions(conn, workspace_id)
    # So contagens e ids no log: titulos e paragrafos sao do visitante.
    logger.info(
        "backlog rationale workspace=%s model_kind=%s items=%d verified=%d discarded=%d"
        " retried=%s calls=%d mode=%s model=%s input_tokens=%d output_tokens=%d"
        " estimated_cost_usd=%s latency_ms=%d",
        workspace_id,
        config.model,
        len(result.items),
        sum(r.verified for r in result.items),
        result.discarded,
        result.retried,
        len(completions),
        generation.mode,
        completions[0].model if completions else None,
        input_tokens,
        output_tokens,
        f"{cost:.6f}" if cost is not None else "unknown",
        latency_ms,
    )
    return _ranking_response(ranking, items, saved, decisions)


@app.post(
    "/api/workspaces/{workspace_id}/backlog/{item_id}/suggest", response_model=BacklogItemResponse
)
def backlog_suggest_endpoint(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> BacklogItemResponse:
    """A IA sugere Reach, Impact e Confidence a partir das evidencias ligadas.
    Os valores entram como `ai_suggested` so em campos vazios ou ainda
    sugeridos; um valor `human` ou `imported` nunca e sobrescrito. Sem campo
    para receber, responde 409 sem chamar o modelo."""
    if not x_workspace_token:
        raise _not_found()
    _check_byok_headers(x_user_api_key, x_user_model)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        item = backlog_store.get_item(conn, workspace_id, item_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
            )
        if not any(
            backlog_suggest.can_apply(item.provenance, f) for f in backlog_suggest.SUGGESTED_FIELDS
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=BACKLOG_NOTHING_TO_SUGGEST_DETAIL
            )
        feedback_ids: list[uuid.UUID] = []
        for link in item.evidence:
            if link.get("kind") == "feedback" and len(feedback_ids) < 8:
                try:
                    feedback_ids.append(uuid.UUID(str(link.get("ref"))))
                except ValueError:
                    continue
        rows = backlog_store.feedback_texts(conn, workspace_id, feedback_ids)
    ctx = backlog_suggest.SuggestContext(
        title=item.title,
        description=item.description,
        opportunity=item.opportunity,
        story_title=(item.story or {}).get("title"),
        feedback_rows=[
            backlog_suggest.EvidenceRow(
                label=" · ".join(p for p in (original or "feedback row", source) if p),
                text=text,
            )
            for _id, original, source, text in rows
        ],
        url_labels=[str(e.get("label", "")) for e in item.evidence if e.get("kind") == "url"],
    )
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
        model, completion = backlog_suggest.suggest(ctx, generation.provider)
    except backlog_suggest.InvalidSuggestionError as exc:
        logger.warning("backlog suggest invalid response: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=BACKLOG_INVALID_SUGGESTION_DETAIL
        ) from exc
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    plan = backlog_suggest.plan(model, item.provenance)
    meta = {
        "model": completion.model,
        "prompt_version": backlog_suggest.PROMPT_NAME,
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        updated = backlog_store.apply_suggestion(conn, workspace_id, item_id, plan, meta)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
        )
    cost = model_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
    logger.info(
        "backlog suggest workspace=%s item=%s applied=%s kept=%d feedback_rows=%d mode=%s"
        " model=%s input_tokens=%d output_tokens=%d estimated_cost_usd=%s latency_ms=%d",
        workspace_id,
        item_id,
        ",".join(sorted(n for n, p in updated.provenance.items() if p == "ai_suggested")) or "-",
        sum(1 for e in plan.suggestions.values() if not e.get("applied")),
        len(rows),
        generation.mode,
        completion.model,
        completion.input_tokens,
        completion.output_tokens,
        f"{cost:.6f}" if cost is not None else "unknown",
        completion.latency_ms,
    )
    return BacklogItemResponse(item=_backlog_out(updated), created=False)


@app.post(
    "/api/workspaces/{workspace_id}/backlog/{item_id}/confirm", response_model=BacklogItemResponse
)
def backlog_confirm_endpoint(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ConfirmRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> BacklogItemResponse:
    """O usuario confirma valores sugeridos pela IA: passam a `human`."""
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        item = backlog_store.confirm_fields(conn, workspace_id, item_id, list(body.fields))
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
        )
    logger.info(
        "backlog confirm workspace=%s item=%s fields=%s",
        workspace_id,
        item_id,
        ",".join(body.fields),
    )
    return BacklogItemResponse(item=_backlog_out(item), created=False)


# --- Decisao humana (F4-S4, US-068) ------------------------------------------
# Aprovar, alterar ou rejeitar a posicao calculada, sempre com motivo. A
# decisao fixa o item: o recalculo (no codigo, sem modelo) nunca a sobrescreve,
# so mostra a posicao calculada ao lado. Nao chama modelo nenhum. O motivo e o
# nome sao do visitante: nunca vao para o log.

MAX_DECISION_REASON_CHARS = 500
MAX_DECIDED_BY_CHARS = 80
DEFAULT_DECIDED_BY = "Anonymous (this workspace)"
DECISION_REASON_REQUIRED_DETAIL = "A reason is required for every decision. Nothing was saved."
DECISION_NOT_RANKED_DETAIL = (
    "This item is not in the computed ranking (an input is missing, or it is done or dropped)."
    " Fill in its inputs or reopen it first; a decision needs a ranked item."
)
DECISION_POSITION_DETAIL = "Pick a position from 1 to {n}."
DECISION_NOTHING_TO_CLEAR_DETAIL = "This item has no decision to clear."


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # approve: fica na posicao calculada agora; change: vai para `position`;
    # reject: sai da ordem; clear: retira a decisao em vigor.
    action: Literal["approve", "change", "reject", "clear"]
    position: int | None = Field(default=None, ge=1, le=backlog.MAX_ITEMS_PER_WORKSPACE)
    # O tamanho e conferido a mao, para a mensagem de motivo vazio ser clara.
    reason: str = Field(default="", max_length=MAX_DECISION_REASON_CHARS * 2)
    decided_by: str | None = Field(default=None, max_length=MAX_DECIDED_BY_CHARS)
    # As opcoes do ranking que o usuario esta vendo: a posicao calculada vem delas.
    config: prioritization.PriorityConfig = Field(default_factory=prioritization.PriorityConfig)


class DecisionResponse(BaseModel):
    decision: DecisionOut


class DecisionLogResponse(BaseModel):
    # As decisoes em vigor, da mais antiga para a mais nova.
    current: list[DecisionOut]
    # O registro inteiro (ate 100), da mais nova para a mais antiga.
    log: list[DecisionOut]


def _reason(text: str) -> str:
    reason = " ".join(text.split())
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=DECISION_REASON_REQUIRED_DETAIL,
        )
    if len(reason) > MAX_DECISION_REASON_CHARS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Keep the reason under {MAX_DECISION_REASON_CHARS} characters.",
        )
    return reason


@app.get("/api/workspaces/{workspace_id}/backlog/decisions", response_model=DecisionLogResponse)
def backlog_decisions_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> DecisionLogResponse:
    """As decisoes em vigor e o registro de todas (quem, quando, antes/depois, motivo)."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        current = backlog_store.current_decisions(conn, workspace_id)
        log = backlog_store.decision_log(conn, workspace_id)
    return DecisionLogResponse(
        current=[_decision_out(d) for d in current], log=[_decision_out(d) for d in log]
    )


@app.post(
    "/api/workspaces/{workspace_id}/backlog/{item_id}/decision",
    status_code=status.HTTP_201_CREATED,
    response_model=DecisionResponse,
)
def backlog_decision_endpoint(
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    body: DecisionRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> DecisionResponse:
    """Grava uma decisao sobre a posicao de um item. O motivo e obrigatorio:
    sem ele, nada e gravado (422). A posicao calculada e a final, antes e
    depois, sao calculadas aqui, com as opcoes que o usuario esta vendo."""
    if not x_workspace_token:
        raise _not_found()
    reason = _reason(body.reason)
    decided_by = " ".join((body.decided_by or "").split()) or DEFAULT_DECIDED_BY
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    # Piloto (F9-S1): so conta se a decisao for gravada (resposta 2xx).
    pilot.note("decision", "backlog")
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        backlog_store.lock_workspace(conn, workspace_id)
        items = backlog_store.list_items(conn, workspace_id)
        item = next((i for i in items if i.id == item_id), None)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
            )
        current = backlog_store.current_decisions(conn, workspace_id)
        ranking = prioritization.rank([_inputs(i) for i in items], body.config)
        computed = {r.item_id: r.position for r in ranking.ranked}
        key = str(item_id)
        previous = next((d for d in current if d.item_id == item_id), None)
        others = [d for d in _pure_decisions(current) if d.item_id != key]
        before_order = _decided(ranking, _pure_decisions(current))

        position: int | None = None
        if body.action == "clear":
            if previous is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=DECISION_NOTHING_TO_CLEAR_DETAIL,
                )
            after_decisions = others
        else:
            if key not in computed:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=DECISION_NOT_RANKED_DETAIL,
                )
            if body.action == "approve":
                position = computed[key]
            elif body.action == "change":
                # Vagas na ordem: os ranqueados menos os rejeitados (sem contar
                # este item, se ele mesmo estava rejeitado).
                size = len([i for i in computed if i == key or i not in before_order.rejected])
                if body.position is None or body.position > size:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail=DECISION_POSITION_DETAIL.format(n=size),
                    )
                position = body.position
            new = prioritization.Decision(
                item_id=key,
                action=body.action,
                position=position,
                order=max((d.seq for d in current), default=0) + 1,
            )
            after_decisions = [*others, new]
        after_order = _decided(ranking, after_decisions)
        decision = backlog_store.record_decision(
            conn,
            workspace_id,
            item_id=item_id,
            item_title=item.title,
            action=body.action,
            position=position,
            reason=reason,
            decided_by=decided_by,
            config=body.config.model_dump(),
            before={
                "computed_position": computed.get(key),
                "position": before_order.position(key),
                "decision": (
                    {"action": previous.action, "position": previous.position} if previous else None
                ),
            },
            after={"position": after_order.position(key)},
        )
    # Sem motivo nem nome no log: sao texto do visitante.
    logger.info(
        "backlog decision workspace=%s item=%s action=%s computed=%s before=%s after=%s",
        workspace_id,
        item_id,
        body.action,
        computed.get(key),
        before_order.position(key),
        after_order.position(key),
    )
    return DecisionResponse(decision=_decision_out(decision))


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# --- Roadmap: objetivos, metricas e Now / Next / Later (F5-S1) ---------------
#
# O roadmap e uma visao do backlog (plano F5): mover um cartao e um PATCH do
# `horizon` do item, pela rota do backlog. Aqui ficam a visao (calculada no
# codigo, app/roadmap.py) e os objetivos e metricas. Nada chama modelo.

OBJECTIVE_NOT_FOUND_DETAIL = "Objective not found."
METRIC_NOT_FOUND_DETAIL = "Metric not found."


class ObjectiveOut(BaseModel):
    objective_id: uuid.UUID
    title: str
    description: str
    period: str | None
    created_at: datetime
    updated_at: datetime


class MetricOut(BaseModel):
    metric_id: uuid.UUID
    objective_id: uuid.UUID | None
    name: str
    baseline: str | None
    target: str | None
    how_to_measure: str
    created_at: datetime
    updated_at: datetime


class RoadmapLimits(BaseModel):
    max_objectives: int = roadmap.MAX_OBJECTIVES_PER_WORKSPACE
    max_metrics: int = roadmap.MAX_METRICS_PER_WORKSPACE
    max_risks: int = roadmap.MAX_RISKS_PER_WORKSPACE
    horizons: list[str] = list(backlog.HORIZONS)


class RiskOut(BaseModel):
    risk_id: uuid.UUID
    kind: str
    title: str
    owner: str | None
    status: str
    item_id: uuid.UUID | None
    item_title: str | None
    note: str
    created_at: datetime
    updated_at: datetime


class RecentDecisionOut(BaseModel):
    decision_id: uuid.UUID
    item_id: uuid.UUID | None
    item_title: str
    action: str
    text: str
    reason: str
    decided_by: str
    created_at: datetime


class RoadmapResponse(BaseModel):
    columns: list[dict[str, Any]]
    unplanned: list[dict[str, Any]]
    dropped: int
    summary: dict[str, dict[str, int]]
    objectives: list[ObjectiveOut]
    metrics: list[MetricOut]
    # F5-S3 (US-073): riscos, bloqueios e decisoes pendentes, e as ultimas
    # decisoes do registro da F4, para a visao executiva.
    risks: list[RiskOut] = Field(default_factory=list)
    recent_decisions: list[RecentDecisionOut] = Field(default_factory=list)
    limits: RoadmapLimits = Field(default_factory=RoadmapLimits)


RECENT_DECISIONS = 10


def _risk_out(r: roadmap_store.StoredRisk) -> RiskOut:
    return RiskOut(
        risk_id=r.id,
        kind=r.kind,
        title=r.title,
        owner=r.owner,
        status=r.status,
        item_id=r.item_id,
        item_title=r.item_title,
        note=r.note,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _recent_out(d: backlog_store.StoredDecision) -> RecentDecisionOut:
    return RecentDecisionOut(
        decision_id=d.id,
        item_id=d.item_id,
        item_title=d.item_title,
        action=d.action,
        text=roadmap.decision_line(d.action, d.position, d.after),
        reason=d.reason,
        decided_by=d.decided_by,
        created_at=d.created_at,
    )


def _objective_out(o: roadmap_store.StoredObjective) -> ObjectiveOut:
    return ObjectiveOut(
        objective_id=o.id,
        title=o.title,
        description=o.description,
        period=o.period,
        created_at=o.created_at,
        updated_at=o.updated_at,
    )


def _metric_out(m: roadmap_store.StoredMetric) -> MetricOut:
    return MetricOut(
        metric_id=m.id,
        objective_id=m.objective_id,
        name=m.name,
        baseline=m.baseline,
        target=m.target,
        how_to_measure=m.how_to_measure,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _roadmap_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, roadmap_store.RoadmapFullError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


@app.get("/api/workspaces/{workspace_id}/roadmap", response_model=RoadmapResponse)
def roadmap_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> RoadmapResponse:
    """Now / Next / Later: os itens do backlog agrupados pelo horizonte, com
    os alertas de cada cartao, mais os objetivos e as metricas."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        return _roadmap_response(conn, workspace_id)


def _roadmap_view(
    items: list[backlog_store.StoredItem],
    objectives: list[roadmap_store.StoredObjective],
    metrics: list[roadmap_store.StoredMetric],
) -> dict[str, Any]:
    return roadmap.build_view(
        [
            roadmap.RoadmapItem(
                id=i.id,
                title=i.title,
                status=i.status,
                horizon=i.horizon,
                objective_id=i.objective_id,
                metric_id=i.metric_id,
                dependencies=tuple(i.dependencies),
                evidence=roadmap.evidence_of(i.story, i.opportunity, i.evidence),
            )
            for i in items
        ],
        {o.id: o.title for o in objectives},
        {m.id: m.name for m in metrics},
    )


def _roadmap_response(conn: psycopg.Connection, workspace_id: uuid.UUID) -> RoadmapResponse:
    items = backlog_store.list_items(conn, workspace_id)
    objectives = roadmap_store.list_objectives(conn, workspace_id)
    metrics = roadmap_store.list_metrics(conn, workspace_id)
    risks = roadmap_store.list_risks(conn, workspace_id)
    log = backlog_store.decision_log(conn, workspace_id, limit=RECENT_DECISIONS)
    return RoadmapResponse(
        **_roadmap_view(items, objectives, metrics),
        objectives=[_objective_out(o) for o in objectives],
        metrics=[_metric_out(m) for m in metrics],
        risks=[_risk_out(r) for r in risks],
        recent_decisions=[_recent_out(d) for d in log],
    )


# --- Impacto antes de confirmar (F5-S2, US-072) --------------------------------
# Mudar o horizonte, o status (descartar = tirar do escopo) ou as dependencias
# de um item passa por duas etapas: a previa (calculada no codigo, nada e
# gravado) e a confirmacao com motivo, que grava a mudanca e uma linha
# 'roadmap' no registro de decisoes da F4. A confirmacao manda a impressao
# digital da previa que o usuario viu: se o backlog mudou no meio, a previa
# fica outra, nada e gravado (409) e a tela mostra a nova.

ROADMAP_PREVIEW_STALE_DETAIL = (
    "The backlog changed since this preview, so the impact is different now. Nothing was"
    " saved. Review the new preview and confirm again."
)
ROADMAP_NO_CHANGE_DETAIL = "This does not change anything. Nothing was saved."


class RoadmapChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: uuid.UUID
    change: roadmap_impact.RoadmapChange


class RoadmapConfirmRequest(RoadmapChangeRequest):
    # A impressao digital da previa que o usuario viu (devolvida por /preview).
    digest: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=MAX_DECISION_REASON_CHARS * 2)
    decided_by: str | None = Field(default=None, max_length=MAX_DECIDED_BY_CHARS)


class RoadmapImpactResponse(BaseModel):
    impact: dict[str, Any]


class RoadmapConfirmResponse(BaseModel):
    impact: dict[str, Any]
    item: BacklogItemOut
    decision: DecisionOut


def _graph(items: list[backlog_store.StoredItem]) -> list[roadmap_impact.GraphItem]:
    return [
        roadmap_impact.GraphItem(
            id=i.id,
            title=i.title,
            status=i.status,
            horizon=i.horizon,
            dependencies=tuple(i.dependencies),
            objective_id=i.objective_id,
            metric_id=i.metric_id,
        )
        for i in items
    ]


def _impact(
    conn: psycopg.Connection, workspace_id: uuid.UUID, body: RoadmapChangeRequest
) -> dict[str, Any]:
    items = backlog_store.list_items(conn, workspace_id)
    if not any(i.id == body.item_id for i in items):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
        )
    try:
        return roadmap_impact.preview(
            _graph(items),
            body.item_id,
            body.change,
            {o.id: o.title for o in roadmap_store.list_objectives(conn, workspace_id)},
            {m.id: m.name for m in roadmap_store.list_metrics(conn, workspace_id)},
        )
    except (roadmap_impact.CycleError, roadmap_impact.ChangeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@app.post("/api/workspaces/{workspace_id}/roadmap/preview", response_model=RoadmapImpactResponse)
def roadmap_preview_endpoint(
    workspace_id: uuid.UUID,
    body: RoadmapChangeRequest,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> RoadmapImpactResponse:
    """O impacto da mudanca, sem gravar nada: dependentes afetados, quem passa
    a ficar bloqueado, objetivos sem item em Now e metricas sem iniciativa.
    Um ciclo de dependencias e recusado (422) com os titulos."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        impact = _impact(conn, workspace_id, body)
    logger.info(
        "roadmap preview workspace=%s item=%s fields=%s blocked=%d",
        workspace_id,
        body.item_id,
        ",".join(sorted(body.change.model_fields_set)),
        len(impact["newly_blocked"]),
    )
    return RoadmapImpactResponse(impact=impact)


@app.post(
    "/api/workspaces/{workspace_id}/roadmap/changes",
    status_code=status.HTTP_201_CREATED,
    response_model=RoadmapConfirmResponse,
)
def roadmap_confirm_endpoint(
    workspace_id: uuid.UUID,
    body: RoadmapConfirmRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> RoadmapConfirmResponse:
    """Grava a mudanca que o usuario viu na previa e confirmou com motivo, e
    registra a decisao. Sem motivo (422), com a previa desatualizada (409) ou
    com ciclo (422), nada e gravado."""
    if not x_workspace_token:
        raise _not_found()
    reason = _reason(body.reason)
    decided_by = " ".join((body.decided_by or "").split()) or DEFAULT_DECIDED_BY
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    pilot.note("decision", "roadmap")
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        # Uma mudanca por vez no workspace: a previa recalculada aqui e a que
        # vale ate o fim da transacao.
        backlog_store.lock_workspace(conn, workspace_id)
        impact = _impact(conn, workspace_id, body)
        if impact["digest"] != body.digest:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=ROADMAP_PREVIEW_STALE_DETAIL
            )
        if impact["no_change"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=ROADMAP_NO_CHANGE_DETAIL
            )
        fields = {name: getattr(body.change, name) for name in body.change.model_fields_set}
        try:
            item = backlog_store.update_item(
                conn, workspace_id, body.item_id, backlog.ItemPatch(**fields)
            )
        except backlog_store.DependencyError as exc:
            raise _backlog_errors(exc) from exc
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=BACKLOG_ITEM_NOT_FOUND_DETAIL
            )
        # Os ids (dependencias, itens do impacto) viram texto para o jsonb.
        impact_json = json.loads(json.dumps(impact, default=str))
        changed = impact_json["changes"]
        decision = backlog_store.record_decision(
            conn,
            workspace_id,
            item_id=item.id,
            item_title=item.title,
            action="roadmap",
            position=None,
            reason=reason,
            decided_by=decided_by,
            config={},
            before={c["field"]: c["before"] for c in changed},
            after={
                **{c["field"]: c["after"] for c in changed},
                "impact": impact_json,
                "summary": roadmap_impact.summary_lines(impact),
            },
        )
    # Sem motivo nem nome no log: sao texto do visitante.
    logger.info(
        "roadmap change confirmed workspace=%s item=%s fields=%s blocked=%d",
        workspace_id,
        body.item_id,
        ",".join(c["field"] for c in changed),
        len(impact["newly_blocked"]),
    )
    return RoadmapConfirmResponse(
        impact=impact, item=_backlog_out(item), decision=_decision_out(decision)
    )


@app.post(
    "/api/workspaces/{workspace_id}/objectives",
    status_code=status.HTTP_201_CREATED,
    response_model=ObjectiveOut,
)
def create_objective_endpoint(
    workspace_id: uuid.UUID,
    body: roadmap.ObjectiveCreate,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ObjectiveOut:
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            objective = roadmap_store.create_objective(conn, workspace_id, body)
        except roadmap_store.RoadmapFullError as exc:
            raise _roadmap_errors(exc) from exc
    logger.info("objective created workspace=%s objective=%s", workspace_id, objective.id)
    return _objective_out(objective)


@app.patch("/api/workspaces/{workspace_id}/objectives/{objective_id}", response_model=ObjectiveOut)
def update_objective_endpoint(
    workspace_id: uuid.UUID,
    objective_id: uuid.UUID,
    body: roadmap.ObjectivePatch,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ObjectiveOut:
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        objective = roadmap_store.update_objective(conn, workspace_id, objective_id, body)
    if objective is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=OBJECTIVE_NOT_FOUND_DETAIL
        )
    logger.info("objective updated workspace=%s objective=%s", workspace_id, objective_id)
    return _objective_out(objective)


@app.delete(
    "/api/workspaces/{workspace_id}/objectives/{objective_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_objective_endpoint(
    workspace_id: uuid.UUID,
    objective_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    """Apaga o objetivo; itens e metricas ligados ficam, sem a ligacao."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        deleted = roadmap_store.delete_objective(conn, workspace_id, objective_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=OBJECTIVE_NOT_FOUND_DETAIL
        )
    logger.info("objective deleted workspace=%s objective=%s", workspace_id, objective_id)


@app.post(
    "/api/workspaces/{workspace_id}/metrics",
    status_code=status.HTTP_201_CREATED,
    response_model=MetricOut,
)
def create_metric_endpoint(
    workspace_id: uuid.UUID,
    body: roadmap.MetricCreate,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> MetricOut:
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            metric = roadmap_store.create_metric(conn, workspace_id, body)
        except (roadmap_store.RoadmapFullError, roadmap_store.LinkError) as exc:
            raise _roadmap_errors(exc) from exc
    logger.info("metric created workspace=%s metric=%s", workspace_id, metric.id)
    return _metric_out(metric)


@app.patch("/api/workspaces/{workspace_id}/metrics/{metric_id}", response_model=MetricOut)
def update_metric_endpoint(
    workspace_id: uuid.UUID,
    metric_id: uuid.UUID,
    body: roadmap.MetricPatch,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> MetricOut:
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            metric = roadmap_store.update_metric(conn, workspace_id, metric_id, body)
        except roadmap_store.LinkError as exc:
            raise _roadmap_errors(exc) from exc
    if metric is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=METRIC_NOT_FOUND_DETAIL)
    logger.info("metric updated workspace=%s metric=%s", workspace_id, metric_id)
    return _metric_out(metric)


@app.delete(
    "/api/workspaces/{workspace_id}/metrics/{metric_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_metric_endpoint(
    workspace_id: uuid.UUID,
    metric_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        deleted = roadmap_store.delete_metric(conn, workspace_id, metric_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=METRIC_NOT_FOUND_DETAIL)
    logger.info("metric deleted workspace=%s metric=%s", workspace_id, metric_id)


# --- Riscos, bloqueios e decisoes pendentes (F5-S3, US-073) --------------------

RISK_NOT_FOUND_DETAIL = "Risk not found."


@app.post(
    "/api/workspaces/{workspace_id}/roadmap/risks",
    status_code=status.HTTP_201_CREATED,
    response_model=RiskOut,
)
def create_risk_endpoint(
    workspace_id: uuid.UUID,
    body: roadmap.RiskCreate,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> RiskOut:
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            risk = roadmap_store.create_risk(conn, workspace_id, body)
        except (roadmap_store.RoadmapFullError, roadmap_store.LinkError) as exc:
            raise _roadmap_errors(exc) from exc
    logger.info("risk created workspace=%s risk=%s kind=%s", workspace_id, risk.id, risk.kind)
    return _risk_out(risk)


@app.patch("/api/workspaces/{workspace_id}/roadmap/risks/{risk_id}", response_model=RiskOut)
def update_risk_endpoint(
    workspace_id: uuid.UUID,
    risk_id: uuid.UUID,
    body: roadmap.RiskPatch,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> RiskOut:
    if not x_workspace_token:
        raise _not_found()
    rate_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        try:
            risk = roadmap_store.update_risk(conn, workspace_id, risk_id, body)
        except roadmap_store.LinkError as exc:
            raise _roadmap_errors(exc) from exc
    if risk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=RISK_NOT_FOUND_DETAIL)
    logger.info("risk updated workspace=%s risk=%s", workspace_id, risk_id)
    return _risk_out(risk)


@app.delete(
    "/api/workspaces/{workspace_id}/roadmap/risks/{risk_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_risk_endpoint(
    workspace_id: uuid.UUID,
    risk_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> None:
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        deleted = roadmap_store.delete_risk(conn, workspace_id, risk_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=RISK_NOT_FOUND_DETAIL)
    logger.info("risk deleted workspace=%s risk=%s", workspace_id, risk_id)


# --- Resumo executivo (F5-S3, US-073) -----------------------------------------
# O modelo escreve o resumo a partir dos dados do roadmap; o codigo confere que
# toda frase cita so itens que existem (app/roadmap_summary.py). Sem frase
# conferida, fica o resumo escrito pelo codigo. Nada e gravado: a tela guarda
# o resumo enquanto esta aberta.

ROADMAP_NOTHING_TO_SUMMARIZE_DETAIL = (
    "Nothing is on the roadmap yet. Move at least one backlog item to Now, Next or Later."
)


class SummaryBulletOut(BaseModel):
    text: str
    items: list[str]


class RoadmapSummaryResponse(BaseModel):
    bullets: list[SummaryBulletOut]
    # "model": frases do modelo, conferidas; "code": o resumo do codigo.
    source: Literal["model", "code"]
    discarded: int
    retried: bool
    model: str | None
    mode: str
    prompt_version: str = roadmap_summary.PROMPT_NAME
    generated_at: datetime


def _summary_inputs(
    response: RoadmapResponse,
) -> tuple[roadmap_summary.SummaryTable, list[str]]:
    view = {"columns": response.columns}
    objectives = [o.model_dump() for o in response.objectives]
    metrics = [m.model_dump() for m in response.metrics]
    risks = [r.model_dump() for r in response.risks]
    decisions = [
        {
            "item_id": d.item_id,
            "text": f"{d.text}; reason: {' '.join(d.reason.split())[:200]}",
        }
        for d in response.recent_decisions
    ]
    table = roadmap_summary.build_table(view, objectives, metrics, risks, decisions)
    return table, roadmap_summary.code_summary(view, objectives, risks)


@app.post("/api/workspaces/{workspace_id}/roadmap/summary", response_model=RoadmapSummaryResponse)
def roadmap_summary_endpoint(
    workspace_id: uuid.UUID,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> RoadmapSummaryResponse:
    """Escreve o resumo executivo (uma chamada; uma segunda so para repor as
    frases que falharam na conferencia). Usa os limites do gerador de story."""
    if not x_workspace_token:
        raise _not_found()
    _check_byok_headers(x_user_api_key, x_user_model)
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        data = _roadmap_response(conn, workspace_id)
    table, fallback = _summary_inputs(data)
    if not table.items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=ROADMAP_NOTHING_TO_SUMMARIZE_DETAIL,
        )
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
    started = time.perf_counter()
    try:
        result = roadmap_summary.generate(table, fallback, generation.provider)
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    latency_ms = round((time.perf_counter() - started) * 1000)
    completions = result.completions
    costs = [model_cost_usd(c.model, c.input_tokens, c.output_tokens) for c in completions]
    cost = None if any(c is None for c in costs) else sum(c or 0.0 for c in costs)
    # So contagens no log: titulos e frases sao do visitante.
    logger.info(
        "roadmap summary workspace=%s items=%d bullets=%d source=%s first_try=%d/%d"
        " discarded=%d calls=%d mode=%s model=%s input_tokens=%d output_tokens=%d"
        " estimated_cost_usd=%s latency_ms=%d",
        workspace_id,
        len(table.items),
        len(result.bullets),
        result.source,
        result.first_try_verified,
        result.first_try_total,
        result.discarded,
        len(completions),
        generation.mode,
        completions[0].model if completions else None,
        sum(c.input_tokens for c in completions),
        sum(c.output_tokens for c in completions),
        f"{cost:.6f}" if cost is not None else "unknown",
        latency_ms,
    )
    return RoadmapSummaryResponse(
        bullets=[SummaryBulletOut(text=b.text, items=b.items) for b in result.bullets],
        source=result.source,  # type: ignore[arg-type]
        discarded=result.discarded,
        retried=result.retried,
        model=completions[0].model if completions else None,
        mode=generation.mode,
        generated_at=datetime.now(UTC),
    )


# --- Progresso do workspace para o "You are here" (F5-S3, US-074) -------------


class ProgressResponse(BaseModel):
    documents: int
    feedback_rows: int
    stories: int
    backlog_items: int
    decisions: int
    objectives: int
    metrics: int
    on_roadmap: int
    now_items: int
    now_without_metric: list[str]
    now_without_objective: list[str]
    now_blocked: list[str]
    open_risks: int
    open_risks_without_owner: int


@app.get("/api/workspaces/{workspace_id}/progress", response_model=ProgressResponse)
def progress_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> ProgressResponse:
    """O que o workspace ja tem, para cada modulo dizer o proximo passo de
    verdade. Calculado no codigo; nada chama modelo."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        counts = roadmap_store.workspace_counts(conn, workspace_id)
        items = backlog_store.list_items(conn, workspace_id)
        objectives = roadmap_store.list_objectives(conn, workspace_id)
        metrics = roadmap_store.list_metrics(conn, workspace_id)
        risks = roadmap_store.list_risks(conn, workspace_id)
    view = _roadmap_view(items, objectives, metrics)
    return ProgressResponse(
        **roadmap.progress(view, counts, [{"status": r.status, "owner": r.owner} for r in risks])
    )


# --- Fluxo "Pacote de refinamento" (F7-S1, US-080, ADR-014) --------------------
# Passos fixos: contexto -> story -> prioridade -> horizonte. Cada endpoint
# recebe a aprovacao do passo anterior (a versao aprovada, editada ou nao) e so
# entao roda o seu. Nenhum segura a conexao do banco durante a chamada ao
# modelo: o workspace fica travado so para conferir e gravar.

WORKFLOW_NOT_FOUND_DETAIL = "Workflow not found. Start a new one."
WORKFLOW_ORDER_DETAIL = (
    "This step cannot run yet: approve, edit or discard the previous step first."
)
WORKFLOW_CALL_CAP_DETAIL = (
    f"This workflow reached its limit of {workflow.MAX_MODEL_CALLS} model calls."
    " Approve what you have, or start a new workflow."
)
WORKFLOW_MODE_DEMO_DETAIL = (
    "This workflow started on the free demo. Clear your own key to continue it,"
    " or start a new workflow with your key."
)
WORKFLOW_MODE_BYOK_DETAIL = (
    "This workflow started with your own Anthropic key. Paste the key again to continue it."
)
WORKFLOW_UNKNOWN_PASSAGE_DETAIL = "Only passages found by the context step can be approved."
WORKFLOW_FINISHED_DETAIL = "This workflow is finished: its story and backlog item are saved."


class WorkflowUsageOut(BaseModel):
    """O que o fluxo ja gastou, para a tela mostrar."""

    mode: Literal["demo", "byok"]
    model: str | None
    model_calls: int
    max_model_calls: int
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    # Demo: o run ja levou a sua 1 geracao da cota.
    counted_in_demo_quota: bool


class WorkflowPassageOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    position: int
    text: str
    similarity: float


class WorkflowStartResponse(BaseModel):
    run_id: uuid.UUID
    stage: str
    passages: list[WorkflowPassageOut]
    # Quantos trechos a busca trouxe antes do limiar (0 sem documentos).
    retrieved: int
    searched: bool
    usage: WorkflowUsageOut


class WorkflowStoryResponse(BaseModel):
    run_id: uuid.UUID
    stage: str
    generation_id: str
    prompt_version: str
    story: dict[str, Any]
    # Os trechos aprovados que foram ao modelo, na ordem S1, S2...
    sources: list[WorkflowPassageOut]
    usage: WorkflowUsageOut


class WorkflowSuggestionOut(BaseModel):
    value: float | None
    reason: str
    # False: valor fora da escala, que a tela nao preenche.
    valid: bool


class WorkflowPriorityResponse(BaseModel):
    run_id: uuid.UUID
    stage: str
    reach: WorkflowSuggestionOut
    impact: WorkflowSuggestionOut
    confidence: WorkflowSuggestionOut
    prompt_version: str
    usage: WorkflowUsageOut


class WorkflowHorizonResponse(BaseModel):
    run_id: uuid.UUID
    stage: str
    horizon: backlog.Horizon
    reason: str
    position: int
    ranked: int
    score: float
    usage: WorkflowUsageOut


class WorkflowFinishResponse(BaseModel):
    run_id: uuid.UUID
    stage: str
    generation_id: str
    item: BacklogItemOut
    usage: WorkflowUsageOut


def _workflow_usage(run: workflow.Run) -> WorkflowUsageOut:
    return WorkflowUsageOut(
        mode=run.mode,
        model=run.last_model,
        model_calls=run.model_calls,
        max_model_calls=workflow.MAX_MODEL_CALLS,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        estimated_cost_usd=round(run.estimated_cost_usd, 6),
        counted_in_demo_quota=run.quota_charged,
    )


def _workflow_run(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    token: str | None,
    step: str,
) -> workflow.Run:
    """O run, autenticado e no estagio certo para `step` (travado ate o fim
    da transacao)."""
    _authenticated(conn, workspace_id, token)
    run = workflow.get_run(conn, workspace_id, run_id, lock=True)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=WORKFLOW_NOT_FOUND_DETAIL)
    if run.stage == "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=WORKFLOW_FINISHED_DETAIL)
    if not workflow.can_run(step, run.stage):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=WORKFLOW_ORDER_DETAIL)
    return run


def _workflow_generation(
    run: workflow.Run,
    *,
    user_key: str | None,
    user_model: str | None,
    ip: str,
    server_provider: AnthropicProvider | None,
    byok_factory: ByokProviderFactory,
    rate_limit: RateLimiter,
    quota: RateLimiter,
    byok_limit: RateLimiter,
) -> tuple[Generation, bool]:
    """Quem gera a proxima chamada do run, e se ela leva a geracao da cota.

    O modo e o do comeco do run. No demo, so a primeira chamada passa pelos
    limites do demo (por IP e do dia): o run inteiro e 1 geracao. Com a chave
    do visitante, cada chamada passa pelo limite do BYOK, como no gerador."""
    if run.model_calls >= workflow.MAX_MODEL_CALLS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=WORKFLOW_CALL_CAP_DETAIL
        )
    byok = _check_byok_headers(user_key, user_model)
    if run.mode == "byok":
        if byok is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=WORKFLOW_MODE_BYOK_DETAIL
            )
        generation = _resolve_generation(
            user_key=user_key,
            user_model=user_model,
            ip=ip,
            server_provider=server_provider,
            byok_factory=byok_factory,
            rate_limit=rate_limit,
            quota=quota,
            byok_limit=byok_limit,
        )
        return generation, False
    if byok is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=WORKFLOW_MODE_DEMO_DETAIL)
    # Um run do piloto: cada chamada passa pela cota e pelo teto do convite, e
    # nenhuma leva a geracao da cota do demo.
    piloted = _pilot_generation(server_provider=server_provider, ip=ip, byok_limit=byok_limit)
    if piloted is not None:
        return piloted, False
    if server_provider is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
        )
    if not run.quota_charged:
        _enforce_limits(rate_limit, quota, ip)
        return Generation(server_provider, "demo"), True
    return Generation(server_provider, "demo"), False


def _reserve_workflow_call(db: Database, run_id: uuid.UUID, *, charge_quota: bool) -> None:
    with db.connect() as conn:
        if not workflow.reserve_call(conn, run_id, charge_quota=charge_quota):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=WORKFLOW_CALL_CAP_DETAIL
            )


def _add_workflow_usage(db: Database, run_id: uuid.UUID, completion: Any) -> None:
    """Os tokens e o custo de uma chamada entram no run, valida ou nao."""
    cost = model_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
    with db.connect() as conn:
        workflow.add_usage(
            conn,
            run_id,
            completion.model,
            completion.input_tokens,
            completion.output_tokens,
            cost,
        )


def _audit_usage(completion: Any) -> audit.Usage:
    return audit.Usage(
        model=completion.model,
        input_tokens=completion.input_tokens,
        output_tokens=completion.output_tokens,
        cost_usd=model_cost_usd(
            completion.model, completion.input_tokens, completion.output_tokens
        ),
    )


def _log_workflow(step: str, run: workflow.Run, completion: Any = None, **extra: object) -> None:
    """Uma linha por passo: ids, contagens, tokens e custo. Nunca o texto."""
    parts = [
        f"workflow step={step} run={run.id} workspace={run.workspace_id} mode={run.mode}",
        f"calls={run.model_calls}/{workflow.MAX_MODEL_CALLS}",
    ]
    if completion is not None:
        cost = model_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
        cost_text = f"{cost:.6f}" if cost is not None else "unknown"
        parts.append(
            f"model={completion.model} input_tokens={completion.input_tokens}"
            f" output_tokens={completion.output_tokens}"
            f" estimated_cost_usd={cost_text} latency_ms={completion.latency_ms}"
        )
    parts.extend(f"{k}={v}" for k, v in extra.items())
    parts.append(f"run_cost_usd={run.estimated_cost_usd:.6f}")
    logger.info(" ".join(parts))


def _decision(kept: int, total: int) -> str:
    if kept == total:
        return "approved"
    return "discarded" if kept == 0 else "edited"


@app.post(
    "/api/workspaces/{workspace_id}/workflows",
    status_code=status.HTTP_201_CREATED,
    response_model=WorkflowStartResponse,
)
def start_workflow_endpoint(
    workspace_id: uuid.UUID,
    body: workflow.StartRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    embedder: VoyageEmbedder | None = Depends(get_embedder),  # noqa: B008
    search_limit: RateLimiter = Depends(get_ask_rate_limit),  # noqa: B008
    write_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    threshold: float = Depends(get_rag_min_similarity),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> WorkflowStartResponse:
    """Passo 1: comeca o run e busca o contexto nos documentos (F1).

    Sem chamada ao modelo: nao gasta cota. O modo (demo ou a chave do
    visitante) fica decidido aqui e vale para o run inteiro."""
    if not x_workspace_token:
        raise _not_found()
    byok = _check_byok_headers(x_user_api_key, x_user_model)
    if byok is None and provider is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=SERVER_KEY_MISSING_DETAIL
        )
    mode: Literal["demo", "byok"] = "demo" if byok is None else "byok"
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        has_chunks = workspaces.count_chunks(conn, workspace_id) > 0
    write_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    retrieved: list[rag.RetrievedChunk] = []
    searched = False
    if body.use_documents and has_chunks:
        if embedder is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=EMBEDDINGS_NOT_CONFIGURED_DETAIL,
            )
        search_limit.enforce(ip, SOURCE_SEARCH_RATE_LIMIT_DETAIL)
        try:
            vector = embedder.embed([body.description], input_type="query").vectors[0]
        except EmbeddingError as exc:
            logger.warning("workflow context search failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=EMBEDDINGS_UNAVAILABLE_DETAIL,
            ) from exc
        searched = True
        with db.connect() as conn:
            retrieved = rag.search_chunks(
                conn, workspace_id, vector, document_ids=body.document_ids
            )
    passages = [workflow.passage_out(c) for c in rag.passes_threshold(retrieved, threshold)]
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        run = workflow.create_run(conn, workspace_id, mode, body.description, passages)
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run.id,
            step="context",
            action="found",
            inputs={
                "use_documents": body.use_documents,
                "document_ids": (
                    [str(d) for d in body.document_ids] if body.document_ids is not None else None
                ),
                "searched": searched,
                "retrieved": len(retrieved),
                "min_similarity": threshold,
            },
            outputs={"passages": len(passages)},
            source_ids=[p["chunk_id"] for p in passages],
        )
    _log_workflow(
        "context", run, searched=searched, passages=len(passages), retrieved=len(retrieved)
    )
    return WorkflowStartResponse(
        run_id=run.id,
        stage=run.stage,
        passages=[WorkflowPassageOut.model_validate(p) for p in passages],
        retrieved=len(retrieved),
        searched=searched,
        usage=_workflow_usage(run),
    )


@app.post(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/story",
    response_model=WorkflowStoryResponse,
)
def workflow_story_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: workflow.StoryStepRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> WorkflowStoryResponse:
    """Passo 2: aprova o contexto (os trechos mantidos: todos, alguns ou
    nenhum) e gera a story com evidencia (F2) so a partir deles."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        run = _workflow_run(conn, workspace_id, run_id, x_workspace_token, "story")
    found = {str(p["chunk_id"]) for p in run.passages}
    kept_ids = {str(i) for i in body.passage_ids}
    if not kept_ids <= found:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=WORKFLOW_UNKNOWN_PASSAGE_DETAIL,
        )
    # Na ordem em que a busca os trouxe: S1 e o mais proximo.
    kept = [p for p in run.passages if str(p["chunk_id"]) in kept_ids]
    chunks = [workflow.passage_chunk(p) for p in kept]
    generation, charge = _workflow_generation(
        run,
        user_key=x_user_api_key,
        user_model=x_user_model,
        ip=ip,
        server_provider=provider,
        byok_factory=byok_factory,
        rate_limit=rate_limit,
        quota=quota,
        byok_limit=byok_limit,
    )
    _reserve_workflow_call(db, run_id, charge_quota=charge)
    retrieval = Retrieval(
        passages=chunks,
        retrieved=len(run.passages),
        top_similarity=chunks[0].similarity if chunks else None,
    )
    context_decision = _decision(len(kept), len(run.passages))
    try:
        result = generate_user_story(
            build_user_message(run.description, None, chunks),
            generation.provider,
            mode=generation.mode,
            context_log=log_summary(None, retrieval),
            evidence=EvidenceBase(facts=facts_text(run.description), passages=chunks),
        )
    except InvalidUserStoryError as exc:
        logger.warning("workflow story invalid response: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=INVALID_STORY_DETAIL
        ) from exc
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    _add_workflow_usage(db, run_id, result.completion)
    story = result.story.model_dump()
    with db.connect() as conn:
        saved = workflow.save_step(
            conn,
            run_id,
            "story",
            generated={
                "story": {
                    "generation_id": result.generation_id,
                    "prompt_version": result.prompt_version,
                    "story": story,
                }
            },
            approved={
                "context": {
                    "passage_ids": [str(p["chunk_id"]) for p in kept],
                    "found": len(run.passages),
                    "decision": context_decision,
                }
            },
        )
        kept_chunk_ids = [str(p["chunk_id"]) for p in kept]
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="context",
            action=context_decision,  # type: ignore[arg-type]
            inputs={"found": len(run.passages)},
            source_ids=kept_chunk_ids,
            approver=audit.approver_name(body.approved_by),
            edits=(
                {}
                if context_decision == "approved"
                else {
                    "removed_passage_ids": [
                        str(p["chunk_id"])
                        for p in run.passages
                        if str(p["chunk_id"]) not in kept_ids
                    ]
                }
            ),
        )
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="story",
            action="generated",
            inputs={"prompt_version": result.prompt_version, "passages": len(kept)},
            outputs={"generation_id": result.generation_id},
            source_ids=kept_chunk_ids,
            usage=_audit_usage(result.completion),
        )
    _log_workflow(
        "story",
        saved,
        result.completion,
        generation_id=result.generation_id,
        context=context_decision,
        passages=len(kept),
    )
    return WorkflowStoryResponse(
        run_id=saved.id,
        stage=saved.stage,
        generation_id=result.generation_id,
        prompt_version=result.prompt_version,
        story=story,
        sources=[WorkflowPassageOut.model_validate(p) for p in kept],
        usage=_workflow_usage(saved),
    )


@app.post(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/priority",
    response_model=WorkflowPriorityResponse,
)
def workflow_priority_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: workflow.PriorityStepRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    provider: AnthropicProvider | None = Depends(get_provider),  # noqa: B008
    byok_factory: ByokProviderFactory = Depends(get_byok_provider_factory),  # noqa: B008
    rate_limit: RateLimiter = Depends(get_rate_limit),  # noqa: B008
    quota: RateLimiter = Depends(get_daily_quota),  # noqa: B008
    byok_limit: RateLimiter = Depends(get_byok_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_user_api_key: str | None = Header(default=None),  # noqa: B008
    x_user_model: str | None = Header(default=None),  # noqa: B008
) -> WorkflowPriorityResponse:
    """Passo 3: aprova a story (a versao que o usuario mandou, editada ou nao)
    e sugere Reach, Impact e Confidence a partir DELA (F4)."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        run = _workflow_run(conn, workspace_id, run_id, x_workspace_token, "priority")
    kept_ids = set((run.approved.get("context") or {}).get("passage_ids") or [])
    kept = [p for p in run.passages if str(p["chunk_id"]) in kept_ids]
    ctx = workflow.suggest_context(body.story, kept)
    generation, charge = _workflow_generation(
        run,
        user_key=x_user_api_key,
        user_model=x_user_model,
        ip=ip,
        server_provider=provider,
        byok_factory=byok_factory,
        rate_limit=rate_limit,
        quota=quota,
        byok_limit=byok_limit,
    )
    _reserve_workflow_call(db, run_id, charge_quota=charge)
    try:
        model, completion = backlog_suggest.suggest(ctx, generation.provider)
    except backlog_suggest.InvalidSuggestionError as exc:
        logger.warning("workflow priority invalid response: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=BACKLOG_INVALID_SUGGESTION_DETAIL
        ) from exc
    except PROVIDER_ERRORS as exc:
        status_code, detail = _provider_error(exc, generation.mode)
        raise HTTPException(status_code=status_code, detail=detail) from exc
    _add_workflow_usage(db, run_id, completion)
    plan = backlog_suggest.plan(model, {})
    suggestions = {
        name: {
            "value": entry.get("value"),
            "reason": entry.get("reason", ""),
            "valid": entry.get("kept") != "invalid",
        }
        for name, entry in plan.suggestions.items()
    }
    story_decision = "edited" if body.edited_sections else "approved"
    with db.connect() as conn:
        saved = workflow.save_step(
            conn,
            run_id,
            "priority",
            generated={
                "priority": {
                    "suggestions": suggestions,
                    "prompt_version": backlog_suggest.PROMPT_NAME,
                }
            },
            approved={
                "story": {
                    "story": body.story.model_dump(),
                    "edited_sections": list(body.edited_sections),
                    "decision": story_decision,
                }
            },
        )
        kept_chunk_ids = [str(p["chunk_id"]) for p in kept]
        story_generation_id = str((run.generated.get("story") or {}).get("generation_id") or "")
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="story",
            action=story_decision,  # type: ignore[arg-type]
            inputs={"generation_id": story_generation_id},
            source_ids=kept_chunk_ids,
            approver=audit.approver_name(body.approved_by),
            edits={"sections": list(body.edited_sections)} if body.edited_sections else {},
        )
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="priority",
            action="suggested",
            inputs={
                "prompt_version": backlog_suggest.PROMPT_NAME,
                "story_generation_id": story_generation_id,
            },
            outputs={
                "suggested": {name: s["value"] for name, s in suggestions.items()},
                "invalid": [name for name, s in suggestions.items() if not s["valid"]],
            },
            source_ids=kept_chunk_ids,
            usage=_audit_usage(completion),
        )
    _log_workflow(
        "priority",
        saved,
        completion,
        story=story_decision,
        edited_sections=",".join(body.edited_sections) or "-",
    )
    return WorkflowPriorityResponse(
        run_id=saved.id,
        stage=saved.stage,
        reach=WorkflowSuggestionOut(**suggestions["reach"]),
        impact=WorkflowSuggestionOut(**suggestions["impact"]),
        confidence=WorkflowSuggestionOut(**suggestions["confidence"]),
        prompt_version=backlog_suggest.PROMPT_NAME,
        usage=_workflow_usage(saved),
    )


@app.post(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/horizon",
    response_model=WorkflowHorizonResponse,
)
def workflow_horizon_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: workflow.HorizonStepRequest,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> WorkflowHorizonResponse:
    """Passo 4: aprova os valores de prioridade e sugere o horizonte do
    roadmap (F5), calculado no codigo a partir do ranking. Sem modelo."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        run = _workflow_run(conn, workspace_id, run_id, x_workspace_token, "horizon")
        items = backlog_store.list_items(conn, workspace_id)
        story = (run.approved.get("story") or {}).get("story") or {}
        suggestion = workflow.suggest_horizon(
            body.values,
            str(story.get("title") or "New item"),
            [(_inputs(i), i.horizon) for i in items],
        )
        if body.discarded_suggestion:
            decision = "discarded"
        else:
            decision = "edited" if body.edited_fields else "approved"
        saved = workflow.save_step(
            conn,
            run_id,
            "horizon",
            generated={
                "horizon": {
                    "horizon": suggestion.horizon,
                    "reason": suggestion.reason,
                    "position": suggestion.position,
                    "ranked": suggestion.ranked,
                }
            },
            approved={
                "priority": {
                    "values": body.values.model_dump(),
                    "edited_fields": list(dict.fromkeys(body.edited_fields)),
                    "decision": decision,
                }
            },
        )
        suggested_values = {
            name: s.get("value")
            for name, s in ((run.generated.get("priority") or {}).get("suggestions") or {}).items()
        }
        if decision == "discarded":
            value_edits: dict[str, Any] = {"suggestion": "discarded"}
        elif decision == "edited":
            value_edits = {
                "fields": audit.field_changes(
                    suggested_values,
                    body.values.model_dump(),
                    list(dict.fromkeys(body.edited_fields)),
                )
            }
        else:
            value_edits = {}
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="priority",
            action=decision,  # type: ignore[arg-type]
            outputs={"values": body.values.model_dump()},
            approver=audit.approver_name(body.approved_by),
            edits=value_edits,
        )
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="horizon",
            action="suggested",
            inputs={"backlog_items": len(items), "weights": "RICE (default)"},
            outputs={
                "horizon": suggestion.horizon,
                "position": suggestion.position,
                "ranked": suggestion.ranked,
                "score": round(suggestion.score, 4),
            },
        )
    _log_workflow(
        "horizon",
        saved,
        priority=decision,
        suggested=suggestion.horizon,
        position=f"{suggestion.position}/{suggestion.ranked}",
    )
    return WorkflowHorizonResponse(
        run_id=saved.id,
        stage=saved.stage,
        horizon=suggestion.horizon,
        reason=suggestion.reason,
        position=suggestion.position,
        ranked=suggestion.ranked,
        score=round(suggestion.score, 4),
        usage=_workflow_usage(saved),
    )


@app.post(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/finish",
    response_model=WorkflowFinishResponse,
)
def workflow_finish_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: workflow.FinishRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    write_limit: RateLimiter = Depends(get_backlog_write_rate_limit),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> WorkflowFinishResponse:
    """Aprova o horizonte e grava o pacote: a story aprovada no workspace e o
    item de backlog com os valores e o horizonte aprovados, ligado a ela.

    Tudo e interno ao workspace (nenhuma acao externa) e numa transacao so:
    ou grava os dois, ou nenhum."""
    if not x_workspace_token:
        raise _not_found()
    write_limit.enforce(ip, BACKLOG_RATE_LIMIT_DETAIL)
    # Piloto (F9-S1): o pacote aprovado e uma story aprovada e uma decisao.
    pilot.note("story_approved", "workflow")
    pilot.note("decision", "workflow")
    with db.connect() as conn:
        run = _workflow_run(conn, workspace_id, run_id, x_workspace_token, "finish")
        generated = run.generated["story"]
        approved_story = run.approved["story"]
        values = run.approved["priority"]["values"]
        generation_id = str(generated["generation_id"])
        kept_ids = set(run.approved["context"]["passage_ids"])
        sources = [
            {**p, "kind": "document"} for p in run.passages if str(p["chunk_id"]) in kept_ids
        ]
        edited = list(approved_story.get("edited_sections") or [])
        record = stories.StoryRecordIn(
            prompt_version=str(generated["prompt_version"]),
            input=run.description,
            story=stories.StoredStory.model_validate(approved_story["story"]),
            sources=sources,
            edited_sections=edited,
            version=stories.VersionIn(
                author="user" if edited else "ai", action="edit" if edited else "generate"
            ),
        )
        try:
            stories.save_story(conn, workspace_id, generation_id, record)
        except stories.StoryLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=STORY_LIMIT_DETAIL
            ) from exc
        linked = backlog.from_story(generation_id, record.story.model_dump(), sources, None, False)
        data = linked.fields.model_dump(exclude_unset=True)
        data.update(values)
        if body.horizon is not None:
            data["horizon"] = body.horizon
        try:
            item = backlog_store.create_item(
                conn,
                workspace_id,
                backlog.ItemCreate.model_validate(data),
                source="human",
                linked=linked,
            )
        except backlog_store.BacklogFullError as exc:
            raise _backlog_errors(exc) from exc
        suggested = run.generated.get("horizon", {}).get("horizon")
        if body.horizon is None:
            horizon_decision = "discarded"
        else:
            horizon_decision = "approved" if body.horizon == suggested else "edited"
        saved = workflow.save_step(
            conn,
            run_id,
            "done",
            approved={"horizon": {"horizon": body.horizon, "decision": horizon_decision}},
            item_id=item.id,
        )
        kept_chunk_ids = [str(p["chunk_id"]) for p in sources]
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="horizon",
            action=horizon_decision,  # type: ignore[arg-type]
            outputs={"horizon": body.horizon},
            approver=audit.approver_name(body.approved_by),
            edits=(
                {} if horizon_decision == "approved" else {"from": suggested, "to": body.horizon}
            ),
        )
        audit.record(
            conn,
            workspace_id=workspace_id,
            run_id=run_id,
            step="package",
            action="saved",
            inputs={"generation_id": generation_id},
            outputs={"item_id": str(item.id), "story_generation_id": generation_id},
            source_ids=kept_chunk_ids,
        )
    _log_workflow(
        "finish",
        saved,
        item=item.id,
        generation_id=generation_id,
        horizon=body.horizon or "-",
        decision=horizon_decision,
    )
    return WorkflowFinishResponse(
        run_id=saved.id,
        stage=saved.stage,
        generation_id=generation_id,
        item=_backlog_out(item),
        usage=_workflow_usage(saved),
    )


# --- Log de auditoria do fluxo (F7-S2, US-082) ---------------------------------------
#
# Leitura, com o token do workspace. A trilha (audit_log) leva ids e numeros;
# aqui os ids das fontes viram os trechos guardados no run, e as secoes
# editadas viram o antes (gerado) e o depois (aprovado), para a tela mostrar.


class WorkflowRunSummaryOut(BaseModel):
    run_id: uuid.UUID
    stage: str
    mode: str
    description_preview: str
    model_calls: int
    estimated_cost_usd: float
    item_id: uuid.UUID | None
    events: int
    created_at: datetime
    updated_at: datetime


class WorkflowRunsResponse(BaseModel):
    runs: list[WorkflowRunSummaryOut]


class AuditSourceOut(BaseModel):
    chunk_id: str
    # null: o trecho nao esta mais no run (nao deveria acontecer).
    document_id: str | None
    document_title: str | None
    position: int | None
    text: str | None
    similarity: float | None


class AuditEntryOut(BaseModel):
    seq: int
    step: str
    action: str
    created_at: datetime
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    sources: list[AuditSourceOut]
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    approver: str | None
    approved_at: datetime | None
    edits: dict[str, Any]


class StoryChangeOut(BaseModel):
    section: str
    before: str
    after: str


class WorkflowAuditRunOut(BaseModel):
    run_id: uuid.UUID
    stage: str
    mode: str
    description: str
    model_calls: int
    max_model_calls: int
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    item_id: uuid.UUID | None
    story_generation_id: str | None


class WorkflowAuditResponse(BaseModel):
    run: WorkflowAuditRunOut
    entries: list[AuditEntryOut]
    # O antes e o depois de cada secao da story editada antes de aprovar.
    story_changes: list[StoryChangeOut]


@app.get("/api/workspaces/{workspace_id}/workflows", response_model=WorkflowRunsResponse)
def list_workflows_endpoint(
    workspace_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> WorkflowRunsResponse:
    """Os runs do workspace, o mais novo primeiro, para abrir a auditoria."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        runs = audit.list_runs(conn, workspace_id)
    return WorkflowRunsResponse(
        runs=[
            WorkflowRunSummaryOut(
                run_id=r.id,
                stage=r.stage,
                mode=r.mode,
                description_preview=r.description_preview,
                model_calls=r.model_calls,
                estimated_cost_usd=round(r.estimated_cost_usd, 6),
                item_id=r.item_id,
                events=r.events,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in runs
        ]
    )


def _audit_sources(ids: list[str], passages: dict[str, dict[str, Any]]) -> list[AuditSourceOut]:
    out = []
    for chunk_id in ids:
        p = passages.get(chunk_id)
        out.append(
            AuditSourceOut(
                chunk_id=chunk_id,
                document_id=str(p["document_id"]) if p else None,
                document_title=str(p["document_title"]) if p else None,
                position=int(p["position"]) if p else None,
                text=str(p["text"]) if p else None,
                similarity=float(p["similarity"]) if p else None,
            )
        )
    return out


@app.get(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/audit",
    response_model=WorkflowAuditResponse,
)
def workflow_audit_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> WorkflowAuditResponse:
    """A trilha de um run: cada passo com as fontes, o modelo, o custo, quem
    aprovou, quando, e o que foi editado antes de aprovar."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        _authenticated(conn, workspace_id, x_workspace_token)
        run = workflow.get_run(conn, workspace_id, run_id)
        if run is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=WORKFLOW_NOT_FOUND_DETAIL
            )
        entries = audit.list_entries(conn, workspace_id, run_id)
    passages = {str(p["chunk_id"]): p for p in run.passages}
    generated_story = (run.generated.get("story") or {}).get("story") or {}
    approved = run.approved.get("story") or {}
    changes = audit.story_changes(
        generated_story, approved.get("story") or {}, list(approved.get("edited_sections") or [])
    )
    story_generation_id = (run.generated.get("story") or {}).get("generation_id")
    return WorkflowAuditResponse(
        run=WorkflowAuditRunOut(
            run_id=run.id,
            stage=run.stage,
            mode=run.mode,
            description=run.description,
            model_calls=run.model_calls,
            max_model_calls=workflow.MAX_MODEL_CALLS,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            estimated_cost_usd=round(run.estimated_cost_usd, 6),
            item_id=run.item_id,
            story_generation_id=str(story_generation_id) if story_generation_id else None,
        ),
        entries=[
            AuditEntryOut(
                seq=e.seq,
                step=e.step,
                action=e.action,
                created_at=e.created_at,
                inputs=e.inputs,
                outputs=e.outputs,
                sources=_audit_sources(e.source_ids, passages),
                model=e.model,
                input_tokens=e.input_tokens,
                output_tokens=e.output_tokens,
                estimated_cost_usd=(
                    round(e.estimated_cost_usd, 6) if e.estimated_cost_usd is not None else None
                ),
                approver=e.approver,
                approved_at=e.approved_at,
                edits=e.edits,
            )
            for e in entries
        ],
        story_changes=[StoryChangeOut(**c) for c in changes],
    )


# --- Exportar para o Linear com aprovacao (F7-S3, US-081) ----------------------------
#
# A API key pessoal do Linear segue as regras do "Traga sua IA": vem no
# cabecalho X-Linear-Api-Key de cada requisicao, nao e gravada, nao vai para o
# log (log_redaction mascara lin_api_...) e nao volta em mensagem de erro.
#
# Tres rotas, nesta ordem:
#   1. POST /api/linear/teams — conecta: confere a chave e lista os times.
#   2. POST .../workflows/{run_id}/linear/preview — monta o que sera criado
#      (time, titulo, descricao, labels) e o hash disso. Nao fala com o Linear.
#   3. POST .../workflows/{run_id}/linear — so com confirmed=true e o hash da
#      confirmacao: cria a issue e grava no audit_log quem confirmou e o link.

LINEAR_KEY_REQUIRED_DETAIL = "Connect Linear first: paste a personal API key."
LINEAR_KEY_FORMAT_DETAIL = (
    "That does not look like a Linear personal API key (it starts with lin_api_)."
)
LINEAR_NOT_FINISHED_DETAIL = (
    "Finish the workflow first: only an approved, saved package can be sent to Linear."
)
LINEAR_CHANGED_DETAIL = (
    "What would be created changed since you reviewed it. Review the confirmation again."
)
LINEAR_RATE_LIMIT_DETAIL = "Too many Linear requests from you. Wait a few minutes and try again."
LINEAR_RATE_LIMIT_REQUESTS = 20
LINEAR_RATE_LIMIT_WINDOW_SECONDS = 3600

linear_rate_limit = RateLimiter(
    limit=LINEAR_RATE_LIMIT_REQUESTS, window_seconds=LINEAR_RATE_LIMIT_WINDOW_SECONDS
)


def get_linear_rate_limit() -> RateLimiter:
    return linear_rate_limit


def get_linear_client_factory() -> linear.LinearClientFactory:
    """O cliente do Linear. Os testes trocam por um com transporte simulado."""
    return linear.default_factory


def _linear_key(value: str | None) -> str:
    key = (value or "").strip()
    if not key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=LINEAR_KEY_REQUIRED_DETAIL
        )
    # Mensagem fixa: o valor recebido nunca volta na resposta.
    if not linear.is_key_format(key):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=LINEAR_KEY_FORMAT_DETAIL
        )
    return key


def _linear_http_error(exc: linear.LinearError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


class LinearTeamOut(BaseModel):
    id: str
    key: str
    name: str


class LinearTeamsResponse(BaseModel):
    teams: list[LinearTeamOut]


@app.post("/api/linear/teams", response_model=LinearTeamsResponse)
def linear_teams_endpoint(
    ip: str = Depends(client_ip),  # noqa: B008
    limit: RateLimiter = Depends(get_linear_rate_limit),  # noqa: B008
    factory: linear.LinearClientFactory = Depends(get_linear_client_factory),  # noqa: B008
    x_linear_api_key: str | None = Header(default=None),  # noqa: B008
) -> LinearTeamsResponse:
    """Conectar o Linear: confere a chave e lista os times que ela enxerga. So
    leitura no Linear; a chave nao fica no servidor."""
    key = _linear_key(x_linear_api_key)
    limit.enforce(ip, LINEAR_RATE_LIMIT_DETAIL)
    try:
        teams = factory(key).teams()
    except linear.LinearError as exc:
        logger.warning("linear teams failed: kind=%s", exc.kind)
        raise _linear_http_error(exc) from None
    logger.info("linear teams listed: count=%d", len(teams))
    return LinearTeamsResponse(
        teams=[LinearTeamOut(id=t.id, key=t.key, name=t.name) for t in teams]
    )


class LinearTeamIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=100)
    key: str = Field(default="", max_length=20)
    name: str = Field(default="", max_length=200)


class LinearPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team: LinearTeamIn


class LinearExportOut(BaseModel):
    identifier: str
    url: str
    team_key: str
    created_at: datetime


class LinearPreviewResponse(BaseModel):
    team: LinearTeamOut
    title: str
    description: str
    labels: list[str]
    # O hash do que esta na tela: a criacao so acontece com ele.
    draft_hash: str
    # Issues ja criadas a partir deste run (cada envio precisa de confirmacao).
    previous_exports: list[LinearExportOut]


class LinearCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_id: str = Field(min_length=1, max_length=100)
    draft_hash: str = Field(min_length=64, max_length=64)
    # A confirmacao explicita, a cada envio: nao existe "aprovar sempre".
    confirmed: Literal[True]
    approved_by: workflow.ApprovedBy = None


class LinearCreateResponse(BaseModel):
    identifier: str
    url: str
    title: str
    team: LinearTeamOut
    labels: list[str]
    created_labels: list[str]


def _finished_run(
    conn: psycopg.Connection, workspace_id: uuid.UUID, run_id: uuid.UUID, token: str
) -> workflow.Run:
    _authenticated(conn, workspace_id, token)
    run = workflow.get_run(conn, workspace_id, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=WORKFLOW_NOT_FOUND_DETAIL)
    if run.stage != "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=LINEAR_NOT_FINISHED_DETAIL)
    return run


def _run_draft(run: workflow.Run) -> linear.IssueDraft:
    """A issue a partir da story APROVADA e dos trechos aprovados, na ordem S1..."""
    kept_ids = set(run.approved["context"]["passage_ids"])
    sources = [p for p in run.passages if str(p["chunk_id"]) in kept_ids]
    return linear.issue_draft(run.approved["story"]["story"], sources)


def _previous_exports(
    conn: psycopg.Connection, workspace_id: uuid.UUID, run_id: uuid.UUID
) -> list[LinearExportOut]:
    return [
        LinearExportOut(
            identifier=str(e.outputs.get("identifier", "")),
            url=str(e.outputs.get("url", "")),
            team_key=str(e.outputs.get("team_key", "")),
            created_at=e.created_at,
        )
        for e in audit.list_entries(conn, workspace_id, run_id)
        if e.step == "export" and e.action == "exported"
    ]


@app.post(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/linear/preview",
    response_model=LinearPreviewResponse,
)
def linear_preview_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: LinearPreviewRequest,
    db: Database = Depends(get_database),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
) -> LinearPreviewResponse:
    """A confirmacao: exatamente o que sera criado no Linear. Nenhuma
    requisicao ao Linear acontece aqui."""
    if not x_workspace_token:
        raise _not_found()
    with db.connect() as conn:
        run = _finished_run(conn, workspace_id, run_id, x_workspace_token)
        previous = _previous_exports(conn, workspace_id, run_id)
    draft = _run_draft(run)
    return LinearPreviewResponse(
        team=LinearTeamOut(id=body.team.id, key=body.team.key, name=body.team.name),
        title=draft.title,
        description=draft.description,
        labels=list(draft.labels),
        draft_hash=linear.draft_hash(draft, body.team.id),
        previous_exports=previous,
    )


@app.post(
    "/api/workspaces/{workspace_id}/workflows/{run_id}/linear",
    response_model=LinearCreateResponse,
)
def linear_create_endpoint(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: LinearCreateRequest,
    ip: str = Depends(client_ip),  # noqa: B008
    db: Database = Depends(get_database),  # noqa: B008
    limit: RateLimiter = Depends(get_linear_rate_limit),  # noqa: B008
    factory: linear.LinearClientFactory = Depends(get_linear_client_factory),  # noqa: B008
    x_workspace_token: str | None = Header(default=None),  # noqa: B008
    x_linear_api_key: str | None = Header(default=None),  # noqa: B008
) -> LinearCreateResponse:
    """Cria a issue no Linear, depois da confirmacao: o hash precisa ser o da
    tela de confirmacao. Grava no audit_log quem confirmou e o link criado."""
    if not x_workspace_token:
        raise _not_found()
    key = _linear_key(x_linear_api_key)
    with db.connect() as conn:
        run = _finished_run(conn, workspace_id, run_id, x_workspace_token)
    draft = _run_draft(run)
    digest = linear.draft_hash(draft, body.team_id)
    if digest != body.draft_hash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=LINEAR_CHANGED_DETAIL)
    limit.enforce(ip, LINEAR_RATE_LIMIT_DETAIL)
    client = factory(key)
    try:
        # O time primeiro: um time que a chave nao enxerga da a mensagem certa.
        team = client.team(body.team_id)
        issue = client.create_issue(team.id, draft)
    except linear.LinearError as exc:
        logger.warning(
            "linear export failed: run=%s workspace=%s kind=%s", run_id, workspace_id, exc.kind
        )
        raise _linear_http_error(exc) from None
    generation_id = str(run.generated["story"]["generation_id"])
    approver = audit.approver_name(body.approved_by)
    try:
        with db.connect() as conn:
            audit.record(
                conn,
                workspace_id=workspace_id,
                run_id=run_id,
                step="export",
                action="approved",
                inputs={"story_generation_id": generation_id, "draft_hash": digest},
                outputs={
                    "target": "linear",
                    "team_id": team.id,
                    "team_key": team.key,
                    "labels": list(draft.labels),
                },
                approver=approver,
            )
            audit.record(
                conn,
                workspace_id=workspace_id,
                run_id=run_id,
                step="export",
                action="exported",
                inputs={"draft_hash": digest},
                outputs={
                    "target": "linear",
                    "identifier": issue.identifier,
                    "url": issue.url,
                    "issue_id": issue.id,
                    "team_key": team.key,
                    "created_labels": list(issue.created_labels),
                },
            )
    except psycopg.Error:
        # A issue ja existe no Linear: devolve o link mesmo sem a trilha, e o
        # log diz qual issue ficou sem registro.
        logger.exception("linear export not audited: run=%s issue=%s", run_id, issue.identifier)
    logger.info(
        "linear export: run=%s workspace=%s team=%s issue=%s created_labels=%d",
        run_id,
        workspace_id,
        team.key,
        issue.identifier,
        len(issue.created_labels),
    )
    return LinearCreateResponse(
        identifier=issue.identifier,
        url=issue.url,
        title=issue.title,
        team=LinearTeamOut(id=team.id, key=team.key, name=team.name),
        labels=list(issue.labels),
        created_labels=list(issue.created_labels),
    )
