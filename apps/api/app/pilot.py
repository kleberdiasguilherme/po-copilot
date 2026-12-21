"""The pilot: invite codes, forms and per-pilot numbers (F9-S1, US-090, US-091).

A small pilot (3-5 POs/PMs, 2-3 weeks) uses the demo model without a key. Each
pilot gets an invite code, created by `scripts/pilot_invites.py` and shown
once; the database keeps only its sha256. The web sends it in the
`X-Invite-Code` header.

What an invite gives, and what stops it (checked before every model call, so a
refused request never reaches the paid API):
- its own quota (default 30 generations in the last 24 hours), separate from
  the free demo's 40 per day across visitors (ADR-016);
- a cost cap per invite, and a cap for the whole pilot (US$2 by default,
  PILOT_TOTAL_COST_CAP_USD). The spend is the estimated cost of the
  usage_events rows paid by invites. A margin (PILOT_COST_MARGIN_USD, more than
  the worst single request) stops the invite *near* the cap, not after it.

What is kept, never tied to a workspace (they expire in 7 days; a pilot lasts
longer): the entry and exit forms, and counts of what the pilot did
(`pilot_activity`). `aggregate` exports counts, times and ratings only: the one
free-text answer ("what was missing") and the name for a quote stay in the
table, for the Kleber to read by hand, and never leave through it.
"""

import hashlib
import logging
import re
import secrets
import statistics
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.db import Database

logger = logging.getLogger(__name__)

INVITE_HEADER = "x-invite-code"

# No 0/O, 1/I/L: the code is typed by hand from a message.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_PATTERN = re.compile(r"^PC-[A-Z0-9]{4}-[A-Z0-9]{4}$")
LABEL_PATTERN = re.compile(r"^[a-z0-9-]{1,40}$")

MODULES = ("story", "rag", "feedback", "backlog", "roadmap", "workflow")
# What the exit form rates: the modules plus the pages that call no model
# (migration 021).
RATED_MODULES = (*MODULES, "metrics", "evals")
ActivityKind = Literal["story_saved", "story_approved", "decision"]
Refusal = Literal["total_cap", "invite_cap", "daily_quota"]


def new_code() -> str:
    """PC-XXXX-XXXX: 31^8 (~850 billion) codes, behind a per-IP limit."""
    part = lambda: "".join(secrets.choice(_ALPHABET) for _ in range(4))  # noqa: E731
    return f"PC-{part()}-{part()}"


def normalize_code(raw: str | None) -> str | None:
    """The code as stored (upper case, no spaces), or None if it cannot be one."""
    code = (raw or "").strip().upper()
    return code if CODE_PATTERN.match(code) else None


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Invite:
    id: uuid.UUID
    label: str
    daily_quota: int
    cost_cap_usd: float
    expires_at: datetime
    created_at: datetime


_INVITE_COLUMNS = "id, label, daily_quota, cost_cap_usd, expires_at, created_at"


def _invite(row: tuple) -> Invite:
    return Invite(row[0], row[1], row[2], float(row[3]), row[4], row[5])


def create_invite(
    conn: psycopg.Connection,
    *,
    label: str,
    daily_quota: int,
    cost_cap_usd: float,
    valid_days: int,
) -> tuple[Invite, str]:
    """A new invite and its code. The code is returned once and never stored."""
    if not LABEL_PATTERN.match(label):
        raise ValueError("label must be lower case letters, digits and dashes (pilot-1)")
    code = new_code()
    row = conn.execute(
        f"INSERT INTO invites (id, code_hash, label, daily_quota, cost_cap_usd, expires_at)"
        f" VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s))"
        f" RETURNING {_INVITE_COLUMNS}",
        (uuid.uuid4(), hash_code(code), label, daily_quota, cost_cap_usd, valid_days),
    ).fetchone()
    assert row is not None
    return _invite(row), code


def find_invite(conn: psycopg.Connection, raw_code: str | None) -> Invite | None:
    """The invite of a code, if it exists and has not expired."""
    code = normalize_code(raw_code)
    if code is None:
        return None
    row = conn.execute(
        f"SELECT {_INVITE_COLUMNS} FROM invites WHERE code_hash = %s AND expires_at > now()",
        (hash_code(code),),
    ).fetchone()
    return _invite(row) if row else None


# The forms and the activity are kept for the case study (F9-S2), then go
# with the invite: 90 days after it expires (stated on /privacy).
RETENTION_DAYS_AFTER_EXPIRY = 90


