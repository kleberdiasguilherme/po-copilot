"""`evals/history.csv`: one line per accepted eval run (F6-S3, US-077).

    python -m evals.history --add docs/evals/<run>.md            # append the run
    python -m evals.history --add docs/evals/<run>.md --override "why the drop is fine"
    python -m evals.history --show                                # print the table

The regression gate compares a new report with the latest line of the same module
here. A pull request that adds a report adds its line in the same PR, so the line
lands on `main` exactly when the run is accepted (merged). Standard library only.
"""

import argparse
import csv
import io
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evals.report import parse_yaml_block

REPO_DIR = Path(__file__).resolve().parent.parent
HISTORY_PATH = REPO_DIR / "evals" / "history.csv"

COLUMNS = (
    "date", "run", "module", "prompt", "model", "cases", "errors", "schema_failures",
    "cost_usd", "judge", "main_criteria", "scores", "override",
)  # fmt: skip


@dataclass
class Entry:
    """One accepted run."""

    date: str
    run: str
    module: str
    prompt: str
    model: str
    cases: int
    errors: int
    schema_failures: int
    cost_usd: float
    judge: str
    main_criteria: list[str] = field(default_factory=list)
    scores: dict[str, float | None] = field(default_factory=dict)
    override: str = ""


def _scores_to_text(scores: dict[str, float | None]) -> str:
    return ";".join(f"{k}={'' if v is None else v}" for k, v in scores.items())


def _scores_from_text(text: str) -> dict[str, float | None]:
    scores: dict[str, float | None] = {}
    for part in filter(None, (p.strip() for p in text.split(";"))):
        key, _, value = part.partition("=")
        scores[key.strip()] = float(value) if value.strip() else None
    return scores


def parse_history(text: str) -> list[Entry]:
    """The rows of history.csv, in file order (oldest first). Empty text: no rows."""
    if not text.strip():
        return []
    reader = csv.DictReader(io.StringIO(text))
    missing = set(COLUMNS) - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"evals/history.csv lacks the columns {sorted(missing)}")
    entries = []
    for row in reader:
        entries.append(
            Entry(
                date=row["date"],
                run=row["run"],
                module=row["module"],
                prompt=row["prompt"],
                model=row["model"],
                cases=int(row["cases"] or 0),
                errors=int(row["errors"] or 0),
                schema_failures=int(row["schema_failures"] or 0),
                cost_usd=float(row["cost_usd"] or 0),
                judge=row["judge"],
                main_criteria=[c for c in row["main_criteria"].split(";") if c],
                scores=_scores_from_text(row["scores"]),
                override=row["override"],
            )
        )
    return entries


def load_history(path: Path = HISTORY_PATH) -> list[Entry]:
    if not path.is_file():
        return []
    return parse_history(path.read_text(encoding="utf-8"))


def entry_from_summary(summary: dict[str, Any], override: str = "") -> Entry:
    """A history line from a report's YAML block."""
    for key in ("run", "module", "prompt", "model"):
        if not summary.get(key):
            raise ValueError(f"the report's summary has no '{key}'")
    judge = summary.get("judge") or []
    return Entry(
        date=str(summary.get("date") or ""),
        run=str(summary["run"]),
        module=str(summary["module"]),
        prompt=str(summary["prompt"]),
        model=str(summary["model"]),
        cases=int(summary.get("cases") or 0),
        errors=int(summary.get("errors") or 0),
        schema_failures=int(summary.get("schema_failures") or 0),
        cost_usd=float(summary.get("cost_usd") or 0),
        judge="; ".join(str(j) for j in judge) if isinstance(judge, list) else str(judge),
        main_criteria=[str(c) for c in summary.get("main_criteria") or []],
        scores=dict(summary.get("scores") or {}),
        override=" ".join(override.split()),
    )


def render_row(entry: Entry) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(
        [
            entry.date, entry.run, entry.module, entry.prompt, entry.model, entry.cases,
            entry.errors, entry.schema_failures, entry.cost_usd, entry.judge,
            ";".join(entry.main_criteria), _scores_to_text(entry.scores), entry.override,
        ]
    )  # fmt: skip
    return buffer.getvalue()


def header() -> str:
    return ",".join(COLUMNS) + "\n"


def add(report_path: Path, history_path: Path = HISTORY_PATH, override: str = "") -> Entry:
    """Append the report's run to history.csv. Refuses a run that is already there."""
    summary = parse_yaml_block(report_path.read_text(encoding="utf-8"))
    entry = entry_from_summary(summary, override)
    existing = load_history(history_path)
    if any(e.run == entry.run for e in existing):
        raise ValueError(f"{entry.run} is already in {history_path.name}")
    if not history_path.is_file():
        history_path.write_text(header(), encoding="utf-8")
    with history_path.open("a", encoding="utf-8", newline="") as f:
        f.write(render_row(entry))
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.history", description=__doc__.split("\n")[0]
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--add", type=Path, metavar="REPORT", help="docs/evals/<run>.md")
    group.add_argument("--show", action="store_true")
    parser.add_argument("--override", default="", help="why a regression is accepted")
    parser.add_argument("--history", type=Path, default=HISTORY_PATH)
    args = parser.parse_args(argv)
    try:
        if args.show:
            for e in load_history(args.history):
                main_scores = ", ".join(f"{k} {e.scores.get(k)}" for k in e.main_criteria)
                print(f"{e.date}  {e.module:<8} {e.prompt} / {e.model}  {main_scores}")
            return 0
        entry = add(args.add, args.history, args.override)
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Added {entry.run} to {args.history.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
