"""Embeddings da Voyage `voyage-4-lite`, em lote e com retry (ADR-001, US-050).

Chamada HTTPS direta com o httpx (ja vem com o SDK da Anthropic): o SDK da
Voyage traria dependencias para uma chamada so.

Lote por orcamento de tokens estimados, e nao so por quantidade de textos. O
limite da Voyage para conta sem cartao nao esta na documentacao (a pagina de
rate limits so lista do Tier 1, "payment method added", para cima) e nao veio
em cabecalho nenhum na verificacao da F1-S1. Lotes pequenos mantem cada
requisicao abaixo de um limite por minuto apertado; um 429 espera o
Retry-After (ou 1 s, 2 s, 4 s...) e tenta de novo.

A chave so viaja no cabecalho Authorization. Nenhuma mensagem de erro leva o
corpo da resposta da Voyage, que pode repetir dados da requisicao.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import httpx

VOYAGE_URL = "https://api.voyageai.com/v1/embeddings"
DEFAULT_MODEL = "voyage-4-lite"
EMBEDDING_DIMENSIONS = 1024
# Pagina de precos da Voyage (17/12/2026): US$0,02 por milhao de tokens, com os
# primeiros 200 milhoes gratis por conta. O custo vai para o log mesmo gratis.
PRICE_PER_MILLION_TOKENS_USD = 0.02
# A API aceita ate 1.000 textos e 1M de tokens por requisicao no voyage-4-lite;
# os limites daqui sao bem menores, pelo rate limit desconhecido.
MAX_INPUTS_PER_BATCH = 128

RETRYABLE_STATUS = {429, 500, 502, 503, 504}

InputType = Literal["document", "query"]


class EmbeddingError(Exception):
    """A Voyage nao devolveu os vetores. A mensagem e segura para log."""


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    # O que a Voyage contou (usage.total_tokens), somado em todos os lotes.
    tokens: int
    batches: int
    retries: int


def estimated_cost_usd(tokens: int) -> float:
    return tokens * PRICE_PER_MILLION_TOKENS_USD / 1_000_000


def _estimate_tokens(text: str) -> int:
    return -(-len(text) // 4)


class VoyageEmbedder:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        batch_max_tokens: int = 8000,
        max_attempts: int = 4,
        # Espera somada maxima numa chamada (todos os lotes). Passou disso, o
        # upload falha em vez de prender a requisicao por minutos.
        max_wait_seconds: float = 60.0,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._api_key = api_key
        self.model = model
        self._batch_max_tokens = batch_max_tokens
        self._max_attempts = max_attempts
        self._max_wait = max_wait_seconds
        self._timeout = timeout_seconds
        self._transport = transport
        self._sleep = sleep

    def _batches(self, texts: list[str]) -> list[list[str]]:
        batches: list[list[str]] = []
        current: list[str] = []
        budget = 0
        for text in texts:
            tokens = _estimate_tokens(text)
            full = len(current) >= MAX_INPUTS_PER_BATCH
            if current and (full or budget + tokens > self._batch_max_tokens):
                batches.append(current)
                current, budget = [], 0
            current.append(text)
            budget += tokens
        if current:
            batches.append(current)
        return batches

    def embed(self, texts: list[str], *, input_type: InputType) -> EmbeddingResult:
        """Um vetor por texto, na ordem da entrada. Levanta EmbeddingError."""
        vectors: list[list[float]] = []
        tokens = retries = 0
        waited = 0.0
        batches = self._batches(texts)
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            for batch in batches:
                attempt = 0
                while True:
                    attempt += 1
                    outcome = self._post(client, batch, input_type)
                    if isinstance(outcome, _Success):
                        vectors.extend(outcome.vectors)
                        tokens += outcome.tokens
                        break
                    if not outcome.retryable or attempt >= self._max_attempts:
                        raise EmbeddingError(f"voyage embeddings failed: {outcome.reason}")
                    # Retry-After quando vem; senao 1 s, 2 s, 4 s...
                    wait = (
                        outcome.retry_after
                        if outcome.retry_after is not None
                        else 2.0 ** (attempt - 1)
                    )
                    if waited + wait > self._max_wait:
                        raise EmbeddingError(
                            f"voyage embeddings failed: {outcome.reason} (retry wait over the cap)"
                        )
                    self._sleep(wait)
                    waited += wait
                    retries += 1
        return EmbeddingResult(vectors, tokens, len(batches), retries)

    def _post(
        self, client: httpx.Client, batch: list[str], input_type: InputType
    ) -> "_Success | _Failure":
        try:
            response = client.post(
                VOYAGE_URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"model": self.model, "input": batch, "input_type": input_type},
            )
        except httpx.TransportError as exc:
            return _Failure(f"network error {type(exc).__name__}", retryable=True)
        if response.status_code != 200:
            return _Failure(
                f"HTTP {response.status_code}",
                retryable=response.status_code in RETRYABLE_STATUS,
                retry_after=_retry_after(response),
            )
        vectors, tokens = _parse(response, len(batch))
        return _Success(vectors, tokens)


@dataclass(frozen=True)
class _Success:
    vectors: list[list[float]]
    tokens: int


@dataclass(frozen=True)
class _Failure:
    reason: str
    retryable: bool
    retry_after: float | None = None


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "")
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _parse(response: httpx.Response, expected: int) -> tuple[list[list[float]], int]:
    try:
        body = response.json()
        items = sorted(body["data"], key=lambda item: item["index"])
        vectors = [item["embedding"] for item in items]
        tokens = int(body.get("usage", {}).get("total_tokens", 0))
    except (ValueError, KeyError, TypeError) as exc:
        raise EmbeddingError("voyage embeddings failed: unexpected response shape") from exc
    if len(vectors) != expected:
        raise EmbeddingError(
            f"voyage embeddings failed: {len(vectors)} vectors for {expected} texts"
        )
    if any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
        raise EmbeddingError(
            f"voyage embeddings failed: vectors are not {EMBEDDING_DIMENSIONS}-dimensional"
        )
    return vectors, tokens
