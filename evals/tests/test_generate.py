"""`python -m evals.generate` (US-076): the estimate, the confirmation and the
run file. No test here calls an API: the runner is a fake, and the CLI tests
stop before `evals.app_runners` (the app and the SDK) is ever imported."""

import datetime as dt
import json
import socket
import sys
from pathlib import Path
from typing import Any

import pytest

from evals import generate
from evals.cases import load_cases


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("no network connection allowed here")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_cost_matches_the_price_table() -> None:
    assert generate.cost_usd("claude-haiku-5-5", 1_000_000, 0) == pytest.approx(0.10)
    assert generate.cost_usd("claude-haiku-5-5", 0, 1_000_000) == pytest.approx(0.50)
    with pytest.raises(ValueError, match="no price"):
        generate.cost_usd("some-other-model", 1, 1)


def test_estimate_counts_one_call_per_case_and_a_worst_case() -> None:
    cases = load_cases("story")
    prompt = generate.load_prompt_text("user_story_v3")
    est = generate.estimate("story", cases, prompt, "claude-haiku-5-5", generate.load_documents())
    assert est.calls == len(cases) == 22
    assert est.typical_output_tokens == 1600 * 22
    assert est.max_output_tokens == 3000 * 22
    assert 0 < est.typical_usd < est.worst_usd < 0.25  # the session's whole budget
    text = est.text("story", "user_story_v3", "claude-haiku-5-5")
    assert "22 API calls" in text and "Estimated cost: US$" in text and "worst case" in text


def test_documents_make_the_estimate_bigger() -> None:
    case = next(c for c in load_cases("story") if c["input"]["documents"])
    docs = generate.load_documents()
    with_docs = generate.estimate("story", [case], "p", "claude-haiku-5-5", docs)
    without = generate.estimate("story", [case], "p", "claude-haiku-5-5", {})
    assert with_docs.input_tokens > without.input_tokens


# Gherkin (US-076): the estimated cost is shown and confirmation is required
# before any API call.
def test_cost_shown_and_confirmation_required_before_any_call() -> None:
    shown: list[str] = []
    asked: list[str] = []
    calls: list[str] = []

    def runner(case: dict[str, Any]) -> dict[str, Any]:
        calls.append(case["id"])
        return {}

    def ask(question: str) -> str:
        asked.append(question)
        assert shown and "US$" in shown[0], "the estimate comes before the question"
        assert not calls
        return "n"

    ok = generate.confirm("Estimated cost: US$0.0300", yes=False, interactive=True, ask=ask,
                          out=shown.append)  # fmt: skip
    assert ok is False and asked and not calls
    assert generate.confirm("US$1", yes=False, interactive=True, ask=lambda q: "y", out=print)


def test_without_a_terminal_and_without_yes_nothing_runs() -> None:
    shown: list[str] = []

    def never(question: str) -> str:
        raise AssertionError("must not ask without a terminal")

    assert not generate.confirm("US$1", yes=False, interactive=False, ask=never, out=shown.append)
    assert any("--yes" in s for s in shown)
    assert generate.confirm("US$1", yes=True, interactive=False, ask=never, out=shown.append)