def purge_expired(conn: psycopg.Connection) -> int:
    """Deletes invites expired more than RETENTION_DAYS_AFTER_EXPIRY ago; the
    forms and the activity go with them (CASCADE). The usage rows stay, as
    numbers, with invite_id null."""
    cur = conn.execute(
        "DELETE FROM invites WHERE expires_at < now() - make_interval(days => %s)",
        (RETENTION_DAYS_AFTER_EXPIRY,),
    )
    return cur.rowcount


def list_invites(conn: psycopg.Connection) -> list[Invite]:
    rows = conn.execute(f"SELECT {_INVITE_COLUMNS} FROM invites ORDER BY created_at, id")
    return [_invite(r) for r in rows.fetchall()]


@dataclass(frozen=True)
class Spend:
    """What an invite, and the whole pilot, has used so far."""

    requests_24h: int
    invite_cost_usd: float
    total_cost_usd: float


def spend_of(conn: psycopg.Connection, invite_id: uuid.UUID) -> Spend:
    # "Generations" are requests, not calls: feedback themes make up to 12
    # calls in one request (the same rule as the /metrics panel).
    row = conn.execute(
        "SELECT"
        " count(DISTINCT request_id) FILTER ("
        "   WHERE invite_id = %s AND created_at > now() - interval '24 hours'),"
        " coalesce(sum(estimated_cost_usd) FILTER (WHERE invite_id = %s), 0),"
        " coalesce(sum(estimated_cost_usd), 0)"
        " FROM usage_events WHERE invite_id IS NOT NULL",
        (invite_id, invite_id),
    ).fetchone()
    assert row is not None
    return Spend(int(row[0]), float(row[1]), float(row[2]))


def refusal(invite: Invite, spend: Spend, *, total_cap: float, margin: float) -> Refusal | None:
    """Why this invite cannot generate now, or None. Caps first: a pilot past
    the budget is told so, not to come back tomorrow."""
    if spend.total_cost_usd + margin >= total_cap:
        return "total_cap"
    if spend.invite_cost_usd + margin >= invite.cost_cap_usd:
        return "invite_cap"
    if spend.requests_24h >= invite.daily_quota:
        return "daily_quota"
    return None


# --- Forms (US-091) ----------------------------------------------------------


class EntryForm(BaseModel):
    """Once, at the start: choices and one number, no free text."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["product_owner", "product_manager", "business_analyst", "founder", "other"]
    team_size: Literal["1-3", "4-8", "9-15", "16+"]
    # "How long does a reviewable story take you today?" (the "before").
    minutes_per_story_before: int = Field(ge=1, le=2400)
    tool: Literal["jira", "azure_devops", "linear", "notion", "docs_or_sheets", "other"]


Rating = int | None


class ExitForm(BaseModel):
    """At the end of the pilot. Sending it again replaces it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating_story: Rating = Field(default=None, ge=1, le=5)
    rating_rag: Rating = Field(default=None, ge=1, le=5)
    rating_feedback: Rating = Field(default=None, ge=1, le=5)
    rating_backlog: Rating = Field(default=None, ge=1, le=5)
    rating_roadmap: Rating = Field(default=None, ge=1, le=5)
    rating_workflow: Rating = Field(default=None, ge=1, le=5)
    rating_metrics: Rating = Field(default=None, ge=1, le=5)
    rating_evals: Rating = Field(default=None, ge=1, le=5)
    would_use_again: Literal["yes", "maybe", "no"]
    missing: str = Field(default="", max_length=2000)
    quote_permission: Literal["no", "anonymous", "with_name"]
    quote_name: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _name_only_with_permission(self) -> "ExitForm":
        if self.quote_permission == "with_name":
            if not self.quote_name:
                raise ValueError("quote_name is required to be quoted with your name")
        else:
            # Asked not to be named: a name typed before changing the choice
            # is dropped, not stored.
            self.quote_name = None
        return self


RATING_FIELDS = tuple(f"rating_{m}" for m in RATED_MODULES)


def save_entry(conn: psycopg.Connection, invite_id: uuid.UUID, form: EntryForm) -> bool:
    """False if this invite already answered: the "before" is answered once."""
    cur = conn.execute(
        "INSERT INTO pilot_entry_forms (invite_id, role, team_size, minutes_per_story_before,"
        " tool) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (invite_id) DO NOTHING",
        (invite_id, form.role, form.team_size, form.minutes_per_story_before, form.tool),
    )
    return cur.rowcount == 1


