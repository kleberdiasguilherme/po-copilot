"""Rubrics, the judged file, option B's requests and the report (US-076).
No API call: the batch client is never built here."""

import json
from pathlib import Path
from typing import Any

import pytest

from evals import judge, report
from evals.cases import MODULES, load_cases

# The rubric criteria the plan asks for, per module (F6-S2).
PLAN_CRITERIA = {
    "rag": {"right_source", "relevance", "no_invention"},
    "story": {"assumptions_marked", "testable_criteria", "right_scope"},
    "feedback": {"faithful_themes"},
    "backlog": {"rationale_consistent"},
    "roadmap": {"dependencies_consistent", "impact_consistent"},
}


@pytest.mark.parametrize("module", MODULES)
def test_every_module_has_a_rubric_with_the_plan_criteria(module: str) -> None:
    text, criteria = judge.load_rubric(module)
    keys = {c.key for c in criteria if c.main}
    assert PLAN_CRITERIA[module] <= keys
    for c in criteria:
        assert "- 5:" in text and "- 1:" in text, "anchors for 5 and 1"
        assert c.name


def test_parse_rubric_needs_the_main_line() -> None:
    with pytest.raises(ValueError, match="Main criterion"):
        judge.parse_rubric("### a_b — A\n\nno main line\n")
    criteria = judge.parse_rubric("### a_b — A\nMain criterion: yes\n### c — C\nMain criterion: no")
    assert [(c.key, c.main) for c in criteria] == [("a_b", True), ("c", False)]


def _criteria() -> list[judge.Criterion]:
    return judge.load_rubric("story")[1]


def _line(case_id: str, score: Any = 4) -> dict[str, Any]:
    keys = [c.key for c in _criteria()]
    return {
        "case_id": case_id,
        "scores": dict.fromkeys(keys, score),
        "reasons": dict.fromkeys(keys, "because the output says so"),
        "judge": "claude-code-subscription (test)",
    }


def test_validate_judged() -> None:
    run = [{"case_id": "a", "output": {}}, {"case_id": "b", "error": "stop_reason=max_tokens"}]
    good = [_line("a"), {"case_id": "b", "skipped": "generation failed", "judge": "x"}]
    assert judge.validate_judged(run, good, _criteria()) == []

    bad = [_line("a", 7), _line("b")]
    problems = judge.validate_judged(run, bad, _criteria())
    assert any("must be 1–5" in p for p in problems)
    assert any("write 'skipped'" in p for p in problems)
    assert any("not judged" in p for p in judge.validate_judged(run, [good[1]], _criteria()))
    na = _line("a")
    na["scores"]["evidence_grounded"] = "n/a"
    assert judge.validate_judged(run, [na, good[1]], _criteria()) == []
    na["reasons"]["right_scope"] = ""
    assert any("no reason" in p for p in judge.validate_judged(run, [na, good[1]], _criteria()))


def test_batch_requests_skip_failed_cases_and_estimate_at_batch_price() -> None:
    cases = load_cases("story")
    run = [
        {"case_id": "e01-password-reset", "output": {"title": "t"}, "output_raw": "secret"},
        {"case_id": "s01-sales-report", "error": "stop_reason=max_tokens"},
    ]
    text, criteria = judge.load_rubric("story")
    docs = {"support-ticket-analysis.md": "30% of tickets are about password reset."}
    requests = judge.batch_requests("r", cases, run, text, criteria, docs)
    assert [r["custom_id"] for r in requests] == ["e01-password-reset"]
    params = requests[0]["params"]
    assert params["model"] == "claude-haiku-5-5"
    assert "Assumptions marked" in params["system"]
    content = params["messages"][0]["content"]
    assert "30% of tickets" in content and "secret" not in content
    schema = params["output_config"]["format"]["schema"]
    assert set(schema["required"]) == {c.key for c in criteria}
    full = judge.batch_cost_usd(requests) / judge.BATCH_DISCOUNT
    assert 0 < judge.batch_cost_usd(requests) < full


def test_batch_results_become_judged_lines() -> None:
    criteria = _criteria()
    answer = json.dumps({c.key: {"score": 4, "reason": "ok"} for c in criteria} | {
        "evidence_grounded": {"score": 0, "reason": "v2 run"}})  # fmt: skip
    run = [{"case_id": "a", "output": {}}, {"case_id": "b", "error": "x"},
           {"case_id": "c", "output": {}}]  # fmt: skip
    lines = judge.judged_lines_from_batch(
        run, {"a": answer, "c": None}, criteria, "claude-haiku-5-5 (batch)", "claude-haiku-5-5"
    )
    assert lines[0]["scores"]["right_scope"] == 4
    assert lines[0]["scores"]["evidence_grounded"] == "n/a"
    assert lines[1]["skipped"] == "generation failed"
    assert lines[2]["skipped"] == "the judge request failed"
    assert all(x["same_model_as_judged"] for x in lines)
    assert judge.validate_judged(run[:2], lines[:2], criteria) == []


