"""Stories guardadas no workspace, com as edicoes do usuario (US-056).

Sem workspace, a story vive so no navegador. Com workspace, o navegador tambem
a grava aqui: a edicao sobrevive a um navegador limpo, e a Sessao 4 pendura as
versoes nesta tabela. Tudo pende do workspace por cascata, entao a retencao de
7 dias (ADR-011) e o "Delete workspace" levam as stories junto.

O texto e do visitante: fica so aqui e nunca vai para o log (o log leva ids).

`edited_sections` e a proveniencia: as secoes que o usuario mudou a mao. Um
refinamento da IA nao sobrescreve essas secoes sem o usuario confirmar
(`protect_edits`).
"""

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, get_args

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import limits

# Os tetos de armazenamento (F2-S4; os da S3 eram 50 stories e 64 KB de trechos,
# e o pior caso passava de 1 GB com 200 workspaces).
#
# Uso real: uma story v3 tem ~6 KB e os 6 trechos de fonte, ~25 KB no maximo;
# um workspace cheio (20 stories, 30 versoes) fica em ~0,8 MB.
#
# Pior caso, so atingido de proposito (cada story e cada versao no teto de
# bytes): 20 x (32 + 32 KB) + 30 versoes x 32 KB = ~2,2 MB por workspace. Com o
# teto global de 200 workspaces (ADR-011), ~450 MB de stories, somados aos ~520
# MB de documentos do ADR-011: o pior caso inteiro NAO cabe no 0,5 GB do Neon
# free. O que segura e o uso real (ordens de grandeza abaixo) e o teto global;
# se encher, o Neon recusa a escrita e a API responde 503.
MAX_STORIES = limits.MAX_STORIES_PER_WORKSPACE
# A story editada, em JSON: ~5x uma story v3 gerada.
MAX_STORY_JSON_BYTES = 32 * 1024
# Os trechos que foram ao modelo, em JSON.
MAX_SOURCES_JSON_BYTES = 32 * 1024
# As versoes (US-058) guardadas: as mais novas de cada story, e as mais novas
# do workspace. As mais antigas saem quando entra uma nova.
MAX_VERSIONS_PER_STORY = 10
MAX_VERSIONS_PER_WORKSPACE = 30

# As secoes que a tela deixa editar. "story" e o titulo com o "As a / I want /
# so that". O problema com evidencia fica de fora de proposito: as citacoes
# dele sao conferidas pelo codigo contra a fonte, e editar livremente quebraria
# essa garantia.
EditableSection = Literal[
    "story",
    "assumptions",
    "acceptance_criteria",
    "definition_of_done",
    "edge_cases",
    "open_questions",
    "out_of_scope",
    "success_metric",
]
EDITABLE_SECTIONS: tuple[str, ...] = get_args(EditableSection)

# Os campos da story que cada secao cobre.
SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "story": ("title", "as_a", "i_want", "so_that"),
    "assumptions": ("assumptions",),
    "acceptance_criteria": ("acceptance_criteria",),
    "definition_of_done": ("definition_of_done",),
    "edge_cases": ("edge_cases",),
    "open_questions": ("open_questions",),
    "out_of_scope": ("out_of_scope",),
    "success_metric": ("success_metric",),
}


class StoryLimitError(Exception):
    """O workspace ja tem MAX_STORIES stories."""


# Quem fez a versao e o que fez (US-058). "generate" e "edit" vem da tela; as
# outras sao as acoes do refinamento (US-057, app/refine.py).
VersionAuthor = Literal["ai", "user"]
VersionAction = Literal[
    "generate",
    "edit",
    "shorten",
    "split",
    "remove_assumptions",
    "add_questions",
    "criteria_only",
]


class VersionIn(BaseModel):
    """O que a gravacao acrescenta ao historico de versoes."""

    model_config = ConfigDict(extra="forbid")

    author: VersionAuthor
    action: VersionAction
    # A secao que a acao tocou; null numa geracao.
    section: EditableSection | None = None


