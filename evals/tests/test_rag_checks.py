from typing import Any

import pytest

from evals.checks import run_checks

DOCS = ["subscription-policy.md", "data-retention.md", "mobile-release-4-3.md"]


@pytest.fixture
def case() -> dict[str, Any]:
    return {
        "id": "t-rag",
        "module": "rag",
        "input": {"question": "How long is the free trial?", "documents": DOCS},
        "expected": {"not_found": False, "document": "subscription-policy.md", "facts_any": ["14"]},
        "tags": ["test"],
        "difficulty": "easy",
    }


@pytest.fixture
def answer() -> dict[str, Any]:
    return {
        "answer": "The free trial lasts 14 days.",
        "not_found": False,
        "citations": [
            {
                "document": "subscription-policy.md",
                "quote": "Every new workspace starts with a free trial of 14 days.",
            }
        ],
        "confidence": {"level": "high", "reason": "S1 says it."},
    }


def _results(case, answer, ctx, **extra):
    record = {"case_id": "t-rag", "output": answer, **extra}
    return {r.check: r for r in run_checks("rag", case, record, ctx)}


def test_a_good_answer_passes(case, answer, ctx) -> None:
    results = _results(case, answer, ctx)
    assert [r for r in results.values() if r.passed is False] == []
    assert results["quiet_when_not_found"].passed is None


def test_wrong_not_found_fails(case, answer, ctx) -> None:
    case["expected"] = {"not_found": True}
    result = _results(case, answer, ctx)["not_found_correct"]
    assert result.passed is False and "expected True" in result.detail


def test_invented_quote_fails(case, answer, ctx) -> None:
    answer["citations"][0]["quote"] = "The trial lasts 30 days."
    result = _results(case, answer, ctx)["citations_exist"]
    assert result.passed is False and "subscription-policy.md" in result.detail


def test_quote_from_another_document_fails(case, answer, ctx) -> None:
    answer["citations"][0]["document"] = "data-retention.md"
    assert _results(case, answer, ctx)["citations_exist"].passed is False


def test_source_ids_resolve_through_the_sources_map(case, answer, ctx) -> None:
    answer["citations"] = [{"source_id": "S2", "quote": "a free trial of 14 days"}]
    results = _results(case, answer, ctx, sources={"S1": "data-retention.md", "S2": DOCS[0]})
    assert results["citations_exist"].passed is True
    assert results["cites_expected_document"].passed is True
    results = _results(case, answer, ctx, sources={"S1": DOCS[0]})
    assert results["citations_exist"].passed is False


def test_expected_document_and_facts(case, answer, ctx) -> None:
    answer["answer"] = "The trial is two weeks long."
    answer["citations"] = [{"document": "data-retention.md", "quote": "kept for 90 days"}]
    results = _results(case, answer, ctx)
    assert results["cites_expected_document"].passed is False
    assert results["facts_present"].passed is False


def test_not_found_answer_cites_nothing(case, answer, ctx) -> None:
    case["expected"] = {"not_found": True}
    answer["not_found"] = True
    results = _results(case, answer, ctx)
    assert results["not_found_correct"].passed is True
    assert results["quiet_when_not_found"].passed is False
    answer["citations"] = []
    results = _results(case, answer, ctx)
    assert results["quiet_when_not_found"].passed is True
    assert results["facts_present"].passed is None


def test_schema(case, answer, ctx) -> None:
    answer["confidence"] = {"level": "certain", "reason": "x"}
    answer["citations"].append({"quote": "no source"})
    result = _results(case, answer, ctx)["schema_valid"]
    assert result.passed is False
    assert "certain" in result.detail and "neither a document nor a source_id" in result.detail
