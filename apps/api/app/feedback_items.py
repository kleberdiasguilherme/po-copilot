"""Feedback importado num workspace: tabela `feedback_items` (F3, US-061).

Cada linha guarda o id original da linha do arquivo (quando mapeado) e o
numero da linha: a sessao 3 liga cada tema e cada citacao a linha de onde
veio. Nada e apagado pela limpeza: duplicatas apontam para a primeira linha
do grupo e o ruido ganha um motivo.

Teto por workspace: 2.000 linhas e 1 MB de texto somados. Com o teto global
de 200 workspaces (ADR-011), o pior caso e ~200 MB de texto (mais indices),
somado aos de documentos e stories, acima do 0,5 GB do Neon free, como ja e
hoje: o que segura e o uso real (o dataset sintetico de 300 linhas tem ~20
KB) e o teto global.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

import psycopg

from app.feedback_import import (
    MAX_CONTENT_BYTES,
    MAX_ROWS_PER_IMPORT,
    ParsedImport,
    find_duplicates,
    noise_reason,
)

MAX_ITEMS_PER_WORKSPACE = MAX_ROWS_PER_IMPORT
MAX_TEXT_BYTES_PER_WORKSPACE = MAX_CONTENT_BYTES

ItemFilter = Literal["all", "duplicates", "noise"]


class FeedbackFullError(Exception):
    """A importacao passaria do teto de linhas ou de texto do workspace."""


@dataclass(frozen=True)
class ImportResult:
    import_id: uuid.UUID
    imported: int
    noise: int


def _stats(conn: psycopg.Connection, workspace_id: uuid.UUID) -> tuple[int, int]:
    row = conn.execute(
        "SELECT count(*), coalesce(sum(octet_length(text)), 0) FROM feedback_items"
        " WHERE workspace_id = %s",
        (workspace_id,),
    ).fetchone()
    assert row is not None
    return int(row[0]), int(row[1])


def insert_import(
    conn: psycopg.Connection, workspace_id: uuid.UUID, parsed: ParsedImport
) -> ImportResult:
    """Grava as linhas (com o ruido marcado) e recalcula as duplicatas do
    workspace inteiro. A linha do workspace fica travada: duas importacoes ao
    mesmo tempo nao passam juntas do teto."""
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    count, size = _stats(conn, workspace_id)
    new_size = sum(len(r.text.encode("utf-8")) for r in parsed.rows)
    if (
        count + len(parsed.rows) > MAX_ITEMS_PER_WORKSPACE
        or size + new_size > MAX_TEXT_BYTES_PER_WORKSPACE
    ):
        raise FeedbackFullError
    import_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO feedback_imports (id, workspace_id, source_format, row_count)"
        " VALUES (%s, %s, %s, %s)",
        (import_id, workspace_id, parsed.source_format, len(parsed.rows)),
    )
    reasons = [noise_reason(r.text) for r in parsed.rows]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO feedback_items (id, workspace_id, import_id, row_number, original_id,"
            " text, feedback_date, source, segment, noise_reason)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    uuid.uuid4(),
                    workspace_id,
                    import_id,
                    r.row_number,
                    r.original_id,
                    r.text,
                    r.feedback_date,
                    r.source,
                    r.segment,
                    reason,
                )
                for r, reason in zip(parsed.rows, reasons, strict=True)
            ],
        )
    refresh_duplicates(conn, workspace_id)
    return ImportResult(import_id, len(parsed.rows), sum(r is not None for r in reasons))


def refresh_duplicates(conn: psycopg.Connection, workspace_id: uuid.UUID) -> None:
    """Agrupa as duplicatas de todas as linhas do workspace que nao sao ruido,
    na ordem de importacao: a primeira linha de cada grupo e a canonica."""
    rows = conn.execute(
        "SELECT i.id, i.text FROM feedback_items i JOIN feedback_imports m ON m.id = i.import_id"
        " WHERE i.workspace_id = %s AND i.noise_reason IS NULL"
        " ORDER BY m.created_at, m.id, i.row_number",
        (workspace_id,),
    ).fetchall()
    links = find_duplicates([r[1] for r in rows])
    conn.execute(
        "UPDATE feedback_items SET duplicate_of = NULL, duplicate_kind = NULL"
        " WHERE workspace_id = %s AND duplicate_of IS NOT NULL",
        (workspace_id,),
    )
    updates = [
        (rows[link.canonical][0], link.kind, rows[index][0])
        for index, link in enumerate(links)
        if link is not None
    ]
    if updates:
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE feedback_items SET duplicate_of = %s, duplicate_kind = %s WHERE id = %s",
                updates,
            )


@dataclass(frozen=True)
class FeedbackSummary:
    total: int
    noise: int
    duplicate_groups: int
    rows_in_duplicate_groups: int
    imports: int
    text_bytes: int


def summarize(conn: psycopg.Connection, workspace_id: uuid.UUID) -> FeedbackSummary:
    row = conn.execute(
        "SELECT count(*),"
        " count(*) FILTER (WHERE noise_reason IS NOT NULL),"
        " count(DISTINCT duplicate_of),"
        " count(*) FILTER (WHERE duplicate_of IS NOT NULL),"
        " (SELECT count(*) FROM feedback_imports WHERE workspace_id = %s),"
        " coalesce(sum(octet_length(text)), 0)"
        " FROM feedback_items WHERE workspace_id = %s",
        (workspace_id, workspace_id),
    ).fetchone()
    assert row is not None
    groups = int(row[2])
    return FeedbackSummary(
        total=int(row[0]),
        noise=int(row[1]),
        duplicate_groups=groups,
        # Cada grupo conta tambem a sua linha canonica.
        rows_in_duplicate_groups=int(row[3]) + groups,
        imports=int(row[4]),
        text_bytes=int(row[5]),
    )


@dataclass(frozen=True)
class StoredItem:
    id: uuid.UUID
    import_id: uuid.UUID
    row_number: int
    original_id: str | None
    text: str
    feedback_date: date | None
    source: str | None
    segment: str | None
    noise_reason: str | None
    duplicate_of: uuid.UUID | None
    duplicate_kind: str | None
    # Na linha canonica: quantas linhas o grupo tem, ela inclusa. 1 sem grupo.
    duplicate_count: int
    created_at: datetime
    # A linha canonica, para a tela nomear ("Duplicate of FB-0014") mesmo
    # quando ela esta noutra pagina.
    duplicate_of_original_id: str | None = None
    duplicate_of_row_number: int | None = None


_FILTERS: dict[ItemFilter, str] = {
    "all": "",
    "noise": " AND i.noise_reason IS NOT NULL",
    "duplicates": (
        " AND (i.duplicate_of IS NOT NULL OR EXISTS"
        " (SELECT 1 FROM feedback_items d WHERE d.duplicate_of = i.id))"
    ),
}


def list_items(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    item_filter: ItemFilter = "all",
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[StoredItem], int]:
    """Uma pagina das linhas, na ordem de importacao, e o total do filtro."""
    where = "i.workspace_id = %s" + _FILTERS[item_filter]
    total_row = conn.execute(
        f"SELECT count(*) FROM feedback_items i WHERE {where}", (workspace_id,)
    ).fetchone()
    # Na lista de duplicatas, cada copia vem logo depois da sua linha canonica.
    order = (
        "coalesce(cm.created_at, m.created_at), coalesce(cm.id, m.id),"
        " coalesce(c.row_number, i.row_number), i.duplicate_of IS NOT NULL,"
        " m.created_at, m.id, i.row_number"
        if item_filter == "duplicates"
        else "m.created_at, m.id, i.row_number"
    )
    rows = conn.execute(
        "SELECT i.id, i.import_id, i.row_number, i.original_id, i.text, i.feedback_date,"
        " i.source, i.segment, i.noise_reason, i.duplicate_of, i.duplicate_kind,"
        " 1 + (SELECT count(*) FROM feedback_items d WHERE d.duplicate_of = i.id), i.created_at,"
        " c.original_id, c.row_number"
        " FROM feedback_items i JOIN feedback_imports m ON m.id = i.import_id"
        " LEFT JOIN feedback_items c ON c.id = i.duplicate_of"
        " LEFT JOIN feedback_imports cm ON cm.id = c.import_id"
        f" WHERE {where} ORDER BY {order} LIMIT %s OFFSET %s",
        (workspace_id, limit, offset),
    ).fetchall()
    items = [
        StoredItem(
            id=r[0],
            import_id=r[1],
            row_number=int(r[2]),
            original_id=r[3],
            text=r[4],
            feedback_date=r[5],
            source=r[6],
            segment=r[7],
            noise_reason=r[8],
            duplicate_of=r[9],
            duplicate_kind=r[10],
            duplicate_count=int(r[11]),
            created_at=r[12],
            duplicate_of_original_id=r[13],
            duplicate_of_row_number=int(r[14]) if r[14] is not None else None,
        )
        for r in rows
    ]
    return items, int(total_row[0]) if total_row else 0


def delete_all(conn: psycopg.Connection, workspace_id: uuid.UUID) -> int:
    """Apaga todo o feedback do workspace (as linhas saem em cascata) e os
    temas gerados a partir dele."""
    conn.execute("DELETE FROM feedback_theme_runs WHERE workspace_id = %s", (workspace_id,))
    cur = conn.execute("DELETE FROM feedback_imports WHERE workspace_id = %s", (workspace_id,))
    return cur.rowcount
