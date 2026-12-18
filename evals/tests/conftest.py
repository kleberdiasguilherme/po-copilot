"""Shared fixtures for the eval checks' tests. No network, no API key."""

import copy
from typing import Any

import pytest

from evals.context import Context, load_context


@pytest.fixture(scope="session")
def ctx() -> Context:
    """The real synthetic fixtures of evals/fixtures/."""
    return load_context()


@pytest.fixture
def story() -> dict[str, Any]:
    """A valid v3 story that passes every check on the `story_case` below."""
    return copy.deepcopy(
        {
            "title": "Self-service password reset",
            "as_a": "customer locked out after a failed login",
            "i_want": "to reset my password myself",
            "so_that": "I get back in without waiting for an agent",
            "problem_and_evidence": [
                {
                    "claim": "30% of tickets are about password reset",
                    "kind": "evidence",
                    "citation": {
                        "source_id": "S1",
                        "quote": "30% of tickets are about password reset.",
                    },
                },
                {
                    "claim": "Customers open a ticket after a failed login",
                    "kind": "evidence",
                    "citation": {"source_id": "description", "quote": "open support tickets"},
                },
                {
                    "claim": "[confirm] Customers have a verified email",
                    "kind": "assumption",
                    "citation": None,
                },
            ],
            "assumptions": [
                "[confirm] Customers have a verified email",
                "[confirm] The reset link expires after 1 hour",
            ],
            "acceptance_criteria": [
                {
                    "scenario": f"Scenario {n}",
                    "given": ["a locked-out customer"],
                    "when": ["they ask for a reset"],
                    "then": ["they get a reset link"],
                }
                for n in range(3)
            ],
            "definition_of_done": ["The reset flow is tested end to end"],
            "edge_cases": ["The customer asks for two links in a row"],
            "open_questions": ["Which channel sends the link?"],
            "out_of_scope": ["Changing the login page"],
            "success_metric": {
                "metric": "Password-reset tickets drop by [confirm] 50% within [confirm] 8 weeks",
                "how_to_measure": "Count tickets tagged password reset per week",
                "baseline": "30% of tickets",
            },
            "size_warning": {"too_big": False, "reason": "", "split_suggestion": []},
        }
    )


@pytest.fixture
def story_case() -> dict[str, Any]:
    return {
        "id": "t-story",
        "module": "story",
        "input": {
            "description": "Customers get locked out after a failed login and open support "
            "tickets to reset their password.",
            "documents": ["support-ticket-analysis.md"],
            "context": None,
        },
        "expected": {"assumptions_required": True, "too_big": False, "min_evidence": 1},
        "tags": ["test"],
        "difficulty": "easy",
    }
