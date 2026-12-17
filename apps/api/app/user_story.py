"""User Story Generator: prompt versionado, schema e parse da resposta.

Os endpoints POST /api/user-story e /api/user-story/stream (app/main.py) sao
quem chama este modulo.
"""

import logging
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_core import from_json

from app.providers.anthropic_provider import AnthropicProvider, Completion

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
# O prompt no ar. O v2_1 ficou fora em 16/12 (o raciocinio do modelo cortou 7
# de 10 geracoes do Sonnet no teto de 3000 tokens) e entrou em 17/12, com o
# raciocinio desligado: 20 de 20 validas (ADR-010,
# docs/evals/2026-12-thinking-disabled.md). O v2 continua no repo.
PROMPT_NAME = "user_story_v2_1"

# Quem paga a geracao: o credito do projeto (demo) ou a chave do visitante
# ("Traga sua IA", ADR-009). Vai para o log de cada geracao.
GenerationMode = Literal["demo", "byok"]

# O marcador de toda premissa: o que nao veio da descricao precisa de alguem
# que confirme antes de virar requisito (ADR-008).
CONFIRM_MARKER = "[confirm]"


# Docstrings dos modelos viram descricao no schema enviado ao modelo, por isso
# as notas para quem le o codigo ficam em comentarios, e as descricoes em ingles.


# Um cenario Gherkin. Cada passo e uma lista para comportar os "And".
class AcceptanceCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str = Field(description="Short scenario name")
    given: list[str] = Field(min_length=1, description="Given steps, without the keyword")
    when: list[str] = Field(min_length=1, description="When steps, without the keyword")
    then: list[str] = Field(min_length=1, description="Then steps, without the keyword")


class SuccessMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str = Field(description="What changes for the user when this story works")
    how_to_measure: str = Field(description="How the team would observe or count it")


# Sinal de story grande demais; o fatiamento detalhado e da F2.
class SizeWarning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    too_big: bool = Field(description="True when the story should be split before a sprint")
    reason: str = Field(description="Why it is too big; empty string when too_big is false")


# O formato que o modelo precisa devolver. As tres partes do "As a X, I want Y,
# so that Z" sao campos separados: o schema garante que nenhuma falta, em vez de
# um regex sobre uma frase.
#
# v2 (ADR-008): `assumptions` vem logo depois da frase, antes dos criterios — a
# ordem das chaves e a ordem em que o modelo escreve, entao ele decide o que e
# premissa antes de escrever o que e requisito.
class UserStory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    as_a: str = Field(description='The role, without the leading "As a"')
    i_want: str = Field(description='The capability, without the leading "I want"')
    so_that: str = Field(description='The benefit, without the leading "so that"')
    assumptions: list[str] = Field(
        description=(
            "Every statement the story relies on that the description did not give "
            f"(SLA, platform, channel, analytics, history...), each starting with {CONFIRM_MARKER}"
        )
    )
    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=3, max_length=5)
    definition_of_done: list[str] = Field(min_length=1)
    edge_cases: list[str]
    open_questions: list[str] = Field(
        description="Questions the PO must answer before the story is ready"
    )
    out_of_scope: list[str] = Field(description="What this story deliberately does not cover")
    success_metric: SuccessMetric
    size_warning: SizeWarning

    @field_validator("assumptions")
    @classmethod
    def _mark_assumptions(cls, items: list[str]) -> list[str]:
        # O marcador e a regra, nao um pedido: se o modelo esquece, o parse poe.
        # Recusar a story inteira por isso seria um 502 por um detalhe que da
        # para corrigir sem ambiguidade.
        marked = []
        for item in items:
            text = item.strip()
            if text.lower().startswith(CONFIRM_MARKER):
                text = text[len(CONFIRM_MARKER) :].strip()
            marked.append(f"{CONFIRM_MARKER} {text}")
        return marked

    @property
    def statement(self) -> str:
        return f"As a {self.as_a}, I want {self.i_want}, so that {self.so_that}"


