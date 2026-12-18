"""O registro de cada pergunta (US-053): a tabela rag_queries.

Uma linha por pergunta respondida: a pergunta, os ids dos trechos usados,
modelo, modo, tokens, latencia, custo estimado, not_found (e o motivo),
citacoes removidas, a similaridade do melhor trecho e, depois, o voto.

A pergunta e do visitante: fica so aqui, pendurada no workspace (some com ele
em 7 dias, por cascata), e nunca vai para o log. Nada da chave do visitante
entra nesta tabela: nem a chave, nem um pedaco dela.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

import psycopg

Vote = Literal["useful", "not_useful"]


@dataclass(frozen=True)
class QueryRecord:
    workspace_id: uuid.UUID
    question: str
    # Os trechos que foram ao modelo (os que passaram do limiar); num
    # not_found sem modelo, os mais proximos que a busca trouxe.
    chunk_ids: list[uuid.UUID]
    model: str | None
    mode: str | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    estimated_cost_usd: float | None
    not_found: bool
    not_found_reason: str | None
    citations_removed: int
    top_similarity: float | None


def insert_query(conn: psycopg.Connection, record: QueryRecord) -> uuid.UUID:
    query_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO rag_queries (id, workspace_id, question, chunk_ids, model, mode,"
        " input_tokens, output_tokens, latency_ms, estimated_cost_usd, not_found,"
        " not_found_reason, citations_removed, top_similarity)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            query_id,
            record.workspace_id,
            record.question,
            record.chunk_ids,
            record.model,
            record.mode,
            record.input_tokens,
            record.output_tokens,
            record.latency_ms,
            (
                Decimal(f"{record.estimated_cost_usd:.6f}")
                if record.estimated_cost_usd is not None
                else None
            ),
            record.not_found,
            record.not_found_reason,
            record.citations_removed,
            record.top_similarity,
        ),
    )
    return query_id


def set_vote(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    query_id: uuid.UUID,
    vote: Vote,
    *,
    example_consent: bool = False,
) -> bool:
    """Grava (ou troca) o voto. False se a pergunta nao e deste workspace: quem
    chama responde 404, sem dizer se existe noutro.

    O consentimento (F6-S4, US-079) acompanha o voto: votar de novo sem a
    caixa marcada retira o consentimento, e ele so vale num "not_useful"."""
    cur = conn.execute(
        "UPDATE rag_queries SET vote = %s, example_consent = %s"
        " WHERE id = %s AND workspace_id = %s",
        (vote, example_consent and vote == "not_useful", query_id, workspace_id),
    )
    return cur.rowcount > 0
