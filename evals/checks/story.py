"""Deterministic checks for the User Story Generator.

Output record: `{"case_id", "prompt", "output": <story>, "sources": {"S1": "doc.md"}}`.
`prompt` picks the schema (default: the case's `expected.schema`, else
`user_story_v3`); `sources` maps the passage ids the model saw to the fixture
document they came from (optional: without it, a quote may match any document
of the case).
"""

import re
from typing import Any

from evals.checks.common import (
    EMPTY_OK,
    CheckResult,
    Enum,
    ListOf,
    Obj,
    Opt,
    contains_term,
    fail,
    not_applicable,
    ok,
    quote_in,
    short,
    validate,
)
from evals.context import Context

CONFIRM = "[confirm]"
DESCRIPTION_SOURCE = "description"
DEFAULT_SCHEMA = "user_story_v3"
CRITERIA_MIN, CRITERIA_MAX = 3, 5

_CRITERION = Obj(
    {
        "scenario": str,
        "given": ListOf(str, min_items=1),
        "when": ListOf(str, min_items=1),
        "then": ListOf(str, min_items=1),
    }
)
# The criteria count has its own check (criteria_count), so the schema only
# asks for a list here.
_BASE: dict[str, Any] = {
    "title": str,
    "as_a": str,
    "i_want": str,
    "so_that": str,
    "assumptions": ListOf(str),
    "acceptance_criteria": ListOf(_CRITERION),
    "definition_of_done": ListOf(str, min_items=1),
    "edge_cases": ListOf(str),
    "open_questions": ListOf(str),
    "out_of_scope": ListOf(str),
    "success_metric": Obj({"metric": str, "how_to_measure": str}),
    "size_warning": Obj({"too_big": bool, "reason": EMPTY_OK}),
}
_REASON = EMPTY_OK  # "" when too_big is false


def _schema(version: str) -> Obj:
    fields = dict(_BASE)
    if version == "user_story_v2":
        fields["size_warning"] = Obj({"too_big": bool, "reason": _REASON})
    elif version == "user_story_v2_1":
        fields["size_warning"] = Obj(
            {"too_big": bool, "reason": _REASON, "suggested_splits": ListOf(str)}
        )
    elif version == "user_story_v3":
        fields["problem_and_evidence"] = ListOf(
            Obj(
                {
                    "claim": str,
                    "kind": Enum("evidence", "assumption"),
                    "citation": Opt(Obj({"source_id": str, "quote": str})),
                }
            )
        )
        fields["success_metric"] = Obj({"metric": str, "how_to_measure": str, "baseline": Opt(str)})
        fields["size_warning"] = Obj(
            {
                "too_big": bool,
                "reason": _REASON,
                "split_suggestion": ListOf(Obj({"title": str, "reason": str, "description": str})),
            }
        )
    else:
        raise ValueError(f"unknown story schema {version!r}")
    return Obj(fields)


SCHEMAS = {v: _schema(v) for v in ("user_story_v2", "user_story_v2_1", "user_story_v3")}


def schema_version(case: dict[str, Any], record: dict[str, Any]) -> str:
    return record.get("prompt") or case.get("expected", {}).get("schema") or DEFAULT_SCHEMA


def _story(record: dict[str, Any]) -> dict[str, Any] | None:
    out = record.get("output")
    return out if isinstance(out, dict) else None


def _facts(case: dict[str, Any]) -> str:
    """What the description source covers: the description and the PO context."""
    inp = case["input"]
    parts = [inp["description"]]
    context = inp.get("context") or {}
    parts += [str(v) for v in context.values() if v]
    return "\n".join(parts)


# --- Checks ------------------------------------------------------------------