def test_cli_dry_run_only_prints_the_estimate(
    no_network: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    sys.modules.pop("evals.app_runners", None)
    code = generate.main(["--module", "story", "--dry-run", "--out-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Estimated cost: US$" in out and "nothing was called" in out
    assert "evals.app_runners" not in sys.modules
    assert not list(tmp_path.iterdir())


def test_cli_refuses_without_confirmation(
    no_network: None,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sys.modules.pop("evals.app_runners", None)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    code = generate.main(["--module", "rag", "--out-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1
    assert "Estimated cost: US$" in out and "confirmation needed" in out
    assert "evals.app_runners" not in sys.modules
    assert not list(tmp_path.iterdir())


def test_cli_rejects_a_prompt_of_another_module(capsys: pytest.CaptureFixture[str]) -> None:
    assert generate.main(["--module", "story", "--prompt", "rag_answer_v1", "--dry-run"]) == 2
    assert "not a story prompt" in capsys.readouterr().err


def test_cli_points_to_the_old_script_for_modules_not_wired(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    assert generate.main(["--module", "backlog", "--yes"]) == 2
    captured = capsys.readouterr()
    assert "US$" in captured.out and "backlog_eval.py" in captured.err


def test_run_name_and_never_overwrite(tmp_path: Path) -> None:
    name = generate.run_name(dt.date(2026, 12, 17), "story", "user_story_v3", "claude-haiku-5-5")
    assert name == "2026-12-17_story_user_story_v3_claude-haiku-5-5"
    first = generate.unique_path(tmp_path, name)
    first.write_text("", encoding="utf-8")
    assert generate.unique_path(tmp_path, name).name == f"{name}-2.jsonl"


def test_select_cases() -> None:
    cases = load_cases("story")
    assert [c["id"] for c in generate.select_cases(cases, "s07-too-big, s01-sales-report")] == [
        "s01-sales-report",
        "s07-too-big",
    ]
    with pytest.raises(ValueError, match="unknown"):
        generate.select_cases(cases, "nope")


def test_only_failures_before_the_model_are_retried(tmp_path: Path) -> None:
    paid_invalid = {"case_id": "s06-english-study-pt", "error": "invalid output",
                    "input_tokens": 900, "cost_usd": 0.0009}  # fmt: skip
    voyage = {"case_id": "e03-overdue-pt-output", "error": "EmbeddingError: HTTP 429",
              "cost_usd": 0.0}  # fmt: skip
    good = {"case_id": "s01-sales-report", "output": {}, "input_tokens": 1, "cost_usd": 0.001}
    assert generate.retryable(voyage)
    assert not generate.retryable(paid_invalid) and not generate.retryable(good)

    path = tmp_path / "run.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in (good, paid_invalid, voyage)), "utf-8")
    (tmp_path / "run.meta.json").write_text(json.dumps({"module": "story", "voyage_tokens": 5}))
    called: list[str] = []

    def runner(case: dict[str, Any]) -> dict[str, Any]:
        called.append(case["id"])
        return {"output": {}, "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.002}

    cases = {c["id"]: c for c in load_cases("story")}
    meta = generate.retry_errors(path, cases, runner, out=lambda s: None,
                                 extra=lambda: {"voyage_tokens": 3})  # fmt: skip
    assert called == ["e03-overdue-pt-output"]
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [x["case_id"] for x in lines] == [good["case_id"], paid_invalid["case_id"],
                                             voyage["case_id"]]  # fmt: skip
    assert lines[1] == paid_invalid and "error" not in lines[2]
    assert meta["errors"] == 1 and meta["cost_usd"] == pytest.approx(0.0039)
    assert meta["retried"] == ["e03-overdue-pt-output"] and meta["voyage_tokens"] == 8


def test_generate_writes_every_case_and_the_totals(tmp_path: Path) -> None:
    cases = load_cases("story")[:3]

    def runner(case: dict[str, Any]) -> dict[str, Any]:
        if case["id"] == cases[1]["id"]:
            raise RuntimeError("API down")
        return {"output": {"title": "x"}, "input_tokens": 100, "output_tokens": 50,
                "cost_usd": 0.001}  # fmt: skip

    path = tmp_path / "run.jsonl"
    result = generate.generate(cases, runner, path, {"module": "story"}, out=lambda s: None,
                               extra=lambda: {"voyage_tokens": 7})  # fmt: skip
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [x["case_id"] for x in lines] == [c["id"] for c in cases]
    assert lines[1]["error"].startswith("RuntimeError: API down")
    assert result["cases"] == 3 and result["errors"] == 1
    assert result["cost_usd"] == pytest.approx(0.002)
    assert result["input_tokens"] == 200 and result["voyage_tokens"] == 7
    meta = json.loads((tmp_path / "run.meta.json").read_text(encoding="utf-8"))
    assert meta["module"] == "story" and meta["errors"] == 1
