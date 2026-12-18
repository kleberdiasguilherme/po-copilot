"""Objetivos, metricas e a visao Now / Next / Later (F5-S1, US-070, US-071).

Logica pura, sem banco (o banco fica em app/roadmap_store.py).

Decisao central do plano F5: **o roadmap e uma visao do backlog, nao um
documento a parte.** Now / Next / Later e o campo `horizon` do item; esta
visao so agrupa os itens e calcula os alertas, no codigo, sem modelo.
"""

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.backlog import HORIZONS
from app.roadmap_impact import GraphItem, blocker_text, blockers

MAX_OBJECTIVE_TITLE_CHARS = 200
MAX_OBJECTIVE_DESCRIPTION_CHARS = 1000
MAX_PERIOD_CHARS = 40
MAX_METRIC_NAME_CHARS = 200
MAX_METRIC_VALUE_CHARS = 60
MAX_HOW_TO_MEASURE_CHARS = 500
# Tetos por workspace: objetivos e metricas sao poucos por natureza; o teto so
# impede um script de encher o banco gratuito.
MAX_OBJECTIVES_PER_WORKSPACE = 50
MAX_METRICS_PER_WORKSPACE = 100

# Os textos dos alertas (o Gherkin da US-071 cita o primeiro palavra por palavra).
ALERT_NO_OBJECTIVE = "not linked to an objective"
ALERT_NO_METRIC = "no metric"

