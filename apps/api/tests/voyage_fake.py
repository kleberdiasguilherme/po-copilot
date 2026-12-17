"""Uma Voyage falsa para os testes: nada sai para a rede, e a CI nunca chama a
Voyage de verdade (ADR-001)."""

import json
from collections.abc import Callable
from typing import Any

import httpx

from app.embeddings import EMBEDDING_DIMENSIONS, VoyageEmbedder

KEY = "pa-test-key-123"


class FakeVoyage:
    """Responde como a API de embeddings da Voyage e guarda o que recebeu."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        # Respostas programadas antes da de sucesso: (status, headers).
        self.failures: list[tuple[int, dict[str, str]]] = []
        self.dimensions = EMBEDDING_DIMENSIONS
        # Opcional: o vetor de cada texto. Sem isto, todo vetor aponta para o
        # mesmo lado (o que basta para a ingestao, nao para a busca).
        self.embed: Callable[[str], list[float]] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        self.headers.append(request.headers)
        if self.failures:
            status, headers = self.failures.pop(0)
            return httpx.Response(status, headers=headers, json={"detail": f"error with {KEY}"})
        texts = body["input"]
        data = [
            {
                "object": "embedding",
                "index": i,
                "embedding": self.embed(text) if self.embed else [float(i + 1)] * self.dimensions,
            }
            for i, text in enumerate(texts)
        ]
        # Fora de ordem de proposito: o cliente ordena pelo index.
        data.reverse()
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": data,
                "model": body["model"],
                "usage": {"total_tokens": sum(len(t) // 4 for t in texts)},
            },
        )

    @property
    def texts(self) -> list[str]:
        return [t for r in self.requests for t in r["input"]]


TOPICS = ("refund", "pricing", "login", "export")


def topic_vector(text: str) -> list[float]:
    """Um vetor por assunto: textos do mesmo assunto ficam proximos (cosseno
    ~1), de assuntos diferentes ficam longe (~0). Uma componente pequena fixa
    evita o vetor nulo."""
    lowered = text.lower()
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for i, topic in enumerate(TOPICS):
        if topic in lowered:
            vector[i] = 1.0
    vector[-1] = 0.05
    return vector


def fake_embedder(
    voyage: FakeVoyage, sleeps: list[float] | None = None, **kwargs: Any
) -> VoyageEmbedder:
    return VoyageEmbedder(
        KEY,
        transport=httpx.MockTransport(voyage),
        sleep=(sleeps if sleeps is not None else []).append,
        **kwargs,
    )