# Mais frouxo que o schema do modelo (UserStoryV3): o usuario pode deixar so 2
# criterios, ou apagar todas as perguntas. O que se confere aqui e o formato que
# a tela renderiza sem quebrar, e o tamanho.
class StoredCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str
    given: list[str]
    when: list[str]
    then: list[str]


class StoredStory(BaseModel):
    # extra="allow": os campos do v3 (problem_and_evidence) e os de versoes
    # futuras passam como vieram; o teto de bytes cobre o tamanho.
    model_config = ConfigDict(extra="allow")

    title: str
    as_a: str
    i_want: str
    so_that: str
    assumptions: list[str]
    acceptance_criteria: list[StoredCriterion]
    definition_of_done: list[str]
    edge_cases: list[str]
    open_questions: list[str]
    out_of_scope: list[str]
    success_metric: dict[str, Any]
    size_warning: dict[str, Any]


def _json_bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


class OpportunityLink(BaseModel):
    """De qual oportunidade de feedback a story saiu (F3-S4, US-064).

    O id liga a story a oportunidade enquanto ela existir; o resto e o retrato
    que fica quando os temas sao gerados de novo e a oportunidade some."""

    model_config = ConfigDict(extra="forbid")

    opportunity_id: uuid.UUID
    title: str = Field(min_length=1, max_length=120)
    theme_id: uuid.UUID
    theme_name: str = Field(min_length=1, max_length=80)


