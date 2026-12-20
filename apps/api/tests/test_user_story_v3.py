"""Saida v3 com evidencia (F2-S2, US-055).

A regra que estes testes guardam: uma afirmacao so e "evidence" se a citacao
existe, palavra por palavra, na fonte citada (um trecho S1, S2... ou a propria
descricao do PO). Citacao que nao confere vira premissa `[confirm]`, nunca
evidencia. A primeira parte roda sem banco; a ultima precisa de
TEST_DATABASE_URL (na CI, o container pgvector), com Voyage e modelo falsos.
"""

import json
import logging
import uuid
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app import user_story
from app.db import Database
from app.main import (
    app,
    get_ask_rate_limit,
    get_byok_rate_limit,
    get_daily_quota,
    get_document_upload_rate_limit,
    get_embedder,
    get_optional_database,
    get_provider,
    get_rag_min_similarity,
    get_rate_limit,
    get_workspace_create_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.rag import RetrievedChunk
from app.rate_limit import RateLimiter
from app.story_context import StoryContext, facts_text
from app.user_story import (
    CONFIRM_MARKER,
    EvidenceBase,
    UserStoryV3,
    generate_user_story,
    load_prompt,
    parse_user_story,
    schema_for,
    stream_user_story,
    verify_evidence,
)
from tests.voyage_fake import FakeVoyage, fake_embedder, topic_vector

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"
DESCRIPTION = (
    "Customers get locked out after a failed login and open support tickets to reset "
    "their password."
)
TICKETS_DOC = (
    "Support ticket analysis, Q3. 30% of tickets are about password reset. "
    "Most of them come after a failed login."
)
V3 = "user_story_v3"


def passage(text: str, title: str = "Ticket analysis") -> RetrievedChunk:
    return RetrievedChunk(uuid.uuid4(), uuid.uuid4(), title, 0, text, 0.8)


def fixture_story() -> UserStoryV3:
    story = parse_user_story(FIXTURE.read_text(encoding="utf-8"), V3)
    assert isinstance(story, UserStoryV3)
    return story


def with_claims(claims: list[dict], assumptions: list[str] | None = None) -> UserStoryV3:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["problem_and_evidence"] = claims
    if assumptions is not None:
        data["assumptions"] = assumptions
    return UserStoryV3.model_validate(data)


def base(*passages: str) -> EvidenceBase:
    return EvidenceBase(facts=DESCRIPTION, passages=[passage(p) for p in passages])


def evidence(source_id: str, quote: str, claim: str = "A claim") -> dict:
    return {
        "claim": claim,
        "kind": "evidence",
        "citation": {"source_id": source_id, "quote": quote},
    }


# --- schema ------------------------------------------------------------------


def test_v3_prompt_and_schema_go_together() -> None:
    prompt = load_prompt(V3)
    assert prompt.version == V3
    assert "problem_and_evidence" in prompt.text
    schema = schema_for(V3)
    assert list(schema["properties"])[:6] == [
        "title",
        "as_a",
        "i_want",
        "so_that",
        "problem_and_evidence",
        "assumptions",
    ]
    claim = schema["$defs"]["ProblemClaim"]
    assert claim["properties"]["kind"]["enum"] == ["evidence", "assumption"]
    # A API exige todo campo em `required`; o opcional e anulavel.
    assert claim["required"] == ["claim", "kind", "citation"]
    metric = schema["$defs"]["SuccessMetricV3"]
    assert "baseline" in metric["required"]


def test_v3_parses_and_marks_assumptions() -> None:
    story = fixture_story()
    assert story.success_metric.baseline == "30% of tickets (S1)"
    assert story.size_warning.split_suggestion == []
    assert all(a.startswith(CONFIRM_MARKER) for a in story.assumptions)


def test_split_suggestion_has_title_reason_and_description() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["size_warning"] = {
        "too_big": True,
        "reason": "It bundles payments and shipping.",
        "split_suggestion": [{"title": "Card payments", "reason": "Own provider."}],
    }
    with pytest.raises(user_story.InvalidUserStoryError):
        parse_user_story(json.dumps(data), V3)
    data["size_warning"]["split_suggestion"][0]["description"] = "Shop owners take cards."
    story = parse_user_story(json.dumps(data), V3)
    assert story.size_warning.split_suggestion[0].title == "Card payments"


def test_older_versions_keep_their_own_schema() -> None:
    # O v2.1 no ar nao ganha campo nenhum do v3.
    assert "problem_and_evidence" not in schema_for("user_story_v2_1")["properties"]


# --- conferencia da evidencia ------------------------------------------------


def test_verified_source_quote_stays_evidence() -> None:
    story = with_claims([evidence("S1", "30% of tickets are about password reset")])
    checked, check = verify_evidence(story, base(TICKETS_DOC))
    claim = checked.problem_and_evidence[0]
    assert claim.kind == "evidence"
    assert claim.citation is not None and claim.citation.source_id == "S1"
    assert (check.evidence, check.from_sources, check.downgraded) == (1, 1, 0)


def test_quote_not_in_the_source_becomes_an_assumption() -> None:
    story = with_claims(
        [evidence("S1", "45% of tickets are about password reset", "Most tickets are resets")],
        assumptions=[],
    )
    checked, check = verify_evidence(story, base(TICKETS_DOC))
    claim = checked.problem_and_evidence[0]
    assert claim.kind == "assumption"
    assert claim.citation is None
    assert claim.claim == "[confirm] Most tickets are resets"
    # Listada tambem nas premissas: a tela pede para confirmar.
    assert checked.assumptions == ["[confirm] Most tickets are resets"]
    assert check.downgraded == 1


def test_quote_from_another_source_does_not_count() -> None:
    story = with_claims([evidence("S2", "30% of tickets are about password reset")])
    checked, _ = verify_evidence(story, base(TICKETS_DOC, "Release notes. Dark mode."))
    assert checked.problem_and_evidence[0].kind == "assumption"


def test_unknown_source_id_becomes_an_assumption() -> None:
    story = with_claims([evidence("S7", "30% of tickets are about password reset")])
    checked, _ = verify_evidence(story, base(TICKETS_DOC))
    assert checked.problem_and_evidence[0].kind == "assumption"


def test_without_passages_a_source_citation_never_verifies() -> None:
    story = with_claims([evidence("S1", "30% of tickets are about password reset")])
    checked, _ = verify_evidence(story, EvidenceBase(facts=DESCRIPTION))
    assert checked.problem_and_evidence[0].kind == "assumption"


def test_description_quote_stays_evidence() -> None:
    story = with_claims([evidence("description", "open support tickets to reset their password")])
    checked, check = verify_evidence(story, base())
    assert checked.problem_and_evidence[0].kind == "evidence"
    assert (check.evidence, check.from_sources) == (1, 0)


def test_po_context_counts_as_description() -> None:
    context = StoryContext(known_facts="About 1,200 tickets per month.")
    facts = facts_text(DESCRIPTION, context)
    story = with_claims([evidence("Description", "1,200 tickets per month")])
    checked, _ = verify_evidence(story, EvidenceBase(facts=facts))
    assert checked.problem_and_evidence[0].citation.source_id == "description"


def test_paraphrase_of_the_description_is_not_evidence() -> None:
    story = with_claims([evidence("description", "customers cannot log in")])
    checked, _ = verify_evidence(story, base())
    assert checked.problem_and_evidence[0].kind == "assumption"


def test_spacing_case_of_id_and_typography_do_not_matter() -> None:
    doc = "Interviews: “Resetting is a nightmare” — said 7 of 12 users."
    story = with_claims([evidence(" s1 ", '"Resetting  is a nightmare"')])
    checked, _ = verify_evidence(story, base(doc))
    claim = checked.problem_and_evidence[0]
    assert claim.kind == "evidence" and claim.citation.source_id == "S1"


def test_empty_quote_never_verifies() -> None:
    story = with_claims([evidence("S1", "  ")])
    checked, _ = verify_evidence(story, base(TICKETS_DOC))
    assert checked.problem_and_evidence[0].kind == "assumption"


def test_evidence_without_citation_becomes_an_assumption() -> None:
    story = with_claims([{"claim": "Resets are common", "kind": "evidence", "citation": None}])
    checked, check = verify_evidence(story, base(TICKETS_DOC))
    assert checked.problem_and_evidence[0].kind == "assumption"
    assert check.downgraded == 1


def test_assumption_loses_any_citation_and_is_not_counted_as_downgraded() -> None:
    claim = {
        "claim": "[confirm] Customers churn",
        "kind": "assumption",
        "citation": {"source_id": "S1", "quote": "30% of tickets"},
    }
    checked, check = verify_evidence(with_claims([claim]), base(TICKETS_DOC))
    assert checked.problem_and_evidence[0].citation is None
    assert check.downgraded == 0 and check.assumptions == 1


def test_assumption_claims_are_not_repeated_in_assumptions() -> None:
    claim = {"claim": "Customers churn", "kind": "assumption", "citation": None}
    story = with_claims([claim], assumptions=["[confirm]   customers churn"])
    checked, _ = verify_evidence(story, base())
    assert checked.assumptions == ["[confirm] customers churn"]


def test_fixture_end_to_end() -> None:
    checked, check = verify_evidence(fixture_story(), base(TICKETS_DOC))
    kinds = [c.kind for c in checked.problem_and_evidence]
    # A 3a citacao ("resolved within an hour") nao esta no trecho.
    assert kinds == ["evidence", "evidence", "assumption", "assumption"]
    assert (check.evidence, check.from_sources, check.assumptions, check.downgraded) == (
        2,
        1,
        2,
        1,
    )
    assert "[confirm] Most of these tickets are resolved within an hour" in checked.assumptions
    assert "[confirm] Customers give up and churn while waiting" in checked.assumptions


# --- geracao -----------------------------------------------------------------


def completion(text: str) -> Completion:
    return Completion(
        text=text,
        model="claude-haiku-5-5",
        input_tokens=1500,
        output_tokens=900,
        latency_ms=6000,
        stop_reason="end_turn",
    )


@pytest.fixture
def v3_provider() -> AnthropicProvider:
    text = FIXTURE.read_text(encoding="utf-8")
    mock = create_autospec(AnthropicProvider, instance=True)
    mock.complete.return_value = completion(text)
    mock.stream.side_effect = lambda **_: iter([text[:50], text[50:], completion(text)])
    return mock


def test_generate_verifies_and_logs_counts_without_text(
    v3_provider: AnthropicProvider, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app"):
        generation = generate_user_story(
            "message", v3_provider, load_prompt(V3), evidence=base(TICKETS_DOC)
        )
    assert generation.evidence_check is not None
    assert generation.evidence_check.downgraded == 1
    assert generation.story.problem_and_evidence[2].kind == "assumption"
    line = next(r.getMessage() for r in caplog.records if "user_story evidence" in r.getMessage())
    assert "evidence=2 from_sources=1 assumption_claims=2 downgraded=1" in line
    assert "tickets" not in line


def test_without_evidence_base_only_the_message_can_be_cited(
    v3_provider: AnthropicProvider,
) -> None:
    generation = generate_user_story(DESCRIPTION, v3_provider, load_prompt(V3))
    kinds = [c.kind for c in generation.story.problem_and_evidence]
    assert kinds == ["assumption", "evidence", "assumption", "assumption"]


def test_stream_done_has_the_verified_story(v3_provider: AnthropicProvider) -> None:
    events = list(
        stream_user_story("message", v3_provider, load_prompt(V3), evidence=base(TICKETS_DOC))
    )
    done = events[-1]
    assert isinstance(done, user_story.CompletedUserStory)
    assert done.generation.story.problem_and_evidence[2].kind == "assumption"


def test_v2_1_generation_has_no_evidence_check() -> None:
    text = (Path(__file__).parent / "fixtures" / "user_story_v2_1_valid.json").read_text(
        encoding="utf-8"
    )
    mock = create_autospec(AnthropicProvider, instance=True)
    mock.complete.return_value = completion(text)
    generation = generate_user_story("message", mock, load_prompt("user_story_v2_1"))
    assert generation.evidence_check is None


# --- endpoint ----------------------------------------------------------------


@pytest.fixture
def use_v3(monkeypatch: pytest.MonkeyPatch) -> None:
    """O endpoint gera com o v3, qualquer que seja o prompt no ar."""
    monkeypatch.setattr(user_story, "load_prompt", lambda name=V3: load_prompt(name))


@pytest.fixture
def bare_client(v3_provider: AnthropicProvider, use_v3: None) -> Iterator[TestClient]:
    app.dependency_overrides[get_provider] = lambda: v3_provider
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(3, 3600)
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(20, 24 * 3600)
    app.dependency_overrides[get_optional_database] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_endpoint_returns_v3_fields(bare_client: TestClient) -> None:
    response = bare_client.post("/api/user-story", json={"description": DESCRIPTION})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success_metric"]["baseline"] == "30% of tickets (S1)"
    assert body["size_warning"]["split_suggestion"] == []
    # Sem fontes, so a citacao da descricao confere.
    assert [c["kind"] for c in body["problem_and_evidence"]] == [
        "assumption",
        "evidence",
        "assumption",
        "assumption",
    ]


def test_endpoint_cites_known_facts_from_the_po_context(
    bare_client: TestClient, v3_provider: AnthropicProvider
) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["problem_and_evidence"] = [evidence("description", "1,200 tickets per month")]
    v3_provider.complete.return_value = completion(json.dumps(data))
    body = {"description": DESCRIPTION, "context": {"known_facts": "About 1,200 tickets per month"}}
    response = bare_client.post("/api/user-story", json=body)
    assert response.json()["problem_and_evidence"][0]["kind"] == "evidence"


def test_stream_done_event_carries_the_verified_story(bare_client: TestClient) -> None:
    response = bare_client.post("/api/user-story/stream", json={"description": DESCRIPTION})
    done = [b for b in response.text.split("\n\n") if b.startswith("event: done")]
    payload = json.loads(done[0].split("data: ", 1)[1])
    assert payload["prompt_version"] == V3
    assert payload["story"]["problem_and_evidence"][0]["kind"] == "assumption"


# --- com banco: o Gherkin da US-055 ------------------------------------------


@pytest.fixture
def db_client(pg: Database, v3_provider: AnthropicProvider, use_v3: None) -> Iterator[TestClient]:
    voyage = FakeVoyage()
    voyage.embed = topic_vector
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_document_upload_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_ask_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_embedder] = lambda: fake_embedder(voyage)
    app.dependency_overrides[get_provider] = lambda: v3_provider
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(3, 3600)
    app.dependency_overrides[get_daily_quota] = lambda: RateLimiter(20, 24 * 3600)
    app.dependency_overrides[get_byok_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_rag_min_similarity] = lambda: 0.35
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_claim_with_a_source_cites_the_selected_document(db_client: TestClient) -> None:
    created = db_client.post("/api/workspaces").json()
    workspace_id = created["workspace_id"]
    token = {"X-Workspace-Token": created["workspace_token"]}
    added = db_client.post(
        f"/api/workspaces/{workspace_id}/documents",
        json={"title": "Ticket analysis", "text": TICKETS_DOC},
        headers=token,
    )
    assert added.status_code == 201, added.text

    body = {"description": DESCRIPTION, "sources": {"workspace_id": workspace_id}}
    response = db_client.post("/api/user-story/stream", json=body, headers=token)
    assert response.status_code == 200, response.text
    done = [b for b in response.text.split("\n\n") if b.startswith("event: done")]
    payload = json.loads(done[0].split("data: ", 1)[1])

    claims = payload["story"]["problem_and_evidence"]
    # Given a document stating "30% of tickets are about password reset"...
    assert claims[0]["kind"] == "evidence"
    assert claims[0]["citation"] == {
        "source_id": "S1",
        "quote": "30% of tickets are about password reset",
    }
    assert payload["sources"][0]["document_title"] == "Ticket analysis"
    # ...and what the document does not say is an assumption, never evidence.
    assert claims[2]["kind"] == "assumption"
    assert claims[2]["claim"].startswith(CONFIRM_MARKER)


def test_open_questions_never_carry_the_confirm_marker() -> None:
    """Revisao de 20/12: "[confirm] Quais bancos e formatos de CSV…" saiu como
    pergunta aberta. Pergunta nao e premissa: o parse tira o marcador."""
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["open_questions"] = [
        "[confirm] Quais bancos e formatos de CSV são suportados?",
        "[CONFIRM]  [confirm] Which channel sends the link?",
        "Who owns the refund policy?",
    ]
    story = UserStoryV3.model_validate(data)
    assert story.open_questions == [
        "Quais bancos e formatos de CSV são suportados?",
        "Which channel sends the link?",
        "Who owns the refund policy?",
    ]
    assert all(CONFIRM_MARKER not in q.lower() for q in story.open_questions)
    # As premissas continuam com o marcador.
    assert all(a.startswith(CONFIRM_MARKER) for a in story.assumptions)
