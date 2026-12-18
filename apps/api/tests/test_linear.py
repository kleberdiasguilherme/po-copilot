"""O cliente do Linear e a issue montada, sem rede e sem banco (F7-S3, US-081).

O Linear e simulado com httpx.MockTransport: cada teste ve as requisicoes que
teriam saido, com o cabecalho e o corpo GraphQL.
"""

import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import linear
from app.log_redaction import install_key_redaction, redact

TOKEN = "lin_api_test123"
FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"
SOURCES = [
    {"chunk_id": "c1", "document_title": "Support ticket analysis", "text": "..."},
]


def story() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class FakeLinear:
    """Responde como o Linear, pelo nome da operacao GraphQL."""

    def __init__(self, labels: list[dict[str, Any]] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.labels = labels if labels is not None else []
        self.reply: dict[str, Any] = {}

    @staticmethod
    def operation(request: httpx.Request) -> str:
        return re.split(r"[\s(]", json.loads(request.content)["query"])[1]

    def operations(self) -> list[str]:
        return [self.operation(r) for r in self.requests]

    def body(self, index: int) -> dict[str, Any]:
        return json.loads(self.requests[index].content)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        name = self.operation(request)
        if name in self.reply:
            status, payload = self.reply[name]
            return httpx.Response(status, json=payload)
        if name == "Teams":
            data = {"teams": {"nodes": [{"id": "team-1", "key": "ENG", "name": "Engineering"}]}}
        elif name == "Team":
            data = {"team": {"id": "team-1", "key": "ENG", "name": "Engineering"}}
        elif name == "Labels":
            data = {"issueLabels": {"nodes": self.labels}}
        elif name == "LabelCreate":
            n = json.loads(request.content)["variables"]["input"]["name"]
            data = {
                "issueLabelCreate": {"success": True, "issueLabel": {"id": f"new-{n}", "name": n}}
            }
        elif name == "IssueCreate":
            data = {
                "issueCreate": {
                    "success": True,
                    "issue": {
                        "id": "issue-1",
                        "identifier": "ENG-42",
                        "url": "https://linear.app/test/issue/ENG-42",
                        "title": "t",
                    },
                }
            }
        else:
            raise AssertionError(name)
        return httpx.Response(200, json={"data": data})

    def client(self, key: str = TOKEN) -> linear.LinearClient:
        return linear.LinearClient(key, transport=httpx.MockTransport(self.handler))


# --- A issue montada ------------------------------------------------------------------


def test_draft_keeps_assumptions_with_confirm_citations_and_sources() -> None:
    s = story()
    s["assumptions"] = ["Reset links expire in [confirm] 30 minutes"]
    draft = linear.issue_draft(s, SOURCES)

    assert draft.title == s["title"]
    assert draft.labels == ("po-copilot", "user-story")
    assert "## Assumptions\n\n- [ ] Reset links expire in [confirm] 30 minutes" in draft.description
    assert '*[S1] Support ticket analysis*: "30% of tickets are about password reset"' in (
        draft.description
    )
    assert "*Your description*" in draft.description
    assert "**Sources**\n\n- [S1] Support ticket analysis\n- Your description" in draft.description
    assert "```gherkin\nScenario:" in draft.description
    assert "## Definition of done\n\n- [ ] " in draft.description
    assert draft.description.rstrip().endswith("*Created by PO Copilot after human approval.*")


def test_draft_uses_only_the_id_when_the_passage_is_missing() -> None:
    draft = linear.issue_draft(story(), [])
    assert "*[S1]*:" in draft.description


def test_draft_hash_changes_with_team_and_content() -> None:
    draft = linear.issue_draft(story(), SOURCES)
    other = linear.issue_draft({**story(), "title": "Another"}, SOURCES)
    assert linear.draft_hash(draft, "team-1") == linear.draft_hash(draft, "team-1")
    assert linear.draft_hash(draft, "team-1") != linear.draft_hash(draft, "team-2")
    assert linear.draft_hash(draft, "team-1") != linear.draft_hash(other, "team-1")


def test_key_format() -> None:
    assert linear.is_key_format(TOKEN)
    assert not linear.is_key_format("sk-ant-test-123")
    assert not linear.is_key_format("lin_api_")
    assert not linear.is_key_format("lin_api_abc def123")


# --- O cliente ------------------------------------------------------------------------


def test_teams_sends_the_raw_key_in_authorization() -> None:
    fake = FakeLinear()
    teams = fake.client().teams()
    assert teams == [linear.Team(id="team-1", key="ENG", name="Engineering")]
    request = fake.requests[0]
    assert str(request.url) == linear.LINEAR_API_URL
    assert request.headers["Authorization"] == TOKEN


def test_create_issue_reuses_existing_labels_and_creates_missing_in_the_team() -> None:
    fake = FakeLinear(
        labels=[
            {"id": "lbl-ws", "name": "PO-Copilot", "isGroup": False, "team": None},
            {"id": "lbl-other", "name": "user-story", "isGroup": False, "team": {"id": "team-9"}},
        ]
    )
    draft = linear.issue_draft(story(), SOURCES)
    issue = fake.client().create_issue("team-1", draft)

    assert issue.identifier == "ENG-42"
    assert issue.url == "https://linear.app/test/issue/ENG-42"
    assert issue.created_labels == ("user-story",)
    assert fake.operations() == ["Labels", "LabelCreate", "IssueCreate"]
    assert fake.body(1)["variables"]["input"] == {"name": "user-story", "teamId": "team-1"}
    sent = fake.body(2)["variables"]["input"]
    assert sent == {
        "teamId": "team-1",
        "title": draft.title,
        "description": draft.description,
        "labelIds": ["lbl-ws", "new-user-story"],
    }


@pytest.mark.parametrize(
    ("status", "payload", "kind"),
    [
        (401, {"errors": [{"message": "x"}]}, "invalid_token"),
        (
            400,
            {
                "errors": [
                    {
                        "message": "Authentication required, not authenticated",
                        "extensions": {"code": "AUTHENTICATION_ERROR"},
                    }
                ]
            },
            "invalid_token",
        ),
        (
            200,
            {"errors": [{"message": "Forbidden", "extensions": {"code": "FORBIDDEN"}}]},
            "forbidden",
        ),
        (
            200,
            {
                "errors": [
                    {"message": "Entity not found: Team", "extensions": {"code": "INVALID_INPUT"}}
                ]
            },
            "team_not_found",
        ),
        (
            400,
            {"errors": [{"message": "Rate limit exceeded", "extensions": {"code": "RATELIMITED"}}]},
            "rate_limited",
        ),
        (429, {}, "rate_limited"),
        (503, {}, "unavailable"),
        (200, {"errors": [{"message": "Something else"}]}, "rejected"),
        (200, {"data": None}, "rejected"),
    ],
)
def test_errors_are_classified_with_our_messages(
    status: int, payload: dict[str, Any], kind: str
) -> None:
    fake = FakeLinear()
    fake.reply["Team"] = (status, payload)
    with pytest.raises(linear.LinearError) as caught:
        fake.client().team("team-1")
    assert caught.value.kind == kind
    assert TOKEN not in caught.value.detail
    assert "Entity not found" not in caught.value.detail


def test_team_null_is_team_not_found() -> None:
    fake = FakeLinear()
    fake.reply["Team"] = (200, {"data": {"team": None}})
    with pytest.raises(linear.LinearError) as caught:
        fake.client().team("nope")
    assert caught.value.kind == "team_not_found"


def test_network_error_is_unavailable_and_hides_the_request() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot connect with {request.headers['Authorization']}")

    client = linear.LinearClient(TOKEN, transport=httpx.MockTransport(boom))
    with pytest.raises(linear.LinearError) as caught:
        client.teams()
    assert caught.value.kind == "unavailable"
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True
    assert TOKEN not in repr(client)


def test_failed_label_creation_creates_no_issue() -> None:
    fake = FakeLinear()
    fake.reply["LabelCreate"] = (200, {"data": {"issueLabelCreate": {"success": False}}})
    with pytest.raises(linear.LinearError):
        fake.client().create_issue("team-1", linear.issue_draft(story(), SOURCES))
    assert "IssueCreate" not in fake.operations()


# --- O token nunca no log ---------------------------------------------------------------


def test_linear_key_is_redacted_from_any_log_record(caplog: pytest.LogCaptureFixture) -> None:
    install_key_redaction()
    caplog.set_level(logging.INFO)
    log = logging.getLogger("app.test_linear")
    log.warning("key=%s", TOKEN)
    log.warning(f"inline {TOKEN}")
    try:
        raise RuntimeError(f"Linear said no to {TOKEN}")
    except RuntimeError:
        log.exception("failed")
    assert TOKEN not in caplog.text
    assert "lin_api_***" in caplog.text
    assert redact(f"a {TOKEN} b sk-ant-x1") == "a lin_api_*** b sk-ant-***"
