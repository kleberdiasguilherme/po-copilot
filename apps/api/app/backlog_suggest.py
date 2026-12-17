"""Sugestao de Reach, Impact e Confidence pela IA (F4-S2, US-066).

O modelo le o item e as evidencias ligadas a ele (a oportunidade com o tamanho
do tema, a story, as linhas de feedback) e propoe os tres valores, cada um com
o motivo. Structured output: o Impact sai numa das 5 palavras da escala, e o
codigo confere as faixas de Reach e Confidence.

Regra central (plano F4): **a IA nunca sobrescreve um valor de humano.** A
sugestao so entra num campo vazio ou que ainda e `ai_suggested`. Um valor
`human` (digitado ou confirmado) ou `imported` (CSV, story, oportunidade) fica
como esta, e a sugestao aparece so como motivo, com applied=false. O valor
aplicado fica `ai_suggested` (outra cor na tela) ate o usuario confirmar.

Sem banco aqui: o store aplica o plano (app/backlog_store.apply_suggestion).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import quoteattr

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.backlog import IMPACT_WORDS, MAX_REACH
from app.providers.anthropic_provider import AnthropicProvider, Completion

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPT_NAME = "backlog_suggest_v1"

SUGGESTED_FIELDS: tuple[str, ...] = ("reach", "impact", "confidence")
# Tres motivos de uma ou duas frases: ~250-400 tokens.
SUGGEST_MAX_TOKENS = 800
MAX_FEEDBACK_ROWS = 8
ROW_MAX_CHARS = 400
MAX_REASON_CHARS = 400

ImpactWord = Literal["minimal", "low", "medium", "high", "massive"]


class ModelSuggestion(BaseModel):
    """O que o modelo devolve. As descricoes vao no schema, por isso em ingles."""

    model_config = ConfigDict(extra="forbid")

    reach_reason: str = Field(
        description="One or two sentences: which evidence the reach estimate comes from"
    )
    reach: int = Field(description="People or events affected per quarter, a whole number")
    impact_reason: str = Field(description="One or two sentences on why this impact level")
    impact: ImpactWord
    confidence_reason: str = Field(
        description="One or two sentences: how strong the evidence behind these numbers is"
    )
    confidence: int = Field(description="Percent from 0 to 100")


SUGGEST_SCHEMA: dict[str, Any] = transform_schema(ModelSuggestion)


class InvalidSuggestionError(Exception):
    """A resposta nao valida contra o schema, ou parou no meio."""


@dataclass(frozen=True)
class EvidenceRow:
    label: str
    text: str


@dataclass(frozen=True)
class SuggestContext:
    title: str
    description: str
    # O retrato da oportunidade de origem (tema, linhas, forca), se houver.
    opportunity: dict[str, Any] | None = None
    story_title: str | None = None
    feedback_rows: Sequence[EvidenceRow] = ()
    url_labels: Sequence[str] = ()


@dataclass
class SuggestionPlan:
    """O que gravar: os valores que entram e o motivo de cada sugestao."""

    apply: dict[str, float] = field(default_factory=dict)
    suggestions: dict[str, dict[str, Any]] = field(default_factory=dict)


# --- Prompt ------------------------------------------------------------------

_FRAME_TAG = re.compile(
    r"<(/?)(item|evidence|feedback_row|opportunity|story|link)\b", re.IGNORECASE
)


def _neutralize(text: str) -> str:
    # O texto e do visitante: um "</feedback_row>" la dentro nao fecha a moldura.
    return _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


def build_user_message(ctx: SuggestContext) -> str:
    parts = [
        "<item>",
        f"title: {_neutralize(ctx.title)}",
        f"description: {_neutralize(ctx.description) or '(none)'}",
        "</item>",
        "<evidence>",
    ]
    if ctx.opportunity:
        o = ctx.opportunity
        parts.append(
            "<opportunity>"
            f"\ntitle: {_neutralize(str(o.get('title', '')))}"
            f"\nfeedback theme: {_neutralize(str(o.get('theme_name', '')))}"
            f"\nrows in the theme: {o.get('row_count', 'unknown')}"
            f"\nstrength of evidence (computed in code): {o.get('strength', 'unknown')}"
            "\n</opportunity>"
        )
    if ctx.story_title:
        parts.append(f"<story>\ntitle: {_neutralize(ctx.story_title)}\n</story>")
    for row in list(ctx.feedback_rows)[:MAX_FEEDBACK_ROWS]:
        text = row.text if len(row.text) <= ROW_MAX_CHARS else row.text[:ROW_MAX_CHARS]
        parts.append(
            f"<feedback_row label={quoteattr(row.label)}>\n{_neutralize(text)}\n</feedback_row>"
        )
    for label in ctx.url_labels:
        parts.append(f"<link>{_neutralize(label)}</link>")
    if len(parts) == 5:
        parts.append("(no evidence is linked to this item)")
    parts.append("</evidence>")
    return "\n".join(parts)


def load_prompt(name: str = PROMPT_NAME) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def parse_suggestion(completion: Completion) -> ModelSuggestion:
    if completion.stop_reason in ("refusal", "max_tokens"):
        raise InvalidSuggestionError(f"stopped early: stop_reason={completion.stop_reason}")
    try:
        return ModelSuggestion.model_validate_json(completion.text)
    except ValidationError as exc:
        raise InvalidSuggestionError(str(exc)) from exc


def suggest(
    ctx: SuggestContext, provider: AnthropicProvider, prompt: str | None = None
) -> tuple[ModelSuggestion, Completion]:
    """Uma chamada ao modelo. Erro da API sobe; resposta invalida tambem
    (InvalidSuggestionError): quem chama decide a mensagem."""
    completion = provider.complete(
        system=prompt or load_prompt(),
        messages=[{"role": "user", "content": build_user_message(ctx)}],
        output_schema=SUGGEST_SCHEMA,
        max_tokens=SUGGEST_MAX_TOKENS,
    )
    return parse_suggestion(completion), completion


# --- O que entra -------------------------------------------------------------


def _clean_reason(text: str) -> str:
    return " ".join(text.split())[:MAX_REASON_CHARS]


def can_apply(provenance: dict[str, str], name: str) -> bool:
    """So campo vazio ou ainda sugerido pela IA recebe a sugestao."""
    return provenance.get(name) in (None, "ai_suggested")


def plan(model: ModelSuggestion, provenance: dict[str, str]) -> SuggestionPlan:
    """Os valores sugeridos que entram (respeitando a proveniencia) e o motivo
    de cada um. Valor fora da escala nao entra."""
    values: dict[str, tuple[float | None, str, str | None]] = {}
    reach_ok = 0 <= model.reach <= MAX_REACH
    values["reach"] = (
        float(model.reach) if reach_ok else None,
        model.reach_reason,
        None if reach_ok else "out of range",
    )
    values["impact"] = (IMPACT_WORDS[model.impact], model.impact_reason, None)
    conf_ok = 0 <= model.confidence <= 100
    values["confidence"] = (
        float(model.confidence) if conf_ok else None,
        model.confidence_reason,
        None if conf_ok else "out of range",
    )
    result = SuggestionPlan()
    for name in SUGGESTED_FIELDS:
        value, reason, problem = values[name]
        entry: dict[str, Any] = {"value": value, "reason": _clean_reason(reason)}
        if problem:
            entry.update(applied=False, kept="invalid")
        elif not can_apply(provenance, name):
            # "human" ou "imported": o valor de quem e dono fica.
            entry.update(applied=False, kept=provenance[name])
        else:
            entry["applied"] = True
            assert value is not None
            result.apply[name] = value
        result.suggestions[name] = entry
    return result
