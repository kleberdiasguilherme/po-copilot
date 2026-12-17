"""Temas de feedback no banco (F3, US-062, US-063). Migracao 007.

Uma geracao por workspace: gerar de novo apaga a anterior (os temas e as
oportunidades vao em cascata). Cada tema guarda as suas linhas
(feedback_theme_items), e cada citacao o id da linha de onde saiu.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.feedback_story import FeedbackRow, OpportunitySource
from app.feedback_themes import MAX_SAMPLES, Theme, ThemeRow


def load_rows(conn: psycopg.Connection, workspace_id: uuid.UUID) -> list[ThemeRow]:
    """As linhas que entram nos temas: todas menos o ruido, na ordem de
    importacao. A chave e o id da linha no banco."""
    rows = conn.execute(
        "SELECT i.id, i.text, i.feedback_date, i.source, i.segment, i.duplicate_of"
        " FROM feedback_items i JOIN feedback_imports m ON m.id = i.import_id"
        " WHERE i.workspace_id = %s AND i.noise_reason IS NULL"
        " ORDER BY m.created_at, m.id, i.row_number",
        (workspace_id,),
    ).fetchall()
    return [
        ThemeRow(
            key=str(r[0]),
            text=r[1],
            feedback_date=r[2],
            source=r[3],
            segment=r[4],
            duplicate_of=str(r[5]) if r[5] is not None else None,
        )
        for r in rows
    ]


@dataclass(frozen=True)
class RunMeta:
    prompt_version: str
    model: str | None
    mode: str | None
    cluster_threshold: float
    total_rows: int
    clustered_rows: int
    unclustered_items: int
    current_period: str | None
    previous_period: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    latency_ms: int


def save_run(
    conn: psycopg.Connection, workspace_id: uuid.UUID, meta: RunMeta, themes: list[Theme]
) -> uuid.UUID:
    """Troca a geracao do workspace por esta. Chame dentro de uma transacao."""
    conn.execute("DELETE FROM feedback_theme_runs WHERE workspace_id = %s", (workspace_id,))
    run_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO feedback_theme_runs (id, workspace_id, prompt_version, model, mode,"
        " cluster_threshold, total_rows, clustered_rows, unclustered_items, current_period,"
        " previous_period, input_tokens, output_tokens, estimated_cost_usd, latency_ms)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            run_id,
            workspace_id,
            meta.prompt_version,
            meta.model,
            meta.mode,
            meta.cluster_threshold,
            meta.total_rows,
            meta.clustered_rows,
            meta.unclustered_items,
            meta.current_period,
            meta.previous_period,
            meta.input_tokens,
            meta.output_tokens,
            meta.estimated_cost_usd,
            meta.latency_ms,
        ),
    )
    with conn.cursor() as cur:
        for position, theme in enumerate(themes, start=1):
            theme_id = uuid.uuid4()
            cur.execute(
                "INSERT INTO feedback_themes (id, run_id, workspace_id, position, name, summary,"
                " sentiment, named, coherent, row_count, unique_count, segments, sources, trend,"
                " strength, strength_reason, quotes, quotes_removed)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    theme_id,
                    run_id,
                    workspace_id,
                    position,
                    theme.name or "Unnamed theme",
                    theme.summary,
                    theme.sentiment,
                    theme.named,
                    theme.coherent,
                    theme.row_count,
                    theme.unique_count,
                    Jsonb(theme.segments),
                    Jsonb(theme.sources),
                    Jsonb(theme.trend.__dict__) if theme.trend else None,
                    theme.evidence.strength,
                    theme.evidence.reason,
                    Jsonb(
                        [
                            {"item_id": q.row_key, "quote": q.quote, "origin": q.origin}
                            for q in theme.quotes
                        ]
                    ),
                    theme.quotes_removed,
                ),
            )
            samples = set(theme.sample_keys)
            cur.executemany(
                "INSERT INTO feedback_theme_items (theme_id, item_id, is_sample)"
                " VALUES (%s, %s, %s)",
                [(theme_id, uuid.UUID(key), key in samples) for key in theme.row_keys],
            )
            cur.executemany(
                "INSERT INTO feedback_opportunities (id, theme_id, workspace_id, position,"
                " title, hypothesis) VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (uuid.uuid4(), theme_id, workspace_id, index, o.title, o.hypothesis)
                    for index, o in enumerate(theme.opportunities, start=1)
                ],
            )
    return run_id


def delete_runs(conn: psycopg.Connection, workspace_id: uuid.UUID) -> None:
    conn.execute("DELETE FROM feedback_theme_runs WHERE workspace_id = %s", (workspace_id,))


# --- Leitura -----------------------------------------------------------------


@dataclass(frozen=True)
class RowRef:
    """Uma linha original, para a tela abri-la a partir de uma citacao."""

    item_id: uuid.UUID
    original_id: str | None
    row_number: int
    text: str
    feedback_date: date | None
    source: str | None
    segment: str | None
    duplicate_of: uuid.UUID | None


@dataclass(frozen=True)
class StoredQuote:
    quote: str
    origin: str
    row: RowRef


@dataclass(frozen=True)
class LinkedStory:
    """Uma story criada a partir da oportunidade (US-064)."""

    generation_id: str
    title: str
    created_at: datetime


@dataclass(frozen=True)
class StoredOpportunity:
    id: uuid.UUID
    title: str
    hypothesis: str
    stories: list[LinkedStory] = field(default_factory=list)


@dataclass(frozen=True)
class StoredTheme:
    id: uuid.UUID
    position: int
    name: str
    summary: str
    sentiment: str | None
    named: bool
    coherent: bool
    row_count: int
    unique_count: int
    segments: dict[str, int]
    sources: dict[str, int]
    trend: dict[str, Any] | None
    strength: str
    strength_reason: str
    quotes: list[StoredQuote]
    quotes_removed: int
    opportunities: list[StoredOpportunity]


@dataclass(frozen=True)
class StoredRun:
    id: uuid.UUID
    prompt_version: str
    model: str | None
    mode: str | None
    cluster_threshold: float
    total_rows: int
    clustered_rows: int
    unclustered_items: int
    current_period: str | None
    previous_period: str | None
    estimated_cost_usd: float | None
    created_at: datetime
    themes: list[StoredTheme]


_ROW_COLUMNS = (
    "i.id, i.original_id, i.row_number, i.text, i.feedback_date, i.source, i.segment,"
    " i.duplicate_of"
)


def _row_ref(r: tuple[Any, ...]) -> RowRef:
    return RowRef(r[0], r[1], int(r[2]), r[3], r[4], r[5], r[6], r[7])


def get_run(conn: psycopg.Connection, workspace_id: uuid.UUID) -> StoredRun | None:
    run = conn.execute(
        "SELECT id, prompt_version, model, mode, cluster_threshold, total_rows, clustered_rows,"
        " unclustered_items, current_period, previous_period, estimated_cost_usd, created_at"
        " FROM feedback_theme_runs WHERE workspace_id = %s",
        (workspace_id,),
    ).fetchone()
    if run is None:
        return None
    theme_rows = conn.execute(
        "SELECT id, position, name, summary, sentiment, named, coherent, row_count,"
        " unique_count, segments, sources, trend, strength, strength_reason, quotes,"
        " quotes_removed FROM feedback_themes WHERE run_id = %s ORDER BY position",
        (run[0],),
    ).fetchall()
    quote_ids = {uuid.UUID(q["item_id"]) for t in theme_rows for q in t[14] if q.get("item_id")}
    refs: dict[uuid.UUID, RowRef] = {}
    if quote_ids:
        for r in conn.execute(
            f"SELECT {_ROW_COLUMNS} FROM feedback_items i WHERE i.id = ANY(%s)",
            (list(quote_ids),),
        ).fetchall():
            refs[r[0]] = _row_ref(r)
    linked: dict[uuid.UUID, list[LinkedStory]] = {}
    for s in conn.execute(
        "SELECT s.opportunity_id, s.generation_id, s.story->>'title', s.created_at"
        " FROM stories s JOIN feedback_opportunities o ON o.id = s.opportunity_id"
        " JOIN feedback_themes t ON t.id = o.theme_id"
        " WHERE t.run_id = %s AND s.workspace_id = %s ORDER BY s.created_at, s.generation_id",
        (run[0], workspace_id),
    ).fetchall():
        linked.setdefault(s[0], []).append(LinkedStory(s[1], s[2] or "Untitled story", s[3]))
    opportunities: dict[uuid.UUID, list[StoredOpportunity]] = {}
    for o in conn.execute(
        "SELECT o.theme_id, o.id, o.title, o.hypothesis FROM feedback_opportunities o"
        " JOIN feedback_themes t ON t.id = o.theme_id WHERE t.run_id = %s"
        " ORDER BY o.theme_id, o.position",
        (run[0],),
    ).fetchall():
        opportunities.setdefault(o[0], []).append(
            StoredOpportunity(o[1], o[2], o[3], linked.get(o[1], []))
        )
    themes = [
        StoredTheme(
            id=t[0],
            position=int(t[1]),
            name=t[2],
            summary=t[3],
            sentiment=t[4],
            named=bool(t[5]),
            coherent=bool(t[6]),
            row_count=int(t[7]),
            unique_count=int(t[8]),
            segments=dict(t[9]),
            sources=dict(t[10]),
            trend=t[11],
            strength=t[12],
            strength_reason=t[13],
            # Citacao cuja linha saiu do banco nao aparece.
            quotes=[
                StoredQuote(q["quote"], q["origin"], refs[uuid.UUID(q["item_id"])])
                for q in t[14]
                if uuid.UUID(q["item_id"]) in refs
            ],
            quotes_removed=int(t[15]),
            opportunities=opportunities.get(t[0], []),
        )
        for t in theme_rows
    ]
    return StoredRun(
        id=run[0],
        prompt_version=run[1],
        model=run[2],
        mode=run[3],
        cluster_threshold=float(run[4]),
        total_rows=int(run[5]),
        clustered_rows=int(run[6]),
        unclustered_items=int(run[7]),
        current_period=run[8],
        previous_period=run[9],
        estimated_cost_usd=run[10],
        created_at=run[11],
        themes=themes,
    )


def opportunity_source(
    conn: psycopg.Connection, workspace_id: uuid.UUID, opportunity_id: uuid.UUID
) -> OpportunitySource | None:
    """A oportunidade, o tema dela e as linhas de amostra do tema (as que o
    modelo viu), na ordem de importacao (US-064). None se a oportunidade nao e
    deste workspace, ou sumiu porque os temas foram gerados de novo."""
    found = conn.execute(
        "SELECT o.id, o.title, o.hypothesis, t.id, t.name, t.row_count, t.strength,"
        " t.strength_reason FROM feedback_opportunities o"
        " JOIN feedback_themes t ON t.id = o.theme_id"
        " WHERE o.id = %s AND o.workspace_id = %s",
        (opportunity_id, workspace_id),
    ).fetchone()
    if found is None:
        return None
    rows = conn.execute(
        "SELECT i.id, i.original_id, i.row_number, i.text, i.feedback_date, i.source, i.segment"
        " FROM feedback_theme_items ti"
        " JOIN feedback_items i ON i.id = ti.item_id"
        " JOIN feedback_imports m ON m.id = i.import_id"
        " WHERE ti.theme_id = %s AND ti.is_sample"
        " ORDER BY m.created_at, m.id, i.row_number LIMIT %s",
        (found[3], MAX_SAMPLES),
    ).fetchall()
    return OpportunitySource(
        opportunity_id=found[0],
        title=found[1],
        hypothesis=found[2],
        theme_id=found[3],
        theme_name=found[4],
        row_count=int(found[5]),
        strength=found[6],
        strength_reason=found[7],
        rows=[FeedbackRow(r[0], r[1], int(r[2]), r[3], r[4], r[5], r[6]) for r in rows],
    )


def theme_rows(
    conn: psycopg.Connection, workspace_id: uuid.UUID, theme_id: uuid.UUID
) -> list[RowRef] | None:
    """Todas as linhas de um tema, na ordem de importacao; None se o tema nao
    e deste workspace."""
    found = conn.execute(
        "SELECT 1 FROM feedback_themes WHERE id = %s AND workspace_id = %s",
        (theme_id, workspace_id),
    ).fetchone()
    if found is None:
        return None
    rows = conn.execute(
        f"SELECT {_ROW_COLUMNS} FROM feedback_theme_items ti"
        " JOIN feedback_items i ON i.id = ti.item_id"
        " JOIN feedback_imports m ON m.id = i.import_id"
        " WHERE ti.theme_id = %s ORDER BY m.created_at, m.id, i.row_number",
        (theme_id,),
    ).fetchall()
    return [_row_ref(r) for r in rows]
