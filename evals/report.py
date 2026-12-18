"""Write the report of one eval run: `docs/evals/<run>.md`.

    python -m evals.report evals/runs/<run>.jsonl     # or just the run name

It reads the run, its `.meta.json`, the judge's `<run>_judged.jsonl` (when it
exists) and the cases; runs the deterministic checks again; and compares with
the previous run of the same module in `evals/runs/`. No API call.

The report starts with a YAML block between `---` lines: the summary the
regression gate (F6-S3) reads. Keys: run, date, module, prompt, model, cases,
errors (failed generations), schema_failures, cost_usd, judge, scores (mean per
rubric criterion), main_criteria, checks (pass rate per check), previous_run.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

from evals.cases import load_cases
from evals.check import check_outputs
from evals.context import load_context
from evals.generate import REPO_DIR, RUNS_DIR
from evals.judge import (
    NA,
    Criterion,
    judged_path,
    load_rubric,
    read_jsonl,
    resolve_run,
    run_meta,
    validate_judged,
)

REPORTS_DIR = REPO_DIR / "docs" / "evals"
EXAMPLES = 3  # failures shown per check / criterion


def summarize(
    run_path: Path, runs_dir: Path | None = None, with_previous: bool = True
) -> dict[str, Any]:
    """Everything the report needs about one run. Pure apart from reading files."""
    meta = run_meta(run_path)
    module = meta["module"]
    run = read_jsonl(run_path)
    cases = load_cases(module)
    run_ids = {r["case_id"] for r in run}
    checked = check_outputs(module, [c for c in cases if c["id"] in run_ids], run, load_context())
    _, criteria = load_rubric(module)

    rates: dict[str, float | None] = {}
    for name, t in checked["totals"].items():
        applied = t["pass"] + t["fail"]
        rates[name] = round(t["pass"] / applied, 3) if applied else None
    schema = checked["totals"].get("schema_valid", {"fail": 0})

    judged: list[dict[str, Any]] = []
    judge_problems: list[str] = []
    jpath = judged_path(run_path)
    if jpath.is_file():
        judged = read_jsonl(jpath)
        judge_problems = validate_judged(run, judged, criteria)

    scores: dict[str, float | None] = {}
    for c in criteria:
        values = [
            j["scores"][c.key]
            for j in judged
            if isinstance(j.get("scores"), dict) and j["scores"].get(c.key) not in (None, NA)
        ]
        scores[c.key] = round(statistics.mean(values), 2) if values else None

    latencies = [int(r["latency_ms"]) for r in run if r.get("latency_ms")]
    summary = {
        "run": run_path.stem,
        "date": meta.get("date"),
        "module": module,
        "prompt": meta.get("prompt"),
        "model": meta.get("model"),
        "cases": len(run),
        "errors": sum(1 for r in run if r.get("error")),
        "schema_failures": schema.get("fail", 0),
        "cost_usd": round(sum(float(r.get("cost_usd") or 0) for r in run), 6),
        "input_tokens": sum(int(r.get("input_tokens") or 0) for r in run),
        "output_tokens": sum(int(r.get("output_tokens") or 0) for r in run),
        "latency_p50_ms": int(statistics.median(latencies)) if latencies else None,
        "latency_max_ms": max(latencies) if latencies else None,
        "judge": sorted({str(j.get("judge")) for j in judged}) or None,
        "same_model_as_judged": any(j.get("same_model_as_judged") for j in judged),
        "scores": scores,
        "main_criteria": [c.key for c in criteria if c.main],
        "checks": rates,
        "_criteria": criteria,
        "_checked": checked,
        "_judged": judged,
        "_judge_problems": judge_problems,
        "_meta": meta,
        "_run": run,
    }
    previous = (
        previous_run(run_path, module, runs_dir or run_path.parent) if with_previous else None
    )
    summary["previous_run"] = previous.stem if previous else None
    summary["_previous"] = None
    if previous:
        before = summarize(previous, with_previous=False)
        summary["_previous"] = {k: v for k, v in before.items() if not k.startswith("_")}
    return summary


def previous_run(run_path: Path, module: str, runs_dir: Path) -> Path | None:
    """The latest run of the same module whose name sorts before this one
    (names start with the date)."""
    if not runs_dir.is_dir():
        return None
    candidates = []
    for meta_path in runs_dir.glob("*.meta.json"):
        name = meta_path.name.removesuffix(".meta.json")
        if name >= run_path.stem:
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        run = runs_dir / f"{name}.jsonl"
        if meta.get("module") == module and run.is_file():
            candidates.append(run)
    return max(candidates, key=lambda p: p.stem) if candidates else None


# --- Rendering -----------------------------------------------------------------


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def yaml_block(summary: dict[str, Any]) -> str:
    """A small, flat YAML subset (scalars, lists of scalars, one level of
    mappings) that the gate can parse with the standard library."""
    keys = (
        "run", "date", "module", "prompt", "model", "cases", "errors", "schema_failures",
        "cost_usd", "judge", "same_model_as_judged", "scores", "main_criteria", "checks",
        "previous_run",
    )  # fmt: skip
    lines = ["---"]
    for key in keys:
        value = summary.get(key)
        if isinstance(value, dict):
            lines.append(f"{key}:")
            lines += [f"  {k}: {_yaml_scalar(v)}" for k, v in value.items()]
        elif isinstance(value, list):
            lines.append(f"{key}: [{', '.join(_yaml_scalar(v) for v in value)}]")
        else:
            lines.append(f"{key}: {_yaml_scalar(value)}")
    lines.append("---")
    return "\n".join(lines)


def parse_yaml_block(text: str) -> dict[str, Any]:
    """Reads back what `yaml_block` writes (used by the tests and the gate)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("the report does not start with a YAML block")
    end = lines.index("---", 1)
    data: dict[str, Any] = {}
    current: dict[str, Any] | None = None
    for line in lines[1:end]:
        if line.startswith("  ") and current is not None:
            k, v = line.strip().split(":", 1)
            current[k] = _parse_scalar(v.strip())
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if value == "":
            current = data[key] = {}
        elif value.startswith("["):
            inner = value[1:-1].strip()
            data[key] = [_parse_scalar(x.strip()) for x in inner.split(",")] if inner else []
            current = None
        else:
            data[key] = _parse_scalar(value)
            current = None
    return data


