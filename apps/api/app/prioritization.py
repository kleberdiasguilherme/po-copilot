"""Modelos de priorizacao do backlog: funcoes puras, sem banco e sem modelo
(F4-S2, US-066).

O calculo e do codigo, nunca do LLM (plano F4, "decisao central"). O modelo
de linguagem so escreve a justificativa a partir da tabela que sai daqui, e a
justificativa e conferida contra ela (app/backlog_rationale.py).

Modelos:
- RICE: Reach x Impact x (Confidence / 100) / Effort.
- WSJF: (Business value + Time criticality + Risk reduction) / Job size, com o
  Effort (pessoa-mes) como job size. As tres entradas usam a escala de
  Fibonacci modificada do SAFe (1, 2, 3, 5, 8, 13, 20).

Pesos configuraveis (PriorityConfig):
- risco penaliza: o score e multiplicado pelo fator do risco do item
  (padrao: low x1, medium x0,8, high x0,6; item sem risco avaliado, x1);
- dependencia bloqueia: um item vem depois dos itens abertos de que depende.

Entram no ranking os itens abertos (new, ready, in_progress) com todas as
entradas do modelo. Done e dropped ficam fora e nao bloqueiam ninguem. Item sem
alguma entrada fica fora, com a lista do que falta.

Empate: mesmo score -> titulo -> id. Deterministico, testado por tabela.

F4-S3 (US-067): o navegador tem uma copia desta formula
(apps/web/src/app/backlog/prioritization.ts) para recalcular na hora. Os dois
lados conferem os casos de evals/fixtures/backlog/ranking_cases.json
(tests/test_ranking_parity.py). Mudou aqui, mude la.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PriorityModel = Literal["rice", "wsjf"]

OPEN_STATUSES = frozenset({"new", "ready", "in_progress"})
CLOSED_STATUSES = frozenset({"done", "dropped"})

DEFAULT_RISK_MULTIPLIERS: dict[str, float] = {"low": 1.0, "medium": 0.8, "high": 0.6}

RICE_INPUTS: tuple[str, ...] = ("reach", "impact", "confidence", "effort")
WSJF_INPUTS: tuple[str, ...] = ("business_value", "time_criticality", "risk_reduction", "effort")

INPUT_LABELS: dict[str, str] = {
    "reach": "Reach",
    "impact": "Impact",
    "confidence": "Confidence",
    "effort": "Effort",
    "business_value": "Business value",
    "time_criticality": "Time criticality",
    "risk_reduction": "Risk reduction",
}

# Casas do score mostrado (na tela e na tabela que vai ao modelo).
SCORE_DECIMALS = 2


class RiskMultipliers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    low: float = Field(default=1.0, ge=0, le=1)
    medium: float = Field(default=0.8, ge=0, le=1)
    high: float = Field(default=0.6, ge=0, le=1)

    def of(self, risk: str | None) -> float:
        return 1.0 if risk is None else float(getattr(self, risk))


class PriorityConfig(BaseModel):
    """O modelo e os pesos de um ranking. Vai junto com a justificativa
    guardada, para saber com que regra ela foi escrita."""

    model_config = ConfigDict(extra="forbid")

    model: PriorityModel = "rice"
    risk_penalty: bool = True
    risk_multipliers: RiskMultipliers = Field(default_factory=RiskMultipliers)
    dependencies_block: bool = True


@dataclass(frozen=True)
class ItemInputs:
    """O que o ranking precisa de um item (o resto do item nao importa aqui)."""

    item_id: str
    title: str
    status: str = "new"
    reach: float | None = None
    impact: float | None = None
    confidence: float | None = None
    effort: float | None = None
    risk: str | None = None
    dependencies: Sequence[str] = ()
    business_value: float | None = None
    time_criticality: float | None = None
    risk_reduction: float | None = None

    def value(self, name: str) -> float | None:
        return getattr(self, name)


@dataclass(frozen=True)
class RankedRow:
    item_id: str
    title: str
    # 1, 2, ... no ranking; None para quem ficou fora.
    position: int | None
    # O score do modelo, antes do risco, e o final (com o fator do risco).
    base_score: float | None
    score: float | None
    risk_multiplier: float
    # As entradas do modelo, como estavam no calculo.
    inputs: dict[str, float | None]
    # Entradas que faltam para entrar no ranking.
    missing: list[str] = field(default_factory=list)
    # Itens abertos de que este depende (ids), na ordem do item.
    waits_for: list[str] = field(default_factory=list)
    # Ficou mais abaixo do que o score daria por causa de uma dependencia.
    held_back: bool = False
    # "done" / "dropped" quando fora por status.
    excluded: str | None = None


@dataclass(frozen=True)
class Ranking:
    config: PriorityConfig
    # Os ranqueados em ordem, depois os sem entradas, depois os fechados.
    rows: list[RankedRow]

    @property
    def ranked(self) -> list[RankedRow]:
        return [r for r in self.rows if r.position is not None]


def rice_score(reach: float, impact: float, confidence: float, effort: float) -> float:
    if effort <= 0:
        raise ValueError("effort must be greater than 0")
    return reach * impact * (confidence / 100) / effort


def wsjf_score(
    business_value: float, time_criticality: float, risk_reduction: float, effort: float
) -> float:
    if effort <= 0:
        raise ValueError("effort must be greater than 0")
    return (business_value + time_criticality + risk_reduction) / effort


def model_inputs(model: PriorityModel) -> tuple[str, ...]:
    return RICE_INPUTS if model == "rice" else WSJF_INPUTS


def missing_inputs(item: ItemInputs, model: PriorityModel) -> list[str]:
    return [INPUT_LABELS[name] for name in model_inputs(model) if item.value(name) is None]


def base_score(item: ItemInputs, model: PriorityModel) -> float | None:
    values = [item.value(name) for name in model_inputs(model)]
    if any(v is None for v in values):
        return None
    numbers = [float(v) for v in values if v is not None]
    return rice_score(*numbers) if model == "rice" else wsjf_score(*numbers)


def _order_key(score: float, item: ItemInputs) -> tuple[float, str, str]:
    # Arredondar antes de comparar: 0.1 + 0.2 nao pode desempatar dois itens.
    return (-round(score, 9), item.title.casefold(), item.item_id)


def rank(items: Sequence[ItemInputs], config: PriorityConfig | None = None) -> Ranking:
    """O ranking do backlog com o modelo e os pesos de `config`."""
    config = config or PriorityConfig()
    by_id = {i.item_id: i for i in items}
    open_ids = {i.item_id for i in items if i.status in OPEN_STATUSES}

    scored: dict[str, tuple[float, float, float]] = {}  # id -> (base, mult, final)
    for item in items:
        if item.status not in OPEN_STATUSES:
            continue
        base = base_score(item, config.model)
        if base is None:
            continue
        mult = config.risk_multipliers.of(item.risk) if config.risk_penalty else 1.0
        scored[item.item_id] = (base, mult, base * mult)

    def waits_for(item: ItemInputs) -> list[str]:
        return [d for d in item.dependencies if d in open_ids and d in by_id]

    candidates = sorted(
        (by_id[i] for i in scored), key=lambda it: _order_key(scored[it.item_id][2], it)
    )
    if config.dependencies_block:
        order = _dependency_order(candidates, waits_for, set(scored))
    else:
        order = candidates

    plain_rank = {it.item_id: n for n, it in enumerate(candidates, start=1)}
    rows: list[RankedRow] = []
    for position, item in enumerate(order, start=1):
        base, mult, final = scored[item.item_id]
        rows.append(
            RankedRow(
                item_id=item.item_id,
                title=item.title,
                position=position,
                base_score=base,
                score=final,
                risk_multiplier=mult,
                inputs={n: item.value(n) for n in model_inputs(config.model)},
                waits_for=waits_for(item),
                held_back=config.dependencies_block and position > plain_rank[item.item_id],
            )
        )
    for item in items:
        if item.item_id in scored:
            continue
        excluded = item.status if item.status in CLOSED_STATUSES else None
        rows.append(
            RankedRow(
                item_id=item.item_id,
                title=item.title,
                position=None,
                base_score=None,
                score=None,
                risk_multiplier=1.0,
                inputs={n: item.value(n) for n in model_inputs(config.model)},
                missing=[] if excluded else missing_inputs(item, config.model),
                waits_for=[] if excluded else waits_for(item),
                excluded=excluded,
            )
        )
    # Sem entradas antes dos fechados; cada grupo na ordem de entrada.
    unranked = [r for r in rows if r.position is None]
    unranked.sort(key=lambda r: r.excluded is not None)
    return Ranking(config, [r for r in rows if r.position is not None] + unranked)


def _dependency_order(
    candidates: list[ItemInputs],
    waits_for,  # noqa: ANN001 - Callable[[ItemInputs], list[str]]
    scored: set[str],
) -> list[ItemInputs]:
    """A ordem por score em que cada item vem depois dos itens abertos de que
    depende. A cada passo entra o de maior score entre os liberados.

    Quem depende de um item aberto SEM score (falta entrada) nao tem como ser
    liberado: vai para o fim, ainda por score e ainda depois das suas
    dependencias com score. Ciclos nao existem (a entrada os recusa)."""
    placed: set[str] = set()
    order: list[ItemInputs] = []

    def free(item: ItemInputs, allow_unscored: bool) -> bool:
        for dep in waits_for(item):
            if dep in scored:
                if dep not in placed:
                    return False
            elif not allow_unscored:
                return False
        return True

    for allow_unscored in (False, True):
        progress = True
        while progress:
            progress = False
            for item in candidates:
                if item.item_id not in placed and free(item, allow_unscored):
                    order.append(item)
                    placed.add(item.item_id)
                    progress = True
                    break
    return order


def format_number(value: float, decimals: int = SCORE_DECIMALS) -> str:
    """800 -> "800", 0.25 -> "0.25", 213.3333 -> "213.33", 1200 -> "1200"."""
    rounded = round(float(value), decimals)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.{decimals}f}".rstrip("0").rstrip(".")


def explain(row: RankedRow, config: PriorityConfig, titles: dict[str, str]) -> str:
    """A conta, escrita pelo codigo: vale sempre, com ou sem a justificativa
    do modelo."""
    if row.excluded:
        return f"Not ranked: the item is {row.excluded}."
    if row.position is None:
        text = f"Not ranked: fill in {', '.join(row.missing)}."
        if row.waits_for:
            text += " It depends on " + ", ".join(_quoted(titles, d) for d in row.waits_for) + "."
        return text
    v = {k: format_number(x) for k, x in row.inputs.items() if x is not None}
    assert row.base_score is not None and row.score is not None
    if config.model == "rice":
        text = (
            f"RICE = Reach {v['reach']} × Impact {v['impact']} × Confidence {v['confidence']}%"
            f" ÷ Effort {v['effort']} = {format_number(row.base_score)}"
        )
    else:
        text = (
            f"WSJF = (Business value {v['business_value']} + Time criticality"
            f" {v['time_criticality']} + Risk reduction {v['risk_reduction']})"
            f" ÷ Effort {v['effort']} = {format_number(row.base_score)}"
        )
    if row.risk_multiplier != 1.0:
        text += (
            f"; × {format_number(row.risk_multiplier)} for its risk = {format_number(row.score)}"
        )
    text += "."
    if row.waits_for:
        deps = ", ".join(_quoted(titles, d) for d in row.waits_for)
        if config.dependencies_block:
            text += f" Placed after {deps}, which it depends on."
        else:
            text += f" Depends on {deps} (dependencies are not blocking in this ranking)."
    return text


def _quoted(titles: dict[str, str], item_id: str) -> str:
    return f"“{titles.get(item_id, 'another item')}”"


# --- Decisao humana (F4-S4, US-068) -------------------------------------------

DecisionAction = Literal["approve", "change", "reject"]


@dataclass(frozen=True)
class Decision:
    """A decisao em vigor de um item. `position` e a posicao fixada (approve e
    change); `order` e a ordem em que as decisoes foram tomadas (a mais antiga
    fica com a vaga num conflito)."""

    item_id: str
    action: DecisionAction
    position: int | None
    order: int


@dataclass(frozen=True)
class DecidedOrder:
    # A ordem final dos itens ranqueados (posicao = indice + 1), sem os rejeitados.
    order: list[str]
    # Rejeitados pelo usuario, na ordem calculada.
    rejected: list[str]
    # Fixados que nao couberam na posicao pedida (outra decisao mais antiga
    # ficou com ela).
    shifted: list[str]

    def position(self, item_id: str) -> int | None:
        return self.order.index(item_id) + 1 if item_id in self.order else None


def apply_decisions(ranked_ids: Sequence[str], decisions: Sequence[Decision]) -> DecidedOrder:
    """A ordem calculada (`ranked_ids`) com as decisoes humanas por cima. O
    calculo nunca sobrescreve uma decisao: o item fixado fica na posicao que o
    usuario escolheu, e os outros preenchem as vagas na ordem calculada.

    - reject: o item sai da ordem (vai para `rejected`);
    - approve / change: o item fica na `position` (limitada ao tamanho da
      lista). Se duas decisoes pedem a mesma vaga, a mais antiga fica com
      ela; a outra vai para a proxima vaga livre abaixo (ou, se nao houver,
      a mais proxima acima) e entra em `shifted`.

    Decisao de item que nao esta na ordem calculada (falta entrada, fechado)
    nao se aplica: volta a valer quando ele for ranqueado de novo."""
    ranked = list(ranked_ids)
    present = set(ranked)
    active = {
        d.item_id: d for d in sorted(decisions, key=lambda d: d.order) if d.item_id in present
    }
    rejected = [i for i in ranked if i in active and active[i].action == "reject"]
    pool = [i for i in ranked if i not in rejected]
    size = len(pool)
    slots: list[str | None] = [None] * size
    shifted: list[str] = []
    # A mais antiga primeiro: ela fica com a vaga que pediu.
    pins = sorted(
        (d for d in active.values() if d.action != "reject" and d.position is not None),
        key=lambda d: d.order,
    )
    for pin in pins:
        target = min(max(pin.position or 1, 1), size) - 1
        free_below = [n for n in range(target, size) if slots[n] is None]
        slot = free_below[0] if free_below else max(n for n in range(size) if slots[n] is None)
        slots[slot] = pin.item_id
        if slot != target:
            shifted.append(pin.item_id)
    pinned = {p.item_id for p in pins}
    rest = iter(i for i in pool if i not in pinned)
    order = [s if s is not None else next(rest) for s in slots]
    return DecidedOrder(order=order, rejected=rejected, shifted=shifted)
