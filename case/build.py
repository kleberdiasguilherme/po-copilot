"""Build docs/case-study.md from the project's own records (F9-S2, US-092).

Usage, from the repo root:

    python -m case.build                 # build, check and write docs/case-study.md
    python -m case.build --verify FILE   # only check a file you edited by hand

Sources, all in the repository (no network, no paid API — it runs in CI):

- ``docs/adr/*.md``: the decisions, with their dates and what they supersede;
- ``evals/history.csv`` and ``docs/evals/*.md``: quality over time and the one-off
  eval reports, each with a decision rule committed before the run;
- ``case/data/metrics-snapshot.json``: a saved copy of ``GET /api/metrics``
  (``curl -o case/data/metrics-snapshot.json <api>/api/metrics``);
- ``case/data/pilot-report.json`` (optional): the output of
  ``apps/api/scripts/pilot_admin.py report``. Only the aggregated ``summary`` is
  used, never the per-pilot rows. Without it, or without usage in it, the
  "Pilot" section says it is pending;
- ``case/narrative.md``: the text a person writes (problem, hypothesis,
  architecture, limitations, what was learned).

The output is a draft for human review. Rule (US-092): every number has its
source next to it. ``check_sources`` enforces it, and the build refuses to write
a file that breaks it.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT / "docs" / "adr"
HISTORY = ROOT / "evals" / "history.csv"
EVAL_REPORTS = ROOT / "docs" / "evals"
METRICS = ROOT / "case" / "data" / "metrics-snapshot.json"
PILOT = ROOT / "case" / "data" / "pilot-report.json"
NARRATIVE = ROOT / "case" / "narrative.md"
OUT = ROOT / "docs" / "case-study.md"

# Absolute links work on GitHub and on the /case page alike.
REPO_BLOB = "https://github.com/kleberdiasguilherme/po-copilot/blob/main"
ADR_013 = "docs/adr/ADR-013-evaluation-strategy-and-regression-gate.md"

# The modules of evals/history.csv, in the order of the /evals page.
EVAL_MODULES = [
    ("story", "User stories"),
    ("rag", "RAG context"),
    ("feedback", "Feedback"),
    ("backlog", "Backlog"),
    ("roadmap", "Roadmap"),
]

# The modules the pilot exit form rates (apps/api/app/pilot.py RATED_MODULES).
RATED_MODULE_LABELS = {
    "story": "User Story Generator",
    "rag": "RAG context",
    "feedback": "Feedback Synthesizer",
    "backlog": "Backlog",
    "roadmap": "Roadmap",
    "workflow": "Workflow with approvals",
    "metrics": "Metrics & costs",
    "evals": "Evals",
}

NARRATIVE_KEYS = ("problem", "hypothesis", "architecture", "limitations", "learned")
MIN_LIMITATIONS = 3
MIN_QUESTIONS = 10  # real RAG questions before the "not found" rate becomes a next step

# Who the pilot is (decided on 2026-12-21): one person, the author, until
# 2027-01-04. Said in both states of the section, because it limits what any
# pilot number can mean.
PILOT_END = "2027-01-04"
PILOT_SCOPE = (
    "The pilot is one person: the author of this project, using the product as a PO until "
    f"{PILOT_END}. So it can measure usability and time — how long a reviewable story takes "
    "against the entry form, how much of each story gets edited — but not adoption, and not "
    "what other POs think. A pilot run by the person who built the tool is biased toward it; "
    "read its numbers as a usability check, not as evidence of demand."
)

# F9-S4 fills the pilot section; until then it is pending.
PILOT_PENDING = (
    "**Pending.** The invite codes, the entry and exit forms and the per-pilot metrics are "
    "built (F9-S1), but the pilot has no usage yet. "
    + PILOT_SCOPE
    + " This section is filled from `pilot_admin.py report` when the pilot ends. Until then "
    "this case makes no claim about time saved or perceived quality."
)


# --- Sources -----------------------------------------------------------------


@dataclass(frozen=True)
class Adr:
    number: str
    title: str
    status: str
    date: str
    supersedes: tuple[str, ...]
    superseded_by: tuple[str, ...]
    filename: str


_ADR_TITLE = re.compile(r"^# ADR-(\d{3}):\s*(.+?)\s*$", re.M)
_ADR_STATUS = re.compile(r"^## Status\s*\n+\s*(\w+)\s*[—–-]\s*(\d{4}-\d{2}-\d{2})", re.M)
_ADR_ID = re.compile(r"ADR-\d{3}")


def _ids(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_ADR_ID.findall(text)))


def _supersession(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(supersedes, superseded by) from the status line, e.g.
    "Supersedes: the limits of ADR-007 (and ADR-010). Superseded by: none. Every
    other guard of ADR-007 stands." — the last sentence is not a supersession."""
    supersedes = re.search(r"Supersedes:\s*(.*?)(?=Superseded by:|\n|$)", text)
    superseded = re.search(r"Superseded by:\s*(.*?)(?:\.\s|\.?\n|\.?$)", text)
    return (
        _ids(supersedes.group(1)) if supersedes else (),
        _ids(superseded.group(1)) if superseded else (),
    )