# --- Report ------------------------------------------------------------------


def _write_run(
    runs: Path, name: str, records: list[dict[str, Any]], judged: list | None = None
) -> Path:
    path = runs / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    meta = {"run": name, "date": name[:10], "module": "story", "prompt": "user_story_v3",
            "model": "claude-haiku-5-5"}  # fmt: skip
    (runs / f"{name}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if judged is not None:
        judge.write_jsonl(judge.judged_path(path), judged)
    return path


def test_report_scores_checks_cost_and_comparison(tmp_path: Path, story: dict[str, Any]) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    record = {"case_id": "e01-password-reset", "prompt": "user_story_v3", "output": story,
              "sources": {"S1": "support-ticket-analysis.md"}, "cost_usd": 0.0012,
              "input_tokens": 3000, "output_tokens": 1500, "latency_ms": 9000}  # fmt: skip
    broken = {"case_id": "s01-sales-report", "error": "stop_reason=max_tokens",
              "cost_usd": 0.0016, "latency_ms": 12000}  # fmt: skip
    skipped = {"case_id": "s01-sales-report", "skipped": "generation failed", "judge": "x"}
    _write_run(runs, "2026-12-16_story_user_story_v3_claude-haiku-5-5",
               [record], [_line("e01-password-reset", 5)])  # fmt: skip
    low = _line("e01-password-reset", 4)
    low["scores"]["right_scope"] = 2
    low["reasons"]["right_scope"] = "It adds a login page nobody asked for."
    path = _write_run(runs, "2026-12-17_story_user_story_v3_claude-haiku-5-5",
                      [record, broken], [low, skipped])  # fmt: skip
    # Another module's run never counts as "previous".
    other = runs / "2026-12-16_rag_x.meta.json"
    other.write_text(json.dumps({"module": "rag"}), encoding="utf-8")

    out = tmp_path / "docs"
    assert report.main([str(path), "--out-dir", str(out), "--runs-dir", str(runs)]) == 0
    text = (out / f"{path.stem}.md").read_text(encoding="utf-8")
    data = report.parse_yaml_block(text)

    assert data["module"] == "story" and data["cases"] == 2 and data["errors"] == 1
    assert data["schema_failures"] == 1
    assert data["cost_usd"] == pytest.approx(0.0028)
    assert data["scores"]["right_scope"] == 2.0 and data["scores"]["assumptions_marked"] == 4.0
    assert data["main_criteria"] == ["assumptions_marked", "testable_criteria", "right_scope"]
    assert data["checks"]["schema_valid"] == 0.5
    assert data["previous_run"] == "2026-12-16_story_user_story_v3_claude-haiku-5-5"
    assert data["judge"] == ["claude-code-subscription (test)", "x"]
    assert "| Right scope (`right_scope`) | yes | 2.00 | 5.00 | -3.00 |" in text
    assert "It adds a login page nobody asked for." in text
    assert "stop_reason=max_tokens" in text
    assert "## Compared with 2026-12-16_story" in text


def test_report_without_judge_or_previous(tmp_path: Path, story: dict[str, Any]) -> None:
    record = {"case_id": "e01-password-reset", "prompt": "user_story_v3", "output": story,
              "sources": {"S1": "support-ticket-analysis.md"}}  # fmt: skip
    path = _write_run(tmp_path, "2026-12-17_story_user_story_v3_claude-haiku-5-5", [record])
    summary = report.summarize(path, tmp_path)
    text = report.render(summary)
    data = report.parse_yaml_block(text)
    assert data["judge"] is None and data["previous_run"] is None
    assert all(v is None for v in data["scores"].values())
    assert "not judged yet" in text
    assert data["checks"]["citations_exist"] == 1.0


def test_yaml_block_round_trip() -> None:
    summary = {"run": "r", "module": "story", "cases": 3, "cost_usd": 0.01, "judge": ["a b"],
               "scores": {"x": 4.5, "y": None}, "main_criteria": [], "checks": {"c": 1.0},
               "same_model_as_judged": False, "previous_run": None}  # fmt: skip
    data = report.parse_yaml_block(report.yaml_block(summary))
    assert data["scores"] == {"x": 4.5, "y": None}
    assert data["judge"] == ["a b"] and data["main_criteria"] == []
    assert data["same_model_as_judged"] is False and data["cost_usd"] == 0.01
