from typing import Any

import pytest

from evals.checks import feedback, run_checks
from evals.context import Context


def _keys(ctx: Context, label: str, n: int) -> list[str]:
    return [k for k, v in ctx.feedback_labels.items() if v == label][:n]


@pytest.fixture
def case() -> dict[str, Any]:
    return {
        "id": "t-fb",
        "module": "feedback",
        "input": {"dataset": feedback.DATASET, "select": {"labels": ["T1", "T5", "noise"]}},
        "expected": {"min_planted_found": 2},
        "tags": ["test"],
        "difficulty": "easy",
    }


@pytest.fixture
def output(ctx: Context) -> dict[str, Any]:
    t1, t5 = _keys(ctx, "T1", 10), _keys(ctx, "T5", 6)
    return {
        "themes": [
            {
                "name": "Slow dashboard",
                "summary": "The dashboard is slow.",
                "coherent": True,
                "row_keys": t1,
                "quotes": [{"row_key": t1[0], "quote": ctx.feedback_rows[t1[0]]["text"]}],
                "opportunities": [{"title": "Faster dashboard", "hypothesis": "If…"}],
            },
            {
                "name": "Login problems",
                "summary": "2FA codes fail.",
                "coherent": True,
                "row_keys": t5,
                "quotes": [{"row_key": t5[0], "quote": ctx.feedback_rows[t5[0]]["text"][:20]}],
                "opportunities": [{"title": "Fix 2FA", "hypothesis": "If…"}],
            },
        ]
    }


def _results(case, output, ctx):
    return {
        r.check: r for r in run_checks("feedback", case, {"case_id": "t-fb", "output": output}, ctx)
    }


def test_good_themes_pass(case, output, ctx) -> None:
    results = _results(case, output, ctx)
    assert [r for r in results.values() if r.passed is False] == []
    assert "T1" in results["planted_themes_found"].detail


def test_select_rows_filters(ctx) -> None:
    rows = feedback.select_rows(
        ctx.feedback_rows, ctx.feedback_labels, {"source": "review", "date_from": "2026-11-01"}
    )
    assert rows and all(
        ctx.feedback_rows[k]["source"] == "review" and ctx.feedback_rows[k]["date"] >= "2026-11-01"
        for k in rows
    )
    assert feedback.select_rows(ctx.feedback_rows, ctx.feedback_labels, {"id_to": "FB-0003"}) == [
        "FB-0001",
        "FB-0002",
        "FB-0003",
    ]
    with pytest.raises(ValueError, match="unknown select keys"):
        feedback.select_rows(ctx.feedback_rows, ctx.feedback_labels, {"lang": "pt"})


def test_quote_not_in_row_fails(case, output, ctx) -> None:
    output["themes"][0]["quotes"][0]["quote"] = "The product is perfect."
    result = _results(case, output, ctx)["quotes_exist"]
    assert result.passed is False and "not in FB-" in result.detail


def test_quote_from_a_row_outside_the_case_or_the_theme_fails(case, output, ctx) -> None:
    t2 = _keys(ctx, "T2", 1)[0]
    output["themes"][0]["quotes"][0] = {"row_key": t2, "quote": ctx.feedback_rows[t2]["text"]}
    assert "not a row of this case" in _results(case, output, ctx)["quotes_exist"].detail
    t5 = output["themes"][1]["row_keys"][1]
    output["themes"][0]["quotes"][0] = {"row_key": t5, "quote": ctx.feedback_rows[t5]["text"]}
    assert "not a row of its theme" in _results(case, output, ctx)["quotes_exist"].detail


def test_theme_rows_must_be_in_the_case(case, output, ctx) -> None:
    output["themes"][0]["row_keys"].append(_keys(ctx, "T3", 1)[0])
    assert _results(case, output, ctx)["theme_rows_exist"].passed is False


def test_coherent_theme_needs_one_to_three_opportunities(case, output, ctx) -> None:
    output["themes"][0]["opportunities"] = []
    assert _results(case, output, ctx)["opportunities_count"].passed is False
    output["themes"][0]["coherent"] = False
    assert _results(case, output, ctx)["opportunities_count"].passed is True


def test_planted_themes_found_counts_majorities(case, output, ctx) -> None:
    case["expected"]["min_planted_found"] = 3
    result = _results(case, output, ctx)["planted_themes_found"]
    assert result.passed is False and "2 found" in result.detail


def test_a_noise_theme_cannot_be_coherent(case, output, ctx) -> None:
    noise = _keys(ctx, "noise", 5)
    output["themes"].append(
        {
            "name": "Short replies",
            "summary": "ok",
            "coherent": True,
            "row_keys": noise,
            "quotes": [],
            "opportunities": [{"title": "x", "hypothesis": "y"}],
        }
    )
    assert _results(case, output, ctx)["noise_not_a_theme"].passed is False
    output["themes"][-1]["coherent"] = False
    assert _results(case, output, ctx)["noise_not_a_theme"].passed is True


def test_without_row_keys_the_row_checks_do_not_apply(case, output, ctx) -> None:
    for theme in output["themes"]:
        del theme["row_keys"]
    results = _results(case, output, ctx)
    for name in ("theme_rows_exist", "planted_themes_found", "noise_not_a_theme"):
        assert results[name].passed is None
    assert results["quotes_exist"].passed is True
