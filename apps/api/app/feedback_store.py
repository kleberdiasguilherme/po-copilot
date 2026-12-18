"""O voto sobre uma story (US-042) na tabela `feedback` (F1, US-048).

So metadados, como no log: id da geracao, versao do prompt, voto e motivos.
Nada de texto da story, descricao ou IP.

A excecao (F6-S4, US-079): num voto "not useful" em que o usuario marcou a
caixa de consentimento, a descricao vai junto, ja anonimizada por quem chama,
para virar caso candidato de eval. Esse texto some depois de
EXAMPLE_RETENTION_DAYS; o voto fica.
"""

import psycopg

EXAMPLE_RETENTION_DAYS = 30


def insert_feedback(
    conn: psycopg.Connection,
    *,
    generation_id: str,
    prompt_version: str,
    vote: str,
    reasons: list[str],
    example_consent: bool = False,
    example_text: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO feedback"
        " (generation_id, prompt_version, vote, reasons, example_consent, example_text)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (generation_id, prompt_version, vote, reasons, example_consent, example_text),
    )


def purge_expired_examples(conn: psycopg.Connection) -> int:
    """Apaga o texto dos exemplos com mais de EXAMPLE_RETENTION_DAYS. Devolve
    quantos votos perderam o texto."""
    cur = conn.execute(
        "UPDATE feedback SET example_text = NULL"
        " WHERE example_text IS NOT NULL"
        " AND created_at < now() - make_interval(days => %s)",
        (EXAMPLE_RETENTION_DAYS,),
    )
    return cur.rowcount
