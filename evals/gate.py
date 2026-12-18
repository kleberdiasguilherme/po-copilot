"""The eval regression gate (F6-S3, US-077). Runs in CI; never calls an API.

    python -m evals.gate --base origin/main

When a pull request changes a prompt (`apps/api/prompts/**`) or the model settings
in `apps/api/app/config.py`, the gate requires a **new** `docs/evals/*.md` in the PR
whose YAML summary names the changed prompt / model. Every new report is then
compared with the latest accepted run of its module in `evals/history.csv`:

- a drop of more than 0.3 on any main criterion fails the job, naming it;
- more schema failures than the baseline fails the job;
- a main criterion without a score (the run was not judged) fails the job;
- the report's run must be added to `evals/history.csv` in the same PR.

Override, for regressions only: the label `eval-regression-accepted` **and** a line
`Eval regression accepted: <why>` in the PR body. The gate then passes and writes
the override, with the reason, to the job summary.

Exit code: 0 pass, 1 the gate failed, 2 bad input (git or files unreadable).
Standard library only; the labels and body come from the environment
(`EVAL_GATE_LABELS`, a JSON list, and `EVAL_GATE_PR_BODY`) or the flags.
"""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from evals.history import Entry, parse_history
from evals.report import parse_yaml_block

REPO_DIR = Path(__file__).resolve().parent.parent

PROMPTS_DIR = "apps/api/prompts/"
CONFIG_PATH = "apps/api/app/config.py"
REPORTS_DIR = "docs/evals/"
HISTORY_PATH = "evals/history.csv"
# The settings that decide which model answers, and how. A change to any other
# setting in config.py (rate limits, CORS…) does not need an eval.
MODEL_SETTINGS = ("demo_model", "byok_allowed_models", "byok_default_model", "generation_thinking")

MAX_DROP = 0.3
OVERRIDE_LABEL = "eval-regression-accepted"
_JUSTIFICATION = re.compile(r"^\s*Eval regression accepted:\s*(\S.{9,})$", re.IGNORECASE | re.M)

Reader = Callable[[str], str | None]


@dataclass
class Change:
    status: str  # A, M, D, R (rename), C (copy)…
    path: str


@dataclass
class Report:
    path: str
    summary: dict


@dataclass
class Result:
    required: list[str] = field(default_factory=list)  # missing reports
    invalid: list[str] = field(default_factory=list)  # reports the gate cannot accept
    regressions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    overridden: str = ""  # the justification, when the override applies

    @property
    def passed(self) -> bool:
        if self.required or self.invalid:
            return False
        return not self.regressions or bool(self.overridden)


# --- What changed ----------------------------------------------------------------


def parse_name_status(text: str) -> list[Change]:
    """`git diff --name-status -M` lines → changes (a rename keeps its new path)."""
    changes = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0]:
            continue
        changes.append(Change(status=parts[0][0], path=parts[-1]))
    return changes


def model_settings(source: str | None) -> dict[str, str]:
    """The model settings' defaults in config.py, read with `ast` (not imported)."""
    if not source:
        return {}
    values: dict[str, str] = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
            continue
        name = node.target.id
        if name not in MODEL_SETTINGS or node.value is None:
            continue
        value = node.value
        if isinstance(value, ast.Call):  # Field(default=...)
            value = next((k.value for k in value.keywords if k.arg == "default"), None)
        if isinstance(value, ast.Constant):
            values[name] = str(value.value)
    return values


def _models(csv_value: str | None) -> set[str]:
    return {m.strip() for m in (csv_value or "").split(",") if m.strip()}


def required_models(base: dict[str, str], head: dict[str, str]) -> tuple[set[str], list[str]]:
    """The models a new report must cover after a model-settings change, and notes."""
    changed = [k for k in MODEL_SETTINGS if base.get(k) != head.get(k)]
    needed: set[str] = set()
    notes = []
    for key in changed:
        notes.append(f"model setting `{key}`: {base.get(key)!r} → {head.get(key)!r}")
        if key in ("demo_model", "generation_thinking") and head.get("demo_model"):
            needed.add(head["demo_model"])
        elif key == "byok_default_model" and head.get(key):
            needed.add(head[key])
        elif key == "byok_allowed_models":
            needed |= _models(head.get(key)) - _models(base.get(key))
    return needed, notes


def is_report(path: str) -> bool:
    rest = path.removeprefix(REPORTS_DIR)
    return path.startswith(REPORTS_DIR) and "/" not in rest and rest.endswith(".md")


# --- The gate --------------------------------------------------------------------


def justification(labels: list[str], body: str) -> str | None:
    """The override reason, or None when the label is absent. "" = label without reason."""
    if OVERRIDE_LABEL not in labels:
        return None
    match = _JUSTIFICATION.search(body or "")
    return match.group(1).strip() if match else ""


