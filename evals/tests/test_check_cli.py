"""`python -m evals.check` on outputs that were already generated (US-075).

The story and RAG outputs here are the real ones recorded by earlier evals
(docs/evals/2026-12-story-v3-evidence/ and docs/evals/2026-12-rag-seed/), so
the checks are also tested against what the model actually wrote."""

import json
import socket
from pathlib import Path
from typing import Any

import pytest

from evals import check
from evals.cases import load_cases

REPO = Path(__file__).resolve().parents[2]
STORY_RUN = REPO / "docs" / "evals" / "2026-12-story-v3-evidence"
RAG_RUN = REPO / "docs" / "evals" / "2026-12-rag-seed" / "run.json"


def _story_records() -> list[dict[str, Any]]:
    records = []
    for path in sorted(STORY_RUN.glob("*.v3.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        sent = [r["document"] for r in data.get("retrieval") or [] if r.get("sent")]
        records.append(
            {
                "case_id": data["case"],
                "prompt": data["prompt"],
                "model": data["model"],
                "output": data["output"],
                "sources": {f"S{i + 1}": doc for i, doc in enumerate(sent)},
            }
        )
    return records


def _rag_records() -> list[dict[str, Any]]:
    data = json.loads(RAG_RUN.read_text(encoding="utf-8"))
    keys = ("answer", "not_found", "not_found_reason", "citations", "confidence")
    return [{"case_id": c["id"], "output": {k: c.get(k) for k in keys}} for c in data["cases"]]


def _write(tmp_path: Path, records: list[dict[str, Any]]) -> Path:
    path = tmp_path / "outputs.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the checks must not open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# Gherkin (US-075): checks run without the API.
def test_story_outputs_get_a_result_per_check_without_any_network(
    tmp_path: Path, ctx, no_network: None, capsys: pytest.CaptureFixture[str]
) -> None:
    records = _story_records()
    assert len(records) == 10
    path = _write(tmp_path, records)

    report = check.check_outputs("story", load_cases("story"), check.load_outputs(path), ctx)
    names = [c.__name__ for c in check.CHECKS["story"]]
    for results in report["per_case"].values():
        assert [r.check for r in results] == names
        assert all(r.passed in (True, False, None) for r in results)
    # The recorded outputs were already verified by the app: valid schema and
    # every evidence quote in its source. They pass every check (s05/s06 are
    # written in Portuguese, the language of their description, as v3 asks).
    assert report["totals"]["schema_valid"] == {"pass": 10, "fail": 0, "n/a": 0}
    assert report["totals"]["citations_exist"] == {"pass": 10, "fail": 0, "n/a": 0}
    assert report["totals"]["output_language"] == {"pass": 4, "fail": 0, "n/a": 6}
    # Except one: since the site review (20/12) being logged in is watched in
    # every case, and s07 says "the owner is logged in to the dashboard" with
    # no login in the input, the assumptions or the questions — a real finding
    # the per-case watch_terms had missed.
    failed = {
        (case_id, r.check)
        for case_id, results in report["per_case"].items()
        for r in results
        if r.passed is False
    }
    assert failed == {("s07-too-big", "no_unconfirmed_dependency")}
    assert "logged in" in next(
        r.detail
        for r in report["per_case"]["s07-too-big"]
        if r.check == "no_unconfirmed_dependency"
    )
    assert len(report["missing"]) == len(load_cases("story")) - 10

    code = check.main(["--module", "story", "--outputs", str(path)])
    out = capsys.readouterr().out
    assert "schema_valid" in out and "citations_exist" in out
    assert code == 1  # the cases without an output count as failures
    assert "No output for:" in out


def test_recorded_rag_run_passes_not_found_and_citations(tmp_path: Path, ctx, no_network) -> None:
    path = _write(tmp_path, _rag_records())
    report = check.check_outputs("rag", load_cases("rag"), check.load_outputs(path), ctx)
    totals = report["totals"]
    assert totals["not_found_correct"] == {"pass": 10, "fail": 0, "n/a": 0}
    assert totals["citations_exist"]["fail"] == 0
    assert totals["facts_present"]["fail"] == 0
    assert totals["quiet_when_not_found"] == {"pass": 4, "fail": 0, "n/a": 6}


def test_a_tampered_output_fails_and_is_named(tmp_path: Path, ctx, capsys) -> None:
    records = [r for r in _story_records() if r["case_id"] == "e01-password-reset"]
    claim = next(c for c in records[0]["output"]["problem_and_evidence"] if c["kind"] == "evidence")
    claim["citation"]["quote"] = "90% of tickets are about invoices."
    path = _write(tmp_path, records)
    code = check.main(["--module", "story", "--outputs", str(path), "--json"])
    summary = json.loads(capsys.readouterr().out)
    assert code == 1
    assert {
        "case_id": "e01-password-reset",
        "check": "citations_exist",
        "detail": "quote not in S1: “90% of tickets are about invoices.”",
    } in summary["failures"]


def test_unknown_case_or_bad_file_is_a_usage_error(tmp_path: Path, capsys) -> None:
    path = _write(tmp_path, [{"case_id": "nope", "output": {}}])
    assert check.main(["--module", "story", "--outputs", str(path)]) == 2
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"output": {}}\n', encoding="utf-8")
    assert check.main(["--module", "story", "--outputs", str(bad)]) == 2
    assert "case_id" in capsys.readouterr().err


def test_validate_cases_command(capsys) -> None:
    assert check.main(["--validate-cases"]) == 0
    assert capsys.readouterr().out.startswith("OK - story: ")
