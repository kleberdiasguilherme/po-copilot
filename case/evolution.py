"""Build the data of the /evolution page from the repository (correction of 21/12).

Usage, from the repo root:

    python -m case.evolution          # write apps/web/src/app/evolution/data.json

Sources, all in the repository (no network, no paid API):

- ``git log --first-parent`` of the current branch: each merged pull request,
  its date, its phase (the scope in ``feat(F3): ...``) and the user stories it
  closed (``US-0NN`` in the subject);
- ``docs/adr/*.md`` (through ``case.build.load_adrs``): the decisions;
- ``evals/history.csv`` and ``docs/evals/*.md``: the measured results;
- ``apps/web/src/app/status.ts``: which modules are live;
- ``case/evolution_content.json``: the hand-written part (phase names, the
  result each phase is remembered by and its source file, why this order, the
  state cards).

``check`` refuses a result whose source file does not exist, or a user story of
the plan (US-037 to US-093) without a merged pull request.

The JSON is committed, so the page never calls anything at runtime. CI does not
regenerate it (its checkout is shallow); it checks the committed file instead.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from case import build

ROOT = build.ROOT
OUT = ROOT / "apps" / "web" / "src" / "app" / "evolution" / "data.json"
CONTENT = ROOT / "case" / "evolution_content.json"
STATUS_TS = ROOT / "apps" / "web" / "src" / "app" / "status.ts"
REPO = "https://github.com/kleberdiasguilherme/po-copilot"

# The plan's user stories for this evolution (plan, section 5).
FIRST_US, LAST_US = 37, 93
# The evolution plan starts on this date; fixes before it belong to M0/M1.
PLAN_START = "2026-12-16"


def load_content(path: Path = CONTENT) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8").replace("{pilot_end}", build.PILOT_END)
    content = json.loads(text)
    content.pop("_note", None)
    return content


# --- Git ---------------------------------------------------------------------

_SCOPE = re.compile(r"^\w+\((F\d+B?)\):\s*")
_PREFIX = re.compile(r"^\w+(?:\([^)]*\))?:\s*")
_PR = re.compile(r"\(#(\d+)\)\s*$")
_US = re.compile(r"US-\d{3}")
_TRAILING_REFS = re.compile(r"(?:\s*\((?:#\d+|US-\d{3}(?:,\s*US-\d{3})*|ADR-\d{3})\))+\s*$")


def parse_merge(line: str) -> dict[str, Any] | None:
    """One ``date<TAB>subject`` line of the log → a merged PR, or None when the
    subject has no PR number (direct commits from before the PR flow)."""
    date, _, subject = line.partition("\t")
    pr = _PR.search(subject)
    if not pr:
        return None
    scope = _SCOPE.match(subject)
    title = _TRAILING_REFS.sub("", _PREFIX.sub("", subject, count=1)).strip()
    return {
        "number": int(pr.group(1)),
        "date": date.strip(),
        "phase": scope.group(1) if scope else None,
        "title": title,
        "stories": list(dict.fromkeys(_US.findall(subject))),
    }


def load_merges() -> list[dict[str, Any]]:
    log = subprocess.run(
        ["git", "log", "--first-parent", "--format=%ad%x09%s", "--date=short"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    merges = [m for m in (parse_merge(line) for line in log.splitlines() if line) if m]
    return sorted(merges, key=lambda m: m["number"])


# --- Other sources -----------------------------------------------------------

_MODULE = re.compile(r'label:\s*"([^"]+)",.*?status:\s*"(\w+)"', re.S)


def load_modules(path: Path = STATUS_TS) -> list[dict[str, str]]:
    """(label, status) of each module of status.ts, without the home page."""
    text = path.read_text(encoding="utf-8")
    body = text.split("export const MODULES", 1)[1].split("];", 1)[0]
    return [
        {"label": label, "status": status}
        for label, status in _MODULE.findall(body)
        if label != "Home"
    ]


def result_from_history(history: list[dict[str, str]]) -> dict[str, str] | None:
    """The latest accepted judged run (evals/history.csv), as the F6 result."""
    if not history:
        return None
    row = history[-1]
    scores = dict(p.split("=", 1) for p in row.get("scores", "").split(";") if "=" in p)
    main = [c for c in row.get("main_criteria", "").split(";") if c]
    values = " / ".join(scores[c] for c in main if c in scores)
    module, cases, model = row["module"], row["cases"], row["model"]
    return {
        "en": (
            f"CI gate live; {module} eval: {cases} cases on {model}, main criteria {values} (1–5)."
        ),
        "pt": (
            f"Gate na CI no ar; eval de {module}: {cases} casos no {model}, "
            f"critérios principais {values.replace('.', ',')} (1–5)."
        ),
    }


# --- Assembly ----------------------------------------------------------------


def _pr(merge: dict[str, Any]) -> dict[str, Any]:
    return {"number": merge["number"], "title": merge["title"], "date": merge["date"]}


def assemble(
    content: dict[str, Any],
    merges: list[dict[str, Any]],
    adrs: list[build.Adr],
    history: list[dict[str, str]],
    reports: list[tuple[str, str]],
    modules: list[dict[str, str]],
) -> dict[str, Any]:
    phases = []
    for phase in content["phases"]:
        prs = [m for m in merges if m["phase"] == phase["id"]]
        result = phase["result"]
        if isinstance(result, str):  # "from evals/history.csv"
            result = result_from_history(history)
        phases.append(
            {
                "id": phase["id"],
                "title": phase["title"],
                "chip": phase.get("chip"),
                "proves": phase["proves"],
                "status": "done" if phase["done"] >= phase["sessions"] else "in_progress",
                "sessions": phase["sessions"],
                "sessions_done": phase["done"],
                "first_merge": prs[0]["date"] if prs else None,
                "last_merge": prs[-1]["date"] if prs else None,
                "prs": [_pr(m) for m in prs],
                "result": result,
                "source": phase["source"],
            }
        )

    reports_by_us = content["us_eval_reports"]
    stories: dict[str, dict[str, Any]] = {}
    for merge in merges:
        for us in merge["stories"]:
            if not FIRST_US <= int(us[3:]) <= LAST_US or us in stories:
                continue
            stories[us] = {
                "id": us,
                "phase": merge["phase"],
                "title": merge["title"],
                "pr": merge["number"],
                "date": merge["date"],
                "eval_report": reports_by_us.get(us),
            }
    for number in range(FIRST_US, LAST_US + 1):
        us = f"US-{number:03d}"
        empty = {"phase": None, "title": None, "pr": None, "date": None, "eval_report": None}
        stories.setdefault(us, {"id": us, **empty})

    fixes = [m for m in merges if m["phase"] is None and m["date"] >= PLAN_START]
    return {
        "built_from": {
            "last_merge": max((m["date"] for m in merges), default=None),
            "last_pr": max((m["number"] for m in merges), default=None),
            "script": "python -m case.evolution",
        },
        "repo": REPO,
        "sessions": {
            "done": sum(p["done"] for p in content["phases"]),
            "total": sum(p["sessions"] for p in content["phases"]),
        },
        "pilot_end": build.PILOT_END,
        "track": content["track"],
        "state": content["state"],
        "modules": modules,
        "phases": phases,
        "fixes": [_pr(m) for m in fixes],
        "roadmap": content["roadmap"],
        "stories": sorted(stories.values(), key=lambda s: s["id"]),
        "adrs": [
            {
                "id": f"ADR-{a.number}",
                "date": a.date,
                "title": a.title,
                "status": a.status,
                "supersedes": list(a.supersedes),
                "superseded_by": list(a.superseded_by),
                "file": f"docs/adr/{a.filename}",
            }
            for a in adrs
        ],
        "eval_reports": [{"title": t, "file": f"docs/evals/{n}"} for t, n in reports],
    }


def check(data: dict[str, Any], root: Path = ROOT) -> list[str]:
    """Problems that would make the page claim something the repo does not back."""
    problems = []
    for story in data["stories"]:
        if not story["pr"]:
            problems.append(f"{story['id']} has no merged pull request")
        if story["eval_report"] and not (root / story["eval_report"]).exists():
            problems.append(f"{story['id']}: eval report {story['eval_report']} not found")
    phase_ids = {p["id"] for p in data["phases"]}
    for phase in data["phases"]:
        if not phase["result"]:
            problems.append(f"{phase['id']} has no result")
        if not (root / phase["source"]).exists():
            problems.append(f"{phase['id']}: source {phase['source']} not found")
        if phase["status"] == "done" and not phase["prs"]:
            problems.append(f"{phase['id']} is done but no PR is tagged with it")
    for phase_id in data["track"]:
        if phase_id not in phase_ids:
            problems.append(f"track names {phase_id}, which is not a phase")
    for item in data["roadmap"]["after_pilot"]:
        if not (root / item["source"]).exists():
            problems.append(f"roadmap source {item['source']} not found")
    return problems


def main() -> int:
    data = assemble(
        load_content(),
        load_merges(),
        build.load_adrs(),
        build.load_history(),
        build.load_eval_reports(),
        load_modules(),
    )
    problems = check(data)
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
