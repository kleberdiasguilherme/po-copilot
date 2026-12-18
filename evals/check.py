"""Run the deterministic checks on outputs that were already generated.

    python -m evals.check --module story --outputs evals/runs/<run>.jsonl
    python -m evals.check --validate-cases          # only check the dataset

No API call, no key: it reads the cases, the synthetic fixtures and the
outputs file. Exit code 0 when every applicable check passed, 1 when any
failed, 2 for a usage or input error.

Outputs file: JSON Lines, one `{"case_id", "output", ...}` per case (see each
module in `evals/checks/` for the fields). A case without an output line is
reported as missing and counts as a failure.
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from evals.cases import MIN_CASES, MODULES, load_cases, validate_case
from evals.checks import CHECKS, CheckResult, run_checks
from evals.context import Context, load_context


def load_outputs(path: Path) -> list[dict[str, Any]]:
    records = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{n}: not JSON: {exc}") from exc
        if not isinstance(record, dict) or "case_id" not in record:
            raise ValueError(f"{path.name}:{n}: each line needs a case_id")
        records.append(record)
    return records


def check_outputs(
    module: str, cases: list[dict[str, Any]], records: list[dict[str, Any]], ctx: Context
) -> dict[str, Any]:
    """The results per case and the pass rate per check. Pure: no I/O."""
    by_id = {c["id"]: c for c in cases}
    unknown = [r["case_id"] for r in records if r["case_id"] not in by_id]
    if unknown:
        raise ValueError(f"outputs for unknown cases: {unknown[:5]}")
    seen = {r["case_id"] for r in records}
    per_case: dict[str, list[CheckResult]] = {}
    for record in records:
        per_case[record["case_id"]] = run_checks(module, by_id[record["case_id"]], record, ctx)
    missing = [c["id"] for c in cases if c["id"] not in seen]
    totals: dict[str, dict[str, int]] = defaultdict(lambda: {"pass": 0, "fail": 0, "n/a": 0})
    for check in CHECKS[module]:
        totals[check.__name__]  # keep the module's check order
    for results in per_case.values():
        for r in results:
            totals[r.check]["pass" if r.passed else "n/a" if r.passed is None else "fail"] += 1
    failed = sum(t["fail"] for t in totals.values()) + len(missing)
    return {
        "module": module,
        "cases": len(cases),
        "outputs": len(records),
        "missing": missing,
        "per_case": per_case,
        "totals": dict(totals),
        "passed": failed == 0,
    }


def format_report(report: dict[str, Any], verbose: bool = False) -> str:
    lines = [
        f"Module: {report['module']} | cases: {report['cases']} | outputs: {report['outputs']}"
        + (f" | missing: {len(report['missing'])}" if report["missing"] else ""),
        "",
        f"{'check':<28} {'pass':>5} {'fail':>5} {'n/a':>5}  rate",
    ]
    for name, t in report["totals"].items():
        applied = t["pass"] + t["fail"]
        rate = f"{t['pass'] / applied:.0%}" if applied else "-"
        lines.append(f"{name:<28} {t['pass']:>5} {t['fail']:>5} {t['n/a']:>5}  {rate}")
    failures = [
        (case_id, r)
        for case_id, results in report["per_case"].items()
        for r in results
        if r.passed is False or verbose
    ]
    if failures:
        lines += ["", "Failures:" if not verbose else "Results:"]
        lines += [f"  {case_id} | {r.check} | {r.status}: {r.detail}" for case_id, r in failures]
    if report["missing"]:
        lines += ["", "No output for: " + ", ".join(report["missing"])]
    lines += ["", "PASSED" if report["passed"] else "FAILED"]
    return "\n".join(lines)


def validate_dataset(ctx: Context, modules: tuple[str, ...] = MODULES) -> list[str]:
    """Problems in the dataset: invalid cases, duplicate ids, too few cases."""
    problems: list[str] = []
    for module in modules:
        cases = load_cases(module)
        ids = [c.get("id") for c in cases]
        problems += [
            f"{module}: duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})
        ]
        if len(cases) < MIN_CASES:
            problems.append(f"{module}: {len(cases)} cases, at least {MIN_CASES} required")
        for case in cases:
            if case.get("module") != module:
                problems.append(f"{module}: case {case.get('id')} says module {case.get('module')}")
            problems += [f"{module}/{case.get('id')}: {p}" for p in validate_case(case, ctx)]
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.check", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--module", choices=MODULES)
    parser.add_argument("--outputs", type=Path, help="JSON Lines file with one output per case")
    parser.add_argument("--validate-cases", action="store_true", help="only validate the dataset")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    parser.add_argument(
        "--verbose", action="store_true", help="show every result, not only failures"
    )
    args = parser.parse_args(argv)
    # Quotes in the details are typographic; a Windows console must not crash on them.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    ctx = load_context()
    if args.validate_cases:
        modules = (args.module,) if args.module else MODULES
        problems = validate_dataset(ctx, modules)
        for p in problems:
            print(p)
        counts = ", ".join(f"{m}: {len(load_cases(m))}" for m in modules)
        print(("INVALID" if problems else "OK") + f" - {counts}")
        return 1 if problems else 0

    if not args.module or not args.outputs:
        parser.error("--module and --outputs are required (or use --validate-cases)")
    try:
        records = load_outputs(args.outputs)
        report = check_outputs(args.module, load_cases(args.module), records, ctx)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        summary = {k: v for k, v in report.items() if k != "per_case"}
        summary["failures"] = [
            {"case_id": cid, "check": r.check, "detail": r.detail}
            for cid, results in report["per_case"].items()
            for r in results
            if r.passed is False
        ]
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(format_report(report, verbose=args.verbose))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
