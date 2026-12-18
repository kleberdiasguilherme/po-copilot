"""O fluxo "Pacote de refinamento" sem banco (F7-S1, US-080): a ordem dos
passos, o que vai ao modelo da prioridade e o horizonte calculado no codigo."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import workflow
from app.prioritization import ItemInputs
from app.stories import StoredStory

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v3_valid.json"


def story() -> StoredStory:
    return StoredStory.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def values(reach: float, effort: float = 1) -> workflow.ApprovedValues:
    return workflow.ApprovedValues(reach=reach, impact=1, confidence=100, effort=effort)


def item(item_id: str, reach: float, status: str = "new") -> ItemInputs:
    return ItemInputs(item_id, item_id.upper(), status, reach, 1, 100, 1)


# --- Ordem dos passos ------------------------------------------------------------


@pytest.mark.parametrize(
    ("step", "stage", "allowed"),
    [
        ("story", "context", True),
        ("story", "story", True),  # gerar de novo
        ("priority", "context", False),  # a story ainda nao foi gerada
        ("priority", "story", True),
        ("horizon", "story", False),  # a story ainda nao foi aprovada
        ("horizon", "priority", True),
        ("finish", "priority", False),
        ("finish", "horizon", True),
        ("story", "priority", False),  # nao volta
    ],
)
def test_a_step_runs_only_after_the_previous_one_was_approved(
    step: str, stage: workflow.Stage, allowed: bool
) -> None:
    assert workflow.can_run(step, stage) is allowed


# --- Passo 3: a story aprovada e o que vai ao modelo -----------------------------


def test_the_priority_message_uses_the_approved_story() -> None:
    approved = story()
    approved.acceptance_criteria[0].then = ["the customer sees EDITED-THEN-ONE"]
    approved.acceptance_criteria[1].when = ["the customer types EDITED-WHEN-TWO"]
    ctx = workflow.suggest_context(
        approved,
        [{"document_title": "Support analysis", "text": "30% of tickets are about password"}],
    )
    assert "EDITED-THEN-ONE" in ctx.description
    assert "EDITED-WHEN-TWO" in ctx.description
    assert "the customer can set a new password" not in ctx.description
    assert ctx.description.startswith("As a customer locked out")
    assert "Assumptions (not confirmed):" in ctx.description
    assert [r.label for r in ctx.feedback_rows] == ["Document: Support analysis"]


def test_the_priority_message_is_clipped() -> None:
    long = story()
    long.assumptions = ["[confirm] " + "x" * 3000]
    assert len(workflow.story_text(long)) == workflow.MAX_SUGGEST_DESCRIPTION_CHARS


def test_approved_values_follow_the_backlog_scales() -> None:
    with pytest.raises(ValidationError):
        workflow.ApprovedValues(reach=10, impact=1.5, confidence=50, effort=1)
    with pytest.raises(ValidationError):
        workflow.ApprovedValues(reach=10, impact=1, confidence=50, effort=0)
    with pytest.raises(ValidationError):
        workflow.ApprovedValues(reach=10, impact=1, confidence=120, effort=1)


def test_an_oversized_story_is_refused() -> None:
    big = story().model_dump()
    big["definition_of_done"] = ["x" * 40_000]
    with pytest.raises(ValidationError):
        workflow.PriorityStepRequest.model_validate({"story": big})


# --- Passo 4: o horizonte, no codigo ---------------------------------------------


def test_only_ranked_item_goes_to_now() -> None:
    s = workflow.suggest_horizon(values(100), "New", [])
    assert (s.horizon, s.position, s.ranked) == ("now", 1, 1)
    assert "only ranked item" in s.reason


def test_scoring_at_least_the_weakest_now_item_goes_to_now() -> None:
    existing = [(item("a", 500), "now"), (item("b", 300), "now"), (item("c", 100), "next")]
    s = workflow.suggest_horizon(values(300), "New", existing)
    assert s.horizon == "now"
    assert "“B”, the lowest-scoring item in Now (300)" in s.reason
    assert s.reason.startswith("By RICE it would rank #")


def test_below_now_but_above_the_weakest_next_goes_to_next() -> None:
    existing = [(item("a", 500), "now"), (item("c", 100), "next")]
    s = workflow.suggest_horizon(values(200), "New", existing)
    assert s.horizon == "next"
    assert (s.position, s.ranked) == (2, 3)


def test_below_every_planned_item_goes_to_later() -> None:
    existing = [(item("a", 500), "now"), (item("c", 100), "next")]
    s = workflow.suggest_horizon(values(50), "New", existing)
    assert s.horizon == "later"
    assert "below every item already in Now and Next" in s.reason


def test_without_a_roadmap_the_ranking_thirds_decide() -> None:
    existing = [(item(x, r), None) for x, r in [("a", 600), ("b", 500), ("c", 400), ("d", 300)]]
    assert workflow.suggest_horizon(values(700), "New", existing).horizon == "now"
    assert workflow.suggest_horizon(values(450), "New", existing).horizon == "next"
    assert workflow.suggest_horizon(values(100), "New", existing).horizon == "later"


def test_closed_and_unscored_items_do_not_count() -> None:
    existing = [
        (item("a", 900, status="done"), "now"),
        (ItemInputs("b", "B", reach=100), "now"),  # sem as outras entradas
    ]
    s = workflow.suggest_horizon(values(10), "New", existing)
    assert (s.horizon, s.ranked) == ("now", 1)
