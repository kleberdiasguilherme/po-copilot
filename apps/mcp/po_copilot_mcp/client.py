"""HTTP client for the public PO Copilot API, limited to read endpoints.

The workspace token goes only in the `X-Workspace-Token` header. It is never
part of an error message, a log line or a tool result: every message that
leaves this module passes through `redact`.

The allow-list below is the read-only guarantee: the client refuses any
method/path pair that is not in it, before opening a connection. The only POST
is the context search, which reads (no model, nothing stored).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_API_URL = "https://po-copilot-api.onrender.com"
# The free server sleeps; the first request can take up to a minute to wake it.
DEFAULT_TIMEOUT_SECONDS = 90.0

# (method, path after /api/workspaces/{id}) — nothing else can be requested.
ALLOWED_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/stories"),
        ("GET", "/backlog"),
        ("GET", "/backlog/ranking"),
        ("POST", "/context/search"),
    }
)

# (method, url, headers, body, timeout) -> (status, body bytes). Tests swap it.
Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]


class ConfigError(Exception):
    """The server is not configured (missing or malformed environment)."""


class ApiError(Exception):
    """A request failed. The message is safe to show: no token in it."""


class NotAllowedError(Exception):
    """A request outside the read-only allow-list. A bug, never a user error."""


@dataclass(frozen=True)
class Config:
    api_url: str
    workspace_id: str
    workspace_token: str

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Config:
        env = dict(os.environ) if env is None else env
        api_url = (env.get("PO_COPILOT_API_URL") or DEFAULT_API_URL).strip().rstrip("/")
        workspace_id = (env.get("PO_COPILOT_WORKSPACE_ID") or "").strip()
        token = (env.get("PO_COPILOT_WORKSPACE_TOKEN") or "").strip()
        missing = [
            name
            for name, value in (
                ("PO_COPILOT_WORKSPACE_ID", workspace_id),
                ("PO_COPILOT_WORKSPACE_TOKEN", token),
            )
            if not value
        ]
        if missing:
            raise ConfigError(
                "Missing " + " and ".join(missing) + ". Copy the workspace id and token from "
                "the PO Copilot site (RAG context → Connect an AI assistant) into the MCP "
                "server configuration. See apps/mcp/README.md."
            )
        try:
            uuid.UUID(workspace_id)
        except ValueError as exc:
            raise ConfigError("PO_COPILOT_WORKSPACE_ID is not a workspace id (a UUID).") from exc
        parsed = urllib.parse.urlparse(api_url)
        local = parsed.hostname in {"localhost", "127.0.0.1"}
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            # The token travels in a header: never over plain HTTP to another host.
            raise ConfigError("PO_COPILOT_API_URL must use https (http only for localhost).")
        return cls(api_url=api_url, workspace_id=workspace_id, workspace_token=token)


def redact(text: str, secret: str) -> str:
    """The text with the secret masked, even if it appears more than once."""
    if not secret:
        return text
    return text.replace(secret, "***")


def urllib_transport(
    method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


_DETAIL_BY_STATUS = {
    404: (
        "Workspace not found. Check PO_COPILOT_WORKSPACE_ID and PO_COPILOT_WORKSPACE_TOKEN; "
        "a workspace is deleted after 7 days without use."
    ),
    429: "The PO Copilot API rate limit was reached. Try again later.",
}


class PoCopilotClient:
    def __init__(
        self,
        config: Config,
        transport: Transport = urllib_transport,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._config = config
        self._transport = transport
        self._timeout = timeout

    # --- the read endpoints -------------------------------------------------

    def search_context(self, query: str, limit: int) -> dict[str, Any]:
        return self._request("POST", "/context/search", {"query": query, "limit": limit})

    def list_stories(self) -> dict[str, Any]:
        return self._request("GET", "/stories")

    def list_backlog(self) -> dict[str, Any]:
        return self._request("GET", "/backlog")

    def backlog_ranking(self, model: str) -> dict[str, Any]:
        return self._request("GET", "/backlog/ranking", query={"model": model})

    # --- plumbing -----------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        query: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if (method, path) not in ALLOWED_ROUTES:
            raise NotAllowedError(f"{method} {path} is not a read-only route")
        url = f"{self._config.api_url}/api/workspaces/{self._config.workspace_id}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {
            "Accept": "application/json",
            "User-Agent": "po-copilot-mcp",
            "X-Workspace-Token": self._config.workspace_token,
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            status, raw = self._transport(method, url, headers, data, self._timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(
                self._safe(
                    f"Could not reach the PO Copilot API at {self._config.api_url} ({reason}). "
                    "The free server can take up to a minute to wake up; try again."
                )
            ) from None
        if 200 <= status < 300:
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ApiError("The PO Copilot API returned a response that is not JSON.") from None
        raise ApiError(self._safe(self._error_message(status, raw)))

    def _error_message(self, status: int, raw: bytes) -> str:
        if status in _DETAIL_BY_STATUS:
            return _DETAIL_BY_STATUS[status]
        detail = ""
        try:
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("detail"), str):
                detail = parsed["detail"]
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        detail = re.sub(r"\s+", " ", detail)[:300]
        return f"The PO Copilot API answered {status}" + (f": {detail}" if detail else ".")

    def _safe(self, message: str) -> str:
        return redact(message, self._config.workspace_token)
