"""Workspace anonimo: id + token, retencao de 7 dias e limites (US-049, ADR-011).

Sem login. O servidor emite o par, o navegador guarda, e o banco guarda so o
sha256 do token. Quem nao tem o token recebe o mesmo 404 de um workspace que
nao existe: nao da para descobrir quais ids existem.

Retencao preguicosa: toda requisicao que usa o banco apaga antes os workspaces
parados ha mais de 7 dias (com documentos, chunks e perguntas, por cascata).
Um cron no Render custaria; esta limpeza nao custa nada.
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

import psycopg

from app import limits
from app.chunking import Chunk, estimate_tokens, rebuild_text

# ADR-011. Os mesmos numeros aparecem na resposta do POST /api/workspaces, para
# a tela mostrar o que vale sem repeti-los.
RETENTION_DAYS = 7
MAX_DOCUMENTS = limits.MAX_DOCUMENTS_PER_WORKSPACE
MAX_DOCUMENT_BYTES = limits.MAX_DOCUMENT_BYTES
DOCUMENT_FORMATS = ("paste", "txt", "md", "csv")

# Mostrado em todo upload (F1-S3): a resposta da API leva o texto, e a tela da
# sessao 4 o exibe junto do campo, sem reescreve-lo.
UPLOAD_NOTICE = (
    "Demo workspace — do not upload confidential data. "
    f"Deleted after {RETENTION_DAYS} days of inactivity."
)


class WorkspaceFullError(Exception):
    """O workspace ja tem MAX_DOCUMENTS documentos."""


class DocumentTooLargeError(Exception):
    """O documento passa de MAX_DOCUMENT_BYTES."""


@dataclass(frozen=True)
class NewWorkspace:
    id: uuid.UUID
    # Devolvido uma vez, na criacao. Nao fica em lugar nenhum do servidor.
    token: str


@dataclass(frozen=True)
class Workspace:
    id: uuid.UUID
    created_at: datetime
    last_used_at: datetime
    document_count: int


def hash_token(token: str) -> str:
    # sha256 sem sal basta: o token tem 256 bits aleatorios, nao e uma senha
    # escolhida por alguem, entao nao ha dicionario para atacar.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def purge_expired(conn: psycopg.Connection) -> int:
    """Apaga os workspaces sem uso ha mais de RETENTION_DAYS. Devolve quantos."""
    cur = conn.execute(
        "DELETE FROM workspaces WHERE last_used_at < now() - make_interval(days => %s)",
        (RETENTION_DAYS,),
    )
    return cur.rowcount


def count_workspaces(conn: psycopg.Connection) -> int:
    row = conn.execute("SELECT count(*) FROM workspaces").fetchone()
    return int(row[0]) if row else 0


def create_workspace(conn: psycopg.Connection) -> NewWorkspace:
    workspace_id = uuid.uuid4()
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO workspaces (id, token_hash) VALUES (%s, %s)",
        (workspace_id, hash_token(token)),
    )
    return NewWorkspace(workspace_id, token)


def authenticate(conn: psycopg.Connection, workspace_id: uuid.UUID, token: str) -> Workspace | None:
    """O workspace, se o token confere; None se nao existe OU se o token nao
    confere (quem chama responde 404 nos dois casos). Usar conta como uso: o
    relogio dos 7 dias recomeca."""
    row = conn.execute(
        "SELECT token_hash FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,)
    ).fetchone()
    if row is None or not hmac.compare_digest(row[0], hash_token(token)):
        return None
    touched = conn.execute(
        "UPDATE workspaces SET last_used_at = now() WHERE id = %s"
        " RETURNING created_at, last_used_at,"
        " (SELECT count(*) FROM documents WHERE workspace_id = %s)",
        (workspace_id, workspace_id),
    ).fetchone()
    assert touched is not None
    return Workspace(workspace_id, touched[0], touched[1], int(touched[2]))


def delete_workspace(conn: psycopg.Connection, workspace_id: uuid.UUID) -> None:
    """Apaga o workspace e tudo o que pende dele (cascata). Chame depois de
    authenticate."""
    conn.execute("DELETE FROM workspaces WHERE id = %s", (workspace_id,))


def insert_document(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    *,
    title: str,
    source_format: str,
    content: str,
) -> uuid.UUID:
    """Grava um documento respeitando os limites (ingestao, US-050).

    O limite de documentos e conferido com a linha do workspace travada: duas
    requisicoes ao mesmo tempo nao fazem um 11o documento entrar. O texto em
    si nao fica aqui: vai para os trechos (insert_chunks).
    """
    data = content.encode("utf-8")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentTooLargeError
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    row = conn.execute(
        "SELECT count(*) FROM documents WHERE workspace_id = %s", (workspace_id,)
    ).fetchone()
    if row and row[0] >= MAX_DOCUMENTS:
        raise WorkspaceFullError
    document_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO documents (id, workspace_id, title, source_format, size_bytes,"
        " content_sha256) VALUES (%s, %s, %s, %s, %s, %s)",
        (
            document_id,
            workspace_id,
            title,
            source_format,
            len(data),
            hashlib.sha256(data).hexdigest(),
        ),
    )
    return document_id


@dataclass(frozen=True)
class DocumentSummary:
    id: uuid.UUID
    title: str
    source_format: str
    size_bytes: int
    chunk_count: int
    created_at: datetime


def list_documents(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[DocumentSummary]:
    """Os documentos do workspace, do mais antigo ao mais novo. Chame depois de
    authenticate. O texto nao sai daqui: a lista so mostra o que a tela usa."""
    rows = conn.execute(
        "SELECT d.id, d.title, d.source_format, d.size_bytes,"
        " (SELECT count(*) FROM chunks c WHERE c.document_id = d.id), d.created_at"
        " FROM documents d WHERE d.workspace_id = %s ORDER BY d.created_at, d.id",
        (workspace_id,),
    ).fetchall()
    return [DocumentSummary(r[0], r[1], r[2], int(r[3]), int(r[4]), r[5]) for r in rows]


def delete_document(
    conn: psycopg.Connection, workspace_id: uuid.UUID, document_id: uuid.UUID
) -> bool:
    """Apaga o documento e os trechos dele (cascata). False se o documento nao
    e deste workspace: quem chama responde 404, sem dizer se existe noutro."""
    cur = conn.execute(
        "DELETE FROM documents WHERE id = %s AND workspace_id = %s", (document_id, workspace_id)
    )
    return cur.rowcount > 0


@dataclass(frozen=True)
class StoredDocument:
    """Um documento remontado dos trechos, para a reindexacao (US-052)."""

    id: uuid.UUID
    title: str
    content_sha256: str
    chunks: list[Chunk]

    @property
    def text(self) -> str:
        return rebuild_text(self.chunks)

    @property
    def intact(self) -> bool:
        """O texto remontado e o que foi enviado (mesmo sha256)."""
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest() == self.content_sha256


def load_document(
    conn: psycopg.Connection, workspace_id: uuid.UUID, document_id: uuid.UUID
) -> StoredDocument | None:
    """O documento e os trechos dele, com a linha do documento travada ate o
    fim da transacao: duas reindexacoes ao mesmo tempo nao se misturam. None
    se o documento nao e deste workspace."""
    row = conn.execute(
        "SELECT title, content_sha256 FROM documents WHERE id = %s AND workspace_id = %s"
        " FOR UPDATE",
        (document_id, workspace_id),
    ).fetchone()
    if row is None:
        return None
    rows = conn.execute(
        "SELECT position, text, char_start, char_end FROM chunks"
        " WHERE document_id = %s ORDER BY position",
        (document_id,),
    ).fetchall()
    chunks = [Chunk(int(r[0]), r[1], int(r[2]), int(r[3])) for r in rows]
    return StoredDocument(document_id, row[0], row[1], chunks)


def replace_chunks(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    source_title: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    """Troca os trechos do documento pelos novos. Na mesma transacao de quem
    chama: se algo falhar, os trechos antigos continuam."""
    conn.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
    insert_chunks(
        conn,
        workspace_id,
        document_id,
        source_title=source_title,
        chunks=chunks,
        vectors=vectors,
    )


def count_chunks(conn: psycopg.Connection, workspace_id: uuid.UUID) -> int:
    row = conn.execute(
        "SELECT count(*) FROM chunks WHERE workspace_id = %s AND embedding IS NOT NULL",
        (workspace_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def insert_chunks(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    source_title: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    """Grava os trechos de um documento, cada um com o seu vetor."""
    if len(chunks) != len(vectors):
        raise ValueError(f"{len(chunks)} chunks but {len(vectors)} vectors")
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO chunks (id, document_id, workspace_id, position, text, source_title,"
            " token_count, embedding, char_start, char_end)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s)",
            [
                (
                    uuid.uuid4(),
                    document_id,
                    workspace_id,
                    chunk.position,
                    chunk.text,
                    source_title,
                    estimate_tokens(chunk.text),
                    # O formato de texto do pgvector: sem adaptador novo.
                    "[" + ",".join(repr(float(x)) for x in vector) + "]",
                    chunk.char_start,
                    chunk.char_end,
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )
