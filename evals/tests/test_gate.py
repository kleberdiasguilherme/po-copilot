"""The regression gate and the history file (US-077). No network, no API key."""

import subprocess
import sys
from pathlib import Path

import pytest

from evals import gate, history
from evals.report import parse_yaml_block, yaml_block

REPO = Path(__file__).resolve().parents[2]

CONFIG = """
from pydantic import Field

class Settings:
    anthropic_api_key: str = ""
    demo_model: str = Field(
        default="{demo}",
        validation_alias=("DEMO_MODEL",),
    )
    byok_allowed_models: str = "{allowed}"
    byok_default_model: str = "claude-haiku-5-5"
    generation_thinking: str = "disabled"
    rate_limit_requests: int = {limit}
"""


def config(demo: str = "claude-haiku-5-5", allowed: str = "claude-haiku-5-5", limit: int = 3):
    return CONFIG.format(demo=demo, allowed=allowed, limit=limit)


def summary(run: str = "2026-12-20_story_user_story_v3_claude-haiku-5-5", **over) -> dict:
    s = {
        "run": run,
        "date": "2026-12-20",
        "module": "story",
        "prompt": "user_story_v3",
        "model": "claude-haiku-5-5",
        "cases": 22,
        "errors": 0,
        "schema_failures": 1,
        "cost_usd": 0.026,
        "judge": ["claude-code-subscription (test)"],
        "same_model_as_judged": False,
        "scores": {
            "assumptions_marked": 4.76,
            "testable_criteria": 4.57,
            "right_scope": 4.76,
            "evidence_grounded": 4.62,
        },
        "main_criteria": ["assumptions_marked", "testable_criteria", "right_scope"],
        "checks": {"schema_valid": 0.955},
        "previous_run": None,
    }
    s.update(over)
    return s


BASELINE = summary(run="2026-12-17_story_user_story_v3_claude-haiku-5-5", date="2026-12-17")


def history_text(*summaries: dict) -> str:
    rows = [history.render_row(history.entry_from_summary(s)) for s in summaries]
    return history.header() + "".join(rows)


class Files:
    """Base and head files of a fake PR."""

    def __init__(self, base: dict[str, str], head: dict[str, str]):
        self.base, self.head = base, head

    def read_base(self, path: str) -> str | None:
        return self.base.get(path)

    def read_head(self, path: str) -> str | None:
        return self.head.get(path)


def run_gate(head: dict[str, str], changes: list[tuple[str, str]], base=None, **kw):
    files = Files(base or {}, head)
    return gate.evaluate(
        [gate.Change(s, p) for s, p in changes], files.read_base, files.read_head, **kw
    )


def report_file(s: dict) -> str:
    return yaml_block(s) + "\n\n# Eval run\n"


NEW = "docs/evals/2026-12-20_story_user_story_v3_claude-haiku-5-5.md"
PROMPT = "apps/api/prompts/user_story_v3.md"


# --- Gherkin: US-077 --------------------------------------------------------------


def test_scenario_prompt_change_without_a_report_fails() -> None:
    """Given a PR that edits user_story_v3.md and no new eval report → "eval report required"."""
    result = run_gate({gate.HISTORY_PATH: history_text(BASELINE)}, [("M", PROMPT)])
    assert not result.passed
    assert result.required and "eval report required" in result.required[0]
    assert "user_story_v3" in result.required[0]
    assert "eval report required" in gate.render(result)


def test_scenario_regression_blocks_naming_the_criterion_and_the_drop() -> None:
    """Given a new report where "assumptions marked" dropped 0.5 points → fails, naming it."""
    new = summary(scores={**BASELINE["scores"], "assumptions_marked": 4.26})
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    result = run_gate(head, [("M", PROMPT), ("A", NEW), ("M", gate.HISTORY_PATH)])
    assert not result.passed
    assert len(result.regressions) == 1
    message = result.regressions[0]
    assert "assumptions_marked" in message and "0.50" in message
    assert "4.76 → 4.26" in message


