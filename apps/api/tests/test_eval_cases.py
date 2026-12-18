"""The eval dataset's answer keys agree with the app (F6-S1, US-075).

evals/ is standard library only and recomputes two things on its own: the
backlog score table (evals/checks/backlog.py) and the roadmap "blocked by"
rule (evals/checks/roadmap.py). Here, case by case, both are compared with the
app's own functions, and `expected.order` with the app's ranking. If the app's
formula or rule changes, this test says which eval cases must change too.
"""

import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from app.prioritization import ItemInputs, PriorityConfig, rank
from app.roadmap_impact import GraphItem, blockers

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from evals.cases import load_cases  # noqa: E402
from evals.checks import backlog as eval_backlog  # noqa: E402
from evals.checks import roadmap as eval_roadmap  # noqa: E402

BACKLOG = load_cases("backlog")
ROADMAP = load_cases("roadmap")


def _items(raw: list[dict[str, Any]]) -> list[ItemInputs]:
    return [
        ItemInputs(
            item_id=i["item_id"],
            title=i["title"],
            status=i["status"],
            reach=i.get("reach"),
            impact=i.get("impact"),
            confidence=i.get("confidence"),
            effort=i.get("effort"),
            risk=i.get("risk"),
            dependencies=tuple(i.get("dependencies", [])),
            business_value=i.get("business_value"),
            time_criticality=i.get("time_criticality"),
            risk_reduction=i.get("risk_reduction"),
        )
        for i in raw
    ]


@pytest.mark.parametrize("case", BACKLOG, ids=[c["id"] for c in BACKLOG])
def test_backlog_case_matches_the_app_ranking(case: dict[str, Any]) -> None:
    config = PriorityConfig.model_validate(case["input"]["config"])
    ranking = rank(_items(case["input"]["items"]), config)
    assert [r.item_id for r in ranking.ranked] == case["expected"]["order"]

    table = eval_backlog.score_table(case["input"]["items"], case["input"]["config"])
    assert set(table) == {r.item_id for r in ranking.ranked}
    for row in ranking.ranked:
        mine = table[row.item_id]
        assert mine.base_score == pytest.approx(row.base_score)
        assert mine.score == pytest.approx(row.score)
        assert mine.risk_multiplier == pytest.approx(row.risk_multiplier)
        assert mine.inputs == {k: float(v) for k, v in row.inputs.items() if v is not None}


@pytest.mark.parametrize("case", ROADMAP, ids=[c["id"] for c in ROADMAP])
def test_roadmap_case_matches_the_app_blocking_rule(case: dict[str, Any]) -> None:
    raw = case["input"]["items"]
    ids = {i["title"]: uuid.uuid4() for i in raw}
    graph = [
        GraphItem(
            id=ids[i["title"]],
            title=i["title"],
            status=i["status"],
            horizon=i.get("horizon"),
            dependencies=tuple(ids[d] for d in i.get("depends_on") or []),
            objective_id=None,
            metric_id=None,
        )
        for i in raw
    ]
    titles = {v: k for k, v in ids.items()}
    app = {
        titles[item_id]: [b["title"] for b in found] for item_id, found in blockers(graph).items()
    }
    assert app == case["expected"]["blocked"]
    assert eval_roadmap.blocked_items(case["input"]) == app