HORIZON_LABEL = {"now": "Now", "next": "Next", "later": "Later"}


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class ObjectiveFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=MAX_OBJECTIVE_TITLE_CHARS)
    description: str | None = Field(default=None, max_length=MAX_OBJECTIVE_DESCRIPTION_CHARS)
    period: str | None = Field(default=None, max_length=MAX_PERIOD_CHARS)

    @field_validator("period")
    @classmethod
    def _period(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None


class ObjectiveCreate(ObjectiveFields):
    title: str = Field(min_length=1, max_length=MAX_OBJECTIVE_TITLE_CHARS)  # type: ignore[assignment]


class ObjectivePatch(ObjectiveFields):
    @model_validator(mode="after")
    def _title_not_null(self) -> "ObjectivePatch":
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("the title cannot be empty")
        return self


class MetricFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=MAX_METRIC_NAME_CHARS)
    baseline: str | None = Field(default=None, max_length=MAX_METRIC_VALUE_CHARS)
    target: str | None = Field(default=None, max_length=MAX_METRIC_VALUE_CHARS)
    how_to_measure: str | None = Field(default=None, max_length=MAX_HOW_TO_MEASURE_CHARS)
    objective_id: uuid.UUID | None = None

    @field_validator("baseline", "target")
    @classmethod
    def _values(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None


class MetricCreate(MetricFields):
    name: str = Field(min_length=1, max_length=MAX_METRIC_NAME_CHARS)  # type: ignore[assignment]


class MetricPatch(MetricFields):
    @model_validator(mode="after")
    def _name_not_null(self) -> "MetricPatch":
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("the name cannot be empty")
        return self


# --- Riscos, bloqueios e decisoes pendentes (F5-S3, US-073) -------------------

RISK_KINDS = ("risk", "blocker", "decision")
RISK_STATUSES = ("open", "closed")
MAX_RISK_TITLE_CHARS = 200
MAX_OWNER_CHARS = 80
MAX_RISK_NOTE_CHARS = 500
MAX_RISKS_PER_WORKSPACE = 100

RiskKind = Literal["risk", "blocker", "decision"]
RiskStatus = Literal["open", "closed"]


class RiskFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: RiskKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=MAX_RISK_TITLE_CHARS)
    owner: str | None = Field(default=None, max_length=MAX_OWNER_CHARS)
    status: RiskStatus | None = None
    item_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=MAX_RISK_NOTE_CHARS)

    @field_validator("owner")
    @classmethod
    def _owner(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None


class RiskCreate(RiskFields):
    kind: RiskKind = "risk"  # type: ignore[assignment]
    title: str = Field(min_length=1, max_length=MAX_RISK_TITLE_CHARS)  # type: ignore[assignment]
    status: RiskStatus = "open"  # type: ignore[assignment]


class RiskPatch(RiskFields):
    @model_validator(mode="after")
    def _not_null(self) -> "RiskPatch":
        for name in ("kind", "title", "status"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"the {name} cannot be empty")
        return self


@dataclass(frozen=True)
class RoadmapItem:
    """O que a visao precisa de um item do backlog."""

    id: uuid.UUID
    title: str
    status: str
    horizon: str | None
    objective_id: uuid.UUID | None
    metric_id: uuid.UUID | None
    # F5-S2: para o "blocked by" (app/roadmap_impact.py).
    dependencies: tuple[uuid.UUID, ...] = ()
    # F5-S3: a evidencia ligada, para a visao do time (evidence_of).
    evidence: dict[str, Any] = field(default_factory=dict)


def evidence_of(
    story: dict[str, Any] | None,
    opportunity: dict[str, Any] | None,
    links: list[dict[str, Any]],
) -> dict[str, Any]:
    """O resumo da evidencia de um item para o cartao: a story, a oportunidade
    (com o tamanho do tema) e quantas linhas de feedback e outros links."""
    opp = opportunity or {}
    return {
        "story": (story or {}).get("title") if story else None,
        "opportunity": (
            {
                "title": opp.get("title"),
                "theme_name": opp.get("theme_name"),
                "row_count": opp.get("row_count"),
                "strength": opp.get("strength"),
            }
            if opportunity
            else None
        ),
        "feedback_rows": sum(1 for e in links if e.get("kind") == "feedback"),
        "other_links": sum(1 for e in links if e.get("kind") != "feedback"),
    }


def alerts_for(item: RoadmapItem) -> list[str]:
    """Os alertas de um cartao: sem objetivo, sem metrica."""
    alerts: list[str] = []
    if item.objective_id is None:
        alerts.append(ALERT_NO_OBJECTIVE)
    if item.metric_id is None:
        alerts.append(ALERT_NO_METRIC)
    return alerts


def build_view(
    items: list[RoadmapItem],
    objective_titles: dict[uuid.UUID, str],
    metric_names: dict[uuid.UUID, str],
) -> dict[str, Any]:
    """As tres colunas, na ordem do backlog, mais os itens ainda sem
    horizonte. Itens `dropped` ficam fora (so contados): nao sao direcao.
    Cada cartao traz os alertas e, por coluna, quantos tem cada alerta.
    F5-S2: cada cartao traz tambem `blocked_by` (depende de um item aberto que
    vem depois dele, ou de um item descartado) e `depends_on` (os titulos)."""
    blocked = blockers(
        [
            GraphItem(
                id=i.id,
                title=i.title,
                status=i.status,
                horizon=i.horizon,
                dependencies=tuple(i.dependencies),
                objective_id=i.objective_id,
                metric_id=i.metric_id,
            )
            for i in items
        ]
    )
    titles = {i.id: i.title for i in items}
    columns: dict[str, list[dict[str, Any]]] = {h: [] for h in HORIZONS}
    unplanned: list[dict[str, Any]] = []
    dropped = 0
    for item in items:
        if item.status == "dropped":
            dropped += 1
            continue
        card = {
            "item_id": item.id,
            "title": item.title,
            "status": item.status,
            "horizon": item.horizon,
            "objective": (
                {"objective_id": item.objective_id, "title": objective_titles[item.objective_id]}
                if item.objective_id in objective_titles
                else None
            ),
            "metric": (
                {"metric_id": item.metric_id, "name": metric_names[item.metric_id]}
                if item.metric_id in metric_names
                else None
            ),
            "alerts": alerts_for(item),
            "depends_on": [
                {"item_id": d, "title": titles[d]} for d in item.dependencies if d in titles
            ],
            "blocked_by": [{**b, "text": blocker_text(b)} for b in blocked.get(item.id, [])],
            "evidence": item.evidence or evidence_of(None, None, []),
        }
        if item.horizon in columns:
            columns[item.horizon].append(card)
        else:
            unplanned.append(card)
    summary = {
        h: {
            "items": len(cards),
            "no_objective": sum(ALERT_NO_OBJECTIVE in c["alerts"] for c in cards),
            "no_metric": sum(ALERT_NO_METRIC in c["alerts"] for c in cards),
            "blocked": sum(bool(c["blocked_by"]) for c in cards),
        }
        for h, cards in columns.items()
    }
    return {
        "columns": [
            {"horizon": h, "label": HORIZON_LABEL[h], "cards": cards}
            for h, cards in columns.items()
        ],
        "unplanned": unplanned,
        "dropped": dropped,
        "summary": summary,
    }


def progress(
    view: dict[str, Any],
    counts: dict[str, int],
    risks: list[dict[str, Any]],
) -> dict[str, Any]:
    """O que o bloco "You are here" precisa saber do workspace (F5-S3,
    US-074): contagens e, para os cartoes de Now, quais estao sem metrica,
    sem objetivo ou bloqueados (com os titulos, para a tela nomear). A regra
    de qual e o proximo passo fica na tela (apps/web/src/app/progress.ts)."""
    now = next(c["cards"] for c in view["columns"] if c["horizon"] == "now")
    open_now = [c for c in now if c["status"] != "done"]
    open_risks = [r for r in risks if r["status"] == "open"]
    return {
        **{name: int(counts.get(name, 0)) for name in PROGRESS_COUNTS},
        "on_roadmap": sum(len(c["cards"]) for c in view["columns"]),
        "now_items": len(now),
        "now_without_metric": [c["title"] for c in open_now if ALERT_NO_METRIC in c["alerts"]],
        "now_without_objective": [
            c["title"] for c in open_now if ALERT_NO_OBJECTIVE in c["alerts"]
        ],
        "now_blocked": [c["title"] for c in open_now if c["blocked_by"]],
        "open_risks": len(open_risks),
        "open_risks_without_owner": sum(1 for r in open_risks if not r.get("owner")),
    }


def decision_line(action: str, position: int | None, after: dict[str, Any]) -> str:
    """Uma decisao do registro da F4 em poucas palavras, para a visao
    executiva: "placed at #4", "rejected", "horizon: Now → Later"."""
    if action == "approve":
        return f"approved at #{position}" if position else "approved"
    if action == "change":
        return f"placed at #{position}" if position else "position changed"
    if action == "reject":
        return "rejected"
    if action == "clear":
        return "decision cleared"
    summary = after.get("summary") or []
    return str(summary[0]) if summary else "roadmap change"


# As contagens que o banco devolve (roadmap_store.workspace_counts).
PROGRESS_COUNTS = (
    "documents",
    "feedback_rows",
    "stories",
    "backlog_items",
    "decisions",
    "objectives",
    "metrics",
)
