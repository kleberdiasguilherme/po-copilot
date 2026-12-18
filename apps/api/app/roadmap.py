"""Objetivos, metricas e a visao Now / Next / Later (F5-S1, US-070, US-071).

Logica pura, sem banco (o banco fica em app/roadmap_store.py).

Decisao central do plano F5: **o roadmap e uma visao do backlog, nao um
documento a parte.** Now / Next / Later e o campo `horizon` do item; esta
visao so agrupa os itens e calcula os alertas, no codigo, sem modelo.
"""

import uuid
from dataclasses import dataclass
from typing import Any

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