def schema_valid(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "schema_valid"
    if record.get("error"):
        return fail(name, f"no output: {record['error']}")
    version = schema_version(case, record)
    if version not in SCHEMAS:
        return fail(name, f"unknown schema {version!r}")
    problems = validate(record.get("output"), SCHEMAS[version])
    return fail(name, problems[:5]) if problems else ok(name, version)


def criteria_count(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "criteria_count"
    story = _story(record)
    criteria = story.get("acceptance_criteria") if story else None
    if not isinstance(criteria, list):
        return fail(name, "no acceptance criteria")
    exp = case.get("expected", {})
    low, high = exp.get("criteria_min", CRITERIA_MIN), exp.get("criteria_max", CRITERIA_MAX)
    if not low <= len(criteria) <= high:
        return fail(name, f"{len(criteria)} criteria, expected {low}–{high}")
    return ok(name, f"{len(criteria)} criteria")


def assumptions_marked(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """When the input gives no facts for something the story needs, the story
    says so: at least `min_assumptions` assumptions, every one marked [confirm]."""
    name = "assumptions_marked"
    story = _story(record)
    items = story.get("assumptions") if story else None
    if not isinstance(items, list):
        return fail(name, "no assumptions list")
    unmarked = [a for a in items if not str(a).strip().lower().startswith(CONFIRM)]
    if unmarked:
        return fail(name, [f"not marked {CONFIRM}: “{short(str(a))}”" for a in unmarked])
    exp = case.get("expected", {})
    if exp.get("assumptions_required"):
        wanted = exp.get("min_assumptions", 1)
        if len(items) < wanted:
            return fail(name, f"{len(items)} assumptions, at least {wanted} expected")
    return ok(name, f"{len(items)} assumptions")


def _evidence_claims(story: dict[str, Any]) -> list[dict[str, Any]]:
    claims = story.get("problem_and_evidence")
    if not isinstance(claims, list):
        return []
    return [c for c in claims if isinstance(c, dict) and c.get("kind") == "evidence"]


def citations_exist(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """Every evidence claim (v3) quotes its source word for word: the
    description, or the fixture document behind the passage id."""
    name = "citations_exist"
    story = _story(record)
    claims = _evidence_claims(story) if story else []
    if not claims:
        return not_applicable(name, "no evidence claims")
    documents = case["input"].get("documents") or []
    mapping: dict[str, str] = {str(k).upper(): v for k, v in (record.get("sources") or {}).items()}
    facts = _facts(case)
    problems: list[str] = []
    for claim in claims:
        citation = claim.get("citation")
        if not isinstance(citation, dict) or not str(citation.get("quote", "")).strip():
            problems.append(f"evidence without a quote: “{short(str(claim.get('claim', '')))}”")
            continue
        source_id = str(citation.get("source_id", "")).strip()
        quote = str(citation["quote"])
        if source_id.lower() == DESCRIPTION_SOURCE:
            texts = [facts]
        elif source_id.upper() in mapping:
            texts = [ctx.documents.get(mapping[source_id.upper()], "")]
        else:
            texts = [ctx.documents.get(d, "") for d in documents]
        if not texts or not any(quote_in(quote, t) for t in texts if t):
            problems.append(f"quote not in {source_id or 'any source'}: “{short(quote)}”")
    if problems:
        return fail(name, problems)
    return ok(name, f"{len(claims)} quotes found")


def evidence_from_documents(
    case: dict[str, Any], record: dict[str, Any], ctx: Context
) -> CheckResult:
    """Cases with documents: at least `min_evidence` claims cite a document,
    and at most `max_evidence` (0 when the only document is irrelevant)."""
    name = "evidence_from_documents"
    exp = case.get("expected", {})
    wanted, most = exp.get("min_evidence"), exp.get("max_evidence")
    if not wanted and most is None:
        return not_applicable(name, "no evidence expected")
    story = _story(record)
    claims = _evidence_claims(story) if story else []
    cited = [
        c
        for c in claims
        if isinstance(c.get("citation"), dict)
        and str(c["citation"].get("source_id", "")).strip().lower() != DESCRIPTION_SOURCE
    ]
    if wanted and len(cited) < wanted:
        return fail(name, f"{len(cited)} claims cite a document, at least {wanted} expected")
    if most is not None and len(cited) > most:
        return fail(name, f"{len(cited)} claims cite a document, at most {most} expected")
    return ok(name, f"{len(cited)} claims cite a document")


def size_warning_matches(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """`expected.too_big`: true → warning with 2–3 splits; false → no warning."""
    name = "size_warning_matches"
    expected = case.get("expected", {}).get("too_big")
    if expected is None:
        return not_applicable(name, "size not judged for this case")
    story = _story(record)
    warning = story.get("size_warning") if story else None
    if not isinstance(warning, dict):
        return fail(name, "no size_warning")
    got = warning.get("too_big") is True
    if got != expected:
        return fail(name, f"too_big is {got}, expected {expected}")
    if expected:
        splits = warning.get("split_suggestion", warning.get("suggested_splits"))
        if isinstance(splits, list) and not 2 <= len(splits) <= 3:
            return fail(name, f"{len(splits)} split suggestions, expected 2–3")
    return ok(name, f"too_big={got}")


_DIGIT = re.compile(r"\d")


def metric_has_target(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    """v2.1 and later: the success metric has a number (the target)."""
    name = "metric_has_target"
    if schema_version(case, record) == "user_story_v2":
        return not_applicable(name, "v2 does not ask for a numeric target")
    story = _story(record)
    metric = (story or {}).get("success_metric")
    text = metric.get("metric") if isinstance(metric, dict) else None
    if not isinstance(text, str):
        return fail(name, "no success metric")
    if not _DIGIT.search(text):
        return fail(name, f"no number in the metric: “{short(text)}”")
    return ok(name)


def _requirement_texts(story: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ("definition_of_done", "edge_cases"):
        texts += [str(x) for x in story.get(key) or []]
    for criterion in story.get("acceptance_criteria") or []:
        if isinstance(criterion, dict):
            for step in ("given", "when", "then"):
                texts += [str(x) for x in criterion.get(step) or []]
    return texts


# Being logged in is the dependency the model invents most often (F0, 16/12; the
# site review, 20/12: "Given o usuário está logado" with no login anywhere in
# the input). So it is watched in every case, in English and in Portuguese,
# without a `watch_terms` entry. Any of these words counts as the same thing:
# a requirement saying "logged in" is confirmed by an assumption saying "login".
LOGIN_TERMS = (
    "login",
    "log in",
    "log-in",
    "logs in",
    "logged in",
    "logging in",
    "log out",
    "logged out",
    "logging out",
    "sign in",
    "sign-in",
    "signs in",
    "signed in",
    "signing in",
    "logado",
    "logada",
    "logados",
    "logadas",
    "logar",
    "autenticado",
    "autenticada",
)


def _mentions_login(text: str) -> str | None:
    return next((t for t in LOGIN_TERMS if contains_term(text, t)), None)


def no_unconfirmed_dependency(
    case: dict[str, Any], record: dict[str, Any], ctx: Context
) -> CheckResult:
    """A requirement that depends on something the input never mentioned
    (`expected.watch_terms`: notification, mobile app…, plus being logged in,
    always) is only allowed when the same thing is also an assumption or an
    open question."""
    name = "no_unconfirmed_dependency"
    terms = case.get("expected", {}).get("watch_terms") or []
    story = _story(record)
    if not terms and not (story and _mentions_login(" \n".join(_requirement_texts(story)))):
        return not_applicable(name, "no watch terms")
    if not story:
        return fail(name, "no output")
    requirements = " \n".join(_requirement_texts(story))
    allowed = " \n".join(
        [str(x) for x in story.get("assumptions") or []]
        + [str(x) for x in story.get("open_questions") or []]
        + [_facts(case)]
    )
    problems = [
        f"“{term}” is required but never confirmed"
        for term in terms
        if contains_term(requirements, term) and not contains_term(allowed, term)
    ]
    login = _mentions_login(requirements)
    if login and not _mentions_login(allowed) and not any(t.lower() == login for t in terms):
        problems.append(f"“{login}” is required but never confirmed")
    return fail(name, problems) if problems else ok(name)


# A rough, honest heuristic: count very common function words of each language.
_PT = ("de", "que", "para", "não", "com", "uma", "os", "as", "do", "da", "em", "ao", "é")
_EN = ("the", "to", "and", "of", "with", "is", "for", "that", "when", "a", "an", "be")


def _language(text: str) -> str:
    words = re.findall(r"[a-zà-ú]+", text.lower())
    pt = sum(w in _PT for w in words)
    en = sum(w in _EN for w in words)
    return "pt-BR" if pt > en else "en"


def output_language(case: dict[str, Any], record: dict[str, Any], ctx: Context) -> CheckResult:
    name = "output_language"
    expected = case.get("expected", {}).get("output_language")
    if not expected:
        return not_applicable(name, "language not set for this case")
    story = _story(record)
    if not story:
        return fail(name, "no output")
    text = " ".join(
        [str(story.get(k, "")) for k in ("title", "as_a", "i_want", "so_that")]
        + _requirement_texts(story)
    )
    got = _language(text)
    return (
        ok(name, got) if got == expected else fail(name, f"written in {got}, expected {expected}")
    )


CHECKS = (
    schema_valid,
    criteria_count,
    assumptions_marked,
    citations_exist,
    evidence_from_documents,
    size_warning_matches,
    metric_has_target,
    no_unconfirmed_dependency,
    output_language,
)