class StoryRecordIn(BaseModel):
    """O corpo do PUT: a story como a tela a mostra, edicoes incluidas."""

    model_config = ConfigDict(extra="forbid")

    prompt_version: str = Field(min_length=1, max_length=64)
    input: str = Field(min_length=1, max_length=limits.MAX_DESCRIPTION_CHARS)
    story: StoredStory
    sources: list[dict[str, Any]] | None = None
    edited_sections: list[EditableSection] = Field(default_factory=list)
    # Com `version`, esta gravacao vira uma versao nova (US-058), com a story
    # como veio. Sem ela, so troca a gravada (a API de antes da S4).
    version: VersionIn | None = None
    # F3-S4: so na story criada a partir de uma oportunidade. Ausente numa
    # gravacao seguinte (uma edicao), a ligacao gravada continua.
    opportunity: OpportunityLink | None = None

    @field_validator("story")
    @classmethod
    def _story_size(cls, story: StoredStory) -> StoredStory:
        if _json_bytes(story.model_dump()) > MAX_STORY_JSON_BYTES:
            raise ValueError(f"story is larger than {MAX_STORY_JSON_BYTES} bytes")
        return story

    @field_validator("sources")
    @classmethod
    def _sources_size(cls, sources: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        if sources is not None and _json_bytes(sources) > MAX_SOURCES_JSON_BYTES:
            raise ValueError(f"sources are larger than {MAX_SOURCES_JSON_BYTES} bytes")
        return sources

    @field_validator("edited_sections")
    @classmethod
    def _unique(cls, sections: list[str]) -> list[str]:
        # Na ordem da tela, sem repetir: a lista e um conjunto.
        return [s for s in EDITABLE_SECTIONS if s in sections]


@dataclass(frozen=True)
class StoredVersion:
    number: int
    author: str
    action: str
    section: str | None
    story: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class StoredRecord:
    generation_id: str
    prompt_version: str
    input: str
    story: dict[str, Any]
    sources: list[dict[str, Any]] | None
    edited_sections: list[str]
    created_at: datetime
    updated_at: datetime
    # Da mais antiga para a mais nova.
    versions: list[StoredVersion] = field(default_factory=list)
    # F3-S4: o retrato da oportunidade de origem, e se a ligacao ainda vale
    # (False depois de os temas serem gerados de novo).
    opportunity: dict[str, Any] | None = None
    opportunity_linked: bool = False


_COLUMNS = (
    "id, generation_id, prompt_version, input, story, sources, edited_sections,"
    " created_at, updated_at, opportunity, opportunity_id"
)


def _record(row: tuple[Any, ...], versions: list[StoredVersion] | None = None) -> StoredRecord:
    return StoredRecord(
        generation_id=row[1],
        prompt_version=row[2],
        input=row[3],
        story=row[4],
        sources=row[5],
        edited_sections=list(row[6]),
        created_at=row[7],
        updated_at=row[8],
        versions=versions or [],
        opportunity=row[9],
        opportunity_linked=row[10] is not None,
    )


_VERSION_COLUMNS = "number, author, action, section, story, created_at"


def _version(row: tuple[Any, ...]) -> StoredVersion:
    return StoredVersion(
        number=row[0],
        author=row[1],
        action=row[2],
        section=row[3],
        story=row[4],
        created_at=row[5],
    )


def _versions_of(conn: psycopg.Connection, story_id: uuid.UUID) -> list[StoredVersion]:
    rows = conn.execute(
        f"SELECT {_VERSION_COLUMNS} FROM story_versions WHERE story_id = %s ORDER BY number",
        (story_id,),
    ).fetchall()
    return [_version(r) for r in rows]


def _add_version(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    story_id: uuid.UUID,
    version: VersionIn,
    story: dict[str, Any],
) -> None:
    """Acrescenta a versao com o proximo numero da story e apara as antigas.

    Roda com a linha do workspace travada (save_story): duas gravacoes ao
    mesmo tempo nao pegam o mesmo numero.
    """
    conn.execute(
        "INSERT INTO story_versions (id, story_id, workspace_id, number, author, action,"
        " section, story) VALUES (%s, %s, %s,"
        " (SELECT coalesce(max(number), 0) + 1 FROM story_versions WHERE story_id = %s),"
        " %s, %s, %s, %s)",
        (
            uuid.uuid4(),
            story_id,
            workspace_id,
            story_id,
            version.author,
            version.action,
            version.section,
            Jsonb(story),
        ),
    )
    # As mais novas ficam: primeiro por story, depois no workspace inteiro.
    conn.execute(
        "DELETE FROM story_versions WHERE story_id = %s AND id NOT IN"
        " (SELECT id FROM story_versions WHERE story_id = %s ORDER BY number DESC LIMIT %s)",
        (story_id, story_id, MAX_VERSIONS_PER_STORY),
    )
    conn.execute(
        "DELETE FROM story_versions WHERE workspace_id = %s AND id NOT IN"
        " (SELECT id FROM story_versions WHERE workspace_id = %s"
        " ORDER BY created_at DESC, number DESC LIMIT %s)",
        (workspace_id, workspace_id, MAX_VERSIONS_PER_WORKSPACE),
    )


def save_story(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    generation_id: str,
    record: StoryRecordIn,
) -> StoredRecord:
    """Grava a story (nova) ou troca a gravada (mesma geracao). Chame depois de
    authenticate.

    O limite de stories e conferido com a linha do workspace travada, como o de
    documentos: duas gravacoes ao mesmo tempo nao fazem a 51a entrar. Trocar uma
    story que ja existe nao conta contra o limite.
    """
    conn.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (workspace_id,))
    exists = conn.execute(
        "SELECT 1 FROM stories WHERE workspace_id = %s AND generation_id = %s",
        (workspace_id, generation_id),
    ).fetchone()
    if exists is None:
        row = conn.execute(
            "SELECT count(*) FROM stories WHERE workspace_id = %s", (workspace_id,)
        ).fetchone()
        if row and row[0] >= MAX_STORIES:
            raise StoryLimitError
    link = record.opportunity
    opportunity_id: uuid.UUID | None = None
    if link is not None:
        # A ligacao so vale para uma oportunidade deste workspace que ainda
        # existe; senao fica so o retrato (os temas podem ter sido gerados de
        # novo entre a geracao da story e a gravacao).
        exists_now = conn.execute(
            "SELECT 1 FROM feedback_opportunities WHERE id = %s AND workspace_id = %s",
            (link.opportunity_id, workspace_id),
        ).fetchone()
        opportunity_id = link.opportunity_id if exists_now else None
    saved = conn.execute(
        "INSERT INTO stories (id, workspace_id, generation_id, prompt_version, input, story,"
        " sources, edited_sections, opportunity_id, opportunity)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (workspace_id, generation_id) DO UPDATE SET"
        " prompt_version = EXCLUDED.prompt_version, input = EXCLUDED.input,"
        " story = EXCLUDED.story, sources = EXCLUDED.sources,"
        " edited_sections = EXCLUDED.edited_sections,"
        # Uma edicao nao manda a oportunidade de novo: a gravada fica.
        " opportunity_id = CASE WHEN EXCLUDED.opportunity IS NULL"
        " THEN stories.opportunity_id ELSE EXCLUDED.opportunity_id END,"
        " opportunity = coalesce(EXCLUDED.opportunity, stories.opportunity),"
        " updated_at = now()"
        f" RETURNING {_COLUMNS}",
        (
            uuid.uuid4(),
            workspace_id,
            generation_id,
            record.prompt_version,
            record.input,
            Jsonb(record.story.model_dump()),
            Jsonb(record.sources) if record.sources is not None else None,
            list(record.edited_sections),
            opportunity_id,
            Jsonb(link.model_dump(mode="json")) if link is not None else None,
        ),
    ).fetchone()
    assert saved is not None
    story_id = saved[0]
    if record.version is not None:
        _add_version(conn, workspace_id, story_id, record.version, record.story.model_dump())
    return _record(saved, _versions_of(conn, story_id))


