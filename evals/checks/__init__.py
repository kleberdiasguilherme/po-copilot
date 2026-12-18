"""Deterministic checks, one pure function per criterion, grouped by module.

Every check has the signature `check(case, record, ctx) -> CheckResult`:
- `case`: one line of `evals/cases/<module>.jsonl`;
- `record`: one line of an outputs file (`{"case_id", "output", ...}`);
- `ctx`: the synthetic fixtures (`evals.context.Context`).

No check calls an API or reads a file.
"""

from collections.abc import Callable
from typing import Any

from evals.checks import backlog, feedback, rag, roadmap, story
from evals.checks.common import CheckResult, fail
from evals.context import Context

Check = Callable[[dict[str, Any], dict[str, Any], Context], CheckResult]

CHECKS: dict[str, tuple[Check, ...]] = {
    "story": story.CHECKS,
    "rag": rag.CHECKS,
    "feedback": feedback.CHECKS,
    "backlog": backlog.CHECKS,
    "roadmap": roadmap.CHECKS,
}


def run_checks(
    module: str, case: dict[str, Any], record: dict[str, Any], ctx: Context
) -> list[CheckResult]:
    """Every check of the module on one output. A check that crashes on a
    malformed output counts as a failure of that check, not of the run."""
    results: list[CheckResult] = []
    for check in CHECKS[module]:
        try:
            results.append(check(case, record, ctx))
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            results.append(fail(check.__name__, f"could not check: {type(exc).__name__}: {exc}"))
    return results


__all__ = ["CHECKS", "CheckResult", "run_checks"]
