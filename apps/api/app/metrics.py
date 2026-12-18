"""The /metrics panel: cost, latency, errors, adoption and quality signals in one
read (F8-S1, US-084).

Everything is an aggregate computed in SQL from our own database (F8 decision:
metrics come from Neon, not from a paid tool):

- usage_events (app/usage.py): one row per model call, kept 90 days;
- rag_queries: "not found" and dropped citations (they live with the
  workspace, so they cover at most the 7-day retention, ADR-011);
- feedback and rag_queries.vote: the useful-vote rate;
- workspaces: active and returning workspaces.

No row, text or id leaves this module: only counts, sums and percentiles.
The eval scores are not here: the web page reads evals/history.csv at build
time, as /evals does.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
from psycopg.rows import dict_row

WINDOW_DAYS = 30
ADOPTION_DAYS = 14
PROJECTION_DAYS = 7


@dataclass(frozen=True)
class CreditSettings:
    """The demo credit as the owner last read it on the Anthropic console."""

    balance_usd: float
    as_of: date


def _num(value: Any) -> float | None:
    return None if value is None else float(value)


def _int(value: Any) -> int:
    return 0 if value is None else int(value)


def module_rows(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Per module and mode, over WINDOW_DAYS. A generation is a request: its
    latency is the sum of its calls (they run one after the other) and it
    failed if any call failed."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            WITH calls AS (
                SELECT * FROM usage_events
                WHERE created_at >= now() - make_interval(days => %(days)s)
            ),
            requests AS (
                SELECT module, mode, request_id,
                       sum(coalesce(estimated_cost_usd, 0)) AS cost,
                       sum(coalesce(latency_ms, 0)) AS latency_ms,
                       min(first_token_ms) AS first_token_ms,
                       bool_or(error_kind IS NOT NULL) AS failed
                FROM calls GROUP BY module, mode, request_id
            )
            SELECT module, mode,
                   count(*) AS generations,
                   sum(cost) AS cost_usd,
                   avg(cost) FILTER (WHERE NOT failed) AS cost_per_generation_usd,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)
                       FILTER (WHERE NOT failed) AS latency_p50_ms,
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
                       FILTER (WHERE NOT failed) AS latency_p95_ms,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY first_token_ms)
                       AS first_token_p50_ms,
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY first_token_ms)
                       AS first_token_p95_ms,
                   count(*) FILTER (WHERE failed) AS failed
            FROM requests GROUP BY module, mode ORDER BY module, mode
            """,
            {"days": WINDOW_DAYS},
        )
        rows = cur.fetchall()
    return [
        {
            "module": r["module"],
            "mode": r["mode"],
            "generations": _int(r["generations"]),
            "cost_usd": _num(r["cost_usd"]) or 0.0,
            "cost_per_generation_usd": _num(r["cost_per_generation_usd"]),
            "latency_p50_ms": _num(r["latency_p50_ms"]),
            "latency_p95_ms": _num(r["latency_p95_ms"]),
            "first_token_p50_ms": _num(r["first_token_p50_ms"]),
            "first_token_p95_ms": _num(r["first_token_p95_ms"]),
            "error_rate": _int(r["failed"]) / _int(r["generations"]) if r["generations"] else 0.0,
        }
        for r in rows
    ]


