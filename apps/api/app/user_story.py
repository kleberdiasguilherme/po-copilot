"""User Story Generator: prompt versionado, schema e parse da resposta.

Os endpoints POST /api/user-story e /api/user-story/stream (app/main.py) sao
quem chama este modulo.
"""

import logging
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_core import from_json

from app.providers.base import Completion, Provider
from app.rag import RetrievedChunk, normalize, quote_in_chunk, source_label
from app.story_context import neutralize

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
# O prompt no ar. O v2_1 ficou fora em 16/12 (o raciocinio do modelo cortou 7
# de 10 geracoes do Sonnet no teto de 3000 tokens) e entrou em 17/12, com o
# raciocinio desligado: 20 de 20 validas (ADR-010,
# docs/evals/2026-12-thinking-disabled.md). O v3 (problema com evidencia
# conferida, F2-S2) entrou em 17/12 pela regra commitada antes da rodada:
# docs/evals/2026-12-story-v3-evidence.md. O v2 e o v2_1 continuam no repo.
PROMPT_NAME = "user_story_v3"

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
        return [_with_confirm(item) for item in items]

    @field_validator("open_questions")
    @classmethod
    def _unmark_questions(cls, items: list[str]) -> list[str]:
        # O espelho da regra acima (revisao de 20/12): pergunta aberta nao e
        # premissa, entao nao leva [confirm] — o modelo as vezes poe.
        return [_without_confirm(item) for item in items]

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


# --- v3 (F2-S2, US-055): problema com evidencia, baseline e fatiamento --------

# O id da "fonte" que e a propria descricao (com o contexto do PO). Os trechos
# dos documentos sao S1, S2... (rag.source_label).
DESCRIPTION_SOURCE_ID = "description"


class EvidenceCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(
        description=f'The id of the cited source passage (e.g. "S1"), or "{DESCRIPTION_SOURCE_ID}"'
    )
    quote: str = Field(description="A short span of words copied verbatim from that source")


ClaimKind = Literal["evidence", "assumption"]


class ProblemClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(description="One short claim about the problem")
    kind: ClaimKind
    citation: EvidenceCitation | None = Field(
        description="Required for evidence; null for an assumption"
    )


class SuccessMetricV3(SuccessMetricV21):
    baseline: str | None = Field(description="Today's value when a fact states it, otherwise null")


class SplitSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="Short title of the smaller story")
    reason: str = Field(description="Why it stands on its own, in one sentence")
    # Vira botao no painel "What to do next": preenche o campo de descricao.
    description: str = Field(
        description="One or two sentences the PO can paste as a new problem description"
    )


class SizeWarningV3(SizeWarning):
    split_suggestion: list[SplitSuggestion] = Field(
        description="When too_big, 2 or 3 smaller stories; empty when too_big is false"
    )


def _with_confirm(text: str) -> str:
    """O texto com o marcador [confirm] no comeco, uma vez so."""
    text = text.strip()
    if text.lower().startswith(CONFIRM_MARKER):
        text = text[len(CONFIRM_MARKER) :].strip()
    return f"{CONFIRM_MARKER} {text}"


def _without_confirm(text: str) -> str:
    """O texto sem o marcador [confirm] no comeco (pergunta aberta)."""
    text = text.strip()
    while text.lower().startswith(CONFIRM_MARKER):
        text = text[len(CONFIRM_MARKER) :].strip()
    return text