def save_exit(conn: psycopg.Connection, invite_id: uuid.UUID, form: ExitForm) -> None:
    columns = (*RATING_FIELDS, "would_use_again", "missing", "quote_permission", "quote_name")
    values = [getattr(form, c) for c in columns]
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
    conn.execute(
        f"INSERT INTO pilot_exit_forms (invite_id, {', '.join(columns)})"
        f" VALUES (%s, {', '.join(['%s'] * len(columns))})"
        f" ON CONFLICT (invite_id) DO UPDATE SET {updates}, updated_at = now()",
        (invite_id, *values),
    )


def forms_done(conn: psycopg.Connection, invite_id: uuid.UUID) -> tuple[bool, bool]:
    row = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pilot_entry_forms WHERE invite_id = %s),"
        " EXISTS (SELECT 1 FROM pilot_exit_forms WHERE invite_id = %s)",
        (invite_id, invite_id),
    ).fetchone()
    assert row is not None
    return bool(row[0]), bool(row[1])


# --- Activity of the current request (US-091) --------------------------------


@dataclass(frozen=True)
class Note:
    kind: ActivityKind
    module: str
    story_id: str | None = None
    sections_edited: int | None = None
    sections_total: int | None = None


@dataclass
class _Request:
    code: str
    notes: list[Note] = field(default_factory=list)


# The invite code of the current request, set by PilotMiddleware. Like the
# usage buffer, the same object is seen in the threadpool and in a stream.
_current: ContextVar[_Request | None] = ContextVar("pilot_request", default=None)


def current_code() -> str | None:
    """The X-Invite-Code of this request (as sent), or None without one."""
    request = _current.get()
    return request.code if request else None


def note(
    kind: ActivityKind,
    module: str,
    *,
    story_id: str | None = None,
    sections_edited: int | None = None,
    sections_total: int | None = None,
) -> None:
    """Something a pilot did. Written after the response, only if the request
    succeeded and the code is a valid invite; a no-op without a code."""
    request = _current.get()
    if request is not None:
        request.notes.append(Note(kind, module, story_id, sections_edited, sections_total))


def insert_notes(conn: psycopg.Connection, code: str, notes: list[Note]) -> int:
    invite = find_invite(conn, code)
    if invite is None:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO pilot_activity (invite_id, kind, module, story_id, sections_edited,"
            " sections_total) VALUES (%s, %s, %s, %s, %s, %s)",
            [
                (invite.id, n.kind, n.module, n.story_id, n.sections_edited, n.sections_total)
                for n in notes
            ],
        )
    return len(notes)


def _flush(db: Database, request: _Request) -> None:
    with db.connect() as conn:
        insert_notes(conn, request.code, request.notes)