def error_rows(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Calls by error kind and module, over WINDOW_DAYS. A call cut at
    max_tokens counts as "truncated" (the provider does not raise for it)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT module,
                   coalesce(error_kind,
                            CASE WHEN stop_reason = 'max_tokens' THEN 'truncated' END) AS kind,
                   count(*) AS calls
            FROM usage_events
            WHERE created_at >= now() - make_interval(days => %(days)s)
              AND (error_kind IS NOT NULL OR stop_reason = 'max_tokens')
            GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2
            """,
            {"days": WINDOW_DAYS},
        )
        return [
            {"module": r["module"], "kind": r["kind"], "calls": _int(r["calls"])}
            for r in cur.fetchall()
        ]


def demo_spend(conn: psycopg.Connection, credit: CreditSettings, now: datetime) -> dict[str, Any]:
    """What the demo took from the credit today, this month, and since the
    balance was read; and how long the rest lasts at the last 7 days' pace."""
    today = now.astimezone(UTC).date()
    month_start = today.replace(day=1)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
              coalesce(sum(estimated_cost_usd) FILTER (WHERE created_at >= %(today)s), 0) AS today,
              coalesce(sum(estimated_cost_usd) FILTER (WHERE created_at >= %(month)s), 0) AS month,
              coalesce(sum(estimated_cost_usd) FILTER (WHERE created_at >= %(as_of)s), 0) AS since,
              coalesce(sum(estimated_cost_usd) FILTER (WHERE created_at >= %(pace)s), 0) AS pace,
              min(created_at) AS first_event
            FROM usage_events WHERE mode = 'demo'
            """,
            {
                "today": datetime.combine(today, datetime.min.time(), UTC),
                "month": datetime.combine(month_start, datetime.min.time(), UTC),
                "as_of": datetime.combine(credit.as_of, datetime.min.time(), UTC),
                "pace": now - timedelta(days=PROJECTION_DAYS),
            },
        )
        r = cur.fetchone() or {}
    return projection(
        today_usd=float(r.get("today") or 0),
        month_usd=float(r.get("month") or 0),
        since_balance_usd=float(r.get("since") or 0),
        last_days_usd=float(r.get("pace") or 0),
        first_event=r.get("first_event"),
        credit=credit,
        now=now,
    )


def projection(
    *,
    today_usd: float,
    month_usd: float,
    since_balance_usd: float,
    last_days_usd: float,
    first_event: datetime | None,
    credit: CreditSettings,
    now: datetime,
) -> dict[str, Any]:
    """The projection, pure: "at the current pace, the demo credit lasts N days".

    The pace is the demo spend of the last PROJECTION_DAYS divided by the days
    it covers (fewer when the table is younger than that, never less than one
    day, so a first hour of use is not read as a whole day's pace)."""
    remaining = max(credit.balance_usd - since_balance_usd, 0.0)
    if first_event is None:
        days_covered = float(PROJECTION_DAYS)
    else:
        age_days = (now - first_event).total_seconds() / 86400
        days_covered = min(float(PROJECTION_DAYS), max(age_days, 1.0))
    per_day = last_days_usd / days_covered
    days_left = None if per_day <= 0 else remaining / per_day
    return {
        "today_usd": today_usd,
        "month_usd": month_usd,
        "balance_usd": credit.balance_usd,
        "balance_as_of": credit.as_of.isoformat(),
        "spent_since_balance_usd": since_balance_usd,
        "remaining_usd": remaining,
        "per_day_usd": per_day,
        "pace_days": round(days_covered, 1),
        "days_left": None if days_left is None else round(days_left, 1),
    }


def adoption(conn: psycopg.Connection, now: datetime) -> dict[str, Any]:
    """Generations per day (all modules and modes) and workspaces."""
    with conn.cursor(row_factory=dict_row) as cur:
        today = now.astimezone(UTC).date()
        days = [today - timedelta(days=n) for n in range(ADOPTION_DAYS - 1, -1, -1)]
        cur.execute(
            """
            SELECT (created_at AT TIME ZONE 'UTC')::date AS day,
                   count(DISTINCT request_id) AS generations
            FROM usage_events WHERE created_at >= %(start)s
            GROUP BY 1
            """,
            {"start": datetime.combine(days[0], datetime.min.time(), UTC)},
        )
        counts = {r["day"]: _int(r["generations"]) for r in cur.fetchall()}
        per_day = [{"day": d.isoformat(), "generations": counts.get(d, 0)} for d in days]
        # Workspaces expire after 7 days without use (ADR-011), so "active"
        # is the 7 days the table can see. "Returning": used again at least a
        # day after it was created.
        cur.execute(
            """
            SELECT count(*) FILTER (WHERE last_used_at >= now() - interval '7 days') AS active,
                   count(*) FILTER (WHERE last_used_at >= now() - interval '7 days'
                                      AND last_used_at >= created_at + interval '1 day')
                       AS returning,
                   count(*) FILTER (WHERE created_at >= now() - interval '7 days') AS created
            FROM workspaces
            """
        )
        w = cur.fetchone() or {}
    active = _int(w.get("active"))
    returning = _int(w.get("returning"))
    return {
        "generations_per_day": per_day,
        "active_workspaces_7d": active,
        "new_workspaces_7d": _int(w.get("created")),
        "returning_workspaces_7d": returning,
        "returning_rate": returning / active if active else None,
    }


def rag_quality(conn: psycopg.Connection) -> dict[str, Any]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT count(*) AS questions,
                   count(*) FILTER (WHERE not_found) AS not_found,
                   count(*) FILTER (WHERE model IS NOT NULL) AS answered_by_model,
                   coalesce(sum(citations_removed), 0) AS citations_removed
            FROM rag_queries
            WHERE created_at >= now() - make_interval(days => %(days)s)
            """,
            {"days": WINDOW_DAYS},
        )
        r = cur.fetchone() or {}
    questions = _int(r.get("questions"))
    return {
        "questions": questions,
        "not_found_rate": _int(r.get("not_found")) / questions if questions else None,
        "citations_removed": _int(r.get("citations_removed")),
        "answered_by_model": _int(r.get("answered_by_model")),
    }


def votes(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Useful-vote rate: story votes (feedback) and RAG answer votes."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT 'story' AS module, count(*) AS votes,
                   count(*) FILTER (WHERE vote = 'useful') AS useful
            FROM feedback
            WHERE created_at >= now() - make_interval(days => %(days)s)
            UNION ALL
            SELECT 'rag', count(*), count(*) FILTER (WHERE vote = 'useful')
            FROM rag_queries
            WHERE vote IS NOT NULL AND created_at >= now() - make_interval(days => %(days)s)
            """,
            {"days": WINDOW_DAYS},
        )
        rows = cur.fetchall()
    return [
        {
            "module": r["module"],
            "votes": _int(r["votes"]),
            "useful_rate": _int(r["useful"]) / _int(r["votes"]) if r["votes"] else None,
        }
        for r in rows
    ]


def snapshot(conn: psycopg.Connection, credit: CreditSettings, now: datetime) -> dict[str, Any]:
    return {
        "generated_at": now.isoformat(),
        "window_days": WINDOW_DAYS,
        "modules": module_rows(conn),
        "errors": error_rows(conn),
        "demo_credit": demo_spend(conn, credit, now),
        "adoption": adoption(conn, now),
        "rag": rag_quality(conn),
        "votes": votes(conn),
    }
