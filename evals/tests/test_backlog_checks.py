from typing import Any

import pytest

from evals.checks import backlog, run_checks


@pytest.fixture
def case() -> dict[str, Any]:
    return {
        "id": "t-bl",
        "module": "backlog",
        "input": {
            "config": {"model": "rice", "risk_penalty": True},
            "items": [
                {
                    "item_id": "B-1",
                    "title": "Faster dashboard",
                    "status": "new",
                    "reach": 800,
                    "impact": 2,
                    "confidence": 80,
                    "effort": 2,
                },
                {
                    "item_id": "B-3",
                    "title": "Stable mobile app 2.0",
                    "status": "new",
                    "reach": 600,
                    "impact": 2,
                    "confidence": 60,
                    "effort": 3,
                    "risk": "medium",
                },
                {"item_id": "B-9", "title": "Gantt view", "status": "dropped", "reach": 1},
            ],
            "evidence": {"B-1": {"theme_rows": 44}},
        },
        "expected": {"order": ["B-1", "B-3"]},
        "tags": ["test"],
        "difficulty": "easy",
    }


@pytest.fixture
def output() -> dict[str, Any]:
    return {
        "ranking": ["B-1", "B-3"],
        "rationales": [
            {
                "item": "B-1",
                "text": "Ranked #1: Reach 800, Impact 2, Confidence 80% and Effort 2 give 640. "
                "44 feedback rows back it.",
            },
            {
                "item": "B-3",
                "text": "Stable mobile app 2.0 is 2nd: Reach 600 × Impact 2 × Confidence 0.6 ÷ "
                "Effort 3 = 240, times 0.8 for its medium risk = 192.",
            },
        ],
    }


def _results(case, output, ctx):
    return {
        r.check: r for r in run_checks("backlog", case, {"case_id": "t-bl", "output": output}, ctx)
    }


def test_score_table_matches_the_formulas(case) -> None:
    table = backlog.score_table(case["input"]["items"], case["input"]["config"])
    assert set(table) == {"B-1", "B-3"}
    assert table["B-1"].score == pytest.approx(640)
    assert table["B-3"].base_score == pytest.approx(240)
    assert table["B-3"].score == pytest.approx(192)
    wsjf = backlog.score_table(
        [{"item_id": "W", "title": "W", "business_value": 8, "time_criticality": 5,
          "risk_reduction": 2, "effort": 3, "risk": "high"}],
        {"model": "wsjf", "risk_penalty": True, "risk_multipliers": {"high": 0.5}},
    )  # fmt: skip
    assert wsjf["W"].score == pytest.approx(2.5)


def test_good_rationales_pass(case, output, ctx) -> None:
    results = _results(case, output, ctx)
    assert [r for r in results.values() if r.passed is False] == []


# The deterministic criterion of F6: the numbers of the rationale match the table.
def test_a_number_that_is_not_in_the_table_fails(case, output, ctx) -> None:
    output["rationales"][0]["text"] = output["rationales"][0]["text"].replace("640", "650")
    result = _results(case, output, ctx)["numbers_match_table"]
    assert result.passed is False and "B-1: 650 is not in the table" in result.detail


def test_numbers_inside_titles_are_not_claims(case, output, ctx) -> None:
    # "2.0" is part of the title "Stable mobile app 2.0" and is not checked.
    assert _results(case, output, ctx)["numbers_match_table"].passed is True


def test_position_out_of_range_fails(case, output, ctx) -> None:
    output["rationales"][1]["text"] += " It was #7 last week."
    result = _results(case, output, ctx)["numbers_match_table"]
    assert result.passed is False and "position 7" in result.detail


def test_each_rationale_states_its_own_inputs(case, output, ctx) -> None:
    output["rationales"][0]["text"] = "Ranked #1 with a score of 640."
    result = _results(case, output, ctx)["quotes_own_inputs"]
    assert result.passed is False and "Reach (800)" in result.detail


def test_coverage_and_order(case, output, ctx) -> None:
    output["rationales"].append({"item": "B-9", "text": "Dropped."})
    output["rationales"].pop(0)
    output["ranking"] = ["B-3", "B-1"]
    results = _results(case, output, ctx)
    assert "no rationale for B-1" in results["rationale_coverage"].detail
    assert "B-9, which is not ranked" in results["rationale_coverage"].detail
    assert results["ranking_matches"].passed is False
    del output["ranking"]
    assert _results(case, output, ctx)["ranking_matches"].passed is None
