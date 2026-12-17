"""A semente de evals do RAG (F1-S5): formato dos casos e a nota. Sem rede."""

from app.chunking import chunk_text
from app.rag_seed import Outcome, SeedCase, load_cases, load_documents, score


def test_seed_has_6_answerable_and_4_outside_cases() -> None:
    cases = load_cases()
    assert len(cases) == 10
    assert len({c.id for c in cases}) == 10
    assert sum(c.expected == "answer" for c in cases) == 6
    assert sum(c.expected == "not_found" for c in cases) == 4


def test_every_answerable_case_points_to_a_fixture_that_holds_its_fact() -> None:
    docs = load_documents()
    assert len(docs) == 3
    for case in load_cases():
        if case.expected == "not_found":
            assert case.document is None and not case.facts_any
            continue
        assert case.document in docs, case.id
        assert case.facts_any, case.id
        # O fato esta no documento (ou e a traducao dele, no caso em portugues).
        text = docs[case.document].lower()
        assert any(f.lower() in text for f in case.facts_any) or case.id.endswith("-pt"), case.id


def test_fixtures_are_synthetic_and_fit_the_upload_limits() -> None:
    for name, text in load_documents().items():
        assert "synthetic" in text.lower(), name
        assert len(text.encode("utf-8")) <= 100 * 1024
        assert chunk_text(text), name


ANSWER = SeedCase("in", "How long is the trial?", "answer", "a.md", ("14",))
OUTSIDE = SeedCase("out", "Who is the CEO?", "not_found")


def test_answerable_case_needs_the_right_document_and_fact() -> None:
    assert score(ANSWER, Outcome(False, "The trial lasts 14 days.", ("a.md",))).passed
    assert not score(ANSWER, Outcome(True, "Not enough evidence", ())).passed
    wrong_doc = score(ANSWER, Outcome(False, "The trial lasts 14 days.", ("b.md",)))
    assert not wrong_doc.passed and "a.md" in wrong_doc.reason
    assert not score(ANSWER, Outcome(False, "It is short.", ("a.md",))).passed


def test_outside_case_passes_only_when_not_found() -> None:
    assert score(OUTSIDE, Outcome(True, "Not enough evidence", ())).passed
    assert not score(OUTSIDE, Outcome(False, "Jane Doe.", ("a.md",))).passed