def evaluate(
    changes: list[Change],
    read_base: Reader,
    read_head: Reader,
    labels: list[str] | None = None,
    body: str = "",
) -> Result:
    """The gate's decision. Pure apart from the two readers (base and head files)."""
    result = Result()
    live = [c for c in changes if c.status != "D"]

    prompts = sorted(
        Path(c.path).stem for c in live if c.path.startswith(PROMPTS_DIR) and c.path.endswith(".md")
    )
    models: set[str] = set()
    if any(c.path == CONFIG_PATH for c in changes):
        models, notes = required_models(
            model_settings(read_base(CONFIG_PATH)), model_settings(read_head(CONFIG_PATH))
        )
        result.notes += notes
        if not notes:
            result.notes.append("config.py changed, but no model setting did")

    reports: list[Report] = []
    for c in live:
        if c.status not in ("A", "R", "C") or not is_report(c.path):
            continue
        try:
            summary = parse_yaml_block(read_head(c.path) or "")
        except (ValueError, KeyError, json.JSONDecodeError):
            result.invalid.append(
                f"{c.path} has no YAML summary at the top: write it with "
                "`python -m evals.report evals/runs/<run>.jsonl`"
            )
            continue
        reports.append(Report(c.path, summary))

    if not prompts and not models and not reports:
        result.notes.append("no prompt, model setting or eval report changed: nothing to check")
        return result

    for prompt in prompts:
        if not any(r.summary.get("prompt") == prompt for r in reports):
            result.required.append(
                f"eval report required: the prompt `{prompt}` changed, and no new "
                f"docs/evals/*.md in this PR reports a run with prompt `{prompt}`"
            )
    for model in sorted(models):
        if not any(r.summary.get("model") == model for r in reports):
            result.required.append(
                f"eval report required: the model settings now use `{model}`, and no new "
                f"docs/evals/*.md in this PR reports a run with model `{model}`"
            )

    history = parse_history(read_head(HISTORY_PATH) or "")
    new_runs = {r.summary.get("run") for r in reports}
    for report in reports:
        _compare(report, history, new_runs, result)

    reason = justification(labels or [], body)
    if reason == "":
        result.invalid.append(
            f"the label `{OVERRIDE_LABEL}` is on the PR, but the body has no line "
            "`Eval regression accepted: <why>` (at least 10 characters)"
        )
    elif reason and result.regressions:
        result.overridden = reason
    return result


def _compare(report: Report, history: list[Entry], new_runs: set, result: Result) -> None:
    s = report.summary
    name = f"{s.get('run')} ({report.path})"
    if not any(e.run == s.get("run") for e in history):
        result.invalid.append(
            f"{name} is not in {HISTORY_PATH}: add it with "
            f"`python -m evals.history --add {report.path}`"
        )
    scores = s.get("scores") or {}
    main = s.get("main_criteria") or []
    unjudged = [c for c in main if scores.get(c) is None]
    if unjudged:
        result.invalid.append(
            f"{name} is not judged: no score for {', '.join(unjudged)} (see evals/JUDGE.md)"
        )

    baseline = next(
        (e for e in reversed(history) if e.module == s.get("module") and e.run not in new_runs),
        None,
    )
    if baseline is None:
        result.notes.append(
            f"{name}: first accepted run of module `{s.get('module')}`; it becomes the baseline"
        )
        return
    result.notes.append(f"{name} compared with {baseline.run}")
    for criterion in main:
        now, before = scores.get(criterion), baseline.scores.get(criterion)
        if now is None or before is None:
            continue
        drop = round(before - now, 4)
        if drop > MAX_DROP + 1e-9:
            result.regressions.append(
                f"{criterion} dropped {drop:.2f} ({before:.2f} → {now:.2f}), more than "
                f"{MAX_DROP} against {baseline.run}"
            )
    failures = int(s.get("schema_failures") or 0)
    if failures > baseline.schema_failures:
        result.regressions.append(
            f"new schema failures: {baseline.schema_failures} → {failures} (against {baseline.run})"
        )


# --- Output ----------------------------------------------------------------------


def render(result: Result) -> str:
    verdict = "PASSED" if result.passed else "FAILED"
    if result.passed and result.overridden:
        verdict = "PASSED BY OVERRIDE"
    lines = [f"## Eval gate: {verdict}", ""]
    for title, items in (
        ("Missing eval reports", result.required),
        ("Reports the gate cannot accept", result.invalid),
        ("Regressions", result.regressions),
        ("Notes", result.notes),
    ):
        if items:
            lines += [f"**{title}**", ""] + [f"- {x}" for x in items] + [""]
    if result.overridden:
        lines += [
            f"**Override:** label `{OVERRIDE_LABEL}`. Reason given in the PR: "
            f"“{result.overridden}”",
            "",
        ]
    elif result.regressions:
        lines += [
            f"To accept a regression on purpose: add the label `{OVERRIDE_LABEL}` and a "
            "line `Eval regression accepted: <why>` to the PR body.",
            "",
        ]
    return "\n".join(lines)


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=REPO_DIR, capture_output=True, text=True, encoding="utf-8"
    )
    if done.returncode != 0:
        raise OSError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def _labels(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("["):
        return [str(x) for x in json.loads(value)]
    return [x.strip() for x in value.split(",") if x.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.gate", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--base", default="origin/main", help="the branch the PR merges into")
    parser.add_argument("--labels", default=os.environ.get("EVAL_GATE_LABELS", ""))
    parser.add_argument("--body-file", type=Path, help="the PR body (else EVAL_GATE_PR_BODY)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        body = (
            args.body_file.read_text(encoding="utf-8")
            if args.body_file
            else os.environ.get("EVAL_GATE_PR_BODY", "")
        )
        merge_base = _git("merge-base", args.base, "HEAD").strip()
        changes = parse_name_status(_git("diff", "--name-status", "-M", f"{merge_base}...HEAD"))

        def read_base(path: str) -> str | None:
            try:
                return _git("show", f"{merge_base}:{path}")
            except OSError:
                return None

        def read_head(path: str) -> str | None:
            file = REPO_DIR / path
            return file.read_text(encoding="utf-8") if file.is_file() else None

        result = evaluate(changes, read_base, read_head, _labels(args.labels), body)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = render(result)
    print(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
