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
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, get_args

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

# Quantas stories um workspace guarda. Com o teto de bytes abaixo, o pior caso
# e ~6 MB por workspace: o teto global de 200 workspaces (ADR-011) continua
# longe do 0,5 GB do Neon free.
MAX_STORIES = 50
# A story editada mais os trechos que foram ao modelo, em JSON. Uma story v3
# gerada fica em ~6 KB; os 6 trechos de fonte, em ~25 KB no maximo.
MAX_STORY_JSON_BYTES = 64 * 1024
MAX_SOURCES_JSON_BYTES = 64 * 1024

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


class StoryRecordIn(BaseModel):
    """O corpo do PUT: a story como a tela a mostra, edicoes incluidas."""

    model_config = ConfigDict(extra="forbid")

    prompt_version: str = Field(min_length=1, max_length=64)
    input: str = Field(min_length=1, max_length=4000)
    story: StoredStory
    sources: list[dict[str, Any]] | None = None
    edited_sections: list[EditableSection] = Field(default_factory=list)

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
class StoredRecord:
    generation_id: str
    prompt_version: str
    input: str
    story: dict[str, Any]
    sources: list[dict[str, Any]] | None
    edited_sections: list[str]
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    "generation_id, prompt_version, input, story, sources, edited_sections, created_at, updated_at"
)


def _record(row: tuple[Any, ...]) -> StoredRecord:
    return StoredRecord(
        generation_id=row[0],
        prompt_version=row[1],
        input=row[2],
        story=row[3],
        sources=row[4],
        edited_sections=list(row[5]),
        created_at=row[6],
        updated_at=row[7],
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
    saved = conn.execute(
        "INSERT INTO stories (id, workspace_id, generation_id, prompt_version, input, story,"
        " sources, edited_sections) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (workspace_id, generation_id) DO UPDATE SET"
        " prompt_version = EXCLUDED.prompt_version, input = EXCLUDED.input,"
        " story = EXCLUDED.story, sources = EXCLUDED.sources,"
        " edited_sections = EXCLUDED.edited_sections, updated_at = now()"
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
        ),
    ).fetchone()
    assert saved is not None
    return _record(saved)


def list_stories(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[StoredRecord]:
    """As stories do workspace, da mais recente para a mais antiga. Chame
    depois de authenticate."""
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM stories WHERE workspace_id = %s"
        " ORDER BY created_at DESC, generation_id",
        (workspace_id,),
    ).fetchall()
    return [_record(r) for r in rows]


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
            for field in SECTION_FIELDS[section]:
                if field in current:
                    merged[field] = current[field]
            kept.append(section)
    return merged, kept
