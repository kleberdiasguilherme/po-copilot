"""Dependencias e impacto antes de confirmar (F5-S2, US-072).

Logica pura, sem banco e sem modelo: o mesmo grafo e as mesmas regras valem
para a previa (nada e gravado) e para a confirmacao (a API recalcula tudo com
a linha travada e grava so se o usuario confirmou com motivo).

Regras (escritas aqui e na tela):
- **Ciclo:** A depende de C que depende de A e recusado, com os titulos.
- **Bloqueio ("blocked by"):** um item no roadmap, ainda nao feito, depende de
  um item aberto que vem depois dele (Now depende de Next/Later ou de um item
  fora do roadmap; Next depende de Later ou de fora), ou de um item descartado.
  Dependencia feita nunca bloqueia.
- **Previa de uma mudanca** (horizonte, status ou dependencias de um item):
  os itens que dependem dele, direta ou indiretamente, e como ficam; os itens
  que passam a ficar bloqueados ou deixam de ficar; os objetivos que ficam sem
  nenhum item em Now; as metricas que ficam sem nenhuma iniciativa no roadmap.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass, replace
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.backlog import MAX_DEPENDENCIES, Horizon, Status, find_cycle

# A ordem dos horizontes: quanto maior, mais tarde. Fora do roadmap vem por ultimo.
HORIZON_RANK: dict[str | None, int] = {"now": 0, "next": 1, "later": 2, None: 3}
HORIZON_LABEL: dict[str | None, str] = {
    "now": "Now",
    "next": "Next",
    "later": "Later",
    None: "not on the roadmap",
}
STATUS_LABEL: dict[str, str] = {
    "new": "New",
    "ready": "Ready",
    "in_progress": "In progress",
    "done": "Done",
    "dropped": "Dropped",
}

CHANGE_FIELDS: tuple[str, ...] = ("horizon", "status", "dependencies")


class CycleError(ValueError):
    """A mudanca fecharia um ciclo de dependencias. A mensagem vai para a tela."""


class ChangeError(ValueError):
    """A mudanca nao e valida (dependencia de outro workspace, do proprio item)."""


@dataclass(frozen=True)
class GraphItem:
    id: uuid.UUID
    title: str
    status: str
    horizon: str | None
    dependencies: tuple[uuid.UUID, ...]
    objective_id: uuid.UUID | None
    metric_id: uuid.UUID | None


class RoadmapChange(BaseModel):
    """O que muda num item. So os campos enviados mudam; `horizon: null` tira
    o item do roadmap."""

    model_config = ConfigDict(extra="forbid")

    horizon: Horizon | None = None
    status: Status | None = None
    dependencies: list[uuid.UUID] | None = Field(default=None, max_length=MAX_DEPENDENCIES)

    @field_validator("dependencies")
    @classmethod
    def _unique(cls, value: list[uuid.UUID] | None) -> list[uuid.UUID] | None:
        return list(dict.fromkeys(value)) if value is not None else None

    @model_validator(mode="after")
    def _something(self) -> "RoadmapChange":
        if not self.model_fields_set:
            raise ValueError("send at least one of: horizon, status, dependencies")
        for name in ("status", "dependencies"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be empty")
        return self


def _is_open(item: GraphItem) -> bool:
    return item.status not in ("done", "dropped")


def _active(item: GraphItem) -> bool:
    """No roadmap e nao descartado (a mesma regra da visao: dropped fica fora)."""
    return item.status != "dropped" and item.horizon is not None


def blockers(items: list[GraphItem]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Para cada item bloqueado, os itens que o bloqueiam e o porque."""
    by_id = {i.id: i for i in items}
    out: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for item in items:
        if not _active(item) or item.status == "done":
            continue
        found: list[dict[str, Any]] = []
        for dep_id in item.dependencies:
            dep = by_id.get(dep_id)
            if dep is None or dep.status == "done":
                continue
            if dep.status == "dropped":
                reason = "dropped"
            elif HORIZON_RANK[dep.horizon] > HORIZON_RANK[item.horizon]:
                reason = "later" if dep.horizon is not None else "unplanned"
            else:
                continue
            found.append(
                {
                    "item_id": dep.id,
                    "title": dep.title,
                    "horizon": dep.horizon,
                    "status": dep.status,
                    "reason": reason,
                }
            )
        if found:
            out[item.id] = found
    return out


