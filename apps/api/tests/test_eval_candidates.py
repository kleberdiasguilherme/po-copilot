"""F6-S4 (US-079): a "not useful" vote becomes a candidate eval case only with
the user's consent, anonymized, and never straight into the dataset.

The first part runs without a database. The second needs TEST_DATABASE_URL
(the pgvector container in CI), with the fake Voyage and model of test_ask.
"""

import json
import logging
import sys
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.eval_candidates import (
    NegativeVote,
    describe,
    list_negative_votes,
    propose_case,
    propose_cases,
)
from app.feedback_store import purge_expired_examples
from app.main import (
    app,
    get_database,
    get_feedback_rate_limit,
    get_optional_database,
    get_query_vote_rate_limit,
)
from app.personal_data import anonymize_personal_data, detect_personal_data
from app.rate_limit import RateLimiter
from tests.test_ask import (  # noqa: F401 (fixtures)
    REFUND_DOC,
    Fixtures,
    UnusableDatabase,
    add,
    ask,
    client,
    create,
    env,
)

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "apps" / "api" / "scripts"))

from collect_eval_candidates import write_candidates  # noqa: E402
from evals.cases import validate_case  # noqa: E402
from evals.context import load_context  # noqa: E402

GENERATION_ID = "0123456789abcdef0123456789abcdef"
DESCRIPTION = (
    "Customers email maria.souza@example.com or call +55 11 98765-4321 to reset a password."
)
CONTEXT = load_context()
ANONYMIZED = "Customers email [email] or call [phone] to reset a password."


def story_vote(**overrides: object) -> NegativeVote:
    fields: dict = {
        "source": "story",
        "vote_id": "7",
        "created_at": datetime(2026, 12, 17, tzinfo=UTC),
        "produced_by": "user_story_v3",
        "reasons": ["invented_requirement"],
        "consent": True,
        "text": DESCRIPTION,
    }
    fields.update(overrides)
    return NegativeVote(**fields)


# --- anonymization ------------------------------------------------------------


def test_anonymize_replaces_each_kind_with_its_label() -> None:
    text, found = anonymize_personal_data(
        "Mail ana@test.io, CPF 529.982.247-25, phone (11) 3456-7890, order 123456789."
    )
    assert text == "Mail [email], CPF [cpf], phone [phone], order 123456789."
    assert found == {"email": 1, "cpf": 1, "phone": 1}


def test_detector_still_counts_the_same_way() -> None:
    assert detect_personal_data(DESCRIPTION) == {"email": 1, "phone": 1}
    assert anonymize_personal_data("No personal data here.") == ("No personal data here.", {})


# --- candidates (pure) ----------------------------------------------------------


def test_vote_without_consent_is_not_proposed() -> None:
    # Gherkin US-079: "Only with consent".
    assert propose_case(story_vote(consent=False)) is None
    assert propose_cases([story_vote(consent=False), story_vote(source="rag", consent=False)]) == []


def test_consented_vote_is_proposed_anonymized_in_the_dataset_format() -> None:
    case = propose_case(story_vote())
    assert case is not None
    assert case["input"]["description"] == ANONYMIZED
    assert "maria" not in json.dumps(case)
    assert case["module"] == "story"
    assert case["expected"] == {"assumptions_required": True}
    assert case["tags"] == ["from-user-feedback", "invented_requirement", "anonymized"]
    assert case["origin"] == "user-feedback:story:7"
    assert "human" in case["note"]
    # Valid for the dataset as is: a human only has to review and move it.
    assert validate_case(case, CONTEXT) == []


def test_consented_rag_vote_uses_the_synthetic_documents() -> None:
    case = propose_case(
        story_vote(source="rag", vote_id=str(uuid.uuid4()), reasons=[], text="Who is the CEO?")
    )
    assert case is not None
    assert case["module"] == "rag"
    assert case["input"]["question"] == "Who is the CEO?"
    assert case["expected"] == {"not_found": True}
    assert validate_case(case, CONTEXT) == []


def test_empty_or_missing_text_is_not_proposed() -> None:
    assert propose_case(story_vote(text=None)) is None
    assert propose_case(story_vote(text="   ")) is None


def test_same_text_twice_is_proposed_once_and_ids_are_stable() -> None:
    cases = propose_cases([story_vote(), story_vote(vote_id="8")])
    assert len(cases) == 1
    assert propose_case(story_vote())["id"] == propose_case(story_vote())["id"]


def test_listing_line_never_has_the_text() -> None:
    line = describe(story_vote())
    assert "2026-12-17" in line and "invented_requirement" in line and "consented" in line
    assert "maria" not in line and "reset" not in line


