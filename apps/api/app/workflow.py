"""O fluxo "Pacote de refinamento" (F7-S1, US-080, ADR-014).

Uma sequencia fixa de passos, nao um agente autonomo:

    contexto -> story -> prioridade sugerida -> horizonte sugerido

Cada passo mostra a saida e para: o usuario aprova, edita ou descarta, e so
entao o seguinte comeca, sempre com a versao APROVADA (a editada, se ele
editou), nunca a gerada. Quem garante a ordem e o servidor: cada endpoint
recebe a aprovacao do passo anterior e confere o estagio do run.

O modelo so e chamado em dois passos (story e prioridade). O contexto e uma
busca (Voyage) e o horizonte e calculado no codigo, a partir de onde o item
ficaria no ranking. No demo, um run conta como 1 geracao da cota, com no
maximo MAX_MODEL_CALLS chamadas (o bastante para gerar cada passo de novo uma
vez).

O texto (descricao, trechos, story) e do visitante: fica na tabela e nunca vai
para o log, que leva ids, contagens, tokens e custo.
"""

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import backlog, limits, prioritization
from app.audit import MAX_APPROVER_CHARS
from app.backlog import Horizon
from app.backlog_suggest import EvidenceRow, SuggestContext
from app.rag import RetrievedChunk
from app.roadmap import HORIZON_LABEL
from app.stories import MAX_STORY_JSON_BYTES, EditableSection, StoredStory

# No demo: 1 geracao da cota por run, com este teto de chamadas ao modelo. Dois
# passos chamam o modelo; o teto deixa gerar cada um de novo uma vez.
MAX_MODEL_CALLS = limits.MAX_MODEL_CALLS_PER_WORKFLOW_RUN
# Os runs mais novos de cada workspace ficam; os mais antigos saem quando entra
# um novo. O workspace inteiro some em 7 dias sem uso (ADR-011).
MAX_RUNS_PER_WORKSPACE = limits.MAX_WORKFLOW_RUNS_PER_WORKSPACE
# O que vai ao modelo da prioridade, a partir da story aprovada.
MAX_SUGGEST_DESCRIPTION_CHARS = 2000

Stage = Literal["context", "story", "priority", "horizon", "done"]
Mode = Literal["demo", "byok"]


# --- Corpos das requisicoes ---------------------------------------------------

# Quem aprova o passo, para o log de auditoria (F7-S2). Opcional: sem nome,
# fica "Anonymous (this workspace)". Vai para o audit_log, nunca para o log.
ApprovedBy = Annotated[str | None, Field(max_length=MAX_APPROVER_CHARS)]