# v2.1 (Correcoes pedidas de 16/12): a meta numerica da metrica e os recortes
# do aviso de tamanho. Classes proprias, e nao campos novos no v2: o v2 continua
# no ar exatamente como foi medido na F0, e o v2.1 so entra quando passar na
# mini-eval (docs/evals/2026-12-haiku55-vs-sonnet5.md — com o teto de 3000
# tokens, o Sonnet foi cortado em 7 de 10).
class SuccessMetricV21(SuccessMetric):
    metric: str = Field(
        description=(
            "What changes for the user, with a numeric target and a time frame; "
            f"values the description did not give are marked {CONFIRM_MARKER}"
        )
    )


class SizeWarningV21(SizeWarning):
    # Viram botoes no painel "What to do next" da tela, que preenchem o campo de
    # descricao com um deles.
    suggested_splits: list[str] = Field(
        description=(
            "When too_big, 2 or 3 smaller problem descriptions, one per independent "
            "capability; empty when too_big is false"
        )
    )


class UserStoryV21(UserStory):
    success_metric: SuccessMetricV21
    size_warning: SizeWarningV21


# O prompt e o schema andam juntos: o nome do arquivo do prompt escolhe a classe
# que valida a resposta.
STORY_MODELS: dict[str, type[UserStory]] = {
    "user_story_v2": UserStory,
    "user_story_v2_1": UserStoryV21,
}

# Calculados uma vez: o schema e o mesmo em toda chamada. Restricoes que a API
# nao aceita (min/max de itens) viram texto na descricao, e o Pydantic as
# confere no parse.
STORY_SCHEMAS: dict[str, dict[str, Any]] = {
    version: transform_schema(model) for version, model in STORY_MODELS.items()
}
USER_STORY_SCHEMA = STORY_SCHEMAS["user_story_v2"]


class InvalidUserStoryError(Exception):
    """A resposta do modelo nao valida contra o schema de UserStory."""


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str


@dataclass(frozen=True)
class UserStoryGeneration:
    story: UserStory
    prompt_version: str
    completion: Completion
    # Liga o voto de feedback (US-042) a linha de log desta geracao: tokens,
    # latencia e modelo, sem guardar o texto em lugar nenhum.
    generation_id: str