def test_candidates_are_written_outside_the_dataset_without_duplicates(tmp_path: Path) -> None:
    cases = propose_cases([story_vote(), story_vote(source="rag", text="Who is the CEO?")])
    first = write_candidates(cases, tmp_path, date(2026, 12, 17))
    again = write_candidates(cases, tmp_path, date(2026, 12, 17))
    assert [p.name for p in first] == ["2026-12-17_rag.jsonl", "2026-12-17_story.jsonl"]
    assert again == []
    lines = (tmp_path / "2026-12-17_story.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1


# --- API without a database ---------------------------------------------------------


@pytest.fixture
def feedback_client() -> Iterator[TestClient]:
    app.dependency_overrides[get_feedback_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def feedback(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "generation_id": GENERATION_ID,
        "vote": "not_useful",
        "reasons": ["too_big"],
        "prompt_version": "user_story_v3",
    }
    body.update(overrides)
    return body


def test_consented_example_never_goes_to_the_log(
    feedback_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        response = feedback_client.post(
            "/api/feedback", json=feedback(allow_example_use=True, example_text=DESCRIPTION)
        )
    assert response.status_code == 204
    assert "reset a password" not in caplog.text and "maria" not in caplog.text
    (line,) = [r.getMessage() for r in caplog.records if r.name == "app.main"]
    logged = json.loads(line.removeprefix("feedback "))
    assert logged["example_consent"] is True
    assert logged["example_text_stored"] is True
    assert logged["example_personal_data"] == {"email": 1, "phone": 1}


@pytest.mark.parametrize(
    "overrides",
    [
        {"example_text": DESCRIPTION},
        {"allow_example_use": False, "example_text": DESCRIPTION},
        {"vote": "useful", "allow_example_use": True},
        {"allow_example_use": True, "example_text": "x" * 4001},
    ],
    ids=["text_without_consent", "text_with_consent_false", "consent_on_useful", "too_long"],
)
def test_example_needs_consent_on_a_not_useful_vote(
    feedback_client: TestClient, overrides: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        response = feedback_client.post("/api/feedback", json=feedback(**overrides))
    assert response.status_code == 422
    assert "reset a password" not in caplog.text


def test_rag_consent_only_on_a_not_useful_vote() -> None:
    app.dependency_overrides[get_database] = UnusableDatabase
    app.dependency_overrides[get_query_vote_rate_limit] = lambda: RateLimiter(100, 3600)
    try:
        response = TestClient(app).put(
            f"/api/workspaces/{uuid.uuid4()}/queries/{uuid.uuid4()}/vote",
            json={"vote": "useful", "allow_example_use": True},
            headers={"X-Workspace-Token": "t"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 422


# --- with a database -----------------------------------------------------------------


@pytest.fixture
def db_feedback_client(pg: Database) -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_feedback_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_story_votes_stored_with_and_without_consent(
    db_feedback_client: TestClient, pg: Database
) -> None:
    assert db_feedback_client.post("/api/feedback", json=feedback()).status_code == 204
    consented = feedback(allow_example_use=True, example_text=DESCRIPTION, reasons=["other"])
    assert db_feedback_client.post("/api/feedback", json=consented).status_code == 204
    useful = feedback(vote="useful", reasons=[])
    assert db_feedback_client.post("/api/feedback", json=useful).status_code == 204

    with pg.connect() as conn:
        stored = conn.execute(
            "SELECT example_consent, example_text FROM feedback ORDER BY id"
        ).fetchall()
        votes = list_negative_votes(conn)
    # Anonymized before it is stored.
    assert stored == [(False, None), (True, ANONYMIZED), (False, None)]
    assert [(v.source, v.consent, v.text) for v in votes] == [
        ("story", True, ANONYMIZED),
        ("story", False, None),
    ]
    [case] = propose_cases(votes)
    assert case["input"]["description"] == ANONYMIZED
    assert case["tags"] == ["from-user-feedback", "other"]


def test_example_text_is_purged_after_the_retention(
    db_feedback_client: TestClient, pg: Database
) -> None:
    consented = feedback(allow_example_use=True, example_text="Old example.")
    db_feedback_client.post("/api/feedback", json=consented)
    with pg.connect() as conn:
        conn.execute("UPDATE feedback SET created_at = now() - interval '31 days'")
        assert purge_expired_examples(conn) == 1
        row = conn.execute("SELECT vote, example_consent, example_text FROM feedback").fetchone()
    # The vote stays; only the text goes.
    assert row == ("not_useful", True, None)


def test_rag_consent_is_stored_and_a_new_vote_without_it_revokes_it(
    client: TestClient,  # noqa: F811
    env: Fixtures,  # noqa: F811
    pg: Database,
) -> None:
    app.dependency_overrides[get_query_vote_rate_limit] = lambda: RateLimiter(100, 3600)
    workspace_id, token = create(client)
    add(client, workspace_id, token, "Refund policy", REFUND_DOC)
    query_id = ask(client, workspace_id, token, question="Refund for mail ana@test.io?").json()[
        "query_id"
    ]
    url = f"/api/workspaces/{workspace_id}/queries/{query_id}/vote"

    body = {"vote": "not_useful", "allow_example_use": True}
    assert client.put(url, json=body, headers=token).status_code == 204
    with pg.connect() as conn:
        [vote] = list_negative_votes(conn)
    assert (vote.source, vote.consent) == ("rag", True)
    [case] = propose_cases([vote])
    assert case["input"]["question"] == "Refund for mail [email]?"

    assert client.put(url, json={"vote": "not_useful"}, headers=token).status_code == 204
    with pg.connect() as conn:
        [vote] = list_negative_votes(conn)
    assert (vote.consent, vote.text) == (False, None)
    assert propose_cases([vote]) == []
