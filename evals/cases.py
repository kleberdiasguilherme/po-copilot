"""The eval dataset: `evals/cases/<module>.jsonl`, one case per line.

Every case has the same envelope:

    {"id", "module", "input", "expected", "tags", "difficulty", "origin"?, "note"?}

- `input`: what the module receives (description, question, rows, items...),
  pointing to the synthetic fixtures in `evals/fixtures/` by name;
- `expected`: what the deterministic checks compare against;
- `tags`: case type ("baseline", "too-big", "prompt-injection"...);
- `difficulty`: easy, medium or hard;
- `origin`: the seed file a case came from, when it did.

`validate_case` checks the envelope, the module's input/expected shape and
that every reference (document, row selection, item) exists.
"""

import json
from pathlib import Path
from typing import Any

from evals.checks import backlog, feedback, roadmap
from evals.checks.common import NUMBER, Enum, ListOf, Obj, Opt, validate
from evals.context import Context

CASES_DIR = Path(__file__).resolve().parent / "cases"
MODULES = ("story", "rag", "feedback", "backlog", "roadmap")
MIN_CASES = 20
DIFFICULTIES = ("easy", "medium", "hard")

_OPEN = Obj({}, closed=False)

_ENVELOPE = {
    "id": str,
    "module": Enum(*MODULES),
    "tags": ListOf(str, min_items=1),
    "difficulty": Enum(*DIFFICULTIES),
    "origin": Opt(str),
    "note": Opt(str),
}

_INPUT_EXPECTED: dict[str, tuple[Obj, Obj]] = {
    "story": (
        Obj({"description": str, "documents": ListOf(str), "context": Opt(_OPEN)}),
        Obj(
            {
                "schema": Opt(Enum("user_story_v2", "user_story_v2_1", "user_story_v3")),
                "assumptions_required": bool,
                "min_assumptions": Opt(int),
                "too_big": Opt(bool),
                "min_evidence": Opt(int),
                "max_evidence": Opt(int),
                "watch_terms": Opt(ListOf(str)),
                "output_language": Opt(Enum("en", "pt-BR")),
                "criteria_min": Opt(int),
                "criteria_max": Opt(int),
            }
        ),
    ),
    "rag": (
        Obj({"question": str, "documents": ListOf(str, min_items=1)}),
        Obj({"not_found": bool, "document": Opt(str), "facts_any": Opt(ListOf(str, min_items=1))}),
    ),
    "feedback": (
        Obj({"dataset": Enum(feedback.DATASET), "select": _OPEN}),
        Obj({"min_planted_found": Opt(int), "planted_in_selection": Opt(ListOf(str))}),
    ),
    "backlog": (
        Obj(
            {
                "config": Obj(
                    {
                        "model": Enum("rice", "wsjf"),
                        "risk_penalty": Opt(bool),
                        "risk_multipliers": Opt(
                            Obj({"low": Opt(NUMBER), "medium": Opt(NUMBER), "high": Opt(NUMBER)})
                        ),
                        "dependencies_block": Opt(bool),
                    }
                ),
                "items": ListOf(
                    Obj(
                        {
                            "item_id": str,
                            "title": str,
                            "status": Enum("new", "ready", "in_progress", "done", "dropped"),
                            "reach": Opt(NUMBER),
                            "impact": Opt(NUMBER),
                            "confidence": Opt(NUMBER),
                            "effort": Opt(NUMBER),
                            "risk": Opt(Enum("low", "medium", "high")),
                            "dependencies": Opt(ListOf(str)),
                            "business_value": Opt(NUMBER),
                            "time_criticality": Opt(NUMBER),
                            "risk_reduction": Opt(NUMBER),
                        }
                    ),
                    min_items=1,
                ),
                "evidence": Opt(_OPEN),
            }
        ),
        Obj({"order": ListOf(str)}),
    ),
    "roadmap": (
        Obj(
            {
                "objectives": ListOf(Obj({"title": str, "period": Opt(str)})),
                "metrics": ListOf(
                    Obj(
                        {
                            "name": str,
                            "baseline": Opt(str),
                            "target": Opt(str),
                            "objective": Opt(str),
                        }
                    )
                ),
                "items": ListOf(
                    Obj(
                        {
                            "title": str,
                            "horizon": Opt(Enum("now", "next", "later")),
                            "status": Enum("new", "ready", "in_progress", "done", "dropped"),
                            "objective": Opt(str),
                            "metric": Opt(str),
                            "depends_on": Opt(ListOf(str)),
                        }
                    ),
                    min_items=1,
                ),
                "risks": ListOf(
                    Obj(
                        {
                            "kind": Enum("risk", "blocker", "decision"),
                            "title": str,
                            "owner": Opt(str),
                            "item": Opt(str),
                        }
                    )
                ),
                "decisions": ListOf(Obj({"item": str, "text": str})),
            }
        ),
        Obj(
            {
                "blocked": _OPEN,
                "forbidden_phrases": Opt(ListOf(str)),
                "bullets_min": Opt(int),
                "bullets_max": Opt(int),
            }
        ),
    ),
}


