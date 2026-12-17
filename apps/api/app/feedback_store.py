"""O voto sobre uma story (US-042) na tabela `feedback` (F1, US-048).

So metadados, como no log: id da geracao, versao do prompt, voto e motivos.
Nada de texto da story, descricao ou IP.
"""

import psycopg


def insert_feedback(
    conn: psycopg.Connection,
    *,
    generation_id: str,
    prompt_version: str,
    vote: str,
    reasons: list[str],
) -> None:
    conn.execute(
        "INSERT INTO feedback (generation_id, prompt_version, vote, reasons)"
        " VALUES (%s, %s, %s, %s)",
        (generation_id, prompt_version, vote, reasons),
    )