class StartRequest(BaseModel):
    """Passo 1: o problema e as fontes."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    description: str = Field(min_length=10, max_length=limits.MAX_DESCRIPTION_CHARS)
    # False: o fluxo segue sem documentos (a story usa so a descricao).
    use_documents: bool = True
    # So estes documentos; null e o workspace inteiro.
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class StoryStepRequest(BaseModel):
    """Aprovar o contexto (inteiro, editado ou descartado) e gerar a story.

    `passage_ids` e o que o usuario manteve dos trechos mostrados: todos
    (aprovou), alguns (editou) ou nenhum (descartou)."""

    model_config = ConfigDict(extra="forbid")

    passage_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    approved_by: ApprovedBy = None


class PriorityStepRequest(BaseModel):
    """Aprovar a story (como veio ou editada) e pedir os valores sugeridos."""

    model_config = ConfigDict(extra="forbid")

    story: StoredStory
    # As secoes que o usuario mudou antes de aprovar (vazio: aprovou como veio).
    edited_sections: list[EditableSection] = Field(default_factory=list)
    approved_by: ApprovedBy = None

    @field_validator("story")
    @classmethod
    def _story_size(cls, story: StoredStory) -> StoredStory:
        # O mesmo teto da story gravada: o pacote termina gravando esta versao.
        if len(json.dumps(story.model_dump(), ensure_ascii=False).encode()) > MAX_STORY_JSON_BYTES:
            raise ValueError(f"story is larger than {MAX_STORY_JSON_BYTES} bytes")
        return story

    @field_validator("edited_sections")
    @classmethod
    def _unique(cls, sections: list[str]) -> list[str]:
        return list(dict.fromkeys(sections))


class ApprovedValues(BaseModel):
    """Os valores de prioridade aprovados (RICE). Effort e sempre do usuario:
    a sugestao da IA cobre Reach, Impact e Confidence."""

    model_config = ConfigDict(extra="forbid")

    reach: float = Field(ge=0, le=backlog.MAX_REACH)
    impact: float
    confidence: float = Field(ge=0, le=100)
    effort: float = Field(gt=0, le=backlog.MAX_EFFORT)

    @field_validator("impact")
    @classmethod
    def _impact(cls, value: float) -> float:
        backlog.check_impact(value)
        return value


class HorizonStepRequest(BaseModel):
    """Aprovar os valores (sugeridos, editados ou digitados) e pedir o
    horizonte sugerido."""

    model_config = ConfigDict(extra="forbid")

    values: ApprovedValues
    # Os campos que o usuario mudou em relacao a sugestao (ou "discarded").
    edited_fields: list[Literal["reach", "impact", "confidence", "effort"]] = Field(
        default_factory=list
    )
    discarded_suggestion: bool = False
    approved_by: ApprovedBy = None


class FinishRequest(BaseModel):
    """Aprovar o horizonte (o sugerido, outro, ou nenhum) e gravar o pacote."""

    model_config = ConfigDict(extra="forbid")

    # null: descartou a sugestao e o item fica fora do roadmap.
    horizon: Horizon | None
    approved_by: ApprovedBy = None


# --- O run ------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    id: uuid.UUID
    workspace_id: uuid.UUID
    mode: Mode
    stage: Stage
    description: str
    passages: list[dict[str, Any]]
    generated: dict[str, Any]
    approved: dict[str, Any]
    model_calls: int
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    last_model: str | None
    quota_charged: bool
    item_id: uuid.UUID | None


_COLUMNS = (
    "id, workspace_id, mode, stage, description, passages, generated, approved, model_calls,"
    " input_tokens, output_tokens, estimated_cost_usd, last_model, quota_charged, item_id"
)


def _run(r: tuple[Any, ...]) -> Run:
    cost = r[11]
    return Run(
        id=r[0],
        workspace_id=r[1],
        mode=r[2],
        stage=r[3],
        description=r[4],
        passages=list(r[5] or []),
        generated=dict(r[6] or {}),
        approved=dict(r[7] or {}),
        model_calls=int(r[8]),
        input_tokens=int(r[9]),
        output_tokens=int(r[10]),
        estimated_cost_usd=float(cost) if isinstance(cost, Decimal) else float(cost or 0),
        last_model=r[12],
        quota_charged=bool(r[13]),
        item_id=r[14],
    )


def passage_out(chunk: RetrievedChunk) -> dict[str, Any]:
    """Um trecho como fica no run e como a tela o mostra."""
    return {
        "chunk_id": str(chunk.id),
        "document_id": str(chunk.document_id),
        "document_title": chunk.document_title,
        "position": chunk.position,
        "text": chunk.text,
        "similarity": round(chunk.similarity, 4),
    }


def passage_chunk(passage: dict[str, Any]) -> RetrievedChunk:
    """O trecho guardado de volta no formato da busca, para a mensagem da story."""
    return RetrievedChunk(
        id=uuid.UUID(str(passage["chunk_id"])),
        document_id=uuid.UUID(str(passage["document_id"])),
        document_title=str(passage["document_title"]),
        position=int(passage["position"]),
        text=str(passage["text"]),
        similarity=float(passage["similarity"]),
    )


def create_run(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    mode: Mode,
    description: str,
    passages: Sequence[dict[str, Any]],
) -> Run:
    """Um run novo, ja com o contexto encontrado. Apara os mais antigos do
    workspace. Chame depois de authenticate."""
    row = conn.execute(
        "INSERT INTO workflow_runs (id, workspace_id, mode, description, passages)"
        f" VALUES (%s, %s, %s, %s, %s) RETURNING {_COLUMNS}",
        (uuid.uuid4(), workspace_id, mode, description, Jsonb(list(passages))),
    ).fetchone()
    assert row is not None
    conn.execute(
        "DELETE FROM workflow_runs WHERE workspace_id = %s AND id NOT IN"
        " (SELECT id FROM workflow_runs WHERE workspace_id = %s"
        " ORDER BY created_at DESC, id LIMIT %s)",
        (workspace_id, workspace_id, MAX_RUNS_PER_WORKSPACE),
    )
    return _run(row)


def get_run(
    conn: psycopg.Connection, workspace_id: uuid.UUID, run_id: uuid.UUID, *, lock: bool = False
) -> Run | None:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM workflow_runs WHERE workspace_id = %s AND id = %s"
        + (" FOR UPDATE" if lock else ""),
        (workspace_id, run_id),
    ).fetchone()
    return _run(row) if row else None


def reserve_call(conn: psycopg.Connection, run_id: uuid.UUID, *, charge_quota: bool) -> bool:
    """Conta uma chamada ao modelo antes de faze-la. False se o run ja chegou
    ao teto: a chamada nao acontece. Uma chamada que falha continua contada
    (pode ter custado)."""
    row = conn.execute(
        "UPDATE workflow_runs SET model_calls = model_calls + 1,"
        " quota_charged = quota_charged OR %s, updated_at = now()"
        " WHERE id = %s AND model_calls < %s RETURNING model_calls",
        (charge_quota, run_id, MAX_MODEL_CALLS),
    ).fetchone()
    return row is not None


def add_usage(
    conn: psycopg.Connection,
    run_id: uuid.UUID,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost: float | None,
) -> Run:
    row = conn.execute(
        "UPDATE workflow_runs SET input_tokens = input_tokens + %s,"
        " output_tokens = output_tokens + %s,"
        " estimated_cost_usd = estimated_cost_usd + %s, last_model = %s, updated_at = now()"
        f" WHERE id = %s RETURNING {_COLUMNS}",
        (input_tokens, output_tokens, Decimal(str(round(cost or 0.0, 6))), model, run_id),
    ).fetchone()
    assert row is not None
    return _run(row)


def save_step(
    conn: psycopg.Connection,
    run_id: uuid.UUID,
    stage: Stage,
    *,
    generated: dict[str, Any] | None = None,
    approved: dict[str, Any] | None = None,
    item_id: uuid.UUID | None = None,
) -> Run:
    """Junta o que o passo gerou e o que o usuario aprovou, e avanca o estagio."""
    row = conn.execute(
        "UPDATE workflow_runs SET stage = %s, generated = generated || %s,"
        " approved = approved || %s, item_id = coalesce(%s, item_id), updated_at = now()"
        f" WHERE id = %s RETURNING {_COLUMNS}",
        (stage, Jsonb(generated or {}), Jsonb(approved or {}), item_id, run_id),
    ).fetchone()
    assert row is not None
    return _run(row)


# --- Ordem dos passos -----------------------------------------------------------

# O que cada passo exige ja ter acontecido: o estagio atual do run precisa
# estar nesta lista. Gerar o mesmo passo de novo e permitido (conta chamada).
REQUIRED_STAGE: dict[str, tuple[Stage, ...]] = {
    "story": ("context", "story"),
    "priority": ("story", "priority"),
    "horizon": ("priority", "horizon"),
    "finish": ("horizon",),
}


def can_run(step: str, stage: Stage) -> bool:
    return stage in REQUIRED_STAGE[step]


# --- Passo 3: o que vai ao modelo da prioridade ----------------------------------


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def story_text(story: StoredStory) -> str:
    """A story aprovada em texto: a frase, os criterios e as premissas. E esta
    versao (a editada, se o usuario editou) que vai ao modelo da prioridade."""
    lines = [f"As a {story.as_a}, I want {story.i_want}, so that {story.so_that}."]
    if story.acceptance_criteria:
        lines.append("Acceptance criteria:")
        for c in story.acceptance_criteria:
            steps = "; ".join(
                [f"Given {g}" for g in c.given]
                + [f"When {w}" for w in c.when]
                + [f"Then {t}" for t in c.then]
            )
            lines.append(f"- {c.scenario}: {steps}")
    if story.assumptions:
        lines.append("Assumptions (not confirmed):")
        lines.extend(f"- {a}" for a in story.assumptions)
    metric = story.success_metric.get("metric") if story.success_metric else None
    if metric:
        lines.append(f"Success metric: {metric}")
    return _clip("\n".join(lines), MAX_SUGGEST_DESCRIPTION_CHARS)


def suggest_context(story: StoredStory, passages: Sequence[dict[str, Any]]) -> SuggestContext:
    """O contexto da sugestao de valores: a story aprovada e os trechos
    aprovados no passo 1 como evidencia."""
    return SuggestContext(
        title=_clip(story.title, backlog.MAX_TITLE_CHARS),
        description=story_text(story),
        story_title=story.title,
        feedback_rows=[
            EvidenceRow(label=f"Document: {p['document_title']}", text=str(p["text"]))
            for p in passages
        ],
    )


# --- Passo 4: o horizonte sugerido, no codigo ------------------------------------

NEW_ITEM_ID = "workflow-new-item"
HORIZON_ORDER: tuple[str, ...] = ("now", "next")


@dataclass(frozen=True)
class HorizonSuggestion:
    horizon: Horizon
    reason: str
    # Onde o item novo ficaria no ranking RICE do workspace.
    position: int
    ranked: int
    score: float


def suggest_horizon(
    values: ApprovedValues,
    title: str,
    existing: Sequence[tuple[prioritization.ItemInputs, str | None]],
) -> HorizonSuggestion:
    """Onde o item ficaria no ranking RICE (com os mesmos pesos padrao do
    backlog) e, dai, o horizonte:

    - se ha itens em Now, entra em Now quem pontua pelo menos como o mais fraco
      de Now; senao, a mesma regra para Next; senao, Later;
    - se nenhum item esta no roadmap ainda, vale o terco do ranking: o terco de
      cima vai para Now, o do meio para Next, o resto para Later.

    Sem modelo: a regra e o motivo sao conferiveis por quem le."""
    new = prioritization.ItemInputs(
        item_id=NEW_ITEM_ID,
        title=title,
        reach=values.reach,
        impact=values.impact,
        confidence=values.confidence,
        effort=values.effort,
    )
    horizons = {i.item_id: h for i, h in existing}
    ranking = prioritization.rank([*(i for i, _ in existing), new])
    rows = ranking.ranked
    me = next(r for r in rows if r.item_id == NEW_ITEM_ID)
    assert me.position is not None and me.score is not None
    score = me.score
    where = (
        f"By RICE it would rank #{me.position} of {len(rows)}"
        f" (score {prioritization.format_number(score)})."
    )
    for horizon in HORIZON_ORDER:
        placed = [
            r for r in rows if r.item_id != NEW_ITEM_ID and horizons.get(r.item_id) == horizon
        ]
        if not placed:
            continue
        weakest = min(placed, key=lambda r: r.score or 0.0)
        label = HORIZON_LABEL[horizon]
        if score >= (weakest.score or 0.0):
            return HorizonSuggestion(
                horizon=horizon,  # type: ignore[arg-type]
                reason=(
                    f"{where} It scores at least as high as “{weakest.title}”, the lowest-scoring"
                    f" item in {label} ({prioritization.format_number(weakest.score or 0.0)})."
                ),
                position=me.position,
                ranked=len(rows),
                score=score,
            )
    planned = any(horizons.get(r.item_id) for r in rows if r.item_id != NEW_ITEM_ID)
    if planned:
        return HorizonSuggestion(
            horizon="later",
            reason=f"{where} It scores below every item already in Now and Next.",
            position=me.position,
            ranked=len(rows),
            score=score,
        )
    n = len(rows)
    if n == 1:
        return HorizonSuggestion(
            horizon="now",
            reason=f"{where} It is the only ranked item in the backlog.",
            position=1,
            ranked=1,
            score=score,
        )
    third = -(-n // 3)  # teto de n/3
    horizon: Horizon = (
        "now" if me.position <= third else "next" if me.position <= 2 * third else "later"
    )
    return HorizonSuggestion(
        horizon=horizon,
        reason=(
            f"{where} No item is on the roadmap yet, so the ranking decides: the top third goes"
            f" to Now, the middle third to Next, the rest to Later."
        ),
        position=me.position,
        ranked=n,
        score=score,
    )
