"""Mesma formula nos dois lados (F4-S3, US-067).

O navegador recalcula o ranking sem chamar a API
(apps/web/src/app/backlog/prioritization.ts). Os dois lados conferem os mesmos
casos de evals/fixtures/backlog/ranking_cases.json: se um mudar sem o outro, um
dos testes cai.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from app.prioritization import (
    Decision,
    ItemInputs,
    PriorityConfig,
    apply_decisions,
    explain,
    format_number,
    rank,
)

CASES_FILE = (
    Path(__file__).resolve().parents[3] / "evals" / "fixtures" / "backlog" / "ranking_cases.json"
)
DATA: dict[str, Any] = json.loads(CASES_FILE.read_text(encoding="utf-8"))


def _item(raw: dict[str, Any]) -> ItemInputs:
    return ItemInputs(
        item_id=raw["item_id"],
        title=raw["title"],
        status=raw["status"],
        reach=raw.get("reach"),
        impact=raw.get("impact"),
        confidence=raw.get("confidence"),
        effort=raw.get("effort"),
        risk=raw.get("risk"),
        dependencies=tuple(raw.get("dependencies", [])),
        business_value=raw.get("business_value"),
        time_criticality=raw.get("time_criticality"),
        risk_reduction=raw.get("risk_reduction"),
    )


@pytest.mark.parametrize(("value", "text"), DATA["format_number"])
def test_format_number_matches_shared_cases(value: float, text: str) -> None:
    assert format_number(value) == text


@pytest.mark.parametrize("case", DATA["cases"], ids=[c["name"] for c in DATA["cases"]])
def test_rank_matches_shared_cases(case: dict[str, Any]) -> None:
    config = PriorityConfig.model_validate(case["config"])
    items = [_item(raw) for raw in case["items"]]
    titles = {i.item_id: i.title for i in items}
    ranking = rank(items, config)
    got = [
        {
            "item_id": row.item_id,
            "position": row.position,
            "score": None if row.score is None else round(row.score, 6),
            "held_back": row.held_back,
            "waits_for": row.waits_for,
            "missing": row.missing,
            "excluded": row.excluded,
            "explanation": explain(row, config, titles),
        }
        for row in ranking.rows
    ]
    assert got == case["expected"]


# F4-S4 (US-068): a decisao humana por cima da ordem calculada, nos dois lados.
@pytest.mark.parametrize(
    "case", DATA["decision_cases"], ids=[c["name"] for c in DATA["decision_cases"]]
)
def test_apply_decisions_matches_shared_cases(case: dict[str, Any]) -> None:
    decisions = [
        Decision(item_id=d["item_id"], action=d["action"], position=d["position"], order=d["order"])
        for d in case["decisions"]
    ]
    got = apply_decisions(case["ranked"], decisions)
    assert {
        "order": got.order,
        "rejected": got.rejected,
        "shifted": got.shifted,
    } == case["expected"]
