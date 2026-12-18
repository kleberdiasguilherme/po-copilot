"""The /metrics panel (F8-S1, US-084): aggregates only, from our own database.

Gherkin (US-084, "Custo, qualidade e valor juntos"): cost per generation,
latency p95, error rate and useful-vote rate come from GET /api/metrics, with
a projection of how many days the demo credit lasts. The last eval score is on
the same page, read from evals/history.csv at build time (apps/web).
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import metrics
from app.db import Database
from app.main import (
    MetricsCache,
    app,
    get_credit_settings,
    get_metrics_cache,
    get_optional_database,
)

CREDIT = metrics.CreditSettings(balance_usd=4.00, as_of=date(2026, 12, 1))
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


# --- projecao (pura) ---------------------------------------------------------


def test_projection_divides_what_is_left_by_the_last_7_days_pace() -> None:
    p = metrics.projection(
        today_usd=0.01,
        month_usd=0.30,
        since_balance_usd=0.50,
        last_days_usd=0.07,
        first_event=NOW - timedelta(days=30),
        credit=CREDIT,
        now=NOW,
    )

    assert p["remaining_usd"] == pytest.approx(3.50)
    assert p["per_day_usd"] == pytest.approx(0.01)
    assert p["days_left"] == pytest.approx(350.0)
    assert p["pace_days"] == 7.0


def test_a_young_table_uses_the_days_it_has_but_at_least_one() -> None:
    two_days = metrics.projection(
        today_usd=0,
        month_usd=0,
        since_balance_usd=0,
        last_days_usd=0.04,
        first_event=NOW - timedelta(days=2),
        credit=CREDIT,
        now=NOW,
    )
    one_hour = metrics.projection(
        today_usd=0,
        month_usd=0,
        since_balance_usd=0,
        last_days_usd=0.04,
        first_event=NOW - timedelta(hours=1),
        credit=CREDIT,
        now=NOW,
    )

    assert two_days["per_day_usd"] == pytest.approx(0.02)
    assert one_hour["per_day_usd"] == pytest.approx(0.04)


def test_no_demo_spend_means_no_projection_and_never_a_negative_balance() -> None:
    idle = metrics.projection(
        today_usd=0,
        month_usd=0,
        since_balance_usd=0,
        last_days_usd=0,
        first_event=None,
        credit=CREDIT,
        now=NOW,
    )
    overspent = metrics.projection(
        today_usd=0,
        month_usd=0,
        since_balance_usd=9.0,
        last_days_usd=0.1,
        first_event=NOW - timedelta(days=10),
        credit=CREDIT,
        now=NOW,
    )

    assert idle["days_left"] is None
    assert overspent["remaining_usd"] == 0.0 and overspent["days_left"] == 0.0


def test_without_a_database_the_panel_answers_503() -> None:
    app.dependency_overrides[get_metrics_cache] = MetricsCache
    try:
        response = TestClient(app).get("/api/metrics")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503


# --- com banco ---------------------------------------------------------------


@pytest.fixture
def api(pg: Database) -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_metrics_cache] = MetricsCache
    app.dependency_overrides[get_credit_settings] = lambda: metrics.CreditSettings(
        balance_usd=4.00, as_of=datetime.now(UTC).date() - timedelta(days=60)
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def add_event(
    pg: Database,
    *,
    module: str = "story",
    mode: str = "demo",
    cost: float | None = 0.001,
    latency: int = 4000,
    first_token: int | None = None,
    error: str | None = None,
    stop: str | None = "end_turn",
    request: str | None = None,
    ago: timedelta = timedelta(hours=1),
) -> str:
    request = request or uuid.uuid4().hex
    with pg.connect() as conn:
        conn.execute(
            "INSERT INTO usage_events (request_id, module, mode, model, input_tokens,"
            " output_tokens, estimated_cost_usd, latency_ms, first_token_ms, stop_reason,"
            " error_kind, created_at)"
            " VALUES (%s, %s, %s, 'claude-haiku-5-5', 1000, 400, %s, %s, %s, %s, %s, now() - %s)",
            (request, module, mode, cost, latency, first_token, stop, error, ago),
        )
    return request


def seed(pg: Database) -> None:
    # Story, demo: 4 good generations (1, 2, 3, 10 s) and 1 that failed.
    for latency in (1000, 2000, 3000, 10000):
        add_event(pg, latency=latency, first_token=500)
    add_event(pg, cost=None, latency=200, error="rate_limit", stop=None)
    # Story, the visitor's key: never counts in the demo credit.
    add_event(pg, mode="byok", cost=0.02)
    # Feedback themes: one generation made of 3 calls of 1 s each.
    themes = uuid.uuid4().hex
    for _ in range(3):
        add_event(pg, module="feedback", latency=1000, request=themes)
    # A truncated call: a success for the provider, an error kind for the panel.
    add_event(pg, module="backlog", stop="max_tokens")
    # Older than the 30-day window: not in the module rows.
    add_event(pg, latency=999999, ago=timedelta(days=40))
    with pg.connect() as conn:
        conn.execute(
            "INSERT INTO feedback (generation_id, prompt_version, vote) VALUES"
            " (%s, 'user_story_v3', 'useful'), (%s, 'user_story_v3', 'useful'),"
            " (%s, 'user_story_v3', 'not_useful')",
            (uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex),
        )
        ws = uuid.uuid4()
        conn.execute(
            "INSERT INTO workspaces (id, token_hash, created_at, last_used_at)"
            " VALUES (%s, %s, now() - interval '3 days', now())",
            (ws, "0" * 64),
        )
        conn.execute(
            "INSERT INTO workspaces (id, token_hash) VALUES (%s, %s)", (uuid.uuid4(), "1" * 64)
        )
        conn.execute(
            "INSERT INTO rag_queries (id, workspace_id, question, not_found, citations_removed,"
            " model, vote) VALUES"
            " (%s, %s, 'What is the refund window?', false, 1, 'claude-haiku-5-5', 'useful'),"
            " (%s, %s, 'Who is the CEO?', true, 0, NULL, NULL)",
            (uuid.uuid4(), ws, uuid.uuid4(), ws),
        )


def module(body: dict, name: str, mode: str = "demo") -> dict:
    return next(m for m in body["modules"] if m["module"] == name and m["mode"] == mode)


def test_cost_latency_errors_votes_and_projection_on_one_response(
    api: TestClient, pg: Database
) -> None:
    seed(pg)

    response = api.get("/api/metrics")

    assert response.status_code == 200
    body = response.json()
    story = module(body, "story")
    assert story["generations"] == 5
    assert story["cost_per_generation_usd"] == pytest.approx(0.001)
    assert story["latency_p50_ms"] == pytest.approx(2500)
    assert story["latency_p95_ms"] == pytest.approx(8950)  # not the 40-day-old row
    assert story["first_token_p50_ms"] == pytest.approx(500)
    assert story["error_rate"] == pytest.approx(0.2)
    assert module(body, "story", "byok")["cost_usd"] == pytest.approx(0.02)
    # One themes generation is 3 calls: 1 generation, 3 s.
    feedback = module(body, "feedback")
    assert feedback["generations"] == 1 and feedback["latency_p50_ms"] == pytest.approx(3000)

    errors = {(e["module"], e["kind"]): e["calls"] for e in body["errors"]}
    assert errors == {("story", "rate_limit"): 1, ("backlog", "truncated"): 1}

    credit = body["demo_credit"]
    # Demo only: 4 + 3 + 1 calls at US$0.001 in the window, + the old one.
    assert credit["month_usd"] >= credit["today_usd"] > 0
    assert credit["spent_since_balance_usd"] == pytest.approx(0.009)
    assert credit["remaining_usd"] == pytest.approx(4.00 - 0.009)
    assert credit["days_left"] is not None and credit["days_left"] > 0

    votes = {v["module"]: v for v in body["votes"]}
    assert votes["story"]["votes"] == 3
    assert votes["story"]["useful_rate"] == pytest.approx(2 / 3)
    assert votes["rag"]["useful_rate"] == pytest.approx(1.0)

    assert body["rag"]["questions"] == 2
    assert body["rag"]["not_found_rate"] == pytest.approx(0.5)
    assert body["rag"]["citations_removed"] == 1

    adoption = body["adoption"]
    assert len(adoption["generations_per_day"]) == metrics.ADOPTION_DAYS
    assert adoption["active_workspaces_7d"] == 2
    assert adoption["returning_workspaces_7d"] == 1
    assert adoption["returning_rate"] == pytest.approx(0.5)

    assert body["demo_model"] == "claude-haiku-5-5"
    assert {p["model"] for p in body["prices"]} >= {"claude-haiku-5-5"}


def test_the_panel_never_returns_text_or_ids(api: TestClient, pg: Database) -> None:
    seed(pg)

    text = json.dumps(api.get("/api/metrics").json())

    assert "refund" not in text and "CEO" not in text
    with pg.connect() as conn:
        ids = [str(r[0]) for r in conn.execute("SELECT id FROM workspaces").fetchall()]
        requests = [r[0] for r in conn.execute("SELECT request_id FROM usage_events").fetchall()]
    assert not any(i in text for i in ids + requests)


def test_an_empty_database_gives_zeros_not_errors(api: TestClient) -> None:
    body = api.get("/api/metrics").json()

    assert body["modules"] == [] and body["errors"] == []
    assert body["demo_credit"]["days_left"] is None
    assert body["rag"]["not_found_rate"] is None
    assert all(v["useful_rate"] is None for v in body["votes"])
    assert body["adoption"]["returning_rate"] is None


def test_the_panel_is_cached_for_a_minute(pg: Database) -> None:
    cache = MetricsCache(ttl_seconds=60)
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_metrics_cache] = lambda: cache
    try:
        client = TestClient(app)
        first = client.get("/api/metrics").json()
        add_event(pg)
        second = client.get("/api/metrics").json()
    finally:
        app.dependency_overrides.clear()

    assert first == second
    assert first["modules"] == []
