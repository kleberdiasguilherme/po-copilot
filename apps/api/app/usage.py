"""Usage events: one row per model call, for the /metrics panel (F8-S1, US-084).

Until now each module only wrote its numbers to the log (Render keeps a few
days and nobody can query it). This module keeps them in the database:

- The provider (providers/anthropic_provider.py) reports every call it makes,
  successful or not, with the model, tokens, latency, time to first token and
  the error kind — never the prompt, the answer or the key.
- `UsageMiddleware` opens a buffer for each API request, tags it with the
  module from the path, and after the response has been sent writes the
  buffer in one transaction. Writing it never fails the request: the panel
  can lose a row, the visitor cannot lose a story.

The table is not tied to a workspace: like the `feedback` votes, it holds only
numbers, and it is what the panel adds up after workspaces expire (ADR-011).
Rows older than RETENTION_DAYS are purged.
"""

import logging
import re
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

import anthropic
import psycopg
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Receive, Scope, Send

from app.db import Database
from app.pricing import estimated_cost_usd

logger = logging.getLogger(__name__)

RETENTION_DAYS = 90

Mode = Literal["demo", "byok"]

# What can go wrong with a call. "truncated" (the model hit max_tokens) is not
# an error the provider raises: the panel counts it from stop_reason.
ERROR_KINDS = (
    "auth",
    "credit",
    "rate_limit",
    "timeout",
    "connection",
    "provider_unavailable",
    "bad_request",
    "invalid_output",
    "other",
)

# The module of a request, from its path. Order matters: the first match wins.
MODULES = ("story", "rag", "feedback", "backlog", "roadmap", "workflow")
_PATH_MODULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^/api/user-story"), "story"),
    (re.compile(r"^/api/workspaces/[^/]+/(ask|context)"), "rag"),
    (re.compile(r"^/api/workspaces/[^/]+/(feedback|opportunities)"), "feedback"),
    (re.compile(r"^/api/workspaces/[^/]+/backlog"), "backlog"),
    (re.compile(r"^/api/workspaces/[^/]+/(roadmap|objectives|metrics|risks)"), "roadmap"),
    (re.compile(r"^/api/workspaces/[^/]+/workflows?"), "workflow"),
)


def module_for_path(path: str) -> str | None:
    for pattern, module in _PATH_MODULES:
        if pattern.match(path):
            return module
    return None


@dataclass
class UsageEvent:
    mode: Mode
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: int | None = None
    first_token_ms: int | None = None
    stop_reason: str | None = None
    error_kind: str | None = None


@dataclass
class _Buffer:
    module: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    events: list[UsageEvent] = field(default_factory=list)
    # The pilot invite that pays for this request (F9-S1, US-090), or None.
    invite_id: uuid.UUID | None = None


# The buffer of the current request. A ContextVar holds the same list object
# in the threadpool and in the streaming generator, so appends are visible to
# the middleware. None outside a tracked request (scripts, evals): nothing is
# recorded.
_current: ContextVar[_Buffer | None] = ContextVar("usage_buffer", default=None)


def error_kind(exc: BaseException) -> str:
    """The kind of a provider error, for the error-rate breakdown."""
    # OpenAI and Gemini (F8-S5) already say which kind they are.
    from app.providers.base import ProviderError

    if isinstance(exc, ProviderError):
        return exc.kind
    if isinstance(exc, anthropic.APIStatusError):
        if exc.status_code == 402 or getattr(exc, "type", None) == "billing_error":
            return "credit"
        if exc.status_code == 400 and "credit balance" in str(exc).lower():
            return "credit"
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return "auth"
    if isinstance(exc, anthropic.RateLimitError):
        return "rate_limit"
    if isinstance(exc, anthropic.APITimeoutError):
        return "timeout"
    if isinstance(exc, anthropic.APIConnectionError):
        return "connection"
    if isinstance(exc, anthropic.InternalServerError):
        return "provider_unavailable"
    if isinstance(exc, anthropic.APIStatusError) and exc.status_code >= 500:
        return "provider_unavailable"
    if isinstance(exc, anthropic.BadRequestError):
        return "bad_request"
    return "other"


