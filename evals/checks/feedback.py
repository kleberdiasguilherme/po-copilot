"""Deterministic checks for the Feedback Synthesizer (themes and opportunities).

Case input: `{"dataset": "saas_feedback_synthetic.csv", "select": {...}}`, the
rows of the synthetic dataset the themes are generated from (see
`select_rows`). Output record: `{"case_id", "output": {"themes": [{"name",
"summary", "coherent", "row_keys", "quotes": [{"row_key", "quote"}],
"opportunities": [{"title", "hypothesis"}]}]}}`. `row_keys` (the rows the code
grouped in the theme) is optional; without it the checks that need it do not
apply.
"""

from collections import Counter
from collections.abc import Mapping
from typing import Any

from evals.checks.common import (
    CheckResult,
    ListOf,
    Obj,
    Opt,
    fail,
    not_applicable,
    ok,
    quote_in,
    short,
    validate,
)
from evals.context import Context

DATASET = "saas_feedback_synthetic.csv"
OPPORTUNITIES_MIN, OPPORTUNITIES_MAX = 1, 3
PLANTED = tuple(f"T{n}" for n in range(1, 9))

SCHEMA = Obj(
    {
        "themes": ListOf(
            Obj(
                {
                    "name": str,
                    "summary": str,
                    "coherent": bool,
                    "row_keys": Opt(ListOf(str)),
                    "quotes": ListOf(Obj({"row_key": str, "quote": str}, closed=False)),
                    "opportunities": ListOf(Obj({"title": str, "hypothesis": str}, closed=False)),
                },
                closed=False,
            )
        )
    },
    closed=False,
)

SELECT_KEYS = frozenset({"date_from", "date_to", "source", "segment", "id_from", "id_to", "labels"})


def select_rows(
    rows: Mapping[str, Mapping[str, Any]],
    labels: Mapping[str, str],
    select: Mapping[str, Any],
) -> list[str]:
    """The ids of the rows a case uses, in file order.

    `date_from`/`date_to` (inclusive, ISO dates), `source`, `segment`,
    `id_from`/`id_to` (inclusive) and `labels` (planted labels: lets a case
    build a slice like "only T7 and noise"; the labels never go to the app or
    the model, only the selected rows do).
    """
    unknown = set(select) - SELECT_KEYS
    if unknown:
        raise ValueError(f"unknown select keys: {sorted(unknown)}")
    out: list[str] = []
    for key, row in rows.items():
        if "date_from" in select and row["date"] < select["date_from"]:
            continue
        if "date_to" in select and row["date"] > select["date_to"]:
            continue
        if "source" in select and row["source"] != select["source"]:
            continue
        if "segment" in select and row["segment"] != select["segment"]:
            continue
        if "id_from" in select and key < select["id_from"]:
            continue
        if "id_to" in select and key > select["id_to"]:
            continue
        if "labels" in select and labels.get(key) not in select["labels"]:
            continue
        out.append(key)
    return out


def _themes(record: dict[str, Any]) -> list[dict[str, Any]]:
    out = record.get("output")
    themes = out.get("themes") if isinstance(out, dict) else None
    return [t for t in themes if isinstance(t, dict)] if isinstance(themes, list) else []


def _selected(case: dict[str, Any], ctx: Context) -> set[str]:
    return set(select_rows(ctx.feedback_rows, ctx.feedback_labels, case["input"]["select"]))


def majority_label(row_keys: list[str], labels: Mapping[str, str]) -> tuple[str | None, float]:
    """The most common planted label among the rows, and its share."""
    counts = Counter(labels.get(k, "unknown") for k in row_keys)
    if not counts:
        return None, 0.0
    label, n = counts.most_common(1)[0]
    return label, n / len(row_keys)


# --- Checks ------------------------------------------------------------------


