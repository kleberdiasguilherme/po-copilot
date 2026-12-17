"""Da oportunidade a story (F3-S4, US-064). Logica pura, sem banco.

O botao "Create story from opportunity" abre o gerador da F2 com:
- a descricao preenchida a partir da oportunidade (`story_description`);
- as linhas de amostra do tema como fontes (`feedback_passages`).

As linhas vao ao modelo como os trechos de documento da F2: dado entre tags,
nunca instrucao, e cada citacao de evidencia e conferida palavra por palavra
contra a linha (user_story.verify_evidence). Por isso a linha vira um
RetrievedChunk: o mesmo caminho, a mesma conferencia.

So as amostras (no maximo 12, as mesmas que o modelo viu para nomear o tema)
vao como fonte, e nao as 50 linhas de um tema grande: o custo de uma story nao
cresce com o volume do tema.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.feedback_themes import MAX_SAMPLES, sample_text
from app.rag import RetrievedChunk


@dataclass(frozen=True)
class FeedbackRow:
    """Uma linha de feedback que vira fonte da story."""

    item_id: uuid.UUID
    original_id: str | None
    row_number: int
    text: str
    feedback_date: date | None
    source: str | None
    segment: str | None


@dataclass(frozen=True)
class OpportunitySource:
    """A oportunidade, o tema dela e as linhas que viram fonte."""

    opportunity_id: uuid.UUID
    title: str
    hypothesis: str
    theme_id: uuid.UUID
    theme_name: str
    row_count: int
    strength: str
    strength_reason: str
    rows: list[FeedbackRow]


def row_label(row: FeedbackRow) -> str:
    """O id original da linha, ou o numero dela na importacao."""
    return row.original_id or f"row {row.row_number}"


def row_title(row: FeedbackRow) -> str:
    """O "titulo" da fonte na tela e na mensagem ao modelo, sem o texto:
    "Feedback FB-0014 · ticket · 2026-11-03"."""
    parts = [f"Feedback {row_label(row)}"]
    if row.source:
        parts.append(row.source)
    if row.feedback_date:
        parts.append(row.feedback_date.isoformat())
    return " · ".join(parts)[:200]


def feedback_passages(theme_id: uuid.UUID, rows: Sequence[FeedbackRow]) -> list[RetrievedChunk]:
    """As linhas como trechos de fonte, na ordem dada, no maximo MAX_SAMPLES.

    O texto e o mesmo que o modelo viu ao nomear o tema (cortado em
    SAMPLE_MAX_CHARS): a citacao confere contra o que foi ao modelo.
    `document_id` e o tema; a similaridade e 1, porque a linha nao veio de uma
    busca: o PO a escolheu ao escolher a oportunidade.
    """
    return [
        RetrievedChunk(
            id=row.item_id,
            document_id=theme_id,
            document_title=row_title(row),
            position=row.row_number,
            text=sample_text(row.text),
            similarity=1.0,
        )
        for row in list(rows)[:MAX_SAMPLES]
    ]


def story_description(source: OpportunitySource) -> str:
    """A descricao que o gerador recebe preenchida. O PO pode editar antes de
    gerar. So o que o codigo e o tema sabem: nada de requisito inventado."""
    return "\n".join(
        [
            f"Opportunity from customer feedback: {source.title.rstrip('.')}.",
            f"Hypothesis to test: {source.hypothesis}",
            f'It comes from the feedback theme "{source.theme_name}" '
            f"({source.strength} evidence: {source.strength_reason}).",
        ]
    )