def tag_invite(invite_id: uuid.UUID) -> None:
    """The calls of this request are paid by a pilot invite (F9-S1): the pilot
    cap adds up the cost of the rows with its id."""
    buffer = _current.get()
    if buffer is not None:
        buffer.invite_id = invite_id


def record_completion(completion: Any, mode: Mode) -> None:
    """A successful call. `completion` is a providers Completion."""
    buffer = _current.get()
    if buffer is None:
        return
    buffer.events.append(
        UsageEvent(
            mode=mode,
            model=completion.model,
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            cost_usd=estimated_cost_usd(
                completion.model, completion.input_tokens, completion.output_tokens
            ),
            latency_ms=completion.latency_ms,
            first_token_ms=completion.first_token_ms,
            stop_reason=completion.stop_reason,
        )
    )


def record_error(exc: BaseException, mode: Mode, model: str, latency_ms: int) -> None:
    """A call that raised. No tokens: a failed call is not billed (or the API
    does not say how much)."""
    buffer = _current.get()
    if buffer is None:
        return
    buffer.events.append(
        UsageEvent(mode=mode, model=model, latency_ms=latency_ms, error_kind=error_kind(exc))
    )


def mark_invalid_output() -> None:
    """The last call answered, but the answer did not validate: it counts as an
    error of kind invalid_output (the tokens and the cost stay)."""
    buffer = _current.get()
    if buffer is None or not buffer.events:
        return
    if buffer.events[-1].error_kind is None:
        buffer.events[-1].error_kind = "invalid_output"


def insert_events(
    conn: psycopg.Connection,
    module: str,
    request_id: str,
    events: list[UsageEvent],
    invite_id: uuid.UUID | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO usage_events (request_id, module, mode, model, input_tokens,"
            " output_tokens, estimated_cost_usd, latency_ms, first_token_ms, stop_reason,"
            " error_kind, invite_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    request_id,
                    module,
                    e.mode,
                    e.model,
                    e.input_tokens,
                    e.output_tokens,
                    e.cost_usd,
                    e.latency_ms,
                    e.first_token_ms,
                    e.stop_reason,
                    e.error_kind,
                    invite_id,
                )
                for e in events
            ],
        )


def purge_expired(conn: psycopg.Connection) -> int:
    cur = conn.execute(
        "DELETE FROM usage_events WHERE created_at < now() - make_interval(days => %s)",
        (RETENTION_DAYS,),
    )
    return cur.rowcount


def _flush(db: Database, buffer: _Buffer) -> None:
    with db.connect() as conn:
        insert_events(conn, buffer.module, buffer.request_id, buffer.events, buffer.invite_id)


class UsageMiddleware:
    """Opens the usage buffer of each tracked request and writes it at the end.

    A pure ASGI middleware, so a streaming response is fully sent before the
    write: the visitor never waits for it. `get_database` is called at the end
    of the request (the tests swap the database).
    """

    def __init__(self, app: ASGIApp, get_database: Callable[[], Database | None]) -> None:
        self.app = app
        self.get_database = get_database

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        module = module_for_path(scope.get("path", "")) if scope["type"] == "http" else None
        if module is None:
            await self.app(scope, receive, send)
            return
        buffer = _Buffer(module=module)
        token = _current.set(buffer)
        try:
            await self.app(scope, receive, send)
        finally:
            _current.reset(token)
            if buffer.events:
                await self._write(buffer)

    async def _write(self, buffer: _Buffer) -> None:
        try:
            db = self.get_database()
            if db is None or not db.ready:
                return
            await run_in_threadpool(_flush, db, buffer)
        except Exception as exc:
            # Never the request's problem, and never the row in the log: only
            # how many were lost and why.
            logger.warning(
                "usage events not recorded module=%s events=%d error=%s",
                buffer.module,
                len(buffer.events),
                type(exc).__name__,
            )
