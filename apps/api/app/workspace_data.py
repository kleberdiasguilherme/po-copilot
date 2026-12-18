"""Export and delete everything in a workspace (F8-S3, US-086).

The workspace is the only place a visitor's text is kept (ADR-011): documents
and their passages, questions, stories and their versions, imported feedback
and its themes, the backlog and its decision log, the roadmap, workflow runs
and their audit trail. Everything hangs from `workspaces` with ON DELETE
CASCADE, so deleting the row deletes it all in one statement.

`WORKSPACE_TABLES` lists every table that holds workspace data, in export
order. A test reads `information_schema` and fails if a table with a
`workspace_id` column is missing from this list, so a new table cannot be
forgotten by the export or the delete confirmation.

What is never exported: the hash of the workspace token (the token itself is
never stored) and the embedding vectors (1,024 numbers per passage, useless
outside the index and recomputed on upload).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg

from app.chunking import Chunk, rebuild_text

EXPORT_FORMAT = "po-copilot-workspace-export"
EXPORT_VERSION = 1


@dataclass(frozen=True)
class WorkspaceTable:
    name: str
    # SQL ORDER BY of the rows (columns of this table only), so the file is stable.
    order_by: str
    # Columns left out of the export.
    excluded: tuple[str, ...] = ()
    # Tables with no workspace_id column: how to find this workspace's rows.
    where: str = "workspace_id = %s"


WORKSPACE_TABLES: tuple[WorkspaceTable, ...] = (
    WorkspaceTable("documents", "created_at, id"),
    WorkspaceTable("chunks", "document_id, position", excluded=("embedding",)),
    WorkspaceTable("rag_queries", "created_at, id"),
    WorkspaceTable("stories", "created_at, id"),
    WorkspaceTable("story_versions", "created_at, id"),
    WorkspaceTable("feedback_imports", "created_at, id"),
    WorkspaceTable("feedback_items", "import_id, row_number"),
    WorkspaceTable("feedback_theme_runs", "created_at, id"),
    WorkspaceTable("feedback_themes", "position, id"),
    WorkspaceTable(
        "feedback_theme_items",
        "theme_id, item_id",
        where="theme_id IN (SELECT id FROM feedback_themes WHERE workspace_id = %s)",
    ),
    WorkspaceTable("feedback_opportunities", "theme_id, position"),
    WorkspaceTable("backlog_items", "created_at, id"),
    WorkspaceTable("backlog_rankings", "created_at"),
    WorkspaceTable("backlog_decisions", "seq"),
    WorkspaceTable("objectives", "created_at, id"),
    WorkspaceTable("metrics", "created_at, id"),
    WorkspaceTable("roadmap_risks", "created_at, id"),
    WorkspaceTable("workflow_runs", "created_at, id"),
    WorkspaceTable("audit_log", "seq"),
)

# What the delete confirmation names, in plain words (the rest is counted as
# "other records": versions, themes, decisions, audit events...).
CONFIRMATION_LABELS: dict[str, str] = {
    "documents": "documents",
    "chunks": "passages",
    "rag_queries": "questions",
    "stories": "stories",
    "feedback_items": "feedback rows",
    "backlog_items": "backlog items",
    "workflow_runs": "workflow runs",
}

NOT_EXPORTED = (
    "The workspace token: only its SHA-256 hash is stored, and it is not exported.",
    "Embedding vectors of the passages: they only serve the search index.",
)


def _count(conn: psycopg.Connection, table: WorkspaceTable, workspace_id: uuid.UUID) -> int:
    row = conn.execute(
        f"SELECT count(*) FROM {table.name} WHERE {table.where}",  # noqa: S608 - names are constants
        (workspace_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def count_rows(conn: psycopg.Connection, workspace_id: uuid.UUID) -> dict[str, int]:
    """How many rows each workspace table holds for this workspace."""
    return {table.name: _count(conn, table, workspace_id) for table in WORKSPACE_TABLES}


def _rows(conn: psycopg.Connection, table: WorkspaceTable, workspace_id: uuid.UUID) -> list:
    row = conn.execute(
        f"SELECT coalesce(jsonb_agg(to_jsonb(t) - %s::text[] ORDER BY {table.order_by}),"  # noqa: S608
        f" '[]'::jsonb) FROM {table.name} t WHERE {table.where}",
        (list(table.excluded), workspace_id),
    ).fetchone()
    return list(row[0]) if row and row[0] is not None else []


def _with_document_text(documents: list, chunks: list) -> list:
    """Each document with its text rebuilt from its passages (the text itself is
    only stored in the passages)."""
    by_document: dict[str, list[Chunk]] = {}
    for chunk in chunks:
        by_document.setdefault(str(chunk["document_id"]), []).append(
            Chunk(
                int(chunk["position"]),
                chunk["text"],
                int(chunk["char_start"]),
                int(chunk["char_end"]),
            )
        )
    return [{**doc, "text": rebuild_text(by_document.get(str(doc["id"]), []))} for doc in documents]


def export_workspace(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    created_at: datetime,
    last_used_at: datetime,
    retention_days: int,
    now: datetime,
) -> dict:
    """Everything in the workspace as one JSON-ready dict. Call after
    authenticate, in the same transaction (a consistent snapshot)."""
    tables = {table.name: _rows(conn, table, workspace_id) for table in WORKSPACE_TABLES}
    tables["documents"] = _with_document_text(tables["documents"], tables["chunks"])
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": now.isoformat(),
        "workspace": {
            "id": str(workspace_id),
            "created_at": created_at.isoformat(),
            "last_used_at": last_used_at.isoformat(),
            "expires_at": (last_used_at + timedelta(days=retention_days)).isoformat(),
            "retention_days": retention_days,
        },
        "not_exported": list(NOT_EXPORTED),
        "counts": {name: len(rows) for name, rows in tables.items()},
        "tables": tables,
    }


def confirmation(counts: dict[str, int]) -> dict[str, int]:
    """The delete confirmation: the named kinds, then everything else together."""
    named = {label: counts.get(name, 0) for name, label in CONFIRMATION_LABELS.items()}
    named["other records"] = sum(
        count for name, count in counts.items() if name not in CONFIRMATION_LABELS
    )
    return named
