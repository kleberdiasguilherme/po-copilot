"""Deterministic checks for the explainable backlog (ranking rationale).

Case input: `{"config": {"model": "rice"|"wsjf", "risk_penalty", "risk_multipliers"},
"items": [{"item_id", "title", "status", "reach", "impact", "confidence",
"effort", "risk", "dependencies", "business_value", "time_criticality",
"risk_reduction"}], "evidence": {item_id: {"theme_rows", "feedback_rows"}}}`.

Output record: `{"case_id", "output": {"ranking": [item_id, ...],
"rationales": [{"item": item_id, "text"}]}}`. `ranking` is optional.

The score table is recomputed here with the same formulas as the app
(apps/api/app/prioritization.py). apps/api/tests/test_eval_cases.py checks,
case by case, that both give the same scores and that `expected.order` is the
app's order.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from evals.checks.common import (
    CheckResult,
    ListOf,
    Obj,
    Opt,
    fail,
    not_applicable,
    ok,
    validate,
)
from evals.context import Context

OPEN_STATUSES = frozenset({"new", "ready", "in_progress"})
DEFAULT_RISK_MULTIPLIERS = {"low": 1.0, "medium": 0.8, "high": 0.6}
INPUTS = {
    "rice": ("reach", "impact", "confidence", "effort"),
    "wsjf": ("business_value", "time_criticality", "risk_reduction", "effort"),
}
INPUT_LABELS = {
    "reach": "Reach",
    "impact": "Impact",
    "confidence": "Confidence",
    "effort": "Effort",
    "business_value": "Business value",
    "time_criticality": "Time criticality",
    "risk_reduction": "Risk reduction",
}

SCHEMA = Obj(
    {
        "ranking": Opt(ListOf(str)),
        "rationales": ListOf(Obj({"item": str, "text": str}, closed=False), min_items=1),
    },
    closed=False,
)


@dataclass(frozen=True)
class Row:
    item_id: str
    title: str
    inputs: dict[str, float]
    base_score: float
    risk_multiplier: float
    score: float


def score_table(items: list[Mapping[str, Any]], config: Mapping[str, Any]) -> dict[str, Row]:
    """The scored items (open, every input of the model filled), by id."""
    model = config.get("model", "rice")
    names = INPUTS[model]
    multipliers = {**DEFAULT_RISK_MULTIPLIERS, **(config.get("risk_multipliers") or {})}
    penalty = config.get("risk_penalty", True)
    table: dict[str, Row] = {}
    for item in items:
        if item.get("status", "new") not in OPEN_STATUSES:
            continue
        values = [item.get(n) for n in names]
        if any(v is None for v in values):
            continue
        v = [float(x) for x in values]
        if model == "rice":
            base = v[0] * v[1] * (v[2] / 100) / v[3]
        else:
            base = (v[0] + v[1] + v[2]) / v[3]
        risk = item.get("risk")
        mult = float(multipliers[risk]) if penalty and risk else 1.0
        table[item["item_id"]] = Row(
            item_id=item["item_id"],
            title=item["title"],
            inputs=dict(zip(names, v, strict=True)),
            base_score=base,
            risk_multiplier=mult,
            score=base * mult,
        )
    return table


# Same patterns as apps/api/app/backlog_rationale.py: positions ("#2", "2nd")
# and plain numbers ("1,200", "0.8", "640").
_POSITION = re.compile(r"#\s?(\d+)\b|\b(\d+)(?:st|nd|rd|th)\b", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.,#])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?!\.?\w)")


def _numbers(text: str) -> list[float]:
    return [float(m.group(1).replace(",", "") + (m.group(2) or "")) for m in _NUMBER.finditer(text)]


def _matches(written: float, value: float) -> bool:
    return (
        any(abs(written - round(value, d)) < 1e-9 for d in (0, 1, 2)) or abs(written - value) < 1e-9
    )


def _allowed(table: dict[str, Row], evidence: Mapping[str, Mapping[str, Any]]) -> list[float]:
    allowed: list[float] = [float(len(table))]
    for row in table.values():
        for name, value in row.inputs.items():
            allowed.append(value)
            if name == "confidence":
                allowed.append(value / 100)
        allowed += [row.base_score, row.score]
        if row.risk_multiplier != 1.0:
            allowed += [row.risk_multiplier, row.risk_multiplier * 100]
    for note in evidence.values():
        allowed += [float(v) for v in note.values() if isinstance(v, int | float)]
    return allowed


def _without_titles(text: str, items: list[Mapping[str, Any]]) -> str:
    # A title like "Export 2.0" must not count as a number.
    for title in sorted({str(i["title"]) for i in items}, key=len, reverse=True):
        text = re.sub(re.escape(title), " ", text, flags=re.IGNORECASE)
    return text


def _rationales(record: dict[str, Any]) -> dict[str, str]:
    out = record.get("output")
    entries = out.get("rationales") if isinstance(out, dict) else None
    result: dict[str, str] = {}
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("text"), str):
            result.setdefault(str(entry.get("item", "")).strip(), entry["text"])
    return result


def _table(case: dict[str, Any]) -> dict[str, Row]:
    return score_table(case["input"]["items"], case["input"].get("config") or {})


# --- Checks ------------------------------------------------------------------


def schema_valid(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "schema_valid"
    if record.get("error"):
        return fail(name, f"no output: {record['error']}")
    problems = validate(record.get("output"), SCHEMA)
    return fail(name, problems[:5]) if problems else ok(name)


def rationale_coverage(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """One rationale per ranked item, and none for an item that is not ranked."""
    name = "rationale_coverage"
    table = _table(case)
    got = _rationales(record)
    missing = [k for k in table if k not in got]
    extra = [k for k in got if k not in table]
    problems = [f"no rationale for {k}" for k in missing]
    problems += [f"rationale for {k or 'an unnamed item'}, which is not ranked" for k in extra]
    return fail(name, problems) if problems else ok(name, f"{len(got)} rationales")


def numbers_match_table(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """Every number written in a rationale is in the score table (an input, a
    score, a risk factor, the number of ranked items or an evidence count),
    and every cited position exists."""
    name = "numbers_match_table"
    table = _table(case)
    got = _rationales(record)
    if not got:
        return not_applicable(name, "no rationales")
    allowed = _allowed(table, case["input"].get("evidence") or {})
    problems: list[str] = []
    for item_id, text in got.items():
        cleaned = _without_titles(text, case["input"]["items"])
        for m in _POSITION.finditer(cleaned):
            position = int(m.group(1) or m.group(2))
            if not 1 <= position <= len(table):
                problems.append(f"{item_id}: position {position}, only {len(table)} ranked")
        for number in _numbers(_POSITION.sub(" ", cleaned)):
            if not any(_matches(number, v) for v in allowed):
                problems.append(f"{item_id}: {number:g} is not in the table")
    return fail(name, problems[:8]) if problems else ok(name)


def _quoted_after_label(text: str, label: str) -> list[float]:
    pattern = re.compile(
        rf"\b{re.escape(label)}\b[^\d#.;]{{0,20}}?(\d{{1,3}}(?:,\d{{3}})+|\d+)(\.\d+)?",
        re.IGNORECASE,
    )
    return [float(m.group(1).replace(",", "") + (m.group(2) or "")) for m in pattern.finditer(text)]


def quotes_own_inputs(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """Each rationale states its own item's inputs next to their names
    ("Reach 800", "an effort of 2"), so the reader can redo the math."""
    name = "quotes_own_inputs"
    table = _table(case)
    got = _rationales(record)
    problems: list[str] = []
    for item_id, row in table.items():
        text = got.get(item_id)
        if text is None:
            continue
        cleaned = _without_titles(text, case["input"]["items"])
        for input_name, value in row.inputs.items():
            candidates = [value, value / 100] if input_name == "confidence" else [value]
            written = _quoted_after_label(cleaned, INPUT_LABELS[input_name])
            if not any(_matches(w, c) for w in written for c in candidates):
                problems.append(
                    f"{item_id}: does not state its {INPUT_LABELS[input_name]} ({value:g})"
                )
    if not got:
        return not_applicable(name, "no rationales")
    return fail(name, problems[:8]) if problems else ok(name)


def ranking_matches(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """The order shown is the computed order (`expected.order`)."""
    name = "ranking_matches"
    out = record.get("output")
    ranking = out.get("ranking") if isinstance(out, dict) else None
    if ranking is None:
        return not_applicable(name, "no ranking in the output")
    expected = case["expected"]["order"]
    if list(ranking) != expected:
        return fail(name, f"order {ranking}, expected {expected}")
    return ok(name)


CHECKS = (
    schema_valid,
    rationale_coverage,
    numbers_match_table,
    quotes_own_inputs,
    ranking_matches,
)
