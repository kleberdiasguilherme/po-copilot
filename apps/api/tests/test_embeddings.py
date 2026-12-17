"""Embeddings da Voyage em lote, com retry (US-050). Escritos antes do codigo.

A Voyage e simulada por um transporte falso do httpx: o cliente real monta a
requisicao, e nada sai para a rede. A CI nunca chama a Voyage.
"""

from typing import Any

import httpx
import pytest

from app.embeddings import (
    EMBEDDING_DIMENSIONS,
    EmbeddingError,
    VoyageEmbedder,
    estimated_cost_usd,
)
from tests.voyage_fake import KEY, FakeVoyage, fake_embedder


@pytest.fixture
def voyage() -> FakeVoyage:
    return FakeVoyage()


def embedder(voyage: FakeVoyage, sleeps: list[float], **kwargs: Any) -> VoyageEmbedder:
    return fake_embedder(voyage, sleeps, **kwargs)


def test_sends_documents_to_voyage_4_lite_with_the_key_in_the_header(voyage: FakeVoyage) -> None:
    result = embedder(voyage, []).embed(["a" * 40, "b" * 80], input_type="document")

    assert voyage.requests == [
        {"model": "voyage-4-lite", "input": ["a" * 40, "b" * 80], "input_type": "document"}
    ]
    assert voyage.headers[0]["authorization"] == f"Bearer {KEY}"
    assert len(result.vectors) == 2
    assert all(len(v) == EMBEDDING_DIMENSIONS for v in result.vectors)
    # Na ordem da entrada, mesmo com a resposta fora de ordem.
    assert result.vectors[0][0] == 1.0
    assert result.vectors[1][0] == 2.0
    assert result.tokens == 30
    assert result.batches == 1
    assert result.retries == 0


def test_splits_into_batches_by_estimated_tokens(voyage: FakeVoyage) -> None:
    texts = [f"{i:04d}" + "x" * 3996 for i in range(5)]  # ~1000 tokens cada

    result = embedder(voyage, [], batch_max_tokens=2500).embed(texts, input_type="document")

    assert [len(r["input"]) for r in voyage.requests] == [2, 2, 1]
    assert result.batches == 3
    assert [v[0] for v in result.vectors] == [1.0, 2.0, 1.0, 2.0, 1.0]
    assert sum(len(r["input"]) for r in voyage.requests) == 5


def test_a_single_text_above_the_budget_still_goes_alone(voyage: FakeVoyage) -> None:
    embedder(voyage, [], batch_max_tokens=10).embed(["x" * 400, "y"], input_type="document")

    assert [len(r["input"]) for r in voyage.requests] == [1, 1]


def test_retries_429_honoring_retry_after(voyage: FakeVoyage) -> None:
    voyage.failures = [(429, {"retry-after": "7"})]
    sleeps: list[float] = []

    result = embedder(voyage, sleeps).embed(["hello world"], input_type="document")

    assert sleeps == [7.0]
    assert result.retries == 1
    assert len(voyage.requests) == 2


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_retries_with_exponential_backoff_without_retry_after(
    voyage: FakeVoyage, status: int
) -> None:
    voyage.failures = [(status, {}), (status, {})]
    sleeps: list[float] = []

    result = embedder(voyage, sleeps).embed(["hello"], input_type="document")

    assert sleeps == [1.0, 2.0]
    assert result.retries == 2


def test_gives_up_after_the_last_attempt_without_leaking_the_error_body(
    voyage: FakeVoyage,
) -> None:
    voyage.failures = [(503, {})] * 10
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError) as info:
        embedder(voyage, sleeps, max_attempts=3).embed(["hello"], input_type="document")

    assert len(voyage.requests) == 3
    assert KEY not in str(info.value)
    assert "503" in str(info.value)


def test_retry_after_longer_than_the_cap_is_not_waited(voyage: FakeVoyage) -> None:
    voyage.failures = [(429, {"retry-after": "3600"})]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError, match="429"):
        embedder(voyage, sleeps, max_wait_seconds=60).embed(["hello"], input_type="document")

    assert sleeps == []


@pytest.mark.parametrize("status", [400, 401, 402, 403])
def test_account_and_request_errors_are_not_retried(voyage: FakeVoyage, status: int) -> None:
    voyage.failures = [(status, {})]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError, match=str(status)):
        embedder(voyage, sleeps).embed(["hello"], input_type="document")

    assert len(voyage.requests) == 1
    assert sleeps == []


def test_network_errors_are_retried() -> None:
    calls: list[int] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("boom", request=request)
        return FakeVoyage()(request)

    sleeps: list[float] = []
    result = VoyageEmbedder(KEY, transport=httpx.MockTransport(flaky), sleep=sleeps.append).embed(
        ["hello"], input_type="document"
    )

    assert len(calls) == 2
    assert result.retries == 1


def test_wrong_vector_size_is_an_error(voyage: FakeVoyage) -> None:
    voyage.dimensions = 512

    with pytest.raises(EmbeddingError, match="1024"):
        embedder(voyage, []).embed(["hello"], input_type="document")


def test_empty_input_makes_no_call(voyage: FakeVoyage) -> None:
    result = embedder(voyage, []).embed([], input_type="document")

    assert voyage.requests == []
    assert result.vectors == []


def test_estimated_cost_uses_the_voyage_4_lite_price() -> None:
    # US$0,02 por milhao de tokens (pagina de precos da Voyage, 17/12/2026).
    assert estimated_cost_usd(1_000_000) == pytest.approx(0.02)
    assert estimated_cost_usd(25_000) == pytest.approx(0.0005)