def parse_adr(text: str, filename: str) -> Adr | None:
    title = _ADR_TITLE.search(text)
    if not title:
        return None
    status = _ADR_STATUS.search(text)
    supersedes, superseded_by = _supersession(text)
    return Adr(
        number=title.group(1),
        title=title.group(2),
        status=status.group(1) if status else "Unknown",
        date=status.group(2) if status else "",
        supersedes=supersedes,
        superseded_by=superseded_by,
        filename=filename,
    )


def link_supersessions(adrs: list[Adr]) -> list[Adr]:
    """An accepted ADR is never edited, so "superseded by" is filled from the
    newer ADRs that say they supersede it (in whole or in part)."""
    result = []
    for adr in adrs:
        name = f"ADR-{adr.number}"
        newer = tuple(f"ADR-{o.number}" for o in adrs if name in o.supersedes)
        merged = tuple(dict.fromkeys(adr.superseded_by + newer))
        result.append(replace(adr, superseded_by=merged))
    return result


def load_adrs(directory: Path = ADR_DIR) -> list[Adr]:
    adrs = []
    for path in sorted(directory.glob("ADR-*.md")):
        adr = parse_adr(path.read_text(encoding="utf-8"), path.name)
        if adr:
            adrs.append(adr)
    return link_supersessions(sorted(adrs, key=lambda a: a.number))


def load_history(path: Path = HISTORY) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row.get("run")]