def test_scenario_ci_does_not_spend() -> None:
    """The gate job installs no app dependency, reads no secret, and imports no SDK."""
    workflow = (REPO / ".github" / "workflows" / "eval-gate.yml").read_text(encoding="utf-8")
    assert "secrets." not in workflow
    assert "requirements" not in workflow and "pip install" not in workflow
    assert "python -m evals.gate" in workflow
    code = (
        "import sys, evals.gate, evals.history; "
        "bad = [m for m in sys.modules if m.split('.')[0] in "
        "('anthropic', 'app', 'voyageai', 'httpx', 'requests')]; "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


# --- More of the gate ---------------------------------------------------------------


def test_a_report_without_regression_passes() -> None:
    new = summary(scores={**BASELINE["scores"], "assumptions_marked": 4.5})  # -0.26
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    result = run_gate(head, [("M", PROMPT), ("A", NEW), ("M", gate.HISTORY_PATH)])
    assert result.passed, gate.render(result)
    assert any("compared with 2026-12-17" in n for n in result.notes)


def test_exactly_the_limit_is_not_a_regression() -> None:
    new = summary(scores={**BASELINE["scores"], "testable_criteria": 4.27})  # -0.30
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    assert run_gate(head, [("M", PROMPT), ("A", NEW)]).passed


def test_a_drop_on_a_criterion_that_is_not_main_passes() -> None:
    new = summary(scores={**BASELINE["scores"], "evidence_grounded": 3.0})
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    assert run_gate(head, [("M", PROMPT), ("A", NEW)]).passed


def test_a_new_schema_failure_blocks() -> None:
    new = summary(schema_failures=2)
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    result = run_gate(head, [("M", PROMPT), ("A", NEW)])
    assert not result.passed
    assert "new schema failures: 1 → 2" in result.regressions[0]


def test_the_report_must_be_about_the_changed_prompt() -> None:
    new = summary(prompt="user_story_v2_1")
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    result = run_gate(head, [("M", PROMPT), ("A", NEW)])
    assert not result.passed and "user_story_v3" in result.required[0]


def test_an_old_report_edited_does_not_count() -> None:
    old = "docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md"
    head = {gate.HISTORY_PATH: history_text(BASELINE), old: report_file(BASELINE)}
    result = run_gate(head, [("M", PROMPT), ("M", old)])
    assert result.required


def test_the_run_must_be_in_history() -> None:
    new = summary()
    head = {gate.HISTORY_PATH: history_text(BASELINE), NEW: report_file(new)}
    result = run_gate(head, [("M", PROMPT), ("A", NEW)])
    assert not result.passed
    assert "python -m evals.history --add" in result.invalid[0]


def test_an_unjudged_report_is_not_accepted() -> None:
    new = summary(scores={k: None for k in BASELINE["scores"]})
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    result = run_gate(head, [("M", PROMPT), ("A", NEW)])
    assert not result.passed and "not judged" in result.invalid[0]


def test_a_report_without_yaml_block_is_not_accepted() -> None:
    head = {gate.HISTORY_PATH: history_text(BASELINE), NEW: "# Hand-written report\n"}
    result = run_gate(head, [("M", PROMPT), ("A", NEW)])
    assert any("no YAML summary" in x for x in result.invalid)


def test_first_run_of_a_module_becomes_the_baseline() -> None:
    new = summary(
        run="2026-12-20_rag_rag_answer_v1_claude-haiku-5-5",
        module="rag",
        prompt="rag_answer_v1",
        scores={"right_source": 4.0, "relevance": 4.0, "no_invention": 5.0},
        main_criteria=["right_source", "relevance", "no_invention"],
    )
    path = "docs/evals/2026-12-20_rag_rag_answer_v1_claude-haiku-5-5.md"
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), path: report_file(new)}
    result = run_gate(head, [("M", "apps/api/prompts/rag_answer_v1.md"), ("A", path)])
    assert result.passed, gate.render(result)
    assert any("becomes the baseline" in n for n in result.notes)


def test_a_new_report_is_checked_even_without_a_prompt_change() -> None:
    new = summary(scores={**BASELINE["scores"], "right_scope": 4.0})
    head = {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}
    result = run_gate(head, [("A", NEW), ("M", gate.HISTORY_PATH)])
    assert not result.passed and "right_scope" in result.regressions[0]


def test_unrelated_changes_pass() -> None:
    result = run_gate({}, [("M", "apps/web/src/app/page.tsx"), ("D", PROMPT)])
    assert result.passed
    assert "nothing to check" in result.notes[0]


# --- Override -------------------------------------------------------------------------


def _regression_head() -> dict[str, str]:
    new = summary(scores={**BASELINE["scores"], "assumptions_marked": 4.0})
    return {gate.HISTORY_PATH: history_text(BASELINE, new), NEW: report_file(new)}


def test_override_needs_label_and_justification() -> None:
    changes = [("M", PROMPT), ("A", NEW)]
    body = "Some text.\nEval regression accepted: the new prompt trades 0.7 for shorter stories\n"
    assert not run_gate(_regression_head(), changes, body=body).passed  # no label

    only_label = run_gate(_regression_head(), changes, labels=[gate.OVERRIDE_LABEL], body="hi")
    assert not only_label.passed
    assert "Eval regression accepted:" in only_label.invalid[0]

    both = run_gate(_regression_head(), changes, labels=[gate.OVERRIDE_LABEL], body=body)
    assert both.passed and both.regressions
    assert both.overridden.startswith("the new prompt trades")
    text = gate.render(both)
    assert "PASSED BY OVERRIDE" in text and "the new prompt trades" in text


def test_override_does_not_excuse_a_missing_report() -> None:
    body = "Eval regression accepted: it is only a typo in a comment line"
    result = run_gate(
        {gate.HISTORY_PATH: history_text(BASELINE)},
        [("M", PROMPT)],
        labels=[gate.OVERRIDE_LABEL],
        body=body,
    )
    assert not result.passed and result.required