def blocker_text(blocker: dict[str, Any]) -> str:
    """'blocked by "A" (Later)', 'blocked by "A" (dropped)'."""
    if blocker["reason"] == "dropped":
        where = "dropped"
    else:
        where = HORIZON_LABEL[blocker["horizon"]]
    return f"blocked by “{blocker['title']}” ({where})"


def cycle_message(
    cycle: list[uuid.UUID], titles: dict[uuid.UUID, str], start: uuid.UUID | None = None
) -> str:
    """A mensagem do ciclo, comecando pelo item que esta sendo mudado (`start`)."""
    core = cycle[:-1] if len(cycle) > 1 and cycle[0] == cycle[-1] else list(cycle)
    if start in core:
        i = core.index(start)
        core = core[i:] + core[:i]
    path = " → ".join(f"“{titles.get(c, '?')}”" for c in [*core, core[0]])
    return (
        f"This would make a dependency cycle: {path}. An item cannot depend, directly or"
        " through other items, on an item that depends on it. Nothing was changed."
    )


def check_cycle(items: list[GraphItem], start: uuid.UUID | None = None) -> None:
    cycle = find_cycle({i.id: list(i.dependencies) for i in items})
    if cycle:
        raise CycleError(cycle_message(cycle, {i.id: i.title for i in items}, start))


def dependents_of(items: list[GraphItem], item_id: uuid.UUID) -> list[uuid.UUID]:
    """Quem depende do item, direta ou indiretamente, na ordem do backlog."""
    reverse: dict[uuid.UUID, list[uuid.UUID]] = {}
    for i in items:
        for d in i.dependencies:
            reverse.setdefault(d, []).append(i.id)
    seen: set[uuid.UUID] = set()
    stack = [item_id]
    while stack:
        for nxt in reverse.get(stack.pop(), []):
            if nxt not in seen and nxt != item_id:
                seen.add(nxt)
                stack.append(nxt)
    return [i.id for i in items if i.id in seen]


def apply_change(
    items: list[GraphItem], item_id: uuid.UUID, change: RoadmapChange
) -> list[GraphItem]:
    """Os itens com a mudanca aplicada (sem gravar nada). Confere dependencias
    e ciclo."""
    ids = {i.id for i in items}
    if item_id not in ids:
        raise ChangeError("Backlog item not found.")
    updates: dict[str, Any] = {}
    fields = change.model_fields_set
    if "horizon" in fields:
        updates["horizon"] = change.horizon
    if "status" in fields:
        updates["status"] = change.status
    if "dependencies" in fields:
        deps = change.dependencies or []
        if item_id in deps:
            raise ChangeError("An item cannot depend on itself.")
        if any(d not in ids for d in deps):
            raise ChangeError("A dependency is not an item of this backlog.")
        updates["dependencies"] = tuple(deps)
    after = [replace(i, **updates) if i.id == item_id else i for i in items]
    check_cycle(after, item_id)
    return after


def _objective_now_count(items: list[GraphItem]) -> dict[uuid.UUID, int]:
    counts: dict[uuid.UUID, int] = {}
    for i in items:
        if i.objective_id is not None and i.horizon == "now" and i.status != "dropped":
            counts[i.objective_id] = counts.get(i.objective_id, 0) + 1
    return counts


def _metric_initiatives(items: list[GraphItem]) -> dict[uuid.UUID, int]:
    counts: dict[uuid.UUID, int] = {}
    for i in items:
        if i.metric_id is not None and _active(i):
            counts[i.metric_id] = counts.get(i.metric_id, 0) + 1
    return counts


def _value_label(name: str, value: Any, titles: dict[uuid.UUID, str]) -> str:
    if name == "horizon":
        return HORIZON_LABEL[value]
    if name == "status":
        return STATUS_LABEL.get(value, str(value))
    names = [f"“{titles.get(d, '?')}”" for d in value]
    return ", ".join(names) if names else "nothing"