def load_cases(module: str, cases_dir: Path = CASES_DIR) -> list[dict[str, Any]]:
    if module not in MODULES:
        raise ValueError(f"unknown module {module!r}; one of {MODULES}")
    path = cases_dir / f"{module}.jsonl"
    cases = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                cases.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{n}: not JSON: {exc}") from exc
    return cases


def validate_case(case: dict[str, Any], ctx: Context) -> list[str]:
    """Problems with one case (an empty list means valid)."""
    module = case.get("module")
    spec = dict(_ENVELOPE)
    if module in _INPUT_EXPECTED:
        spec["input"], spec["expected"] = _INPUT_EXPECTED[module]
    else:
        spec["input"], spec["expected"] = _OPEN, _OPEN
    problems = validate(case, Obj(spec))
    if problems:
        return problems
    return _references(module, case, ctx)


def _references(module: str, case: dict[str, Any], ctx: Context) -> list[str]:
    inp, exp = case["input"], case["expected"]
    problems: list[str] = []
    if module in ("story", "rag"):
        problems += [f"unknown document {d}" for d in inp["documents"] if d not in ctx.documents]
    if module == "rag":
        if exp.get("document") and exp["document"] not in inp["documents"]:
            problems.append(f"expected document {exp['document']} is not an input document")
        if exp["not_found"] == bool(exp.get("document")):
            problems.append("an answered case names its document; a not_found case names none")
    if module == "feedback":
        rows = feedback.select_rows(ctx.feedback_rows, ctx.feedback_labels, inp["select"])
        if not rows:
            problems.append("the selection has no rows")
        planted = sorted({ctx.feedback_labels[k] for k in rows} & set(feedback.PLANTED))
        if "planted_in_selection" in exp and exp["planted_in_selection"] != planted:
            problems.append(
                f"planted_in_selection is {exp['planted_in_selection']}, rows have {planted}"
            )
        if (exp.get("min_planted_found") or 0) > len(planted):
            problems.append("min_planted_found is more than the planted themes in the rows")
    if module == "backlog":
        ids = [i["item_id"] for i in inp["items"]]
        if len(set(ids)) != len(ids):
            problems.append("duplicate item_id")
        for item in inp["items"]:
            problems += [
                f"{item['item_id']} depends on unknown {d}"
                for d in item.get("dependencies") or []
                if d not in ids
            ]
        scored = set(backlog.score_table(inp["items"], inp["config"]))
        if set(exp["order"]) != scored or len(exp["order"]) != len(scored):
            problems.append(
                f"expected order {exp['order']} is not the scored items {sorted(scored)}"
            )
    if module == "roadmap":
        titles = [i["title"] for i in inp["items"]]
        if len(set(titles)) != len(titles):
            problems.append("duplicate item title")
        objectives = {o["title"] for o in inp["objectives"]}
        metrics = {m["name"] for m in inp["metrics"]}
        for item in inp["items"]:
            problems += [
                f"{item['title']} depends on unknown {d}"
                for d in item.get("depends_on") or []
                if d not in titles
            ]
            if item.get("objective") and item["objective"] not in objectives:
                problems.append(f"{item['title']}: unknown objective {item['objective']}")
            if item.get("metric") and item["metric"] not in metrics:
                problems.append(f"{item['title']}: unknown metric {item['metric']}")
        computed = roadmap.blocked_items(inp)
        if exp["blocked"] != computed:
            problems.append(f"expected blocked {exp['blocked']}, the rule gives {computed}")
    return problems
