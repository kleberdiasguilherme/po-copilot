"""Refinamento dirigido de uma secao da story (US-057).

O visitante escolhe uma acao e a secao alvo. Ao modelo vai **so o resumo da
story e a secao alvo** (mais as premissas, quando a acao precisa delas), e nao
a story inteira: e mais barato, e as outras secoes nao tem como mudar.

A resposta e um `patch`: os campos da story que a acao troca. Quem decide se o
patch entra e a tela: uma secao editada pelo usuario so e trocada se ele
confirmar (US-056, edits.ts protectEdits; o mesmo de stories.protect_edits).
"""

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.providers.anthropic_provider import estimated_cost_usd
from app.providers.base import Completion, Provider
from app.stories import MAX_STORY_JSON_BYTES, EditableSection, StoredStory, _json_bytes
from app.user_story import (
    CONFIRM_MARKER,
    PROMPTS_DIR,
    AcceptanceCriterion,
    GenerationMode,
    SplitSuggestion,
    _with_confirm,
)

logger = logging.getLogger(__name__)

# v2 (F2-S5): sem a saida "devolva como esta" do v1, metas claras por acao, e
# add_questions pede so as perguntas novas (o codigo junta as existentes).
# Medido em docs/evals/2026-12-story-refine-v2.md.
PROMPT_NAME = "user_story_refine_v2"

# No maximo 3 perguntas novas por pedido (a instrucao pede de 1 a 3).
MAX_NEW_QUESTIONS = 3

# Um refinamento e uma secao: bem menos que uma story inteira (~1000-1700
# tokens de saida). O teto limita o custo de uma chamada (ADR-007).
REFINE_MAX_TOKENS = 1500

RefineAction = Literal["shorten", "split", "remove_assumptions", "add_questions", "criteria_only"]

# As secoes que cada acao aceita. "split" parte da story (o "As a / I want") e
# devolve o fatiamento; "add_questions" e "criteria_only" so tem uma secao.
ACTION_SECTIONS: dict[str, tuple[str, ...]] = {
    "shorten": (
        "story",
        "assumptions",
        "acceptance_criteria",
        "definition_of_done",
        "edge_cases",
        "open_questions",
        "out_of_scope",
        "success_metric",
    ),
    "split": ("story",),
    "remove_assumptions": (
        "story",
        "acceptance_criteria",
        "definition_of_done",
        "edge_cases",
        "success_metric",
    ),
    "add_questions": ("open_questions",),
    "criteria_only": ("acceptance_criteria",),
}

# As acoes que precisam ver as premissas: tirar a dependencia delas, ou
# escrever criterios sem transformar premissa em requisito.
NEEDS_ASSUMPTIONS = ("remove_assumptions", "criteria_only", "add_questions")

# O que o modelo le como instrucao da acao. Em ingles, como o prompt.
ACTION_INSTRUCTIONS: dict[str, str] = {
    "shorten": (
        "Rewrite the section to at most about 70% of its current length in characters: "
        "merge items that overlap, cut filler words and anything that only repeats the story "
        "summary, keep the same meaning. Do not add anything new. The same text back is a "
        "failed answer."
    ),
    "split": (
        "The story is too big for one sprint. Split it into 2 or 3 smaller stories, one per "
        "independent capability, as split suggestions."
    ),
    "remove_assumptions": (
        "Rewrite the section so that no item states as a requirement anything that is only in "
        "the assumptions block. Go through every item: if it holds only when an assumption is "
        "true, generalise it so it holds either way, or delete it. Keep everything else. If "
        "any item depended on an assumption, the same text back is a failed answer."
    ),
    "add_questions": (
        "Write 1 to 3 NEW questions that the PO must answer before the story is ready, "
        "especially about the listed assumptions. Return only the new questions: the existing "
        "ones are shown so you do not repeat or rephrase them, and the system keeps them. "
        "No generic questions."
    ),
    "criteria_only": (
        "Write the acceptance criteria again from the story summary: 3 to 5 Gherkin scenarios, "
        "the main success path first, then the most important alternative or failure paths. "
        "No step may state as a requirement anything that is only in the assumptions block, "
        "and no step contains [confirm]."
    ),
}

SECTION_LABELS: dict[str, str] = {
    "story": "story statement",
    "assumptions": "assumptions",
    "acceptance_criteria": "acceptance criteria",
    "definition_of_done": "definition of done",
    "edge_cases": "edge cases",
    "open_questions": "open questions",
    "out_of_scope": "out of scope",
    "success_metric": "success metric",
}


