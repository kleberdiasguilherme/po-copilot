"""Acesso ao Postgres (Neon em producao, container pgvector na CI).

Uma conexao por requisicao, sem pool, de proposito (ADR-011): o Neon gratuito
suspende o compute depois de 5 minutos sem conexao aberta, e um pool com
conexoes ociosas o manteria acordado o dia todo, gastando as horas de compute
do plano. O preco e o handshake TLS em cada requisicao que usa o banco, que
nesta fase sao poucas (workspaces, feedback).

Sem DATABASE_URL a API sobe do mesmo jeito: o gerador de story nao depende do
banco, e as rotas que dependem respondem 503.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg import sql


class Database:
    """Abre conexoes com a URL configurada. `schema` e so para os testes, que
    rodam isolados num schema proprio."""

    def __init__(self, url: str, *, schema: str | None = None, connect_timeout: int = 15):
        self._url = url
        self._schema = schema
        # O Neon pode estar suspenso: acordar leva alguns segundos.
        self._connect_timeout = connect_timeout
        # Vira True quando as migracoes rodaram neste processo (migrations.py).
        self.ready = False

    @contextmanager
    def connect(self, *, autocommit: bool = False) -> Iterator[psycopg.Connection]:
        """Uma conexao. Sem autocommit, o bloco inteiro e uma transacao: commit
        no fim, rollback se levantar excecao."""
        with psycopg.connect(
            self._url, connect_timeout=self._connect_timeout, autocommit=autocommit
        ) as conn:
            if self._schema:
                # Depois de conectar, e nao no `options` da URL: o pooler do
                # Neon (PgBouncer) recusa parametros de startup.
                conn.execute(
                    sql.SQL("SET search_path TO {}, public").format(sql.Identifier(self._schema))
                )
            yield conn