def preview(
    items: list[GraphItem],
    item_id: uuid.UUID,
    change: RoadmapChange,
    objective_titles: dict[uuid.UUID, str],
    metric_names: dict[uuid.UUID, str],
) -> dict[str, Any]:
    """O impacto da mudanca, sem gravar nada. Levanta CycleError ou ChangeError."""
    after = apply_change(items, item_id, change)
    titles = {i.id: i.title for i in items}
    before_item = next(i for i in items if i.id == item_id)
    after_item = next(i for i in after if i.id == item_id)

    changes = []
    for name in CHANGE_FIELDS:
        old, new = getattr(before_item, name), getattr(after_item, name)
        if old != new:
            changes.append(
                {
                    "field": name,
                    "before": list(old) if name == "dependencies" else old,
                    "after": list(new) if name == "dependencies" else new,
                    "before_label": _value_label(name, old, titles),
                    "after_label": _value_label(name, new, titles),
                }
            )

    blocked_before = blockers(items)
    blocked_after = blockers(after)
    by_id_after = {i.id: i for i in after}

    def state(target: uuid.UUID) -> dict[str, Any]:
        i = by_id_after[target]
        return {
            "item_id": i.id,
            "title": i.title,
            "horizon": i.horizon,
            "status": i.status,
            "blocked_before": [blocker_text(b) for b in blocked_before.get(target, [])],
            "blocked_after": [blocker_text(b) for b in blocked_after.get(target, [])],
        }

    # A mudanca so mexe nas dependencias do proprio item: quem depende dele e o
    # mesmo antes e depois.
    dependents = [state(d) for d in dependents_of(items, item_id)]

    def blocker_ids(found: dict[uuid.UUID, list[dict[str, Any]]], target: uuid.UUID) -> set[Any]:
        return {b["item_id"] for b in found.get(target, [])}

    # Inclui o proprio item: mudar as dependencias dele pode bloquea-lo. Conta
    # como "passa a ficar bloqueado" quem ganha um bloqueador novo.
    newly_blocked = [
        state(i.id)
        for i in after
        if blocker_ids(blocked_after, i.id) - blocker_ids(blocked_before, i.id)
    ]
    unblocked = [state(i.id) for i in after if i.id in blocked_before and i.id not in blocked_after]

    now_before = _objective_now_count(items)
    now_after = _objective_now_count(after)
    objectives_without_now = [
        {"objective_id": o, "title": objective_titles.get(o, "?")}
        for o in now_before
        if now_after.get(o, 0) == 0
    ]
    init_before = _metric_initiatives(items)
    init_after = _metric_initiatives(after)
    metrics_without_initiative = [
        {"metric_id": m, "name": metric_names.get(m, "?")}
        for m in init_before
        if init_after.get(m, 0) == 0
    ]

    impact = {
        "item_id": item_id,
        "title": before_item.title,
        "changes": changes,
        "no_change": not changes,
        "dependents": dependents,
        "newly_blocked": newly_blocked,
        "unblocked": unblocked,
        "objectives_without_now": objectives_without_now,
        "metrics_without_initiative": metrics_without_initiative,
    }
    impact["digest"] = digest(impact)
    return impact


def digest(impact: dict[str, Any]) -> str:
    """Uma impressao digital da previa. A confirmacao manda a que o usuario viu;
    se o backlog mudou no meio e a previa ficou outra, nada e gravado."""
    body = {k: v for k, v in impact.items() if k != "digest"}
    raw = json.dumps(body, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def summary_lines(impact: dict[str, Any]) -> list[str]:
    """O impacto em frases curtas (vai para o registro da decisao)."""
    lines: list[str] = []
    for c in impact["changes"]:
        lines.append(f"{c['field']}: {c['before_label']} → {c['after_label']}")
    for s in impact["newly_blocked"]:
        lines.append(f"“{s['title']}” becomes {'; '.join(s['blocked_after'])}")
    for s in impact["unblocked"]:
        lines.append(f"“{s['title']}” is no longer blocked")
    for o in impact["objectives_without_now"]:
        lines.append(f"objective “{o['title']}” has no Now item")
    for m in impact["metrics_without_initiative"]:
        lines.append(f"metric “{m['name']}” has no initiative on the roadmap")
    return lines