class RefineRequest(BaseModel):
    """O corpo do POST /api/user-story/refine.

    A story vai inteira (a tela a tem), mas o modelo so recebe o resumo e a
    secao: quem monta a mensagem e o servidor (refine_message), e um teste
    confere que as outras secoes nao vao.
    """

    model_config = ConfigDict(extra="forbid")

    action: RefineAction
    section: EditableSection
    story: StoredStory

    @model_validator(mode="after")
    def _section_fits_the_action(self) -> "RefineRequest":
        allowed = ACTION_SECTIONS[self.action]
        if self.section not in allowed:
            raise ValueError(f"{self.action} works on: {', '.join(allowed)}")
        if _json_bytes(self.story.model_dump()) > MAX_STORY_JSON_BYTES:
            raise ValueError(f"story is larger than {MAX_STORY_JSON_BYTES} bytes")
        return self


# --- O que o modelo devolve, por secao ------------------------------------
# Docstrings viram descricao no schema: as notas ficam em comentarios.


class RefinedStory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    as_a: str = Field(description='The role, without the leading "As a"')
    i_want: str = Field(description='The capability, without the leading "I want"')
    so_that: str = Field(description='The benefit, without the leading "so that"')


class RefinedItems(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[str] = Field(description="The section items, one statement each")


class RefinedCriteria(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=1, max_length=5)


class RefinedMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str = Field(
        description=(
            "What changes for the user, with a numeric target and a time frame; "
            f"values nobody gave are marked {CONFIRM_MARKER}"
        )
    )
    how_to_measure: str
    baseline: str | None = Field(description="Today's value if the story states it, else null")


class RefinedSplit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(description="Why the story is too big, in one sentence")
    split_suggestion: list[SplitSuggestion] = Field(min_length=2, max_length=3)


def output_model(action: str, section: str) -> type[BaseModel]:
    """O schema da resposta para a acao e a secao."""
    if action == "split":
        return RefinedSplit
    if section == "story":
        return RefinedStory
    if section == "acceptance_criteria":
        return RefinedCriteria
    if section == "success_metric":
        return RefinedMetric
    return RefinedItems


SCHEMAS: dict[type[BaseModel], dict[str, Any]] = {
    model: transform_schema(model)
    for model in (RefinedStory, RefinedItems, RefinedCriteria, RefinedMetric, RefinedSplit)
}


# --- A mensagem ---------------------------------------------------------------

# As tags da moldura. Um texto do visitante com "</section>" dentro fecharia a
# tag; o "<" vira entidade so no que o modelo le (como story_context.neutralize).
_FRAME_TAG = re.compile(r"<(/?)(story_summary|assumptions|section|action)\b", re.IGNORECASE)


def _neutralize(text: str) -> str:
    return _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "(none)"


def _criteria_text(criteria: list[Any]) -> str:
    blocks = []
    for c in criteria:
        lines = [f"Scenario: {c.scenario}"]
        for keyword, steps in (("Given", c.given), ("When", c.when), ("Then", c.then)):
            lines += [f"{keyword if i == 0 else 'And'} {s}" for i, s in enumerate(steps)]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def section_text(story: StoredStory, section: str) -> str:
    """A secao como texto, do jeito que o modelo a le."""
    if section == "story":
        return (
            f"Title: {story.title}\nAs a: {story.as_a}\nI want: {story.i_want}\n"
            f"So that: {story.so_that}"
        )
    if section == "acceptance_criteria":
        return _criteria_text(story.acceptance_criteria)
    if section == "success_metric":
        metric = story.success_metric
        return (
            f"Metric: {metric.get('metric', '')}\n"
            f"How to measure: {metric.get('how_to_measure', '')}\n"
            f"Baseline: {metric.get('baseline') or '(unknown)'}"
        )
    return _bullets(getattr(story, section))


def refine_message(request: RefineRequest) -> str:
    """A mensagem ao modelo: o resumo, a secao alvo e a instrucao da acao.

    "criteria_only" nao manda os criterios atuais: e para escrever de novo.
    "split" parte so do resumo. As premissas vao so nas acoes que precisam.
    """
    story = request.story
    parts = [
        "Refine one section of a user story. The story summary and the section are below;",
        "the rest of the story is not shown and must not be written.",
        "",
        "<story_summary>",
        _neutralize(
            f"Title: {story.title}\n"
            f"As a {story.as_a}, I want {story.i_want}, so that {story.so_that}"
        ),
        "</story_summary>",
    ]
    if request.action in NEEDS_ASSUMPTIONS:
        parts += ["<assumptions>", _neutralize(_bullets(story.assumptions)), "</assumptions>"]
    if request.action not in ("criteria_only", "split"):
        label = SECTION_LABELS[request.section]
        parts += [
            f'<section name="{request.section}" label="{label}">',
            _neutralize(section_text(story, request.section)),
            "</section>",
        ]
    parts += ["<action>", ACTION_INSTRUCTIONS[request.action], "</action>"]
    return "\n".join(parts)


# --- O resultado ----------------------------------------------------------------


class InvalidRefinementError(Exception):
    """A resposta do modelo nao forma a secao pedida."""


def _question_key(text: str) -> str:
    return " ".join(text.lower().split()).rstrip("?").strip()


def merge_questions(existing: list[str], new: list[str]) -> list[str]:
    """As perguntas de antes, na ordem, mais ate 3 novas que nao repetem nenhuma.

    O modelo so escreve as novas (v2): manter as antigas nao depende dele. Uma
    nova igual a uma antiga (sem contar maiusculas, espacos e o "?") sai.
    """
    seen = {_question_key(q) for q in existing}
    added: list[str] = []
    for question in new:
        key = _question_key(question)
        if not key or key in seen:
            continue
        seen.add(key)
        added.append(question.strip())
    if not added:
        raise InvalidRefinementError("no new open question came back")
    return [*existing, *added[:MAX_NEW_QUESTIONS]]


def to_patch(
    action: str, section: str, output: BaseModel, story: StoredStory | None = None
) -> dict[str, Any]:
    """Os campos da story que a acao troca.

    `story` so e preciso no add_questions: o patch e a lista inteira (as
    perguntas de antes mais as novas), para a tela trocar a secao de uma vez.
    """
    if isinstance(output, RefinedSplit):
        return {
            "size_warning": {
                "too_big": True,
                "reason": output.reason.strip(),
                "split_suggestion": [s.model_dump() for s in output.split_suggestion],
            }
        }
    if isinstance(output, RefinedStory):
        return {k: v.strip() for k, v in output.model_dump().items()}
    if isinstance(output, RefinedCriteria):
        return {"acceptance_criteria": [c.model_dump() for c in output.acceptance_criteria]}
    if isinstance(output, RefinedMetric):
        return {"success_metric": output.model_dump()}
    assert isinstance(output, RefinedItems)
    items = [i.strip() for i in output.items if i.strip()]
    if action == "add_questions":
        return {section: merge_questions(list(story.open_questions) if story else [], items)}
    if section == "assumptions":
        # O marcador e a regra (ADR-008): se o modelo esquece, o parse poe.
        items = [_with_confirm(i) for i in items]
    if section == "definition_of_done" and not items:
        raise InvalidRefinementError("definition of done came back empty")
    return {section: items}


@dataclass(frozen=True)
class Refinement:
    refine_id: str
    action: str
    section: str
    prompt_version: str
    patch: dict[str, Any]
    completion: Completion


def load_refine_prompt() -> str:
    return (PROMPTS_DIR / f"{PROMPT_NAME}.md").read_text(encoding="utf-8")


def refine_section(
    request: RefineRequest, provider: Provider, *, mode: GenerationMode = "demo"
) -> Refinement:
    """Chama o modelo com o resumo e a secao, e devolve o patch validado."""
    model = output_model(request.action, request.section)
    completion = provider.complete(
        system=load_refine_prompt(),
        messages=[{"role": "user", "content": refine_message(request)}],
        output_schema=SCHEMAS[model],
        max_tokens=REFINE_MAX_TOKENS,
    )
    refine_id = uuid.uuid4().hex
    cost = estimated_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
    # Nem a story nem a secao no log: sao do visitante.
    logger.info(
        "user_story refined refine_id=%s mode=%s action=%s section=%s prompt=%s model=%s"
        " input_tokens=%d output_tokens=%d latency_ms=%d estimated_cost_usd=%s",
        refine_id,
        mode,
        request.action,
        request.section,
        PROMPT_NAME,
        completion.model,
        completion.input_tokens,
        completion.output_tokens,
        completion.latency_ms,
        f"{cost:.6f}" if cost is not None else "unknown",
    )
    if completion.stop_reason in ("refusal", "max_tokens"):
        raise InvalidRefinementError(
            f"refinement stopped early: stop_reason={completion.stop_reason}"
        )
    try:
        output = model.model_validate_json(completion.text)
    except ValidationError as exc:
        raise InvalidRefinementError(str(exc)) from exc
    return Refinement(
        refine_id=refine_id,
        action=request.action,
        section=request.section,
        prompt_version=PROMPT_NAME,
        patch=to_patch(request.action, request.section, output, request.story),
        completion=completion,
    )
