"""O log de auditoria do fluxo "Pacote de refinamento" (F7-S2, US-082).

Cada evento de um run vira uma linha: o que um passo encontrou ou gerou, e o
que o usuario aprovou, editou ou descartou antes do passo seguinte. As linhas
entram na MESMA transacao do passo (o endpoint passa a conexao), entao a
trilha nunca discorda do run.

Entradas e saidas sao ids e numeros, nunca o texto do visitante: o texto fica
no workflow_runs, e a tela de auditoria resolve os ids das fontes contra os
trechos guardados la. Nada daqui vai para o log da aplicacao.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

import psycopg
from psycopg.types.json import Jsonb

from app.stories import SECTION_FIELDS
from app.story_labels import StoryLabels, story_labels

Step = Literal["context", "story", "priority", "horizon", "package", "export"]
Action = Literal[
    "found", "generated", "suggested", "approved", "edited", "discarded", "saved", "exported"
]
APPROVAL_ACTIONS: tuple[str, ...] = ("approved", "edited", "discarded")

# Quem aprovou, quando o usuario nao deu nome: o mesmo texto do registro de
# decisoes do backlog e do roadmap. Sem login, e quem tem o token do workspace.
DEFAULT_APPROVER = "Anonymous (this workspace)"
MAX_APPROVER_CHARS = 80
# Quantos runs a tela lista (o workspace guarda no maximo 20).
MAX_LISTED_RUNS = 20
DESCRIPTION_PREVIEW_CHARS = 140


def approver_name(name: str | None) -> str:
    """O nome de quem aprovou, com os espacos normalizados; o padrao se vazio."""
    clean = " ".join((name or "").split())
    return clean[:MAX_APPROVER_CHARS] or DEFAULT_APPROVER


@dataclass(frozen=True)
class Usage:
    """Uma chamada ao modelo: o que ela custou."""

    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


@dataclass(frozen=True)
class Entry:
    id: uuid.UUID
    seq: int
    run_id: uuid.UUID
    step: Step
    action: Action
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    source_ids: list[str]
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    approver: str | None
    approved_at: datetime | None
    edits: dict[str, Any]
    created_at: datetime


_COLUMNS = (
    "id, seq, run_id, step, action, inputs, outputs, source_ids, model, input_tokens,"
    " output_tokens, estimated_cost_usd, approver, approved_at, edits, created_at"
)


def _entry(r: tuple[Any, ...]) -> Entry:
    cost = r[11]
    return Entry(
        id=r[0],
        seq=int(r[1]),
        run_id=r[2],
        step=r[3],
        action=r[4],
        inputs=dict(r[5] or {}),
        outputs=dict(r[6] or {}),
        source_ids=[str(s) for s in (r[7] or [])],
        model=r[8],
        input_tokens=r[9],
        output_tokens=r[10],
        estimated_cost_usd=float(cost) if isinstance(cost, Decimal) else cost,
        approver=r[12],
        approved_at=r[13],
        edits=dict(r[14] or {}),
        created_at=r[15],
    )


def record(
    conn: psycopg.Connection,
    *,
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    step: Step,
    action: Action,
    inputs: Mapping[str, Any] | None = None,
    outputs: Mapping[str, Any] | None = None,
    source_ids: Sequence[str] = (),
    usage: Usage | None = None,
    approver: str | None = None,
    edits: Mapping[str, Any] | None = None,
) -> Entry:
    """Grava um evento. Aprovacoes (aprovou, editou, descartou) exigem quem
    aprovou; os outros eventos nao podem ter. Chame dentro da transacao do
    passo, depois de autenticar."""
    approval = action in APPROVAL_ACTIONS
    if approval != (approver is not None):
        raise ValueError(f"action {action!r} {'needs' if approval else 'cannot have'} an approver")
    cost = None
    if usage is not None and usage.cost_usd is not None:
        cost = Decimal(str(round(usage.cost_usd, 6)))
    row = conn.execute(
        "INSERT INTO audit_log (id, workspace_id, run_id, step, action, inputs, outputs,"
        " source_ids, model, input_tokens, output_tokens, estimated_cost_usd, approver,"
        " approved_at, edits)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " CASE WHEN %s THEN now() END, %s)"
        f" RETURNING {_COLUMNS}",
        (
            uuid.uuid4(),
            workspace_id,
            run_id,
            step,
            action,
            Jsonb(dict(inputs or {})),
            Jsonb(dict(outputs or {})),
            Jsonb([str(s) for s in source_ids]),
            usage.model if usage else None,
            usage.input_tokens if usage else None,
            usage.output_tokens if usage else None,
            cost,
            approver,
            approval,
            Jsonb(dict(edits or {})),
        ),
    ).fetchone()
    assert row is not None
    return _entry(row)


def list_entries(
    conn: psycopg.Connection, workspace_id: uuid.UUID, run_id: uuid.UUID
) -> list[Entry]:
    """A trilha de um run, na ordem em que aconteceu."""
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM audit_log WHERE workspace_id = %s AND run_id = %s ORDER BY seq",
        (workspace_id, run_id),
    ).fetchall()
    return [_entry(r) for r in rows]


@dataclass(frozen=True)
class RunSummary:
    id: uuid.UUID
    stage: str
    mode: str
    description_preview: str
    model_calls: int
    estimated_cost_usd: float
    item_id: uuid.UUID | None
    events: int
    created_at: datetime
    updated_at: datetime


def list_runs(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[RunSummary]:
    """Os runs do workspace, o mais novo primeiro, com o numero de eventos."""
    rows = conn.execute(
        "SELECT r.id, r.stage, r.mode, r.description, r.model_calls, r.estimated_cost_usd,"
        " r.item_id, (SELECT count(*) FROM audit_log a WHERE a.run_id = r.id),"
        " r.created_at, r.updated_at"
        " FROM workflow_runs r WHERE r.workspace_id = %s"
        " ORDER BY r.created_at DESC, r.id LIMIT %s",
        (workspace_id, MAX_LISTED_RUNS),
    ).fetchall()
    out = []
    for r in rows:
        description = str(r[3])
        if len(description) > DESCRIPTION_PREVIEW_CHARS:
            description = description[: DESCRIPTION_PREVIEW_CHARS - 1].rstrip() + "…"
        out.append(
            RunSummary(
                id=r[0],
                stage=r[1],
                mode=r[2],
                description_preview=description,
                model_calls=int(r[4]),
                estimated_cost_usd=float(r[5] or 0),
                item_id=r[6],
                events=int(r[7]),
                created_at=r[8],
                updated_at=r[9],
            )
        )
    return out


# --- O que o usuario mudou na story antes de aprovar -------------------------------


def _criterion_text(c: Mapping[str, Any], labels: StoryLabels) -> str:
    lines = [f"{labels.scenario}: {c.get('scenario', '')}"]
    for keyword, key in ((labels.given, "given"), (labels.when, "when"), (labels.then, "then")):
        for i, step in enumerate(c.get(key) or []):
            lines.append(f"{keyword if i == 0 else labels.and_} {step}")
    return "\n".join(lines)


def section_text(story: Mapping[str, Any], section: str) -> str:
    """Uma secao editavel da story como texto, para mostrar antes e depois.
    Rotulos no idioma da story (revisao de 20/12)."""
    labels = story_labels(story)
    if section == "story":
        return (
            f"{story.get('title', '')}\n"
            f"{labels.as_a} {story.get('as_a', '')}, {labels.i_want} {story.get('i_want', '')},"
            f" {labels.so_that} {story.get('so_that', '')}."
        )
    if section == "acceptance_criteria":
        return "\n\n".join(
            _criterion_text(c, labels) for c in story.get("acceptance_criteria") or []
        )
    if section == "success_metric":
        metric = story.get("success_metric") or {}
        return "\n".join(f"{k}: {v}" for k, v in metric.items() if v)
    value = story.get(section)
    if isinstance(value, list):
        return "\n".join(f"- {v}" for v in value)
    return str(value or "")


def story_changes(
    generated: Mapping[str, Any], approved: Mapping[str, Any], sections: Sequence[str]
) -> list[dict[str, str]]:
    """Antes (gerada) e depois (aprovada) de cada secao que o usuario editou.
    Secao marcada como editada sem diferenca real fica de fora."""
    out = []
    for section in sections:
        fields = SECTION_FIELDS.get(section)
        if not fields or all(generated.get(f) == approved.get(f) for f in fields):
            continue
        out.append(
            {
                "section": section,
                "before": section_text(generated, section),
                "after": section_text(approved, section),
            }
        )
    return out


def field_changes(
    suggested: Mapping[str, Any], approved: Mapping[str, Any], fields: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """Valor sugerido e valor aprovado de cada campo de prioridade editado."""
    return {f: {"suggested": suggested.get(f), "approved": approved.get(f)} for f in fields}
