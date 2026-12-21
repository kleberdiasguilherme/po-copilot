"""The pilot (F9-S1, US-090 and US-091): invite codes with their own quota and a
cost cap, the two forms, and per-pilot numbers exported without user text.

The provider is the real AnthropicProvider with a fake SDK client, so a test
can tell that a refused request made no paid call.
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import pilot
from app.db import Database
from app.main import (
    app,
    get_byok_rate_limit,
    get_daily_quota,
    get_optional_database,
    get_pilot_rate_limit,
    get_provider,
    get_rate_limit,
    get_story_save_rate_limit,
    get_workspace_create_rate_limit,
)
from app.providers.anthropic_provider import AnthropicProvider
from app.rate_limit import RateLimiter

FIXTURE = Path(__file__).parent / "fixtures" / "user_story_valid.json"
DESCRIPTION = "Pilot users cannot export the report of their synthetic project Heron."


def fake_client() -> MagicMock:
    text = FIXTURE.read_text(encoding="utf-8")
    client = MagicMock()
    client.messages.create.return_value = SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        model="claude-haiku-5-5",
        usage=SimpleNamespace(input_tokens=1000, output_tokens=400),
        stop_reason="end_turn",
    )
    return client


# --- without a database ------------------------------------------------------


def test_codes_look_alike_and_are_normalized() -> None:
    code = pilot.new_code()
    assert pilot.CODE_PATTERN.match(code)
    assert pilot.normalize_code(f"  {code.lower()} ") == code
    assert pilot.normalize_code("PC-1234") is None
    assert pilot.normalize_code(None) is None
    assert pilot.hash_code(code) != code and len(pilot.hash_code(code)) == 64


INVITE = pilot.Invite(uuid.uuid4(), "pilot-1", 30, 0.40, datetime.now(UTC), datetime.now(UTC))


@pytest.mark.parametrize(
    ("spend", "expected"),
    [
        (pilot.Spend(0, 0.0, 0.0), None),
        (pilot.Spend(29, 0.10, 0.50), None),
        (pilot.Spend(30, 0.10, 0.50), "daily_quota"),
        # Near the cap is already the cap: the margin covers the worst request.
        (pilot.Spend(0, 0.39, 0.50), "invite_cap"),
        (pilot.Spend(0, 0.10, 1.99), "total_cap"),
        # The budget wins over the quota: "come back tomorrow" would be wrong.
        (pilot.Spend(30, 0.10, 2.00), "total_cap"),
    ],
)
def test_refusal(spend: pilot.Spend, expected: str | None) -> None:
    assert pilot.refusal(INVITE, spend, total_cap=2.0, margin=0.02) == expected


def test_exit_form_keeps_a_name_only_with_permission() -> None:
    kept = pilot.ExitForm(
        would_use_again="yes", quote_permission="with_name", quote_name="Pat Example"
    )
    dropped = pilot.ExitForm(
        would_use_again="yes", quote_permission="anonymous", quote_name="Pat Example"
    )

    assert kept.quote_name == "Pat Example"
    assert dropped.quote_name is None
    with pytest.raises(ValueError):
        pilot.ExitForm(would_use_again="no", quote_permission="with_name")
    with pytest.raises(ValueError):
        pilot.ExitForm(would_use_again="no", quote_permission="no", rating_story=6)


def test_entry_form_has_no_free_text() -> None:
    with pytest.raises(ValueError):
        pilot.EntryForm(
            role="product_owner",
            team_size="4-8",
            minutes_per_story_before=45,
            tool="jira",
            notes="anything",  # type: ignore[call-arg]
        )


def test_a_note_outside_a_pilot_request_is_ignored() -> None:
    pilot.note("decision", "backlog")
    assert pilot.current_code() is None


@pytest.fixture
def no_db_api() -> Iterator[TestClient]:
    app.dependency_overrides[get_optional_database] = lambda: None
    app.dependency_overrides[get_provider] = lambda: AnthropicProvider(client=fake_client())
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_an_invite_code_without_a_database_never_reaches_the_model(
    no_db_api: TestClient,
) -> None:
    response = no_db_api.post(
        "/api/user-story",
        json={"description": DESCRIPTION},
        headers={"X-Invite-Code": "PC-ABCD-EFGH"},
    )
    assert response.status_code == 503


# --- with a database ---------------------------------------------------------


@pytest.fixture
def client_mock() -> MagicMock:
    return fake_client()


@pytest.fixture
def api(pg: Database, client_mock: MagicMock) -> Iterator[TestClient]:
    server = AnthropicProvider(client=client_mock)
    app.dependency_overrides[get_optional_database] = lambda: pg
    app.dependency_overrides[get_provider] = lambda: server
    app.dependency_overrides[get_rate_limit] = lambda: RateLimiter(100, 3600)
    # The demo quota is 1: a pilot generation must not use it.
    demo_quota = RateLimiter(1, 3600)
    app.dependency_overrides[get_daily_quota] = lambda: demo_quota
    app.dependency_overrides[get_byok_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_pilot_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_workspace_create_rate_limit] = lambda: RateLimiter(100, 3600)
    app.dependency_overrides[get_story_save_rate_limit] = lambda: RateLimiter(100, 3600)
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_invite(pg: Database, **kwargs: object) -> tuple[pilot.Invite, str]:
    params = {"label": "pilot-1", "daily_quota": 3, "cost_cap_usd": 0.40, "valid_days": 21}
    params.update(kwargs)
    with pg.connect() as conn:
        return pilot.create_invite(conn, **params)  # type: ignore[arg-type]


def spend(pg: Database, invite_id: uuid.UUID | None, cost: float, n: int = 1) -> None:
    with pg.connect() as conn:
        for _ in range(n):
            conn.execute(
                "INSERT INTO usage_events (request_id, module, mode, model, estimated_cost_usd,"
                " invite_id) VALUES (%s, 'story', 'demo', 'claude-haiku-5-5', %s, %s)",
                (uuid.uuid4().hex, cost, invite_id),
            )


def usage_rows(pg: Database) -> list[dict]:
    with pg.connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM usage_events ORDER BY id")
        return cur.fetchall()


def generate(api: TestClient, code: str) -> object:
    return api.post(
        "/api/user-story", json={"description": DESCRIPTION}, headers={"X-Invite-Code": code}
    )


def test_the_code_is_stored_only_as_a_hash(pg: Database) -> None:
    _, code = make_invite(pg)
    with pg.connect() as conn:
        stored = json.dumps(conn.execute("SELECT * FROM invites").fetchall(), default=str)
    assert code not in stored and pilot.hash_code(code) in stored


def test_a_pilot_generation_uses_the_invite_not_the_demo_quota(
    api: TestClient, pg: Database, client_mock: MagicMock
) -> None:
    invite, code = make_invite(pg)

    assert generate(api, code).status_code == 200
    assert generate(api, code.lower()).status_code == 200

    rows = usage_rows(pg)
    assert [r["invite_id"] for r in rows] == [invite.id, invite.id]
    assert rows[0]["mode"] == "demo"
    # The demo quota (1 per day here) is still free for everyone else.
    assert api.post("/api/user-story", json={"description": DESCRIPTION}).status_code == 200
    assert usage_rows(pg)[-1]["invite_id"] is None
    assert client_mock.messages.create.call_count == 3


def test_pilot_cap_reached_refuses_without_a_paid_call(
    api: TestClient, pg: Database, client_mock: MagicMock
) -> None:
    """Gherkin US-090: Given pilot spending reached the configured cap, When a
    pilot user generates with an invite code, Then the request is refused with
    a message offering "bring your own key", And no paid call is made."""
    invite, code = make_invite(pg, cost_cap_usd=5.0)
    other, _ = make_invite(pg, label="pilot-2", cost_cap_usd=5.0)
    spend(pg, other.id, 1.99)  # the whole pilot: US$2 by default

    response = generate(api, code)

    assert response.status_code == 429
    assert "your own Anthropic key" in response.json()["detail"]
    assert "pilot budget is used up" in response.json()["detail"]
    client_mock.messages.create.assert_not_called()
    assert len(usage_rows(pg)) == 1


def test_the_invite_cap_stops_one_pilot_only(
    api: TestClient, pg: Database, client_mock: MagicMock
) -> None:
    spent, spent_code = make_invite(pg, cost_cap_usd=0.10)
    _, fresh_code = make_invite(pg, label="pilot-2")
    spend(pg, spent.id, 0.09)

    assert generate(api, spent_code).status_code == 429
    client_mock.messages.create.assert_not_called()
    assert generate(api, fresh_code).status_code == 200


def test_the_daily_quota_of_an_invite(api: TestClient, pg: Database) -> None:
    invite, code = make_invite(pg, daily_quota=2)
    spend(pg, invite.id, 0.0001, n=2)

    response = generate(api, code)

    assert response.status_code == 429
    assert "Pilot quota reached: 2 generations" in response.json()["detail"]


def test_an_unknown_or_expired_code_is_refused(
    api: TestClient, pg: Database, client_mock: MagicMock
) -> None:
    invite, code = make_invite(pg)
    with pg.connect() as conn:
        conn.execute(
            "UPDATE invites SET expires_at = now() - interval '1 minute' WHERE id = %s",
            (invite.id,),
        )

    for sent in (code, "PC-ZZZZ-ZZZZ", "not-a-code"):
        response = generate(api, sent)
        assert response.status_code == 403
        assert "not valid or has expired" in response.json()["detail"]
    client_mock.messages.create.assert_not_called()


def test_status_and_forms(api: TestClient, pg: Database) -> None:
    invite, code = make_invite(pg)
    headers = {"X-Invite-Code": code}
    spend(pg, invite.id, 0.001)

    status = api.get("/api/pilot", headers=headers).json()
    assert status["mode"] == "pilot" and status["label"] == "pilot-1"
    assert status["remaining_today"] == 2 and status["budget_available"] is True
    assert status["entry_form_done"] is False

    entry = {
        "role": "product_owner",
        "team_size": "4-8",
        "minutes_per_story_before": 45,
        "tool": "jira",
    }
    assert api.post("/api/pilot/entry", json=entry, headers=headers).status_code == 201
    # The "before" is answered once.
    assert api.post("/api/pilot/entry", json=entry, headers=headers).status_code == 409

    exit_form = {"rating_story": 4, "would_use_again": "maybe", "quote_permission": "no"}
    assert api.post("/api/pilot/exit", json=exit_form, headers=headers).status_code == 204
    exit_form["would_use_again"] = "yes"
    assert api.post("/api/pilot/exit", json=exit_form, headers=headers).status_code == 204

    status = api.get("/api/pilot", headers=headers).json()
    assert status["entry_form_done"] is True and status["exit_form_done"] is True
    with pg.connect() as conn:
        assert conn.execute("SELECT would_use_again FROM pilot_exit_forms").fetchall() == [("yes",)]
    assert api.get("/api/pilot", headers={"X-Invite-Code": "PC-ZZZZ-ZZZZ"}).status_code == 404
    assert api.get("/api/pilot").status_code == 404


def test_activity_is_recorded_only_for_a_valid_invite(api: TestClient, pg: Database) -> None:
    invite, code = make_invite(pg)
    body = {"kind": "story_approved", "module": "story"}

    assert (
        api.post("/api/pilot/activity", json=body, headers={"X-Invite-Code": code}).status_code
        == 204
    )
    assert (
        api.post(
            "/api/pilot/activity", json=body, headers={"X-Invite-Code": "PC-ZZZZ-ZZZZ"}
        ).status_code
        == 404
    )
    assert (
        api.post(
            "/api/pilot/activity",
            json={"kind": "decision", "module": "story"},
            headers={"X-Invite-Code": code},
        ).status_code
        == 422
    )

    with pg.connect() as conn:
        rows = conn.execute("SELECT invite_id, kind, module FROM pilot_activity").fetchall()
    assert rows == [(invite.id, "story_approved", "story")]


def test_a_saved_story_counts_its_edited_sections(api: TestClient, pg: Database) -> None:
    _, code = make_invite(pg)
    created = api.post("/api/workspaces").json()
    headers = {"X-Workspace-Token": created["workspace_token"], "X-Invite-Code": code}
    story = json.loads((FIXTURE.parent / "user_story_v3_valid.json").read_text(encoding="utf-8"))
    body = {
        "prompt_version": "user_story_v3",
        "input": DESCRIPTION,
        "story": story,
        "edited_sections": ["acceptance_criteria", "story"],
    }

    response = api.put(
        f"/api/workspaces/{created['workspace_id']}/stories/{'a' * 32}", json=body, headers=headers
    )

    assert response.status_code == 200, response.text
    with pg.connect() as conn:
        row = conn.execute(
            "SELECT kind, story_id, sections_edited, sections_total FROM pilot_activity"
        ).fetchone()
    assert row == ("story_saved", "a" * 32, 2, 8)


def test_the_export_has_numbers_and_choices_never_text(pg: Database) -> None:
    """Gherkin US-091: When pilot metrics are exported, Then they contain
    counts, times and ratings only, never user-provided text."""
    invite, code = make_invite(pg, label="pilot-secret-label")
    make_invite(pg, label="pilot-2")
    start = datetime.now(UTC) - timedelta(hours=2)
    with pg.connect() as conn:
        pilot.save_entry(
            conn,
            invite.id,
            pilot.EntryForm(
                role="product_manager", team_size="9-15", minutes_per_story_before=60, tool="linear"
            ),
        )
        conn.execute(
            "UPDATE pilot_entry_forms SET created_at = %s WHERE invite_id = %s", (start, invite.id)
        )
        pilot.save_exit(
            conn,
            invite.id,
            pilot.ExitForm(
                rating_story=5,
                rating_backlog=3,
                rating_metrics=4,
                would_use_again="yes",
                missing="SECRET-MISSING-TEXT about export to our tracker",
                quote_permission="with_name",
                quote_name="Pat Example-Name",
            ),
        )
        activity = [
            ("story_saved", "story", "b" * 32, 4, 8, start + timedelta(minutes=10)),
            # The same story saved again: only the last save counts.
            ("story_saved", "story", "b" * 32, 2, 8, start + timedelta(minutes=20)),
            ("story_saved", "story", "c" * 32, 0, 8, start + timedelta(minutes=25)),
            ("story_approved", "story", None, None, None, start + timedelta(minutes=30)),
            ("decision", "backlog", None, None, None, start + timedelta(minutes=40)),
        ]
        for kind, module, story_id, edited, total, at in activity:
            conn.execute(
                "INSERT INTO pilot_activity (invite_id, kind, module, story_id, sections_edited,"
                " sections_total, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (invite.id, kind, module, story_id, edited, total, at),
            )
    spend(pg, invite.id, 0.001, n=2)

    with pg.connect() as conn:
        numbers = pilot.aggregate(conn, datetime.now(UTC))

    exported = json.dumps(numbers, default=str)
    for text in ("SECRET-MISSING-TEXT", "Pat Example", "pilot-secret-label", code, str(invite.id)):
        assert text not in exported
    first = numbers["pilots"][0]
    assert first["pilot"] == 1
    assert first["minutes_to_first_approved_story"] == 30.0
    assert first["share_of_sections_edited"] == pytest.approx((2 / 8 + 0 / 8) / 2, abs=1e-3)
    assert first["stories_saved"] == 2 and first["decisions"] == 1
    assert first["modules_used"] == ["backlog", "story"]
    assert first["generations"] == 2
    assert first["exit"]["ratings"]["story"] == 5
    assert first["exit"]["quote_permission"] == "with_name"
    summary = numbers["summary"]
    assert summary["pilots"] == 2 and summary["active_pilots"] == 1
    assert summary["median_minutes_per_story_before"] == 60
    assert summary["mean_rating_by_module"]["backlog"] == 3
    assert summary["mean_rating_by_module"]["rag"] is None
    # Migration 021: the panels that call no model are rated too.
    assert first["exit"]["ratings"]["metrics"] == 4
    assert summary["mean_rating_by_module"]["metrics"] == 4
    assert summary["mean_rating_by_module"]["evals"] is None
    assert summary["would_use_again"] == {"yes": 1, "maybe": 0, "no": 0}


def test_pilot_data_goes_90_days_after_the_invite_expires(pg: Database) -> None:
    old, _ = make_invite(pg, label="pilot-old")
    recent, _ = make_invite(pg, label="pilot-recent")
    spend(pg, old.id, 0.001)
    with pg.connect() as conn:
        pilot.save_exit(conn, old.id, pilot.ExitForm(would_use_again="no", quote_permission="no"))
        conn.execute(
            "UPDATE invites SET expires_at = now() - interval '91 days' WHERE id = %s", (old.id,)
        )
        conn.execute(
            "UPDATE invites SET expires_at = now() - interval '89 days' WHERE id = %s",
            (recent.id,),
        )
        assert pilot.purge_expired(conn) == 1
        assert conn.execute("SELECT count(*) FROM pilot_exit_forms").fetchone() == (0,)
        # The panel keeps the number, without the invite.
        assert conn.execute("SELECT invite_id FROM usage_events").fetchall() == [(None,)]
