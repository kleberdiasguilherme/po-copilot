"""The eval runner calls the app's own path (F6-S2, US-076).

`evals/app_runners.py` is the only part of `python -m evals.generate` that
imports the app. Here it runs with a fake provider and a fake embedder: no
Anthropic or Voyage call, no key. What it writes must be what
`python -m evals.check` reads, so the checks run on it too.
"""

import json
import sys
from pathlib import Path
from typing import Any

from app.providers.anthropic_provider import PRICES_PER_MILLION_USD, Completion

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from evals import app_runners, generate  # noqa: E402
from evals.cases import load_cases  # noqa: E402
from evals.checks import run_checks  # noqa: E402
from evals.context import load_context  # noqa: E402

RECORDED = REPO / "docs" / "evals" / "2026-12-story-v3-evidence" / "e01-password-reset.v3.json"


class FakeEmbedding:
    def __init__(self, vectors: list[list[float]]):
        self.vectors = vectors
        self.tokens = 10 * len(vectors)


class FakeEmbedder:
    """Texts about the free trial or passwords point one way, a question about
    the CEO a third way (close to nothing), everything else another."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    @staticmethod
    def _vector(text: str) -> list[float]:
        t = text.lower()
        if "ceo" in t:
            return [0.0, 0.0, 1.0]
        if "trial" in t or "password" in t:
            return [1.0, 0.1, 0.0]
        return [0.1, 1.0, 0.0]

    def embed(self, texts: list[str], input_type: str) -> FakeEmbedding:
        self.calls.append(input_type)
        return FakeEmbedding([self._vector(t) for t in texts])


class FakeProvider:
    def __init__(self, text: str):
        self.text = text
        self.messages: list[str] = []

    def _completion(self) -> Completion:
        return Completion(self.text, "claude-haiku-5-5", 4000, 1200, 900, "end_turn", 300)

    def stream(self, system: str, messages: list, **kwargs: Any):
        self.messages.append(messages[0]["content"])
        yield self.text
        yield self._completion()

    def complete(self, system: str, messages: list, **kwargs: Any) -> Completion:
        self.messages.append(messages[0]["content"])
        return self._completion()


def _case(module: str, case_id: str) -> dict[str, Any]:
    return next(c for c in load_cases(module) if c["id"] == case_id)


def test_eval_prices_are_the_app_prices() -> None:
    assert generate.PRICES_PER_MILLION_USD == PRICES_PER_MILLION_USD


def test_story_runner_records_what_the_checks_read() -> None:
    story = json.loads(RECORDED.read_text(encoding="utf-8"))["output"]
    case = _case("story", "e01-password-reset")
    provider = FakeProvider(json.dumps(story))
    embedder = FakeEmbedder()
    runner, info, corpus = app_runners.make_runner(
        "story", "claude-haiku-5-5", "user_story_v3", [case],
        provider=provider, embedder_factory=lambda: embedder,  # type: ignore[arg-type]
    )  # fmt: skip
    record = runner(case)

    assert record["sources"] == {"S1": "support-ticket-analysis.md"}
    assert record["retrieval"][0]["sent"] is True
    assert "<sources>" in provider.messages[0]
    assert record["cost_usd"] == round((4000 * 0.10 + 1200 * 0.50) / 1e6, 6)
    assert record["first_token_ms"] == 300
    assert record["output"] == story
    assert record["evidence_check"]["from_sources"] >= 1
    assert info["thinking"] == "disabled" and corpus.voyage_tokens > 0
    results = {r.check: r for r in run_checks("story", case, {"case_id": case["id"], **record},
                                              load_context())}  # fmt: skip
    assert results["schema_valid"].passed is True
    assert results["citations_exist"].passed is True


def test_voyage_gets_two_requests_for_the_whole_run() -> None:
    """Free tier: a few requests per minute. Documents in one call, every
    query in another, whatever the number of cases."""
    story = json.loads(RECORDED.read_text(encoding="utf-8"))["output"]
    cases = [c for c in load_cases("story") if c["input"]["documents"]]
    embedder = FakeEmbedder()
    runner, _, _ = app_runners.make_runner(
        "story", "claude-haiku-5-5", "user_story_v3", cases,
        provider=FakeProvider(json.dumps(story)), embedder_factory=lambda: embedder,  # type: ignore[arg-type]
    )  # fmt: skip
    for case in cases:
        runner(case)
    assert len(cases) >= 5 and embedder.calls == ["document", "query"]


def test_story_without_documents_never_calls_voyage() -> None:
    story = json.loads(RECORDED.read_text(encoding="utf-8"))["output"]
    case = _case("story", "s01-sales-report")

    def no_voyage() -> FakeEmbedder:
        raise AssertionError("no documents: Voyage must not be called")

    runner, _, corpus = app_runners.make_runner(
        "story", "claude-haiku-5-5", "user_story_v3", [case],
        provider=FakeProvider(json.dumps(story)), embedder_factory=no_voyage,  # type: ignore[arg-type]
    )  # fmt: skip
    record = runner(case)
    assert record["sources"] == {} and "retrieval" not in record
    assert corpus.voyage_tokens == 0


def test_story_cut_by_max_tokens_is_an_error_with_the_raw_text() -> None:
    case = _case("story", "s01-sales-report")
    provider = FakeProvider('{"title": "half')
    provider._completion = lambda: Completion(  # type: ignore[method-assign]
        '{"title": "half', "claude-haiku-5-5", 100, 3000, 900, "max_tokens", 300
    )
    runner, _, _ = app_runners.make_runner(
        "story", "claude-haiku-5-5", "user_story_v3", [case],
        provider=provider, embedder_factory=FakeEmbedder,  # type: ignore[arg-type]
    )  # fmt: skip
    record = runner(case)
    assert record["error"] == "stop_reason=max_tokens" and "output" not in record
    assert record["output_raw"] == '{"title": "half'


def test_rag_runner_answers_and_not_found() -> None:
    answer = {
        "answer": "The free trial lasts 14 days.",
        "citations": [{"source_id": "S1", "quote": "a free trial of 14 days"}],
        "confidence": {"level": "high", "reason": "S1 states it."},
        "conflicts": [],
        "not_found": False,
    }
    case = _case("rag", "in-01-trial-length")
    runner, _, _ = app_runners.make_runner(
        "rag", "claude-haiku-5-5", "rag_answer_v1", [case],
        provider=FakeProvider(json.dumps(answer)), embedder_factory=FakeEmbedder,  # type: ignore[arg-type]
    )  # fmt: skip
    record = runner(case)
    assert record["output"]["not_found"] is False
    assert record["output"]["citations"] == [
        {"document": "subscription-policy.md", "quote": "a free trial of 14 days"}
    ]
    results = {r.check: r.passed for r in run_checks("rag", case, {"case_id": case["id"], **record},
                                                     load_context())}  # fmt: skip
    assert results["schema_valid"] and results["not_found_correct"]
    assert results["citations_exist"] and results["facts_present"]

    # A question no passage is close to: "not found" without calling the model.
    off = {**case, "id": "x", "input": {**case["input"], "question": "Who is the CEO?"}}
    provider = FakeProvider("{}")
    runner, _, _ = app_runners.make_runner(
        "rag", "claude-haiku-5-5", "rag_answer_v1", [off],
        provider=provider, embedder_factory=FakeEmbedder,  # type: ignore[arg-type]
    )  # fmt: skip
    record = runner(off)
    assert record["output"]["not_found"] is True and record["model_called"] is False
    assert provider.messages == []