def load_eval_reports(directory: Path = EVAL_REPORTS) -> list[tuple[str, str]]:
    """(title, filename) of each report; the per-run reports are in history.csv."""
    reports = []
    for path in sorted(directory.glob("*.md")):
        title = next(
            (
                line[2:].strip()
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.startswith("# ")
            ),
            None,
        )
        if title and not title.startswith("Eval run"):
            reports.append((title, path.name))
    return reports


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def parse_narrative(text: str) -> dict[str, str]:
    """``## key`` blocks of case/narrative.md. A missing key is an error."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        heading = re.match(r"^## (\w+)\s*$", line)
        if heading:
            current = heading.group(1).lower()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
        # Lines before the first heading are notes to the writer, not case text.
    parsed = {key: "\n".join(lines).strip() for key, lines in sections.items()}
    missing = [key for key in NARRATIVE_KEYS if not parsed.get(key)]
    if missing:
        raise ValueError(f"case/narrative.md is missing sections: {', '.join(missing)}")
    return parsed


# --- Formatting --------------------------------------------------------------


def usd(value: float | None) -> str:
    if value is None:
        return "—"
    if value == 0:
        return "US$0"
    if value < 0.01:
        return f"US${value:.4f}"
    return f"US${value:.2f}"


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.0f}%"


def ms(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value / 1000:.1f} s" if value >= 1000 else f"{value:.0f} ms"


def plural(count: str | int, noun: str) -> str:
    return f"{count} {noun}" if str(count) == "1" else f"{count} {noun}s"


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def link(path: str) -> str:
    return f"[`{path}`]({REPO_BLOB}/{path})"


# --- Sections ----------------------------------------------------------------


def decisions_section(adrs: list[Adr]) -> str:
    rows = []
    for adr in adrs:
        status = f"{adr.status}"
        if adr.supersedes:
            status += f"; supersedes (all or part of) {', '.join(adr.supersedes)}"
        if adr.superseded_by:
            status += f"; superseded (all or part) by {', '.join(adr.superseded_by)}"
        rows.append(
            [
                f"ADR-{adr.number}",
                adr.date or "—",
                adr.title,
                status,
                link(f"docs/adr/{adr.filename}"),
            ]
        )
    intro = (
        "Every decision that shaped the product is an Architecture Decision Record. An "
        "accepted ADR is never edited: a new one supersedes it, so the trail of changed "
        "minds stays visible. ADR-003 (fine-tuning) is reserved and was left out of this "
        "evolution on purpose."
    )
    return intro + "\n\n" + table(["ADR", "Date", "Decision", "Status", "Source"], rows)


def _main_scores(row: dict[str, str]) -> str:
    main = [c for c in row.get("main_criteria", "").split(";") if c]
    scores = dict(part.split("=", 1) for part in row.get("scores", "").split(";") if "=" in part)
    shown = [f"{name.replace('_', ' ')} {scores[name]}" for name in main if scores.get(name)]
    return "; ".join(shown) or "—"


def evals_section(history: list[dict[str, str]], reports: list[tuple[str, str]]) -> str:
    parts = [
        "Quality is measured on a fixed, fully synthetic dataset: deterministic checks run in "
        "CI for free, and a judge scores each criterion 1 to 5 against a written rubric. A pull "
        "request that changes a prompt or a model cannot merge without a new report, and a drop "
        f"on a main criterion blocks it ({link(ADR_013)})."
    ]
    parts.append("### Accepted runs")
    if history:
        rows = []
        for row in history:
            run = row["run"]
            rows.append(
                [
                    row["date"],
                    row["module"],
                    f"`{row['prompt']}` · `{row['model']}`",
                    f"{row['cases']} cases ({plural(row['errors'], 'error')}, "
                    f"{plural(row['schema_failures'], 'schema failure')})",
                    _main_scores(row),
                    usd(float(row["cost_usd"] or 0)),
                    link(f"docs/evals/{run}.md"),
                ]
            )
        parts.append(
            table(
                [
                    "Date",
                    "Module",
                    "Prompt · model",
                    "Cases",
                    "Main criteria (1–5)",
                    "Cost",
                    "Source",
                ],
                rows,
            )
        )
    else:
        parts.append("No accepted run yet _(source: `evals/history.csv`)_.")
    measured = {row["module"] for row in history}
    missing = [label for key, label in EVAL_MODULES if key not in measured]
    if missing:
        parts.append(
            f"Modules without an accepted judged run: {', '.join(missing)}. Their datasets and "
            "deterministic checks exist; the judged run is still to come "
            f"_(source: {link('evals/history.csv')})_."
        )
    parts.append("### Decision reports")
    parts.append(
        "Before each paid run that decided something (which model, which prompt goes live), "
        "the decision rule was committed first. Several features stayed off the screen "
        "because they failed their own rule."
    )
    parts.append(
        table(
            ["Report", "Source"], [[title, link(f"docs/evals/{name}")] for title, name in reports]
        )
    )
    return "\n\n".join(parts)


def metrics_section(metrics: dict[str, Any] | None) -> str:
    if metrics is None:
        return "No `/api/metrics` snapshot was found when this draft was built."
    taken = str(metrics.get("generated_at", ""))[:10] or "unknown date"
    source = f"`/api/metrics` snapshot of {taken}, {link('case/data/metrics-snapshot.json')}"
    window = metrics.get("window_days")
    rows: list[list[str]] = []
    for module in metrics.get("modules", []):
        name = f"{module.get('module')} ({module.get('mode')})"
        rows.append(
            [
                f"{name}: generations in the window",
                str(module.get("generations", 0)),
                source,
            ]
        )
        rows.append(
            [f"{name}: cost per generation", usd(module.get("cost_per_generation_usd")), source]
        )
        latency = f"{ms(module.get('latency_p50_ms'))} / {ms(module.get('latency_p95_ms'))}"
        rows.append([f"{name}: latency p50 / p95", latency, source])
        if module.get("first_token_p50_ms") is not None:
            rows.append(
                [f"{name}: time to first token p50", ms(module.get("first_token_p50_ms")), source]
            )
        rows.append([f"{name}: error rate", pct(module.get("error_rate")), source])
    credit = metrics.get("demo_credit") or {}
    rows += [
        ["Demo spend this month", usd(credit.get("month_usd")), source],
        ["Demo credit remaining", usd(credit.get("remaining_usd")), source],
        [
            "Days the demo credit lasts at the current pace",
            "—" if credit.get("days_left") is None else f"{credit['days_left']:.0f}",
            source,
        ],
    ]
    adoption = metrics.get("adoption") or {}
    rows += [
        ["Active workspaces, last 7 days", str(adoption.get("active_workspaces_7d", 0)), source],
        ["Returning workspaces, last 7 days", pct(adoption.get("returning_rate")), source],
    ]
    rag = metrics.get("rag") or {}
    if rag.get("questions"):
        rows += [
            ["RAG questions", str(rag["questions"]), source],
            [
                "RAG questions answered “not enough evidence”",
                pct(rag.get("not_found_rate")),
                source,
            ],
        ]
    total_votes = sum(int(v.get("votes") or 0) for v in metrics.get("votes", []))
    rows.append(["Useful / not useful votes", str(total_votes), source])
    rows.append(["Demo model", f"`{metrics.get('demo_model', '—')}`", source])
    intro = (
        "The `/metrics` panel aggregates the product's own usage events — no text, workspace "
        f"or key ({link('docs/adr/ADR-002-llmops-observability-guardrails-cost.md')}). "
        "These numbers are honest about scale: so far the usage is the author's own testing "
        "and a few visitors, not a usage claim."
    )
    if window:
        intro += f" Window: the last {window} days _(source: {source})_."
    return intro + "\n\n" + table(["Metric", "Value", "Source"], rows)


def pilot_has_usage(pilot: dict[str, Any] | None) -> bool:
    summary = (pilot or {}).get("summary") or {}
    return bool(summary.get("active_pilots")) or bool(summary.get("exit_forms"))


def pilot_section(pilot: dict[str, Any] | None) -> str:
    if not pilot_has_usage(pilot):
        return PILOT_PENDING
    assert pilot is not None
    summary = pilot["summary"]
    taken = str(pilot.get("generated_at", ""))[:10] or "unknown date"
    source = f"`pilot_admin.py report` of {taken} (aggregates only)"
    rows = [
        [
            "Pilots invited / active",
            f"{summary.get('pilots', 0)} / {summary.get('active_pilots', 0)}",
        ],
        ["Entry / exit forms", f"{summary.get('entry_forms', 0)} / {summary.get('exit_forms', 0)}"],
        [
            "Median minutes per reviewable story before (entry form)",
            str(summary.get("median_minutes_per_story_before") or "—"),
        ],
        [
            "Median minutes to the first approved story",
            str(summary.get("median_minutes_to_first_approved_story") or "—"),
        ],
        ["Mean share of sections edited", pct(summary.get("mean_share_of_sections_edited"))],
    ]
    for module, rating in (summary.get("mean_rating_by_module") or {}).items():
        if rating is not None:
            name = RATED_MODULE_LABELS.get(module, module)
            rows.append([f"Mean usefulness, {name} (1–5, exit form)", f"{rating:.1f}"])
    again = summary.get("would_use_again") or {}
    rows += [
        [
            "Would use again (yes / maybe / no)",
            f"{again.get('yes', 0)} / {again.get('maybe', 0)} / {again.get('no', 0)}",
        ],
        ["Generations", str(summary.get("generations", 0))],
        ["Decisions recorded", str(summary.get("decisions", 0))],
        ["Pilot API cost", usd(summary.get("cost_usd"))],
    ]
    return (
        PILOT_SCOPE + "\n\n"
        "Aggregates only; no row identifies a person and no text they wrote is "
        "included.\n\n" + table(["Metric", "Value", "Source"], [r + [source] for r in rows])
    )


def next_steps_section(
    history: list[dict[str, str]],
    metrics: dict[str, Any] | None,
    pilot: dict[str, Any] | None,
) -> str:
    steps = []
    if not pilot_has_usage(pilot):
        steps.append(
            "Run the pilot and measure time to a reviewable story against the entry form — the "
            "half of the hypothesis this case cannot answer yet _(source: pilot report "
            "missing or without usage)_."
        )
    measured = {row["module"] for row in history}
    for key, label in EVAL_MODULES:
        if key not in measured:
            steps.append(
                f"Run the first judged eval for {label}, so a prompt change there is guarded "
                "by a score, not only by deterministic checks "
                f"_(source: {link('evals/history.csv')})_."
            )
    if metrics is not None:
        taken = str(metrics.get("generated_at", ""))[:10]
        source = f"`/api/metrics` snapshot of {taken}"
        total_votes = sum(int(v.get("votes") or 0) for v in metrics.get("votes", []))
        if total_votes < 10:
            steps.append(
                f"Get quality votes from real use: {total_votes} useful / not useful votes "
                f"so far, too few for the useful rate to mean anything _(source: {source})_."
            )
        rag = metrics.get("rag") or {}
        # Below MIN_QUESTIONS the rate is noise, not a signal.
        if (rag.get("questions") or 0) >= MIN_QUESTIONS and (rag.get("not_found_rate") or 0) >= 0.3:
            steps.append(
                f"Review the RAG threshold with real questions: {pct(rag['not_found_rate'])} "
                f"came back “not enough evidence” _(source: {source})_."
            )
    return "\n".join(f"- {step}" for step in steps) or "- Nothing derived from the data yet."


# --- Assembly and checks -----------------------------------------------------


def build(
    adrs: list[Adr],
    history: list[dict[str, str]],
    reports: list[tuple[str, str]],
    metrics: dict[str, Any] | None,
    pilot: dict[str, Any] | None,
    narrative: dict[str, str],
) -> str:
    taken = str((metrics or {}).get("generated_at", ""))[:10] or "no metrics snapshot"
    pilot_state = "with pilot data" if pilot_has_usage(pilot) else "pilot pending"
    header = (
        "# PO Copilot — case study (draft)\n\n"
        f"> **Draft for human review** · built by `python -m case.build` from the records of "
        f"{taken} · {pilot_state}.\n"
        "> Every number has its source next to it. The text lives in `case/narrative.md`; "
        "the numbers come from the ADRs, `evals/history.csv`, the `/api/metrics` snapshot and "
        "the pilot report. Only synthetic data was used to build and test the product.\n"
    )
    sections = [
        ("1. Problem", narrative["problem"]),
        ("2. Hypothesis", narrative["hypothesis"]),
        ("3. Architecture", narrative["architecture"]),
        ("4. Decisions", decisions_section(adrs)),
        ("5. Evals", evals_section(history, reports)),
        ("6. Metrics", metrics_section(metrics)),
        ("7. Pilot", pilot_section(pilot)),
        ("8. Limitations", narrative["limitations"]),
        ("9. What I learned", narrative["learned"]),
        ("10. Next steps, derived from the data", next_steps_section(history, metrics, pilot)),
    ]
    body = "\n\n".join(f"## {title}\n\n{text}" for title, text in sections)
    return f"{header}\n{body}\n"


# A number that measures something: money, a share, a time, a count of things,
# a 1–5 score, "N of M". Dates, ADR/US ids and version names do not match.
_METRIC = re.compile(
    r"US\$\s?~?\d"
    r"|(?<![\w.-])~?\d[\d,]*(?:\.\d+)?\s?(?:%|×"
    r"|(?:ms|s|days?|hours?|minutes?|cases?|calls?|generations?|tokens?|questions?"
    r"|workspaces?|votes?|stories|pilots?|runs?)\b)"
    r"|(?<![\w.-])[0-5]\.\d{2}(?![\w.-])"
    r"|(?<![\w.-])\d+\s?(?:of|/)\s?\d+(?![\w.-])"
)


def check_sources(markdown: str) -> list[str]:
    """Lines with a number and no source next to it. Empty list = the rule holds.

    A line passes if it has "source:" in it, or if it is a row of a table whose
    header has a "Source" column. Headings and the draft banner are exempt.
    """
    problems = []
    table_has_source = False
    in_table = False
    for number, line in enumerate(markdown.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("|"):
            if not in_table:
                in_table = True
                table_has_source = "| source |" in stripped.lower().replace("  ", " ")
            if table_has_source:
                continue
        else:
            in_table = False
        if stripped.startswith("#") or stripped.startswith(">") or not stripped:
            continue
        if _METRIC.search(stripped) and "source:" not in stripped.lower():
            problems.append(f"line {number}: {stripped[:120]}")
    return problems


def count_limitations(markdown: str) -> int:
    match = re.search(r"^## \d+\. Limitations\s*$(.*?)(?=^## |\Z)", markdown, re.M | re.S)
    if not match:
        return 0
    return len(re.findall(r"^- ", match.group(1), re.M))


def verify(markdown: str) -> list[str]:
    problems = [f"number without a source — {p}" for p in check_sources(markdown)]
    found = count_limitations(markdown)
    if found < MIN_LIMITATIONS:
        problems.append(f"the case lists {found} limitations; at least {MIN_LIMITATIONS} needed")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metrics", type=Path, default=METRICS)
    parser.add_argument("--pilot", type=Path, default=PILOT)
    parser.add_argument("--narrative", type=Path, default=NARRATIVE)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--verify", type=Path, help="only check this file, do not build")
    args = parser.parse_args(argv)

    if args.verify:
        problems = verify(args.verify.read_text(encoding="utf-8"))
    else:
        markdown = build(
            load_adrs(),
            load_history(),
            load_eval_reports(),
            load_json(args.metrics),
            load_json(args.pilot),
            parse_narrative(args.narrative.read_text(encoding="utf-8")),
        )
        problems = verify(markdown)
        if not problems:
            args.out.write_text(markdown, encoding="utf-8", newline="\n")
            print(
                f"wrote {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}"
            )
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
