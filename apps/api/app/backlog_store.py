"""Itens de backlog no banco: tabela `backlog_items` (F4-S1, US-065).

Chame tudo depois de workspaces.authenticate. Criar e importar travam a linha
do workspace, como as stories: duas gravacoes ao mesmo tempo nao passam juntas
do teto de itens.

O texto e do visitante: nunca vai para o log (quem chama loga ids e contagens).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.backlog import (
    MAX_ITEMS_PER_WORKSPACE,
    ImportedRow,
    ItemCreate,
    ItemPatch,
    LinkedItem,
    Provenance,
    find_cycle,
    has_value,
    provenance_for,
    values_of,
)
from app.roadmap_impact import cycle_message
from app.roadmap_store import (
    check_links,
    find_or_create_metric,
    find_or_create_objective,
)


class BacklogFullError(Exception):
    """O workspace ja tem (ou passaria de) MAX_ITEMS_PER_WORKSPACE itens."""


class DependencyError(Exception):
    """Dependencia para um item que nao existe neste workspace, para o proprio
    item, ou que fecha um ciclo. A mensagem vai para a tela."""


@dataclass(frozen=True)
class StoredItem:
    id: uuid.UUID
    external_id: str | None
    title: str
    description: str
    reach: float | None
    impact: float | None
    confidence: float | None
    effort: float | None
    business_value: float | None
    time_criticality: float | None
    risk_reduction: float | None
    risk: str | None
    dependencies: list[uuid.UUID]
    estimated_cost: float | None
    evidence: list[dict[str, Any]]
    status: str
    provenance: dict[str, str]
    story: dict[str, Any] | None
    story_linked: bool
    opportunity: dict[str, Any] | None
    opportunity_linked: bool
    created_at: datetime
    updated_at: datetime
    # {campo: {"value", "reason", "applied"}}: o que a IA sugeriu e por que.
    suggestions: dict[str, Any]
    # F5-S1 (US-070, US-071): horizonte e ligacoes, com o titulo e o nome
    # lidos do objetivo e da metrica (o texto livre da F4 virou objetivo).
    horizon: str | None = None
    objective_id: uuid.UUID | None = None
    metric_id: uuid.UUID | None = None
    objective_title: str | None = None
    metric_name: str | None = None

    def value(self, name: str) -> Any:
        return getattr(self, name)


_COLUMNS = (
    "id, external_id, title, description, reach, impact, confidence, effort, risk,"
    " dependencies, estimated_cost, evidence, status, provenance, story,"
    " story_generation_id, opportunity, opportunity_id, created_at, updated_at,"
    " business_value, time_criticality, risk_reduction, suggestions, horizon, objective_id,"
    " metric_id,"
    " (SELECT o.title FROM objectives o WHERE o.id = backlog_items.objective_id),"
    " (SELECT m.name FROM metrics m WHERE m.id = backlog_items.metric_id)"
)


def _item(r: tuple[Any, ...]) -> StoredItem:
    return StoredItem(
        id=r[0],
        external_id=r[1],
        title=r[2],
        description=r[3],
        reach=r[4],
        impact=r[5],
        confidence=r[6],
        effort=r[7],
        business_value=r[20],
        time_criticality=r[21],
        risk_reduction=r[22],
        risk=r[8],
        dependencies=list(r[9] or []),
        estimated_cost=r[10],
        evidence=list(r[11] or []),
        status=r[12],
        provenance=dict(r[13] or {}),
        story=r[14],
        story_linked=r[15] is not None,
        opportunity=r[16],
        opportunity_linked=r[17] is not None,
        created_at=r[18],
        updated_at=r[19],
        suggestions=dict(r[23] or {}),
        horizon=r[24],
        objective_id=r[25],
        metric_id=r[26],
        objective_title=r[27],
        metric_name=r[28],
    )


def _lock_workspace(conn: psycopg.Connection, workspace_id: uuid.UUID) -> int:
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    row = conn.execute(
        "SELECT count(*) FROM backlog_items WHERE workspace_id = %s", (workspace_id,)
    ).fetchone()
    return int(row[0]) if row else 0


def _edges(conn: psycopg.Connection, workspace_id: uuid.UUID) -> dict[uuid.UUID, list[uuid.UUID]]:
    rows = conn.execute(
        "SELECT id, dependencies FROM backlog_items WHERE workspace_id = %s", (workspace_id,)
    ).fetchall()
    return {r[0]: list(r[1] or []) for r in rows}


def _check_dependencies(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    dependencies: list[uuid.UUID],
) -> None:
    if item_id in dependencies:
        raise DependencyError("An item cannot depend on itself.")
    edges = _edges(conn, workspace_id)
    missing = [d for d in dependencies if d not in edges]
    if missing:
        raise DependencyError("A dependency is not an item of this backlog.")
    edges[item_id] = list(dependencies)
    cycle = find_cycle(edges)
    if cycle:
        # F5-S2: a mensagem diz quais itens fecham o ciclo.
        rows = conn.execute(
            "SELECT id, title FROM backlog_items WHERE workspace_id = %s", (workspace_id,)
        ).fetchall()
        raise DependencyError(cycle_message(cycle, {r[0]: r[1] for r in rows}, item_id))


def _insert(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    fields: ItemCreate,
    source: Provenance,
    *,
    external_id: str | None = None,
    dependencies: list[uuid.UUID] | None = None,
    linked: LinkedItem | None = None,
) -> StoredItem:
    values = values_of(fields)
    values["title"] = fields.title
    if dependencies is not None:
        values["dependencies"] = dependencies
    provenance = provenance_for(values, source)
    row = conn.execute(
        "INSERT INTO backlog_items (id, workspace_id, external_id, title, description, reach,"
        " impact, confidence, effort, risk, dependencies, estimated_cost, evidence, status,"
        " provenance, story_generation_id, story, opportunity_id, opportunity,"
        " business_value, time_criticality, risk_reduction, horizon, objective_id, metric_id)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s, %s, %s, %s)"
        f" RETURNING {_COLUMNS}",
        (
            item_id,
            workspace_id,
            external_id,
            values["title"],
            values.get("description") or "",
            values.get("reach"),
            values.get("impact"),
            values.get("confidence"),
            values.get("effort"),
            values.get("risk"),
            values.get("dependencies") or [],
            values.get("estimated_cost"),
            Jsonb(values.get("evidence") or []),
            values.get("status") or "new",
            Jsonb(provenance),
            linked.story_generation_id if linked else None,
            Jsonb(linked.story) if linked and linked.story is not None else None,
            linked.opportunity_id if linked else None,
            Jsonb(linked.opportunity) if linked and linked.opportunity is not None else None,
            values.get("business_value"),
            values.get("time_criticality"),
            values.get("risk_reduction"),
            values.get("horizon"),
            values.get("objective_id"),
            values.get("metric_id"),
        ),
    ).fetchone()
    assert row is not None
    return _item(row)


def create_item(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    fields: ItemCreate,
    *,
    source: Provenance = "human",
    linked: LinkedItem | None = None,
) -> StoredItem:
    """Um item novo. Os campos preenchidos ganham a proveniencia `source`."""
    if _lock_workspace(conn, workspace_id) >= MAX_ITEMS_PER_WORKSPACE:
        raise BacklogFullError
    item_id = uuid.uuid4()
    if fields.dependencies:
        _check_dependencies(conn, workspace_id, item_id, fields.dependencies)
    check_links(conn, workspace_id, objective_id=fields.objective_id, metric_id=fields.metric_id)
    return _insert(conn, workspace_id, item_id, fields, source, linked=linked)


def import_rows(
    conn: psycopg.Connection, workspace_id: uuid.UUID, rows: list[ImportedRow]
) -> list[StoredItem]:
    """Grava as linhas de um CSV ja conferido (app/backlog.parse_csv), todas
    `imported`. As dependencias do arquivo (por `id`) viram os ids novos."""
    if _lock_workspace(conn, workspace_id) + len(rows) > MAX_ITEMS_PER_WORKSPACE:
        raise BacklogFullError
    ids = [uuid.uuid4() for _ in rows]
    by_external = {r.external_id: i for r, i in zip(rows, ids, strict=True) if r.external_id}
    stored: list[StoredItem] = []
    for row, item_id in zip(rows, ids, strict=True):
        fields = row.fields
        # F5-S1: a coluna objective (e a metric) liga o item pelo titulo; o
        # que ainda nao existe e criado. O teto de objetivos vale aqui tambem.
        links: dict[str, uuid.UUID] = {}
        if row.objective_title:
            links["objective_id"] = find_or_create_objective(
                conn, workspace_id, row.objective_title
            )
        if row.metric_name:
            links["metric_id"] = find_or_create_metric(
                conn, workspace_id, row.metric_name, links.get("objective_id")
            )
        if links:
            fields = fields.model_copy(update=links)
            fields.model_fields_set.update(links)
        stored.append(
            _insert(
                conn,
                workspace_id,
                item_id,
                fields,
                "imported",
                external_id=row.external_id,
                dependencies=[by_external[d] for d in row.depends_on],
            )
        )
    return stored


def list_items(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredItem]:
    """Os itens do workspace, na ordem em que entraram."""
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM backlog_items WHERE workspace_id = %s ORDER BY created_at, id",
        (workspace_id,),
    ).fetchall()
    return [_item(r) for r in rows]


def get_item(
    conn: psycopg.Connection, workspace_id: uuid.UUID, item_id: uuid.UUID, *, lock: bool = False
) -> StoredItem | None:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM backlog_items WHERE id = %s AND workspace_id = %s"
        + (" FOR UPDATE" if lock else ""),
        (item_id, workspace_id),
    ).fetchone()
    return _item(row) if row else None


def update_item(
    conn: psycopg.Connection, workspace_id: uuid.UUID, item_id: uuid.UUID, patch: ItemPatch
) -> StoredItem | None:
    """Muda so os campos enviados. Um campo cujo valor mudou passa a `human`
    (o usuario digitou); se ficou vazio, perde a proveniencia. Mandar o mesmo
    valor de volta nao muda a proveniencia: um valor importado continua
    `imported` se a tela reenviar o formulario inteiro. None se o item nao e
    deste workspace."""
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    current = get_item(conn, workspace_id, item_id, lock=True)
    if current is None:
        return None
    changed = {
        name: value for name, value in values_of(patch).items() if value != current.value(name)
    }
    if not changed:
        return current
    if "dependencies" in changed:
        _check_dependencies(conn, workspace_id, item_id, changed["dependencies"])
    check_links(
        conn,
        workspace_id,
        objective_id=changed.get("objective_id"),
        metric_id=changed.get("metric_id"),
    )
    provenance = dict(current.provenance)
    suggestions = dict(current.suggestions)
    for name, value in changed.items():
        # O usuario trocou o valor: a sugestao da IA para este campo sai.
        suggestions.pop(name, None)
        if has_value(value):
            provenance[name] = "human"
        else:
            provenance.pop(name, None)
    assignments = [f"{name} = %s" for name in changed]
    params: list[Any] = [
        Jsonb(value) if name == "evidence" else value for name, value in changed.items()
    ]
    row = conn.execute(
        f"UPDATE backlog_items SET {', '.join(assignments)}, provenance = %s, suggestions = %s,"
        f" updated_at = now() WHERE id = %s AND workspace_id = %s RETURNING {_COLUMNS}",
        (*params, Jsonb(provenance), Jsonb(suggestions), item_id, workspace_id),
    ).fetchone()
    return _item(row) if row else None


def delete_item(conn: psycopg.Connection, workspace_id: uuid.UUID, item_id: uuid.UUID) -> bool:
    """Apaga o item e o tira das dependencias dos outros. False se nao e deste
    workspace."""
    cur = conn.execute(
        "DELETE FROM backlog_items WHERE id = %s AND workspace_id = %s", (item_id, workspace_id)
    )
    if cur.rowcount == 0:
        return False
    conn.execute(
        "UPDATE backlog_items SET dependencies = array_remove(dependencies, %s)"
        " WHERE workspace_id = %s AND %s = ANY(dependencies)",
        (item_id, workspace_id, item_id),
    )
    return True


def find_linked(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    story_generation_id: str | None = None,
    opportunity_id: uuid.UUID | None = None,
) -> StoredItem | None:
    """O item que ja saiu desta story ou desta oportunidade: clicar duas vezes
    em "Add to backlog" nao duplica o item."""
    if story_generation_id is not None:
        where: str = "story_generation_id = %s"
        param: object = story_generation_id
    elif opportunity_id is not None:
        where, param = "opportunity_id = %s AND story_generation_id IS NULL", opportunity_id
    else:
        return None
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM backlog_items WHERE workspace_id = %s AND {where}"
        " ORDER BY created_at LIMIT 1",
        (workspace_id, param),
    ).fetchone()
    return _item(row) if row else None


def apply_suggestion(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    item_id: uuid.UUID,
    plan: Any,  # app.backlog_suggest.SuggestionPlan
    meta: dict[str, Any],
) -> StoredItem | None:
    """Grava a sugestao da IA. So os campos de `plan.apply` mudam (vazios ou
    ainda `ai_suggested`, conferido de novo aqui, com a linha travada: um
    valor que virou `human` durante a chamada ao modelo nao e sobrescrito)."""
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    current = get_item(conn, workspace_id, item_id, lock=True)
    if current is None:
        return None
    provenance = dict(current.provenance)
    suggestions = dict(current.suggestions)
    values: dict[str, float] = {}
    for name, entry in plan.suggestions.items():
        entry = dict(entry, **meta)
        if name in plan.apply and provenance.get(name) in (None, "ai_suggested"):
            values[name] = plan.apply[name]
            provenance[name] = "ai_suggested"
        elif entry.get("applied"):
            entry.update(applied=False, kept=provenance.get(name, "human"))
        suggestions[name] = entry
    assignments = "".join(f"{name} = %s, " for name in values)
    row = conn.execute(
        f"UPDATE backlog_items SET {assignments}provenance = %s, suggestions = %s,"
        f" updated_at = now() WHERE id = %s AND workspace_id = %s RETURNING {_COLUMNS}",
        (*values.values(), Jsonb(provenance), Jsonb(suggestions), item_id, workspace_id),
    ).fetchone()
    return _item(row) if row else None


def confirm_fields(
    conn: psycopg.Connection, workspace_id: uuid.UUID, item_id: uuid.UUID, fields: list[str]
) -> StoredItem | None:
    """O usuario confirmou valores sugeridos: `ai_suggested` -> `human`. Campo
    que nao e sugestao fica como esta. None se o item nao e deste workspace."""
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    current = get_item(conn, workspace_id, item_id, lock=True)
    if current is None:
        return None
    provenance = dict(current.provenance)
    suggestions = dict(current.suggestions)
    changed = False
    for name in fields:
        if provenance.get(name) == "ai_suggested":
            provenance[name] = "human"
            if name in suggestions:
                suggestions[name] = dict(suggestions[name], confirmed=True)
            changed = True
    if not changed:
        return current
    row = conn.execute(
        "UPDATE backlog_items SET provenance = %s, suggestions = %s, updated_at = now()"
        f" WHERE id = %s AND workspace_id = %s RETURNING {_COLUMNS}",
        (Jsonb(provenance), Jsonb(suggestions), item_id, workspace_id),
    ).fetchone()
    return _item(row) if row else None


def feedback_texts(
    conn: psycopg.Connection, workspace_id: uuid.UUID, ids: list[uuid.UUID]
) -> list[tuple[uuid.UUID, str | None, str | None, str]]:
    """As linhas de feedback ainda no workspace (id, id original, fonte,
    texto), na ordem pedida. Linha apagada (feedback limpo) fica de fora."""
    if not ids:
        return []
    rows = conn.execute(
        "SELECT id, original_id, source, text FROM feedback_items"
        " WHERE workspace_id = %s AND id = ANY(%s)",
        (workspace_id, ids),
    ).fetchall()
    by_id = {r[0]: (r[0], r[1], r[2], r[3]) for r in rows}
    return [by_id[i] for i in ids if i in by_id]


@dataclass(frozen=True)
class StoredRanking:
    created_at: datetime
    config: dict[str, Any]
    fingerprint: str
    rows: list[dict[str, Any]]
    prompt_version: str
    model: str | None
    mode: str | None
    estimated_cost_usd: float | None
    discarded: int
    retried: bool


def save_ranking(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    config: dict[str, Any],
    fingerprint: str,
    rows: list[dict[str, Any]],
    prompt_version: str,
    model: str | None,
    mode: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
    estimated_cost_usd: float | None,
    discarded: int,
    retried: bool,
) -> None:
    """Guarda a ultima justificativa (uma por workspace: a nova troca a velha)."""
    conn.execute(
        "INSERT INTO backlog_rankings (workspace_id, config, fingerprint, rows, prompt_version,"
        " model, mode, input_tokens, output_tokens, estimated_cost_usd, discarded, retried)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (workspace_id) DO UPDATE SET created_at = now(), config = EXCLUDED.config,"
        " fingerprint = EXCLUDED.fingerprint, rows = EXCLUDED.rows,"
        " prompt_version = EXCLUDED.prompt_version, model = EXCLUDED.model,"
        " mode = EXCLUDED.mode, input_tokens = EXCLUDED.input_tokens,"
        " output_tokens = EXCLUDED.output_tokens,"
        " estimated_cost_usd = EXCLUDED.estimated_cost_usd, discarded = EXCLUDED.discarded,"
        " retried = EXCLUDED.retried",
        (
            workspace_id,
            Jsonb(config),
            fingerprint,
            Jsonb(rows),
            prompt_version,
            model,
            mode,
            input_tokens,
            output_tokens,
            estimated_cost_usd,
            discarded,
            retried,
        ),
    )


def get_ranking(conn: psycopg.Connection, workspace_id: uuid.UUID) -> StoredRanking | None:
    row = conn.execute(
        "SELECT created_at, config, fingerprint, rows, prompt_version, model, mode,"
        " estimated_cost_usd, discarded, retried FROM backlog_rankings WHERE workspace_id = %s",
        (workspace_id,),
    ).fetchone()
    if row is None:
        return None
    return StoredRanking(
        created_at=row[0],
        config=dict(row[1]),
        fingerprint=row[2],
        rows=list(row[3]),
        prompt_version=row[4],
        model=row[5],
        mode=row[6],
        estimated_cost_usd=row[7],
        discarded=row[8],
        retried=row[9],
    )


def story_for_backlog(
    conn: psycopg.Connection, workspace_id: uuid.UUID, generation_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]] | None, dict[str, Any] | None, bool] | None:
    """A story guardada (story, fontes, retrato da oportunidade, se a ligacao
    ainda vale), ou None se nao esta neste workspace."""
    row = conn.execute(
        "SELECT story, sources, opportunity, opportunity_id FROM stories"
        " WHERE workspace_id = %s AND generation_id = %s",
        (workspace_id, generation_id),
    ).fetchone()
    if row is None:
        return None
    return row[0], row[1], row[2], row[3] is not None


# --- Decisoes humanas (F4-S4, US-068) -----------------------------------------


@dataclass(frozen=True)
class StoredDecision:
    id: uuid.UUID
    seq: int
    item_id: uuid.UUID | None
    item_title: str
    action: str
    position: int | None
    reason: str
    decided_by: str
    config: dict[str, Any]
    before: dict[str, Any]
    after: dict[str, Any]
    created_at: datetime


_DECISION_COLUMNS = (
    "id, seq, item_id, item_title, action, position, reason, decided_by, config, before,"
    " after, created_at"
)


def _decision(r: tuple[Any, ...]) -> StoredDecision:
    return StoredDecision(
        id=r[0],
        seq=r[1],
        item_id=r[2],
        item_title=r[3],
        action=r[4],
        position=r[5],
        reason=r[6],
        decided_by=r[7],
        config=dict(r[8] or {}),
        before=dict(r[9] or {}),
        after=dict(r[10] or {}),
        created_at=r[11],
    )


def lock_workspace(conn: psycopg.Connection, workspace_id: uuid.UUID) -> None:
    """Uma decisao por vez no workspace: o "antes" e o "depois" gravados sao
    os de uma tabela que ninguem mudou no meio."""
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))


def current_decisions(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredDecision]:
    """A decisao em vigor de cada item (a ultima; "clear" retira), da mais
    antiga para a mais nova. Item apagado fica de fora (o registro fica).
    As mudancas de roadmap confirmadas (F5-S2, action 'roadmap') estao no
    mesmo registro, mas nao fixam posicao: ficam de fora daqui."""
    rows = conn.execute(
        f"SELECT DISTINCT ON (item_id) {_DECISION_COLUMNS} FROM backlog_decisions"
        " WHERE workspace_id = %s AND item_id IS NOT NULL AND action <> 'roadmap'"
        " ORDER BY item_id, seq DESC",
        (workspace_id,),
    ).fetchall()
    found = [_decision(r) for r in rows]
    return sorted((d for d in found if d.action != "clear"), key=lambda d: d.seq)


def decision_log(
    conn: psycopg.Connection, workspace_id: uuid.UUID, limit: int = 100
) -> list[StoredDecision]:
    """O registro de decisoes, da mais nova para a mais antiga."""
    rows = conn.execute(
        f"SELECT {_DECISION_COLUMNS} FROM backlog_decisions WHERE workspace_id = %s"
        " ORDER BY seq DESC LIMIT %s",
        (workspace_id, limit),
    ).fetchall()
    return [_decision(r) for r in rows]


def record_decision(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    item_id: uuid.UUID,
    item_title: str,
    action: str,
    position: int | None,
    reason: str,
    decided_by: str,
    config: dict[str, Any],
    before: dict[str, Any],
    after: dict[str, Any],
) -> StoredDecision:
    """Acrescenta uma decisao ao registro (nunca muda uma linha antiga)."""
    row = conn.execute(
        "INSERT INTO backlog_decisions (id, workspace_id, item_id, item_title, action, position,"
        " reason, decided_by, config, before, after)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        f" RETURNING {_DECISION_COLUMNS}",
        (
            uuid.uuid4(),
            workspace_id,
            item_id,
            item_title,
            action,
            position,
            reason,
            decided_by,
            Jsonb(config),
            Jsonb(before),
            Jsonb(after),
        ),
    ).fetchone()
    assert row is not None
    return _decision(row)