class PilotMiddleware:
    """Reads X-Invite-Code on /api requests and writes the pilot's activity
    after a successful response. Never fails the request."""

    def __init__(self, app: ASGIApp, get_database: Callable[[], Database | None]) -> None:
        self.app = app
        self.get_database = get_database

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        code = _header(scope) if scope["type"] == "http" else None
        if code is None or not scope.get("path", "").startswith("/api/"):
            await self.app(scope, receive, send)
            return
        request = _Request(code=code)
        token = _current.set(request)
        status_code = 500

        async def capture(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            _current.reset(token)
        if request.notes and status_code < 400:
            await self._write(request)

    async def _write(self, request: _Request) -> None:
        try:
            db = self.get_database()
            if db is None or not db.ready:
                return
            await run_in_threadpool(_flush, db, request)
        except Exception as exc:
            logger.warning(
                "pilot activity not recorded notes=%d error=%s",
                len(request.notes),
                type(exc).__name__,
            )


def _header(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == INVITE_HEADER.encode("latin-1"):
            text = value.decode("latin-1").strip()
            return text or None
    return None


# --- Aggregated export (US-091) ----------------------------------------------


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 2) if values else None


def aggregate(conn: psycopg.Connection, now: datetime) -> dict[str, Any]:
    """The pilot in numbers: counts, times and ratings only.

    Pilots are numbered by when their invite was created ("pilot 1"), not by
    label. Never: `missing`, `quote_name`, labels, codes, ids, or any text a
    pilot typed (the forms' other answers are fixed choices).
    """
    invites = list_invites(conn)
    entries = {
        r[0]: r[1:]
        for r in conn.execute(
            "SELECT invite_id, role, team_size, minutes_per_story_before, tool, created_at"
            " FROM pilot_entry_forms"
        ).fetchall()
    }
    exits = {
        r[0]: r[1:]
        for r in conn.execute(
            f"SELECT invite_id, {', '.join(RATING_FIELDS)}, would_use_again, quote_permission"
            " FROM pilot_exit_forms"
        ).fetchall()
    }
    pilots = [_pilot_numbers(conn, i + 1, inv, entries, exits) for i, inv in enumerate(invites)]

    def values(key: str) -> list[float]:
        return [p[key] for p in pilots if p[key] is not None]

    ratings: dict[str, float | None] = {
        m: _mean([p["exit"]["ratings"][m] for p in pilots if p["exit"] and p["exit"]["ratings"][m]])
        for m in RATED_MODULES
    }
    would = [p["exit"]["would_use_again"] for p in pilots if p["exit"]]
    return {
        "generated_at": now.isoformat(),
        "source": "pilot tables (invites, pilot_entry_forms, pilot_exit_forms, pilot_activity)"
        " and usage_events with invite_id",
        "summary": {
            "pilots": len(pilots),
            "active_pilots": sum(1 for p in pilots if p["generations"] > 0),
            "entry_forms": len(entries),
            "exit_forms": len(exits),
            "median_minutes_per_story_before": _median(values("minutes_per_story_before")),
            "median_minutes_to_first_approved_story": _median(
                values("minutes_to_first_approved_story")
            ),
            "mean_share_of_sections_edited": _mean(values("share_of_sections_edited")),
            "mean_rating_by_module": ratings,
            "would_use_again": {k: would.count(k) for k in ("yes", "maybe", "no")},
            "generations": sum(p["generations"] for p in pilots),
            "decisions": sum(p["decisions"] for p in pilots),
            "cost_usd": round(sum(p["cost_usd"] for p in pilots), 4),
        },
        "pilots": pilots,
    }


def _pilot_numbers(
    conn: psycopg.Connection,
    number: int,
    invite: Invite,
    entries: dict[uuid.UUID, tuple],
    exits: dict[uuid.UUID, tuple],
) -> dict[str, Any]:
    usage_row = conn.execute(
        "SELECT count(DISTINCT request_id), count(*), coalesce(sum(estimated_cost_usd), 0),"
        " min(created_at), coalesce(array_agg(DISTINCT module), '{}'),"
        " coalesce(array_agg(DISTINCT (created_at AT TIME ZONE 'UTC')::date), '{}')"
        " FROM usage_events WHERE invite_id = %s",
        (invite.id,),
    ).fetchone()
    assert usage_row is not None
    generations, calls, cost, first_call, call_modules, call_days = usage_row
    activity = conn.execute(
        "SELECT kind, module, story_id, sections_edited, sections_total, created_at"
        " FROM pilot_activity WHERE invite_id = %s ORDER BY created_at, id",
        (invite.id,),
    ).fetchall()
    entry = entries.get(invite.id)
    exit_row = exits.get(invite.id)

    # The start: the entry form, the first model call or the first step,
    # whichever came first.
    starts = [t for t in (entry[4] if entry else None, first_call) if t is not None]
    starts += [a[5] for a in activity[:1]]
    start = min(starts) if starts else None
    approved = [a[5] for a in activity if a[0] == "story_approved"]
    to_first_approved = (
        round((approved[0] - start) / timedelta(minutes=1), 1) if approved and start else None
    )
    # The last save of each story: saving again after more edits replaces it.
    last_save: dict[str, tuple[int, int]] = {}
    for kind, _m, story_id, edited, total, _t in activity:
        if kind == "story_saved" and story_id and total:
            last_save[story_id] = (edited or 0, total)
    shares = [edited / total for edited, total in last_save.values()]
    modules = sorted(set(call_modules) | {a[1] for a in activity})
    days = set(call_days) | {a[5].astimezone(UTC).date() for a in activity}
    return {
        "pilot": number,
        "entry": (
            {
                "role": entry[0],
                "team_size": entry[1],
                "minutes_per_story_before": entry[2],
                "tool": entry[3],
            }
            if entry
            else None
        ),
        "minutes_per_story_before": entry[2] if entry else None,
        "generations": int(generations),
        "model_calls": int(calls),
        "cost_usd": round(float(cost), 4),
        "modules_used": modules,
        "stories_saved": len(last_save),
        "share_of_sections_edited": round(statistics.fmean(shares), 3) if shares else None,
        "stories_approved": len(approved),
        "minutes_to_first_approved_story": to_first_approved,
        "decisions": sum(1 for a in activity if a[0] == "decision"),
        "days_with_activity": len(days),
        "exit": (
            {
                "ratings": dict(zip(RATED_MODULES, exit_row[: len(RATED_MODULES)], strict=True)),
                "would_use_again": exit_row[len(RATED_MODULES)],
                "quote_permission": exit_row[len(RATED_MODULES) + 1],
            }
            if exit_row
            else None
        ),
    }