# --- Model settings --------------------------------------------------------------------


def test_model_settings_are_read_without_importing() -> None:
    values = gate.model_settings(config(demo="claude-sonnet-5"))
    assert values["demo_model"] == "claude-sonnet-5"
    assert values["byok_allowed_models"] == "claude-haiku-5-5"
    assert "rate_limit_requests" not in values
    real = gate.model_settings((REPO / gate.CONFIG_PATH).read_text(encoding="utf-8"))
    assert set(real) == set(gate.MODEL_SETTINGS)


def test_demo_model_change_requires_a_report_with_that_model() -> None:
    base = {gate.CONFIG_PATH: config()}
    head = {gate.CONFIG_PATH: config(demo="claude-sonnet-5"), gate.HISTORY_PATH: ""}
    result = run_gate(head, [("M", gate.CONFIG_PATH)], base=base)
    assert not result.passed
    assert "claude-sonnet-5" in result.required[0]


def test_new_byok_model_requires_a_report_but_removing_one_does_not() -> None:
    base = {gate.CONFIG_PATH: config(allowed="claude-haiku-5-5,claude-sonnet-5")}
    removed = run_gate(
        {gate.CONFIG_PATH: config(allowed="claude-haiku-5-5")},
        [("M", gate.CONFIG_PATH)],
        base=base,
    )
    assert removed.passed
    added = run_gate(
        {gate.CONFIG_PATH: config(allowed="claude-haiku-5-5,claude-sonnet-5,claude-opus-5-5")},
        [("M", gate.CONFIG_PATH)],
        base=base,
    )
    assert not added.passed and "claude-opus-5-5" in added.required[0]


def test_other_config_changes_need_no_report() -> None:
    result = run_gate(
        {gate.CONFIG_PATH: config(limit=5)},
        [("M", gate.CONFIG_PATH)],
        base={gate.CONFIG_PATH: config()},
    )
    assert result.passed
    assert "no model setting" in result.notes[0]


def test_parse_name_status_keeps_the_new_path_of_a_rename() -> None:
    text = "M\tapps/api/prompts/a.md\nR087\told.md\tdocs/evals/new.md\nA\tx.py\n"
    changes = gate.parse_name_status(text)
    assert [(c.status, c.path) for c in changes] == [
        ("M", "apps/api/prompts/a.md"),
        ("R", "docs/evals/new.md"),
        ("A", "x.py"),
    ]


def test_only_top_level_reports_count() -> None:
    assert gate.is_report("docs/evals/2026-12-20_story.md")
    assert not gate.is_report("docs/evals/2026-12-feedback-themes/case.md")
    assert not gate.is_report("docs/adr/ADR-013.md")


# --- End to end, with a real git repository ----------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _write(root: Path, path: str, text: str) -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def test_main_on_a_real_branch(tmp_path: Path, monkeypatch, capsys) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _write(tmp_path, PROMPT, "You write user stories.\n")
    _write(tmp_path, gate.CONFIG_PATH, config())
    _write(tmp_path, gate.HISTORY_PATH, history_text(BASELINE))
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "checkout", "-q", "-b", "pr")
    _write(tmp_path, PROMPT, "You write short user stories.\n")
    _git(tmp_path, "commit", "-q", "-am", "edit the prompt")

    monkeypatch.setattr(gate, "REPO_DIR", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert gate.main(["--base", "main", "--labels", ""]) == 1
    assert "eval report required" in capsys.readouterr().out

    new = summary()
    _write(tmp_path, NEW, report_file(new))
    _write(tmp_path, gate.HISTORY_PATH, history_text(BASELINE, new))
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "add the eval report")
    summary_file = tmp_path / "step_summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    assert gate.main(["--base", "main", "--labels", "[]"]) == 0
    assert "Eval gate: PASSED" in summary_file.read_text(encoding="utf-8")


# --- History -----------------------------------------------------------------------------


def test_history_round_trip_and_add(tmp_path: Path) -> None:
    report = tmp_path / "r.md"
    report.write_text(report_file(BASELINE), encoding="utf-8")
    path = tmp_path / "history.csv"
    entry = history.add(report, path, override="  accepted, see PR #1 ")
    assert entry.override == "accepted, see PR #1"
    [back] = history.load_history(path)
    assert back.run == BASELINE["run"] and back.scores == BASELINE["scores"]
    assert back.main_criteria == BASELINE["main_criteria"] and back.schema_failures == 1
    with pytest.raises(ValueError, match="already"):
        history.add(report, path)


def test_the_committed_history_matches_its_reports() -> None:
    entries = history.load_history()
    assert entries, "evals/history.csv has at least the first story run"
    for e in entries:
        report = REPO / "docs" / "evals" / f"{e.run}.md"
        assert report.is_file(), f"{e.run} has no report"
        s = parse_yaml_block(report.read_text(encoding="utf-8"))
        assert e.scores == s["scores"] and e.module == s["module"]
