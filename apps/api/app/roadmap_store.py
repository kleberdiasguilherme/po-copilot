"""Objetivos e metricas no banco (F5-S1, US-070).

Chame tudo depois de workspaces.authenticate. Criar trava a linha do workspace,
como os itens do backlog: duas gravacoes juntas nao passam do teto.

O texto e do visitante: nunca vai para o log (quem chama loga ids).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from app.roadmap import (
    MAX_METRICS_PER_WORKSPACE,
    MAX_OBJECTIVES_PER_WORKSPACE,
    MAX_RISKS_PER_WORKSPACE,
    PROGRESS_COUNTS,
    MetricCreate,
    MetricPatch,
    ObjectiveCreate,
    ObjectivePatch,
    RiskCreate,
    RiskPatch,
)


class RoadmapFullError(Exception):
    """O workspace ja tem o maximo de objetivos ou de metricas. A mensagem vai
    para a tela."""


class LinkError(Exception):
    """Ligacao para um objetivo ou metrica que nao e deste workspace."""


@dataclass(frozen=True)
class StoredObjective:
    id: uuid.UUID
    title: str
    description: str
    period: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StoredMetric:
    id: uuid.UUID
    objective_id: uuid.UUID | None
    name: str
    baseline: str | None
    target: str | None
    how_to_measure: str
    created_at: datetime
    updated_at: datetime


_OBJ = "id, title, description, period, created_at, updated_at"
_MET = "id, objective_id, name, baseline, target, how_to_measure, created_at, updated_at"


def _objective(r: tuple[Any, ...]) -> StoredObjective:
    return StoredObjective(*r)


def _metric(r: tuple[Any, ...]) -> StoredMetric:
    return StoredMetric(*r)


def _lock(conn: psycopg.Connection, workspace_id: uuid.UUID) -> None:
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))


def _count(conn: psycopg.Connection, table: str, workspace_id: uuid.UUID) -> int:
    row = conn.execute(
        f"SELECT count(*) FROM {table} WHERE workspace_id = %s", (workspace_id,)
    ).fetchone()
    return int(row[0]) if row else 0


def objective_exists(
    conn: psycopg.Connection, workspace_id: uuid.UUID, objective_id: uuid.UUID
) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM objectives WHERE id = %s AND workspace_id = %s",
            (objective_id, workspace_id),
        ).fetchone()
        is not None
    )


def metric_exists(conn: psycopg.Connection, workspace_id: uuid.UUID, metric_id: uuid.UUID) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM metrics WHERE id = %s AND workspace_id = %s",
            (metric_id, workspace_id),
        ).fetchone()
        is not None
    )


def check_links(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    objective_id: uuid.UUID | None = None,
    metric_id: uuid.UUID | None = None,
) -> None:
    """Recusa ligacao para objetivo ou metrica de outro workspace (ou apagado).
    A chave estrangeira composta da migracao 012 garante o mesmo no banco; aqui
    a mensagem e clara."""
    if objective_id is not None and not objective_exists(conn, workspace_id, objective_id):
        raise LinkError("That objective is not in this workspace.")
    if metric_id is not None and not metric_exists(conn, workspace_id, metric_id):
        raise LinkError("That metric is not in this workspace.")


# --- Objetivos -----------------------------------------------------------------


def list_objectives(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredObjective]:
    rows = conn.execute(
        f"SELECT {_OBJ} FROM objectives WHERE workspace_id = %s ORDER BY created_at, id",
        (workspace_id,),
    ).fetchall()
    return [_objective(r) for r in rows]


def create_objective(
    conn: psycopg.Connection, workspace_id: uuid.UUID, body: ObjectiveCreate
) -> StoredObjective:
    _lock(conn, workspace_id)
    if _count(conn, "objectives", workspace_id) >= MAX_OBJECTIVES_PER_WORKSPACE:
        raise RoadmapFullError(
            f"This workspace can hold up to {MAX_OBJECTIVES_PER_WORKSPACE} objectives."
        )
    row = conn.execute(
        "INSERT INTO objectives (id, workspace_id, title, description, period)"
        f" VALUES (%s, %s, %s, %s, %s) RETURNING {_OBJ}",
        (uuid.uuid4(), workspace_id, body.title, body.description or "", body.period),
    ).fetchone()
    assert row is not None
    return _objective(row)


def update_objective(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    objective_id: uuid.UUID,
    patch: ObjectivePatch,
) -> StoredObjective | None:
    values = {name: getattr(patch, name) for name in patch.model_fields_set}
    if "description" in values and values["description"] is None:
        values["description"] = ""
    if not values:
        row = conn.execute(
            f"SELECT {_OBJ} FROM objectives WHERE id = %s AND workspace_id = %s",
            (objective_id, workspace_id),
        ).fetchone()
        return _objective(row) if row else None
    assignments = ", ".join(f"{name} = %s" for name in values)
    row = conn.execute(
        f"UPDATE objectives SET {assignments}, updated_at = now()"
        f" WHERE id = %s AND workspace_id = %s RETURNING {_OBJ}",
        (*values.values(), objective_id, workspace_id),
    ).fetchone()
    return _objective(row) if row else None


def delete_objective(
    conn: psycopg.Connection, workspace_id: uuid.UUID, objective_id: uuid.UUID
) -> bool:
    """Apaga o objetivo. Os itens e as metricas ligados ficam, sem a ligacao
    (ON DELETE SET NULL na migracao 012), e o item perde a proveniencia dela."""
    cur = conn.execute(
        "DELETE FROM objectives WHERE id = %s AND workspace_id = %s", (objective_id, workspace_id)
    )
    if cur.rowcount == 0:
        return False
    conn.execute(
        "UPDATE backlog_items SET provenance = provenance - 'objective_id'"
        " WHERE workspace_id = %s AND objective_id IS NULL AND provenance ? 'objective_id'",
        (workspace_id,),
    )
    return True


def find_or_create_objective(
    conn: psycopg.Connection, workspace_id: uuid.UUID, title: str
) -> uuid.UUID:
    """O objetivo com este titulo (sem diferenca de maiusculas), criado se nao
    existe. Usado pela importacao de CSV."""
    row = conn.execute(
        "SELECT id FROM objectives WHERE workspace_id = %s AND lower(title) = lower(%s)"
        " ORDER BY created_at LIMIT 1",
        (workspace_id, title),
    ).fetchone()
    if row:
        return row[0]
    return create_objective(conn, workspace_id, ObjectiveCreate(title=title)).id


# --- Metricas ------------------------------------------------------------------


def list_metrics(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredMetric]:
    rows = conn.execute(
        f"SELECT {_MET} FROM metrics WHERE workspace_id = %s ORDER BY created_at, id",
        (workspace_id,),
    ).fetchall()
    return [_metric(r) for r in rows]


def create_metric(
    conn: psycopg.Connection, workspace_id: uuid.UUID, body: MetricCreate
) -> StoredMetric:
    _lock(conn, workspace_id)
    if _count(conn, "metrics", workspace_id) >= MAX_METRICS_PER_WORKSPACE:
        raise RoadmapFullError(
            f"This workspace can hold up to {MAX_METRICS_PER_WORKSPACE} metrics."
        )
    check_links(conn, workspace_id, objective_id=body.objective_id)
    row = conn.execute(
        "INSERT INTO metrics (id, workspace_id, objective_id, name, baseline, target,"
        f" how_to_measure) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {_MET}",
        (
            uuid.uuid4(),
            workspace_id,
            body.objective_id,
            body.name,
            body.baseline,
            body.target,
            body.how_to_measure or "",
        ),
    ).fetchone()
    assert row is not None
    return _metric(row)


def update_metric(
    conn: psycopg.Connection, workspace_id: uuid.UUID, metric_id: uuid.UUID, patch: MetricPatch
) -> StoredMetric | None:
    values = {name: getattr(patch, name) for name in patch.model_fields_set}
    if "how_to_measure" in values and values["how_to_measure"] is None:
        values["how_to_measure"] = ""
    if values.get("objective_id") is not None:
        check_links(conn, workspace_id, objective_id=values["objective_id"])
    if not values:
        row = conn.execute(
            f"SELECT {_MET} FROM metrics WHERE id = %s AND workspace_id = %s",
            (metric_id, workspace_id),
        ).fetchone()
        return _metric(row) if row else None
    assignments = ", ".join(f"{name} = %s" for name in values)
    row = conn.execute(
        f"UPDATE metrics SET {assignments}, updated_at = now()"
        f" WHERE id = %s AND workspace_id = %s RETURNING {_MET}",
        (*values.values(), metric_id, workspace_id),
    ).fetchone()
    return _metric(row) if row else None


def delete_metric(conn: psycopg.Connection, workspace_id: uuid.UUID, metric_id: uuid.UUID) -> bool:
    cur = conn.execute(
        "DELETE FROM metrics WHERE id = %s AND workspace_id = %s", (metric_id, workspace_id)
    )
    if cur.rowcount == 0:
        return False
    conn.execute(
        "UPDATE backlog_items SET provenance = provenance - 'metric_id'"
        " WHERE workspace_id = %s AND metric_id IS NULL AND provenance ? 'metric_id'",
        (workspace_id,),
    )
    return True


def find_or_create_metric(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    name: str,
    objective_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """A metrica com este nome, criada se nao existe (ligada ao objetivo da
    mesma linha do CSV, quando ha um). Uma metrica que ja existe nao muda."""
    row = conn.execute(
        "SELECT id FROM metrics WHERE workspace_id = %s AND lower(name) = lower(%s)"
        " ORDER BY created_at LIMIT 1",
        (workspace_id, name),
    ).fetchone()
    if row:
        return row[0]
    return create_metric(conn, workspace_id, MetricCreate(name=name, objective_id=objective_id)).id


# --- Riscos, bloqueios e decisoes pendentes (F5-S3, US-073) --------------------


@dataclass(frozen=True)
class StoredRisk:
    id: uuid.UUID
    kind: str
    title: str
    owner: str | None
    status: str
    item_id: uuid.UUID | None
    note: str
    created_at: datetime
    updated_at: datetime
    # O titulo do item ligado (None sem ligacao).
    item_title: str | None = None


_RISK = (
    "id, kind, title, owner, status, item_id, note, created_at, updated_at,"
    " (SELECT b.title FROM backlog_items b WHERE b.id = roadmap_risks.item_id)"
)


def _risk(r: tuple[Any, ...]) -> StoredRisk:
    return StoredRisk(*r)


def check_item(conn: psycopg.Connection, workspace_id: uuid.UUID, item_id: uuid.UUID) -> None:
    """Recusa ligacao para item de outro workspace (ou apagado)."""
    row = conn.execute(
        "SELECT 1 FROM backlog_items WHERE id = %s AND workspace_id = %s",
        (item_id, workspace_id),
    ).fetchone()
    if row is None:
        raise LinkError("That backlog item is not in this workspace.")


def list_risks(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredRisk]:
    """Abertos primeiro, depois os fechados; dentro de cada, na ordem de criacao."""
    rows = conn.execute(
        f"SELECT {_RISK} FROM roadmap_risks WHERE workspace_id = %s"
        " ORDER BY status = 'closed', created_at, id",
        (workspace_id,),
    ).fetchall()
    return [_risk(r) for r in rows]


def create_risk(conn: psycopg.Connection, workspace_id: uuid.UUID, body: RiskCreate) -> StoredRisk:
    _lock(conn, workspace_id)
    if _count(conn, "roadmap_risks", workspace_id) >= MAX_RISKS_PER_WORKSPACE:
        raise RoadmapFullError(
            f"This workspace can hold up to {MAX_RISKS_PER_WORKSPACE} risks, blockers and"
            " decisions."
        )
    if body.item_id is not None:
        check_item(conn, workspace_id, body.item_id)
    row = conn.execute(
        "INSERT INTO roadmap_risks (id, workspace_id, kind, title, owner, status, item_id, note)"
        f" VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING {_RISK}",
        (
            uuid.uuid4(),
            workspace_id,
            body.kind,
            body.title,
            body.owner,
            body.status,
            body.item_id,
            body.note or "",
        ),
    ).fetchone()
    assert row is not None
    return _risk(row)


def update_risk(
    conn: psycopg.Connection, workspace_id: uuid.UUID, risk_id: uuid.UUID, patch: RiskPatch
) -> StoredRisk | None:
    values = {name: getattr(patch, name) for name in patch.model_fields_set}
    if "note" in values and values["note"] is None:
        values["note"] = ""
    if values.get("item_id") is not None:
        check_item(conn, workspace_id, values["item_id"])
    if not values:
        row = conn.execute(
            f"SELECT {_RISK} FROM roadmap_risks WHERE id = %s AND workspace_id = %s",
            (risk_id, workspace_id),
        ).fetchone()
        return _risk(row) if row else None
    assignments = ", ".join(f"{name} = %s" for name in values)
    row = conn.execute(
        f"UPDATE roadmap_risks SET {assignments}, updated_at = now()"
        f" WHERE id = %s AND workspace_id = %s RETURNING {_RISK}",
        (*values.values(), risk_id, workspace_id),
    ).fetchone()
    return _risk(row) if row else None


def delete_risk(conn: psycopg.Connection, workspace_id: uuid.UUID, risk_id: uuid.UUID) -> bool:
    cur = conn.execute(
        "DELETE FROM roadmap_risks WHERE id = %s AND workspace_id = %s", (risk_id, workspace_id)
    )
    return cur.rowcount > 0


# --- Progresso do workspace (F5-S3, US-074) ------------------------------------

_COUNT_SQL = {
    "documents": "SELECT count(*) FROM documents WHERE workspace_id = %s",
    "feedback_rows": "SELECT count(*) FROM feedback_items WHERE workspace_id = %s",
    "stories": "SELECT count(*) FROM stories WHERE workspace_id = %s",
    "backlog_items": "SELECT count(*) FROM backlog_items WHERE workspace_id = %s",
    "decisions": "SELECT count(*) FROM backlog_decisions WHERE workspace_id = %s",
    "objectives": "SELECT count(*) FROM objectives WHERE workspace_id = %s",
    "metrics": "SELECT count(*) FROM metrics WHERE workspace_id = %s",
}
assert set(_COUNT_SQL) == set(PROGRESS_COUNTS)


def workspace_counts(conn: psycopg.Connection, workspace_id: uuid.UUID) -> dict[str, int]:
    """Quantos registros de cada modulo o workspace tem (so contagens)."""
    counts: dict[str, int] = {}
    for name, sql in _COUNT_SQL.items():
        row = conn.execute(sql, (workspace_id,)).fetchone()
        counts[name] = int(row[0]) if row else 0
    return counts