def _parse_scalar(value: str) -> Any:
    if value == "null":
        return None
    if value in ("true", "false"):
        return value == "true"
    if value.startswith('"'):
        return json.loads(value)
    try:
        return int(value)
    except ValueError:
        return float(value)


def _fmt(value: float | None, pct: bool = False) -> str:
    if value is None:
        return "—"
    return f"{value:.0%}" if pct else f"{value:.2f}"


def _delta(now: float | None, before: float | None, pct: bool = False) -> str:
    if now is None or before is None:
        return "—"
    d = now - before
    if abs(d) < 1e-9:
        return "="
    return f"{d:+.0%}" if pct else f"{d:+.2f}"


def _one_line(text: Any, limit: int = 300) -> str:
    """A detail on one Markdown line: whitespace collapsed, long text cut."""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def render(summary: dict[str, Any]) -> str:
    prev = summary["_previous"]
    criteria: list[Criterion] = summary["_criteria"]
    out = [yaml_block(summary), "", f"# Eval run — {summary['run']}", ""]
    out += [
        f"- Module **{summary['module']}**, prompt `{summary['prompt']}`, model "
        f"`{summary['model']}`, {summary['cases']} cases, on {summary['date']}.",
        f"- Failed generations: {summary['errors']}; schema failures: "
        f"{summary['schema_failures']}.",
        f"- Cost: **US${summary['cost_usd']:.4f}** ({summary['input_tokens']:,} input + "
        f"{summary['output_tokens']:,} output tokens); latency p50 "
        f"{summary['latency_p50_ms']} ms, max {summary['latency_max_ms']} ms.",
        "- Judge: "
        + (
            ", ".join(summary["judge"])
            if summary["judge"]
            else "not judged yet (see evals/JUDGE.md)"
        )
        + (" — **the judge is the model being judged**" if summary["same_model_as_judged"] else "")
        + ".",
        f"- Previous run of this module: {summary['previous_run'] or 'none (this is the first)'}.",
        "",
        "Generated by `python -m evals.report`. The outputs are in "
        f"`evals/runs/{summary['run']}.jsonl`.",
        "",
        "## Rubric scores (1–5, mean over the judged cases)",
        "",
        "| Criterion | Main | Score | Previous | Change |",
        "|---|---|---|---|---|",
    ]
    for c in criteria:
        before = prev["scores"].get(c.key) if prev else None
        now = summary["scores"].get(c.key)
        out.append(
            f"| {c.name} (`{c.key}`) | {'yes' if c.main else 'no'} | {_fmt(now)} | "
            f"{_fmt(before)} | {_delta(now, before)} |"
        )
    if summary["_judge_problems"]:
        out += ["", "**The judged file has problems** (`python -m evals.judge --validate`):", ""]
        out += [f"- {p}" for p in summary["_judge_problems"][:10]]

    out += [
        "",
        "## Deterministic checks (pass rate over the cases where the check applies)",
        "",
        "| Check | Pass | Fail | n/a | Rate | Previous | Change |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, t in summary["_checked"]["totals"].items():
        rate = summary["checks"].get(name)
        before = prev["checks"].get(name) if prev else None
        out.append(
            f"| `{name}` | {t['pass']} | {t['fail']} | {t['n/a']} | {_fmt(rate, True)} | "
            f"{_fmt(before, True)} | {_delta(rate, before, True)} |"
        )

    out += ["", "## Failures, with examples", ""]
    failures: dict[str, list[str]] = {}
    failed = {r["case_id"] for r in summary["_run"] if r.get("error")}
    for record in summary["_run"]:
        if record.get("error"):
            failures.setdefault("generation failed (every check fails on it)", []).append(
                f"`{record['case_id']}`: {_one_line(record['error'])}"
            )
    for case_id, results in summary["_checked"]["per_case"].items():
        if case_id in failed:
            continue
        for r in results:
            if r.passed is False:
                failures.setdefault(r.check, []).append(f"`{case_id}`: {_one_line(r.detail)}")
    low: dict[str, list[str]] = {}
    for j in summary["_judged"]:
        for key, value in (j.get("scores") or {}).items():
            if value != NA and isinstance(value, int) and value <= 3:
                reason = (j.get("reasons") or {}).get(key, "")
                low.setdefault(key, []).append(f"`{j['case_id']}` ({value}): {_one_line(reason)}")
    if not failures and not low:
        out.append("None: every check passed and no criterion scored 3 or less.")
    for name, items in failures.items():
        out.append(f"- **{name}** — {len(items)} case(s):")
        out += [f"  - {x}" for x in items[:EXAMPLES]]
    for key, items in low.items():
        out.append(f"- **judge: {key} ≤ 3** — {len(items)} case(s):")
        out += [f"  - {x}" for x in items[:EXAMPLES]]

    if prev:
        out += [
            "",
            f"## Compared with {prev['run']}",
            "",
            f"- Prompt `{prev['prompt']}` → `{summary['prompt']}`; model `{prev['model']}` → "
            f"`{summary['model']}`.",
            f"- Cases {prev['cases']} → {summary['cases']}; failed generations "
            f"{prev['errors']} → {summary['errors']}; schema failures {prev['schema_failures']} "
            f"→ {summary['schema_failures']}.",
            f"- Cost US${prev['cost_usd']:.4f} → US${summary['cost_usd']:.4f}.",
        ]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.report", description=__doc__.split("\n")[0]
    )
    parser.add_argument("run", help="evals/runs/<run>.jsonl, or the run name")
    parser.add_argument("--out-dir", type=Path, default=REPORTS_DIR)
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        run_path = resolve_run(args.run, args.runs_dir)
        summary = summarize(run_path, args.runs_dir)
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.out_dir.mkdir(parents=True, exist_ok=True)
    path = args.out_dir / f"{summary['run']}.md"
    path.write_text(render(summary), encoding="utf-8")
    shown = path.relative_to(REPO_DIR) if path.is_relative_to(REPO_DIR) else path
    print(f"Wrote {shown}")
    if summary["_judge_problems"]:
        print(f"warning: the judged file has {len(summary['_judge_problems'])} problem(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