def list_stories(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredRecord]:
    """As stories do workspace, da mais recente para a mais antiga, cada uma
    com as versoes guardadas. Chame depois de authenticate."""
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM stories WHERE workspace_id = %s"
        " ORDER BY created_at DESC, generation_id",
        (workspace_id,),
    ).fetchall()
    versions: dict[uuid.UUID, list[StoredVersion]] = {}
    for row in conn.execute(
        f"SELECT story_id, {_VERSION_COLUMNS} FROM story_versions WHERE workspace_id = %s"
        " ORDER BY story_id, number",
        (workspace_id,),
    ).fetchall():
        versions.setdefault(row[0], []).append(_version(row[1:]))
    return [_record(r, versions.get(r[0])) for r in rows]


def delete_story(conn: psycopg.Connection, workspace_id: uuid.UUID, generation_id: str) -> bool:
    """False se a story nao e deste workspace: quem chama responde 404."""
    cur = conn.execute(
        "DELETE FROM stories WHERE workspace_id = %s AND generation_id = %s",
        (workspace_id, generation_id),
    )
    return cur.rowcount > 0


def protect_edits(
    current: dict[str, Any],
    incoming: dict[str, Any],
    edited_sections: Sequence[str],
    *,
    replace: Sequence[str] = (),
) -> tuple[dict[str, Any], list[str]]:
    """A story que um refinamento da IA deixa, sem perder edicao do usuario.

    Para cada secao editada pelo usuario e NAO listada em `replace` (o que ele
    confirmou trocar), fica o texto atual. Devolve a story e as secoes mantidas,
    para a tela dizer "kept your edits in ...". A Sessao 4 (refine) usa isto; a
    tela tem a mesma regra em edits.ts.
    """
    merged = dict(incoming)
    kept: list[str] = []
    for section in EDITABLE_SECTIONS:
        if section in edited_sections and section not in replace:
            for name in SECTION_FIELDS[section]:
                if name in current:
                    merged[name] = current[name]
            kept.append(section)
    return merged, kept
