"""Toda chamada ao modelo sai deste arquivo.

E a forma minima da interface Provider do ADR-000: uma classe, dois metodos —
`complete` e `stream`, a mesma chamada com e sem streaming. Trocar ou acrescentar
provedor depois significa escrever outra classe com os mesmos metodos, sem cacar
chamadas ao SDK espalhadas pelo codigo.
"""

import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import anthropic
from anthropic.types import MessageParam

from app.config import settings

# O teto de saida e o que limita quanto uma geracao custa (ADR-007): a 3000
# tokens, o pior caso no Sonnet 5 e ~US$0,033, contra ~US$0,16 a 16000. Uma
# story tipica usa ~1000 tokens de saida e uma de 5 cenarios ~1700; o raciocinio
# adaptativo do modelo conta no mesmo teto, dai a folga. O mesmo teto vale para
# `stream`, para as duas saidas serem iguais.
DEFAULT_MAX_TOKENS = 3000


# US$ por milhao de tokens (entrada, saida), os mesmos das mini-evals da F0B
# (scripts/mini_eval_demo_model.py). So para estimar o custo no log.
PRICES_PER_MILLION_USD = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5": (2.0, 10.0),
}


def estimated_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """O custo estimado de uma chamada, ou None se o modelo nao tem preco aqui.

    A resposta da API traz o id com data as vezes (claude-haiku-5-5-2026...):
    vale o prefixo.
    """
    for name, (price_in, price_out) in PRICES_PER_MILLION_USD.items():
        if model == name or model.startswith(f"{name}-"):
            return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
    return None


@dataclass(frozen=True)
class Completion:
    """O texto da resposta e os metadados da chamada.

    Os metadados alimentam o dashboard de custos do M3 (US-018): coletar agora
    custa quase nada, reconstruir depois e impossivel.
    """

    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    stop_reason: str | None
    # Do inicio da chamada ate o primeiro trecho de texto do modelo: conexao com
    # a API mais o tempo ate o primeiro token. So existe com streaming; sem ele
    # a resposta chega inteira, e o unico tempo e `latency_ms`.
    first_token_ms: int | None = None


class AnthropicProvider:
    """Encapsula o cliente da Anthropic."""

    def __init__(self, client: anthropic.Anthropic | None = None, model: str | None = None):
        self._client = client or anthropic.Anthropic(api_key=settings.anthropic_api_key or None)
        self.model = model or settings.demo_model

    @classmethod
    def for_user_key(cls, api_key: str, model: str) -> "AnthropicProvider":
        """Um provider novo com a chave do visitante ("Traga sua IA", ADR-009).

        Um por requisicao, e nunca o do servidor em cache: a chave vive so
        enquanto a requisicao dura. Passada explicita, o SDK nao cai na
        ANTHROPIC_API_KEY do ambiente, que e a do projeto.
        """
        return cls(client=anthropic.Anthropic(api_key=api_key), model=model)

    def complete(
        self,
        system: str,
        messages: list[MessageParam],
        *,
        output_schema: dict[str, Any] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> Completion:
        """Envia uma conversa ao modelo e devolve o texto com os metadados.

        Com `output_schema`, a resposta sai restrita a esse JSON schema
        (structured outputs): o modelo nao consegue gerar JSON fora dele.
        """
        started = time.perf_counter()
        response = self._client.messages.create(
            **self._params(system, messages, output_schema, max_tokens)
        )
        return _completion(response, started)

    def stream(
        self,
        system: str,
        messages: list[MessageParam],
        *,
        output_schema: dict[str, Any] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> Iterator[str | Completion]:
        """A mesma chamada de `complete`, entregue aos pedacos.

        Produz cada trecho de texto (`str`) conforme chega e, por ultimo, um
        `Completion` com o texto inteiro e os metadados — os mesmos de `complete`,
        para o streaming nao apagar tokens e latencia do dashboard de custos.

        Fechar o gerador antes do fim (o cliente desconectou) fecha a conexao com
        a API, e o modelo para de gerar tokens que ninguem vai ler.
        """
        started = time.perf_counter()
        first_token_at: float | None = None
        with self._client.messages.stream(
            **self._params(system, messages, output_schema, max_tokens)
        ) as stream:
            for text in stream.text_stream:
                # Medido quando o trecho chega, antes de entrega-lo: o tempo que
                # quem consome leva com ele nao entra na conta.
                if first_token_at is None:
                    first_token_at = time.perf_counter()
                yield text
            response = stream.get_final_message()
        yield _completion(response, started, first_token_at)

    def _params(
        self,
        system: str,
        messages: list[MessageParam],
        output_schema: dict[str, Any] | None,
        max_tokens: int,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            # Sem isto o modelo raciocina por conta propria, e o raciocinio
            # come o max_tokens antes de a story terminar (ADR-010).
            "thinking": {"type": settings.generation_thinking},
        }
        if output_schema is not None:
            params["output_config"] = {"format": {"type": "json_schema", "schema": output_schema}}
        return params


def _completion(response: Any, started: float, first_token_at: float | None = None) -> Completion:
    """Monta o Completion a partir da mensagem final, com ou sem streaming."""
    return Completion(
        text="".join(block.text for block in response.content if block.type == "text"),
        model=response.model,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        latency_ms=round((time.perf_counter() - started) * 1000),
        stop_reason=response.stop_reason,
        first_token_ms=(
            None if first_token_at is None else round((first_token_at - started) * 1000)
        ),
    )