# Classe nova, e nao subclasse do v2.1: a ordem das chaves e a ordem em que o
# modelo escreve, e o problema com evidencia precisa vir antes das premissas e
# dos criterios (num subclasse, o campo novo iria para o fim).
class UserStoryV3(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    as_a: str = Field(description='The role, without the leading "As a"')
    i_want: str = Field(description='The capability, without the leading "I want"')
    so_that: str = Field(description='The benefit, without the leading "so that"')
    problem_and_evidence: list[ProblemClaim] = Field(
        description="2 to 5 claims that explain the problem, each evidence or assumption"
    )
    assumptions: list[str] = Field(
        description=(
            "Every statement the story relies on that no fact gave "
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
    success_metric: SuccessMetricV3
    size_warning: SizeWarningV3

    @field_validator("assumptions")
    @classmethod
    def _mark_assumptions(cls, items: list[str]) -> list[str]:
        return [_with_confirm(item) for item in items]

    @field_validator("open_questions")
    @classmethod
    def _unmark_questions(cls, items: list[str]) -> list[str]:
        return [_without_confirm(item) for item in items]

    @property
    def statement(self) -> str:
        return f"As a {self.as_a}, I want {self.i_want}, so that {self.so_that}"


# O prompt e o schema andam juntos: o nome do arquivo do prompt escolhe a classe
# que valida a resposta.
STORY_MODELS: dict[str, type[UserStory] | type[UserStoryV3]] = {
    "user_story_v2": UserStory,
    "user_story_v2_1": UserStoryV21,
    "user_story_v3": UserStoryV3,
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


# Qualquer versao no ar: as do v2 tem `assumptions` e as listas iguais; so o v3
# tem o problema com evidencia.
AnyUserStory = UserStory | UserStoryV3


# --- Conferencia da evidencia (v3) -------------------------------------------
# A mesma regra da F1 (rag.verify): a citacao precisa existir, palavra por
# palavra, na fonte citada. A que nao confere vira premissa, nunca evidencia.


@dataclass(frozen=True)
class EvidenceBase:
    """O que uma afirmacao do v3 pode citar."""

    # A descricao e os valores do contexto do PO: a fonte "description".
    facts: str
    # Os trechos que foram ao modelo, na ordem dos ids S1, S2...
    passages: list[RetrievedChunk] = field(default_factory=list)


@dataclass(frozen=True)
class EvidenceCheck:
    """Contagens para o log e para o relatorio de eval. Sem texto."""

    evidence: int
    from_sources: int
    assumptions: int
    downgraded: int

    def log(self) -> str:
        return (
            f"evidence={self.evidence} from_sources={self.from_sources} "
            f"assumption_claims={self.assumptions} downgraded={self.downgraded}"
        )


def _quote_in_facts(quote: str, facts: str) -> bool:
    # O modelo leu a descricao com as tags da moldura neutralizadas.
    return quote_in_chunk(quote, facts) or quote_in_chunk(quote, neutralize(facts))


def _assumption_key(text: str) -> str:
    return normalize(_with_confirm(text)).lower()


def verify_evidence(story: UserStoryV3, base: EvidenceBase) -> tuple[UserStoryV3, EvidenceCheck]:
    """Confere cada afirmacao do problema contra a fonte citada.

    - evidencia cuja citacao confere: fica, com a citacao aparada;
    - evidencia sem citacao, com fonte que nao existe ou com citacao que nao
      confere: vira premissa `[confirm]`, sem citacao;
    - premissa: sem citacao, com `[confirm]`.

    Toda premissa do problema tambem fica em `assumptions` (sem repetir), para
    a contagem "confirm the N assumptions" da tela valer.
    """
    by_label = {source_label(i): chunk for i, chunk in enumerate(base.passages)}
    claims: list[ProblemClaim] = []
    evidence = from_sources = downgraded = 0
    for item in story.problem_and_evidence:
        citation = item.citation
        if item.kind == "evidence" and citation is not None:
            source_id = citation.source_id.strip()
            if source_id.lower() == DESCRIPTION_SOURCE_ID:
                ok = _quote_in_facts(citation.quote, base.facts)
                source_id = DESCRIPTION_SOURCE_ID
            else:
                chunk = by_label.get(source_id.upper())
                ok = chunk is not None and quote_in_chunk(citation.quote, chunk.text)
                source_id = source_id.upper()
            if ok:
                evidence += 1
                from_sources += source_id != DESCRIPTION_SOURCE_ID
                claims.append(
                    ProblemClaim(
                        claim=item.claim.strip(),
                        kind="evidence",
                        citation=EvidenceCitation(
                            source_id=source_id, quote=citation.quote.strip()
                        ),
                    )
                )
                continue
        if item.kind == "evidence":
            downgraded += 1
        claims.append(
            ProblemClaim(claim=_with_confirm(item.claim), kind="assumption", citation=None)
        )

    assumptions = list(story.assumptions)
    known = {_assumption_key(a) for a in assumptions}
    for claim in claims:
        if claim.kind == "assumption" and _assumption_key(claim.claim) not in known:
            known.add(_assumption_key(claim.claim))
            assumptions.append(claim.claim)

    checked = story.model_copy(update={"problem_and_evidence": claims, "assumptions": assumptions})
    return checked, EvidenceCheck(
        evidence=evidence,
        from_sources=from_sources,
        assumptions=len(claims) - evidence,
        downgraded=downgraded,
    )


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str


@dataclass(frozen=True)
class UserStoryGeneration:
    story: AnyUserStory
    prompt_version: str
    completion: Completion
    # Liga o voto de feedback (US-042) a linha de log desta geracao: tokens,
    # latencia e modelo, sem guardar o texto em lugar nenhum.
    generation_id: str
    # So no v3: o resultado da conferencia das citacoes.
    evidence_check: EvidenceCheck | None = None


def load_prompt(name: str = PROMPT_NAME) -> Prompt:
    """Le o prompt do disco em runtime. O nome do arquivo e a versao."""
    return Prompt(version=name, text=(PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8"))


def schema_for(prompt_version: str) -> dict[str, Any]:
    """O schema de saida que acompanha a versao do prompt."""
    return STORY_SCHEMAS[prompt_version]


def parse_user_story(text: str, prompt_version: str = PROMPT_NAME) -> AnyUserStory:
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
    provider: Provider,
    prompt: Prompt | None = None,
    *,
    mode: GenerationMode = "demo",
    context_log: str = "",
    evidence: EvidenceBase | None = None,
) -> UserStoryGeneration:
    """Gera uma user story a partir da descricao do problema.

    `description` e a mensagem inteira ao modelo: a descricao pura, ou a
    montada com o contexto e as fontes (story_context.build_user_message).
    `context_log` so resume o contexto para o log, sem valores. `evidence` e o
    que as citacoes do v3 podem citar; sem ele, so a propria mensagem."""
    prompt = prompt or load_prompt()
    completion = provider.complete(
        system=prompt.text,
        messages=[{"role": "user", "content": description}],
        output_schema=schema_for(prompt.version),
    )
    return _finish(
        completion,
        prompt,
        streamed=False,
        mode=mode,
        context_log=context_log,
        evidence=evidence or EvidenceBase(facts=description),
    )


def stream_user_story(
    description: str,
    provider: Provider,
    prompt: Prompt | None = None,
    *,
    interval: float = SNAPSHOT_INTERVAL_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    mode: GenerationMode = "demo",
    context_log: str = "",
    evidence: EvidenceBase | None = None,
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
        _finish(
            completion,
            prompt,
            streamed=True,
            mode=mode,
            context_log=context_log,
            evidence=evidence or EvidenceBase(facts=description),
        )
    )


def _finish(
    completion: Completion,
    prompt: Prompt,
    *,
    streamed: bool,
    mode: GenerationMode,
    context_log: str = "",
    evidence: EvidenceBase,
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

    story = parse_user_story(completion.text, prompt.version)
    check: EvidenceCheck | None = None
    if isinstance(story, UserStoryV3):
        story, check = verify_evidence(story, evidence)
        logger.info("user_story evidence generation_id=%s %s", generation_id, check.log())

    return UserStoryGeneration(
        story=story,
        prompt_version=prompt.version,
        completion=completion,
        generation_id=generation_id,
        evidence_check=check,
    )
