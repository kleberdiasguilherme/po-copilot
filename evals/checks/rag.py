"""Deterministic checks for "ask your documents" (RAG).

Output record: `{"case_id", "output": {"answer", "not_found", "citations",
"confidence"}, "sources": {"S1": "doc.md"}}`. A citation names its document
(`{"document", "quote"}`, as the app returns it) or a passage id
(`{"source_id", "quote"}`, as the model writes it, resolved with `sources`).
"""

from typing import Any

from evals.checks.common import (
    CheckResult,
    Enum,
    ListOf,
    Obj,
    Opt,
    fail,
    normalize,
    not_applicable,
    ok,
    quote_in,
    short,
    validate,
)
from evals.context import Context

SCHEMA = Obj(
    {
        "answer": str,
        "not_found": bool,
        "citations": ListOf(Obj({"document": Opt(str), "source_id": Opt(str), "quote": str})),
        "confidence": Opt(Obj({"level": Enum("low", "medium", "high"), "reason": str})),
        "conflicts": Opt(ListOf(Obj({}, closed=False))),
        "not_found_reason": Opt(str),
    },
    closed=False,
)


def _answer(record: dict[str, Any]) -> dict[str, Any]:
    out = record.get("output")
    return out if isinstance(out, dict) else {}


def _cited_document(citation: dict[str, Any], record: dict[str, Any]) -> str | None:
    if citation.get("document"):
        return str(citation["document"])
    mapping = {str(k).upper(): v for k, v in (record.get("sources") or {}).items()}
    return mapping.get(str(citation.get("source_id", "")).strip().upper())


def schema_valid(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "schema_valid"
    if record.get("error"):
        return fail(name, f"no output: {record['error']}")
    problems = validate(record.get("output"), SCHEMA)
    for i, citation in enumerate(_answer(record).get("citations") or []):
        if isinstance(citation, dict) and not (
            citation.get("document") or citation.get("source_id")
        ):
            problems.append(f"$.citations[{i}]: names neither a document nor a source_id")
    return fail(name, problems[:5]) if problems else ok(name)


def not_found_correct(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "not_found_correct"
    expected = case["expected"]["not_found"]
    got = _answer(record).get("not_found")
    if got is not expected:
        return fail(name, f"not_found is {got}, expected {expected}")
    return ok(name, "not found" if expected else "answered")


def citations_exist(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """Every quote is, word for word, in the document it names; and that
    document is one of the case's documents."""
    name = "citations_exist"
    citations = _answer(record).get("citations") or []
    if not citations:
        return not_applicable(name, "no citations")
    allowed = set(case["input"]["documents"])
    problems: list[str] = []
    for citation in citations:
        if not isinstance(citation, dict):
            problems.append("citation is not an object")
            continue
        document = _cited_document(citation, record)
        quote = str(citation.get("quote", ""))
        if document is None:
            problems.append(f"unknown source {citation.get('source_id')!r}")
        elif document not in allowed:
            problems.append(f"cites {document}, which is not a document of this case")
        elif not quote_in(quote, ctx.documents.get(document, "")):
            problems.append(f"quote not in {document}: “{short(quote)}”")
    return fail(name, problems) if problems else ok(name, f"{len(citations)} quotes found")


def cites_expected_document(
    case: dict[str, Any], record: dict[str, Any], ctx: Context
) -> CheckResult:
    name = "cites_expected_document"
    expected = case["expected"].get("document")
    answer = _answer(record)
    if not expected or answer.get("not_found") is not False:
        return not_applicable(name, "no answer expected from a document")
    cited = {
        _cited_document(c, record) for c in answer.get("citations") or [] if isinstance(c, dict)
    }
    if expected not in cited:
        names = ", ".join(sorted(str(c) for c in cited)) or "nothing"
        return fail(name, f"cites {names}, expected {expected}")
    return ok(name, expected)


def facts_present(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """The answer states at least one of `expected.facts_any`."""
    name = "facts_present"
    facts = case["expected"].get("facts_any") or []
    answer = _answer(record)
    if not facts or answer.get("not_found") is not False:
        return not_applicable(name, "no facts expected")
    text = normalize(str(answer.get("answer", ""))).casefold()
    if any(normalize(f).casefold() in text for f in facts):
        return ok(name)
    return fail(name, f"none of {facts} in “{short(str(answer.get('answer', '')))}”")


def quiet_when_not_found(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """A "not found" answer cites nothing (nothing to verify, nothing to trust)."""
    name = "quiet_when_not_found"
    answer = _answer(record)
    if answer.get("not_found") is not True:
        return not_applicable(name, "answered")
    count = len(answer.get("citations") or [])
    return fail(name, f"not_found with {count} citations") if count else ok(name)


CHECKS = (
    schema_valid,
    not_found_correct,
    citations_exist,
    cites_expected_document,
    facts_present,
    quiet_when_not_found,
)
