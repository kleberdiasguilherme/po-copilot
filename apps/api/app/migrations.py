"""Migracoes em SQL versionado, aplicadas no startup (US-048).

Os arquivos ficam em apps/api/migrations/NNN_nome.sql e rodam em ordem de
numero. Cada um roda numa transacao propria e fica registrado em
`schema_migrations`; o que ja esta registrado e pulado. Aplicar duas vezes nao
muda nada.

Sem Alembic (ADR-011): o esquema e SQL puro, sem ORM, e um runner de 40
linhas e mais simples de ler do que a configuracao do Alembic. Nao ha
migracao para tras: corrigir e escrever o arquivo seguinte.
"""

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from app.db import Database

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
FILE_PATTERN = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")

# Chave do pg_advisory_xact_lock: dois processos subindo juntos (um deploy do
# Render sobrepoe a instancia velha e a nova) nao aplicam a mesma migracao.
# Lock de transacao, e nao de sessao, porque o pooler do Neon (PgBouncer) troca
# a conexao do servidor entre transacoes.
LOCK_KEY = 4_801_001


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    sql: str


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Os arquivos de migracao, em ordem. Nome fora do padrao e erro, nao
    arquivo ignorado: um 1_init.sql esquecido seria uma migracao que nunca roda."""
    migrations = []
    for path in sorted(directory.glob("*.sql")):
        match = FILE_PATTERN.match(path.name)
        if not match:
            raise ValueError(f"Migration file name must look like 001_name.sql: {path.name}")
        migrations.append(Migration(match.group(1), path.stem, path.read_text(encoding="utf-8")))
    versions = [m.version for m in migrations]
    if len(set(versions)) != len(versions):
        raise ValueError(f"Two migrations share a version number: {versions}")
    return migrations


def apply_migrations(db: Database, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Aplica as migracoes pendentes. Devolve os nomes das que rodaram agora."""
    applied_now = []
    with db.connect(autocommit=True) as conn:
        for migration in discover(directory):
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS schema_migrations ("
                    " version text PRIMARY KEY,"
                    " name text NOT NULL,"
                    " applied_at timestamptz NOT NULL DEFAULT now())"
                )
                # Conferido depois do lock: outro processo pode ter acabado de
                # aplicar esta mesma migracao.
                done = conn.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = %s", (migration.version,)
                ).fetchone()
                if done:
                    continue
                # Sem parametros, o psycopg aceita varios comandos numa string.
                conn.execute(migration.sql)  # type: ignore[call-overload]
                conn.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)",
                    (migration.version, migration.name),
                )
                applied_now.append(migration.name)
    logger.info("migrations applied=%s", ",".join(applied_now) or "none")
    db.ready = True
    return applied_now


_ensure_lock = threading.Lock()


def ensure_migrated(db: Database) -> None:
    """Aplica as migracoes uma vez por processo. Se o startup falhou (o Neon
    demorou a acordar, por exemplo), a proxima requisicao tenta de novo, em
    vez de o banco ficar fora ate o proximo deploy. Levanta se falhar."""
    if db.ready:
        return
    with _ensure_lock:
        if not db.ready:
            apply_migrations(db)