def load_prompt(name: str = PROMPT_NAME) -> Prompt:
    """Le o prompt do disco em runtime. O nome do arquivo e a versao."""
    return Prompt(version=name, text=(PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8"))


def schema_for(prompt_version: str) -> dict[str, Any]:
    """O schema de saida que acompanha a versao do prompt."""
    return STORY_SCHEMAS[prompt_version]


def parse_user_story(text: str, prompt_version: str = PROMPT_NAME) -> UserStory:
    """Valida o JSON da resposta contra o schema da versao do prompt."""
    try:
        return STORY_MODELS[prompt_version].model_validate_json(text)
    except ValidationError as exc:
        raise InvalidUserStoryError(str(exc)) from exc


# Intervalo minimo entre dois snapshots parciais no streaming. Um snapshot por
# trecho de texto seriam centenas de mensagens com o objeto inteiro; a cada
# ~100 ms a tela ainda parece continua (ADR-006).
SNAPSHOT_INTERVAL_SECONDS = 0.1


@dataclass(frozen=True)
class PartialUserStory:
    """O objeto ate onde o JSON chegou. Provisorio: ainda nao validado."""

    data: dict[str, Any]


@dataclass(frozen=True)
class CompletedUserStory:
    """Fim do stream: a story validada, que substitui o parcial."""

    generation: UserStoryGeneration


def parse_partial_user_story(text: str) -> dict[str, Any] | None:
    """Le um JSON incompleto e devolve o que ja da para mostrar.

    Strings abertas entram como estao ("trailing-strings"), para o texto crescer
    na tela em vez de esperar a aspa final. Chaves e valores pela metade ficam de
    fora. Devolve None quando ainda nao ha objeto nenhum.
    """
    try:
        value = from_json(text, allow_partial="trailing-strings")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def generate_user_story(
    description: str,
    provider: AnthropicProvider,
    prompt: Prompt | None = None,
    *,
    mode: GenerationMode = "demo",
    context_log: str = "",
) -> UserStoryGeneration:
    """Gera uma user story a partir da descricao do problema.

    `description` e a mensagem inteira ao modelo: a descricao pura, ou a
    montada com o contexto e as fontes (story_context.build_user_message).
    `context_log` so resume o contexto para o log, sem valores."""
    prompt = prompt or load_prompt()
    completion = provider.complete(
        system=prompt.text,
        messages=[{"role": "user", "content": description}],
        output_schema=schema_for(prompt.version),
    )
    return _finish(completion, prompt, streamed=False, mode=mode, context_log=context_log)


def stream_user_story(
    description: str,
    provider: AnthropicProvider,
    prompt: Prompt | None = None,
    *,
    interval: float = SNAPSHOT_INTERVAL_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    mode: GenerationMode = "demo",
    context_log: str = "",
) -> Iterator[PartialUserStory | CompletedUserStory]:
    """Gera a user story em streaming.

    Produz snapshots parciais no maximo a cada `interval` segundos e termina com
    a story validada. Se a validacao falhar, levanta InvalidUserStoryError depois
    do ultimo parcial: quem esta na tela ve tudo o que chegou, e o erro.
    """
    prompt = prompt or load_prompt()
    text = ""
    sent: dict[str, Any] | None = None
    last_sent_at = float("-inf")

    for chunk in provider.stream(
        system=prompt.text,
        messages=[{"role": "user", "content": description}],
        output_schema=schema_for(prompt.version),
    ):
        if isinstance(chunk, Completion):
            completion = chunk
            break
        text += chunk
        # O trecho que chega antes do intervalo fecha nao se perde: entra no
        # proximo snapshot, ou no ultimo, logo abaixo.
        if clock() - last_sent_at < interval:
            continue
        snapshot = parse_partial_user_story(text)
        if snapshot and snapshot != sent:
            sent, last_sent_at = snapshot, clock()
            yield PartialUserStory(snapshot)
    else:
        raise RuntimeError("provider stream ended without a Completion")

    final = parse_partial_user_story(completion.text)
    if final and final != sent:
        yield PartialUserStory(final)

    yield CompletedUserStory(
        _finish(completion, prompt, streamed=True, mode=mode, context_log=context_log)
    )


def _finish(
    completion: Completion,
    prompt: Prompt,
    *,
    streamed: bool,
    mode: GenerationMode,
    context_log: str = "",
) -> UserStoryGeneration:
    """Loga os metadados e valida a resposta — igual com e sem streaming.

    `mode` separa no log o que o credito do projeto pagou (demo) do que a chave
    do visitante pagou (byok). A chave em si nunca entra aqui.
    """
    generation_id = uuid.uuid4().hex
    logger.info(
        "user_story generated generation_id=%s mode=%s prompt=%s model=%s input_tokens=%d "
        "output_tokens=%d latency_ms=%d first_token_ms=%s stream=%s %s",
        generation_id,
        mode,
        prompt.version,
        completion.model,
        completion.input_tokens,
        completion.output_tokens,
        completion.latency_ms,
        completion.first_token_ms,
        streamed,
        context_log or "context_fields=none language=default sources=none",
    )

    # Com recusa ou corte por max_tokens, o JSON pode vir fora do schema ou
    # incompleto; o motivo real e mais util que o erro de validacao.
    if completion.stop_reason in ("refusal", "max_tokens"):
        raise InvalidUserStoryError(
            f"generation stopped early: stop_reason={completion.stop_reason}"
        )

    return UserStoryGeneration(
        story=parse_user_story(completion.text, prompt.version),
        prompt_version=prompt.version,
        completion=completion,
        generation_id=generation_id,
    )
