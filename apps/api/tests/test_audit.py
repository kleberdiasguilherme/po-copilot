"""O log de auditoria sem banco (F7-S2, US-082): quem aprovou, o antes e o
depois das secoes editadas, e a regra de aprovacao."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app import audit, workflow

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"


def story() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_approver_defaults_to_the_anonymous_workspace_and_normalizes_spaces() -> None:
    assert audit.approver_name(None) == audit.DEFAULT_APPROVER
    assert audit.approver_name("   ") == audit.DEFAULT_APPROVER
    assert audit.approver_name("  Ana   Lima ") == "Ana Lima"
    assert len(audit.approver_name("x" * 200)) == audit.MAX_APPROVER_CHARS


def test_approval_needs_an_approver_and_other_events_cannot_have_one() -> None:
    conn = MagicMock()
    ids = {"workspace_id": MagicMock(), "run_id": MagicMock()}
    with pytest.raises(ValueError, match="needs an approver"):
        audit.record(conn, step="story", action="edited", **ids)
    with pytest.raises(ValueError, match="cannot have an approver"):
        audit.record(conn, step="story", action="generated", approver="Ana", **ids)
    conn.execute.assert_not_called()


def test_story_changes_show_before_and_after_of_the_edited_sections_only() -> None:
    generated = story()
    approved = json.loads(json.dumps(generated))
    approved["acceptance_criteria"][0]["then"] = ["the customer sees EDITED"]
    approved["title"] = "A new title"

    changes = audit.story_changes(
        generated, approved, ["story", "acceptance_criteria", "assumptions"]
    )

    # "assumptions" was marked but did not change: it is left out.
    assert [c["section"] for c in changes] == ["story", "acceptance_criteria"]
    story_change, criteria_change = changes
    assert story_change["before"].startswith(generated["title"])
    assert story_change["after"].startswith("A new title")
    assert "Then the customer sees EDITED" in criteria_change["after"]
    assert "EDITED" not in criteria_change["before"]
    assert criteria_change["before"].startswith("Scenario: ")


def test_section_text_renders_lists_and_the_metric() -> None:
    s = story()
    assert audit.section_text({"assumptions": ["a", "b"]}, "assumptions") == "- a\n- b"
    metric = audit.section_text(s, "success_metric")
    assert metric and ":" in metric


def test_field_changes_pair_the_suggested_and_the_approved_value() -> None:
    assert audit.field_changes(
        {"reach": 800, "effort": None},
        {"reach": 500, "effort": 3},
        [
            "reach",
            "effort",
        ],
    ) == {
        "reach": {"suggested": 800, "approved": 500},
        "effort": {"suggested": None, "approved": 3},
    }


def test_approved_by_is_optional_and_capped_on_every_approval_body() -> None:
    assert workflow.StoryStepRequest().approved_by is None
    assert workflow.FinishRequest(horizon=None, approved_by="Ana").approved_by == "Ana"
    with pytest.raises(ValidationError):
        workflow.FinishRequest(horizon="now", approved_by="x" * (audit.MAX_APPROVER_CHARS + 1))
