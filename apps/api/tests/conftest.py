"""Fixtures de banco para os testes de integracao (F1, US-048).

Os testes de integracao rodam num Postgres de verdade com pgvector: na CI, o
service container `pgvector/pgvector:pg18` (ADR-001). Sem TEST_DATABASE_URL
eles sao pulados, e o resto da suite roda igual.

Cada sessao de testes cria um schema proprio (`test_<hex>`) e o apaga no fim:
nada encosta nas tabelas do schema public, mesmo se a URL apontar para um banco
que ja tem dados.
"""

import os
import uuid
from collections.abc import Iterator

import pytest
from psycopg import sql

from app import main
from app.db import Database
from app.migrations import apply_migrations

TABLES = ("workspaces", "feedback", "usage_events", "invites")


@pytest.fixture(autouse=True)
def no_real_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nenhum teste usa o DATABASE_URL do .env (o Neon de producao).

    Local, o apps/api/.env tem a URL real, e sem isto um teste de feedback
    gravaria votos falsos no banco publicado. Quem precisa de banco troca
    get_optional_database pelo `pg` abaixo.
    """
    monkeypatch.setattr(main, "database", None)


@pytest.fixture(scope="session")
def pg_schema_db() -> Iterator[Database]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        # Na CI, pular em silencio esconderia um container quebrado.
        if os.environ.get("REQUIRE_DATABASE_TESTS"):
            pytest.fail("REQUIRE_DATABASE_TESTS is set but TEST_DATABASE_URL is empty")
        pytest.skip("TEST_DATABASE_URL not set: integration tests need Postgres with pgvector")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = Database(url)
    with admin.connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield Database(url, schema=schema)
    finally:
        with admin.connect() as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def pg(pg_schema_db: Database) -> Database:
    """O banco de teste com as migracoes aplicadas e as tabelas vazias."""
    apply_migrations(pg_schema_db)
    with pg_schema_db.connect() as conn:
        # Cascata: documentos, chunks e perguntas saem junto com os workspaces.
        conn.execute(
            sql.SQL("TRUNCATE {} CASCADE").format(
                sql.SQL(", ").join(sql.Identifier(t) for t in TABLES)
            )
        )
    return pg_schema_db