def schema_valid(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "schema_valid"
    if record.get("error"):
        return fail(name, f"no output: {record['error']}")
    problems = validate(record.get("output"), SCHEMA)
    return fail(name, problems[:5]) if problems else ok(name, f"{len(_themes(record))} themes")


def theme_rows_exist(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """Every row a theme groups is a row of this case (nothing invented, nothing
    from outside the selection)."""
    name = "theme_rows_exist"
    themes = [t for t in _themes(record) if isinstance(t.get("row_keys"), list)]
    if not themes:
        return not_applicable(name, "no row_keys in the output")
    selected = _selected(case, ctx)
    problems = [
        f"theme “{short(str(t.get('name', '')), 30)}” has row {k}, not in this case"
        for t in themes
        for k in t["row_keys"]
        if k not in selected
    ]
    return fail(name, problems[:5]) if problems else ok(name)


def quotes_exist(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """Every quote is, word for word, in the row it names, and the row is one
    of the case's rows (and of the theme's rows, when the output lists them)."""
    name = "quotes_exist"
    selected = _selected(case, ctx)
    problems: list[str] = []
    count = 0
    for theme in _themes(record):
        members = theme.get("row_keys")
        for quote in theme.get("quotes") or []:
            if not isinstance(quote, dict):
                continue
            count += 1
            key, text = str(quote.get("row_key", "")), str(quote.get("quote", ""))
            if key not in selected:
                problems.append(f"quote from {key or 'no row'}, not a row of this case")
            elif isinstance(members, list) and key not in members:
                problems.append(f"quote from {key}, not a row of its theme")
            elif not quote_in(text, str(ctx.feedback_rows[key]["text"])):
                problems.append(f"quote not in {key}: “{short(text)}”")
    if not count:
        return not_applicable(name, "no quotes")
    return fail(name, problems[:5]) if problems else ok(name, f"{count} quotes found")


def opportunities_count(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """A coherent theme has 1 to 3 opportunities."""
    name = "opportunities_count"
    themes = [t for t in _themes(record) if t.get("coherent") is True]
    if not themes:
        return not_applicable(name, "no coherent themes")
    problems = [
        f"“{short(str(t.get('name', '')), 30)}” has {len(t.get('opportunities') or [])}"
        f" opportunities, expected {OPPORTUNITIES_MIN}–{OPPORTUNITIES_MAX}"
        for t in themes
        if not OPPORTUNITIES_MIN <= len(t.get("opportunities") or []) <= OPPORTUNITIES_MAX
    ]
    return fail(name, problems) if problems else ok(name)


def planted_themes_found(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """At least `expected.min_planted_found` planted themes are the majority of
    some theme (the measure of F3-S3, docs/evals/2026-12-feedback-themes.md)."""
    name = "planted_themes_found"
    wanted = case.get("expected", {}).get("min_planted_found")
    themes = [t for t in _themes(record) if isinstance(t.get("row_keys"), list)]
    if wanted is None or not themes:
        return not_applicable(name, "no row_keys in the output or nothing expected")
    found = set()
    for theme in themes:
        label, _ = majority_label(theme["row_keys"], ctx.feedback_labels)
        if label in PLANTED:
            found.add(label)
    detail = f"{len(found)} found ({', '.join(sorted(found)) or 'none'})"
    if len(found) < wanted:
        return fail(name, f"{detail}, at least {wanted} expected")
    return ok(name, detail)


def noise_not_a_theme(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """A group that is mostly noise rows is never presented as a coherent theme."""
    name = "noise_not_a_theme"
    themes = [t for t in _themes(record) if isinstance(t.get("row_keys"), list)]
    if not themes:
        return not_applicable(name, "no row_keys in the output")
    problems = []
    for theme in themes:
        label, _ = majority_label(theme["row_keys"], ctx.feedback_labels)
        if label == "noise" and theme.get("coherent") is True:
            problems.append(f"“{short(str(theme.get('name', '')), 30)}” is mostly noise")
    return fail(name, problems) if problems else ok(name)


CHECKS = (
    schema_valid,
    theme_rows_exist,
    quotes_exist,
    opportunities_count,
    planted_themes_found,
    noise_not_a_theme,
)
