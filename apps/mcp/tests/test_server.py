"""The read-only MCP server (F7-S4, US-083), with a simulated API.

No test reaches the network: the HTTP transport is a fake that records every
request and answers from a table. The subprocess test starts the real stdio
entry point but only lists tools and calls one without configuration.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from po_copilot_mcp.client import (
    ALLOWED_ROUTES,
    ApiError,
    Config,
    ConfigError,
    NotAllowedError,
    PoCopilotClient,
)
from po_copilot_mcp.server import SUPPORTED_PROTOCOL_VERSIONS, Server
from po_copilot_mcp.tools import TOOLS

WORKSPACE_ID = "0b5c6f7e-1a2b-4c3d-8e9f-0123456789ab"
TOKEN = "ws-secret-token-abc123"
BASE = f"https://api.example.test/api/workspaces/{WORKSPACE_ID}"

STORY_NEW = {
    "generation_id": "gen-new",
    "prompt_version": "user_story_v3",
    "input": "Customers locked out after failed logins.",
    "story": {"title": "Self-service password reset", "assumptions": ["[confirm] e-mail"]},
    "sources": [{"document_title": "Support analysis"}],
    "edited_sections": ["acceptance_criteria"],
    "created_at": "2026-12-18T10:00:00Z",
    "updated_at": "2026-12-18T11:00:00Z",
    "versions": [{"number": 1}, {"number": 2}],
    "opportunity": None,
    "opportunity_linked": False,
}
STORY_OLD = {
    **STORY_NEW,
    "generation_id": "gen-old",
    "story": {"title": "Export to CSV"},
    "edited_sections": [],
    "versions": [],
}

ITEM_A, ITEM_B, ITEM_C = "item-a", "item-b", "item-c"
RANKING = {
    "config": {"model": "rice"},
    "rows": [
        {
            "item_id": ITEM_B,
            "title": "B",
            "position": 1,
            "final_position": None,
            "score": 500.0,
            "explanation": "RICE = 500",
            "excluded": None,
            "missing": [],
            "waits_for": [],
            "decision": {
                "action": "reject",
                "position": None,
                "reason": "Out of scope",
                "decided_by": "Anonymous (this workspace)",
            },
        },
        {
            "item_id": ITEM_C,
            "title": "C",
            "position": 3,
            "final_position": 2,
            "score": 300.0,
            "explanation": "RICE = 300",
            "excluded": None,
            "missing": [],
            "waits_for": [ITEM_A],
            "decision": None,
        },
        {
            "item_id": ITEM_A,
            "title": "A",
            "position": 2,
            "final_position": 1,
            "score": 600.0,
            "explanation": "RICE = 600",
            "excluded": None,
            "missing": [],
            "waits_for": [],
            "decision": None,
        },
    ],
    "rationale": None,
}
BACKLOG = {
    "items": [
        {
            "item_id": ITEM_A,
            "title": "A",
            "description": "desc A",
            "status": "open",
            "horizon": "now",
            "objective_title": "Churn below 3%",
            "metric_name": "Monthly churn",
        },
        {"item_id": ITEM_B, "title": "B", "description": "desc B", "status": "open"},
        {"item_id": ITEM_C, "title": "C", "description": "desc C", "status": "open"},
    ]
}
SEARCH = {
    "passages": [
        {
            "chunk_id": "c1",
            "document_id": "d1",
            "document_title": "Refund policy",
            "position": 0,
            "text": "Customers can ask for a refund within 30 days.",
            "similarity": 0.91,
            "above_threshold": True,
        },
        {
            "chunk_id": "c2",
            "document_id": "d2",
            "document_title": "Release notes",
            "position": 0,
            "text": "The login page remembers the e-mail.",
            "similarity": 0.12,
            "above_threshold": False,
        },
    ],
    "threshold": 0.35,
    "retrieval": "semantic",
    "model": None,
}


class FakeApi:
    """Records requests; answers by (method, path) from a table."""

    def __init__(self, routes: dict[tuple[str, str], tuple[int, Any]] | None = None) -> None:
        self.requests: list[dict[str, Any]] = []
        self.routes = routes or {
            ("GET", f"{BASE}/stories"): (200, {"stories": [STORY_NEW, STORY_OLD]}),
            ("GET", f"{BASE}/backlog"): (200, BACKLOG),
            ("GET", f"{BASE}/backlog/ranking?model=rice"): (200, RANKING),
            ("GET", f"{BASE}/backlog/ranking?model=wsjf"): (200, RANKING),
            ("POST", f"{BASE}/context/search"): (200, SEARCH),
        }

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "body": json.loads(body) if body else None,
            }
        )
        status, payload = self.routes.get((method, url), (404, {"detail": "nope"}))
        if isinstance(payload, Exception):
            raise payload
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, raw


def config() -> Config:
    return Config(
        api_url="https://api.example.test", workspace_id=WORKSPACE_ID, workspace_token=TOKEN
    )


def make_server(api: FakeApi, log: io.StringIO | None = None) -> Server:
    return Server(
        client_factory=lambda: PoCopilotClient(config(), transport=api),
        log=log if log is not None else io.StringIO(),
        secret=TOKEN,
    )


def call(server: Server, name: str, arguments: dict | None = None, msg_id: int = 1) -> dict:
    response = server.handle(
        {
            "jsonrpc": "2.0",
            "id": msg_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    assert response is not None
    return response


# --- protocol -----------------------------------------------------------------------


def test_initialize_echoes_a_supported_version_and_declares_only_tools() -> None:
    server = make_server(FakeApi())
    response = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
        }
    )
    result = response["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "po-copilot"
    assert "read-only" in result["instructions"].lower()


def test_initialize_with_an_unknown_version_offers_the_newest() -> None:
    response = make_server(FakeApi()).handle(
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "1999"}}
    )
    assert response["result"]["protocolVersion"] == SUPPORTED_PROTOCOL_VERSIONS[0]


def test_notifications_get_no_answer_and_unknown_methods_an_error() -> None:
    server = make_server(FakeApi())
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}
    error = server.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})["error"]
    assert error["code"] == -32601
    assert server.handle({"id": 5, "method": "ping"})["error"]["code"] == -32600


def test_the_three_tools_are_listed_and_all_read_only() -> None:
    response = make_server(FakeApi()).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = response["result"]["tools"]
    assert [t["name"] for t in tools] == ["search_context", "get_story", "list_backlog"]
    for tool in tools:
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
        assert tool["inputSchema"]["type"] == "object"


def test_unknown_tool_is_an_invalid_params_error() -> None:
    response = call(make_server(FakeApi()), "delete_story")
    assert response["error"]["code"] == -32602


# --- read-only guarantee -------------------------------------------------------------


def test_allow_list_has_only_reads_and_the_search() -> None:
    assert ALLOWED_ROUTES == {
        ("GET", "/stories"),
        ("GET", "/backlog"),
        ("GET", "/backlog/ranking"),
        ("POST", "/context/search"),
    }


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/stories"),
        ("DELETE", "/stories"),
        ("PATCH", "/backlog"),
        ("POST", "/backlog"),
        ("POST", "/ask"),
        ("DELETE", ""),
    ],
)
def test_client_refuses_anything_outside_the_allow_list(method: str, path: str) -> None:
    api = FakeApi()
    client = PoCopilotClient(config(), transport=api)
    with pytest.raises(NotAllowedError):
        client._request(method, path)
    assert api.requests == []


def test_every_tool_only_sends_allowed_requests() -> None:
    api = FakeApi()
    server = make_server(api)
    call(server, "search_context", {"query": "refund window"})
    call(server, "get_story")
    call(server, "list_backlog", {"model": "wsjf"})
    for request in api.requests:
        path = request["url"].removeprefix(BASE).split("?")[0]
        assert (request["method"], path) in ALLOWED_ROUTES
    assert {r["method"] for r in api.requests} <= {"GET", "POST"}
    # The only POST is the search.
    assert [r["url"] for r in api.requests if r["method"] == "POST"] == [f"{BASE}/context/search"]


# --- search_context --------------------------------------------------------------------


def test_search_context_returns_the_passages_and_the_threshold_note() -> None:
    api = FakeApi()
    response = call(make_server(api), "search_context", {"query": "  refund window ", "limit": 2})
    result = response["result"]
    assert result["isError"] is False
    data = result["structuredContent"]
    assert data["query"] == "refund window"
    assert data["threshold"] == 0.35
    assert data["note"] == "1 of 2 passage(s) reach the similarity threshold."
    assert [p["document_title"] for p in data["passages"]] == ["Refund policy", "Release notes"]
    assert json.loads(result["content"][0]["text"]) == data
    [request] = api.requests
    assert request["body"] == {"query": "refund window", "limit": 2}
    assert request["headers"]["X-Workspace-Token"] == TOKEN


def test_search_context_says_when_nothing_is_sufficient() -> None:
    weak = {**SEARCH, "passages": [SEARCH["passages"][1]]}
    api = FakeApi({("POST", f"{BASE}/context/search"): (200, weak)})
    data = call(make_server(api), "search_context", {"query": "pricing"})["result"]
    assert "not sufficient evidence" in data["structuredContent"]["note"]


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"query": "hi"},
        {"query": "x" * 501},
        {"query": "ok query", "limit": 0},
        {"query": "ok query", "limit": True},
        {"query": "ok query", "write": True},
    ],
)
def test_search_context_checks_its_arguments_without_calling_the_api(arguments: dict) -> None:
    api = FakeApi()
    result = call(make_server(api), "search_context", arguments)["result"]
    assert result["isError"] is True
    assert api.requests == []


# --- get_story ---------------------------------------------------------------------------


def test_get_story_without_id_returns_the_latest_and_lists_the_others() -> None:
    data = call(make_server(FakeApi()), "get_story")["result"]["structuredContent"]
    assert data["found"] is True
    assert data["story_id"] == "gen-new"
    assert data["story"]["title"] == "Self-service password reset"
    assert data["edited_sections"] == ["acceptance_criteria"]
    assert data["version_count"] == 2
    assert data["other_stories"] == [
        {"story_id": "gen-old", "title": "Export to CSV", "updated_at": "2026-12-18T11:00:00Z"}
    ]


def test_get_story_by_id_and_unknown_id() -> None:
    server = make_server(FakeApi())
    data = call(server, "get_story", {"story_id": "gen-old"})["result"]["structuredContent"]
    assert data["story"]["title"] == "Export to CSV"
    missing = call(server, "get_story", {"story_id": "nope"})["result"]["structuredContent"]
    assert missing["found"] is False
    assert [s["story_id"] for s in missing["stories"]] == ["gen-new", "gen-old"]


def test_get_story_in_an_empty_workspace() -> None:
    api = FakeApi({("GET", f"{BASE}/stories"): (200, {"stories": []})})
    data = call(make_server(api), "get_story")["result"]["structuredContent"]
    assert data == {
        "found": False,
        "note": "No story is saved in this workspace yet.",
        "stories": [],
    }


# --- list_backlog --------------------------------------------------------------------------


def test_list_backlog_follows_the_final_order_with_decisions_and_links() -> None:
    api = FakeApi()
    data = call(make_server(api), "list_backlog")["result"]["structuredContent"]
    items = data["items"]
    # Final positions first (A #1, C #2), then the rejected B.
    assert [i["title"] for i in items] == ["A", "C", "B"]
    a, c, b = items
    assert a["position"] == 1 and a["computed_position"] == 2
    assert a["horizon"] == "now" and a["objective"] == "Churn below 3%"
    assert a["metric"] == "Monthly churn"
    assert c["waits_for"] == ["A"]
    assert b["position"] is None
    assert b["decision"] == {
        "action": "reject",
        "position": None,
        "reason": "Out of scope",
        "decided_by": "Anonymous (this workspace)",
    }
    assert "description" not in a
    assert [r["url"] for r in api.requests] == [
        f"{BASE}/backlog/ranking?model=rice",
        f"{BASE}/backlog",
    ]


def test_list_backlog_with_descriptions_and_wsjf() -> None:
    api = FakeApi()
    data = call(make_server(api), "list_backlog", {"model": "wsjf", "include_description": True})
    items = data["result"]["structuredContent"]["items"]
    assert items[0]["description"] == "desc A"
    assert api.requests[0]["url"].endswith("?model=wsjf")


def test_list_backlog_rejects_an_unknown_model() -> None:
    api = FakeApi()
    assert call(make_server(api), "list_backlog", {"model": "moscow"})["result"]["isError"]
    assert api.requests == []


# --- errors and the token -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (404, {"detail": "Workspace not found."}, "Workspace not found. Check"),
        (429, {"detail": "Too many"}, "rate limit"),
        (503, {"detail": f"Embeddings down for {TOKEN}"}, "answered 503: Embeddings down for ***"),
        (500, b"<html>oops</html>", "answered 500."),
    ],
)
def test_api_errors_become_readable_tool_errors_without_the_token(
    status: int, payload: Any, expected: str
) -> None:
    api = FakeApi({("GET", f"{BASE}/stories"): (status, payload)})
    log = io.StringIO()
    result = call(make_server(api, log), "get_story")["result"]
    assert result["isError"] is True
    text = result["content"][0]["text"]
    assert expected in text
    assert TOKEN not in text
    assert TOKEN not in log.getvalue()


def test_network_failure_is_a_tool_error_without_the_token() -> None:
    import urllib.error

    api = FakeApi({("GET", f"{BASE}/stories"): (0, urllib.error.URLError(f"refused {TOKEN}"))})
    log = io.StringIO()
    result = call(make_server(api, log), "get_story")["result"]
    assert result["isError"] is True
    assert "Could not reach the PO Copilot API" in result["content"][0]["text"]
    assert TOKEN not in json.dumps(result)
    assert TOKEN not in log.getvalue()


def test_non_json_success_is_an_api_error() -> None:
    api = FakeApi({("GET", f"{BASE}/stories"): (200, b"not json")})
    result = call(make_server(api), "get_story")["result"]
    assert result["isError"] is True


def test_unexpected_crash_does_not_leak_details() -> None:
    def boom(*_: object) -> tuple[int, bytes]:
        raise RuntimeError(f"secret {TOKEN}")

    log = io.StringIO()
    server = Server(
        client_factory=lambda: PoCopilotClient(config(), transport=boom), log=log, secret=TOKEN
    )
    result = call(server, "get_story")["result"]
    assert result["isError"] is True
    assert TOKEN not in json.dumps(result)
    assert TOKEN not in log.getvalue()


def test_api_error_type_is_exported() -> None:
    assert issubclass(ApiError, Exception)


# --- configuration ------------------------------------------------------------------------


def test_config_from_env() -> None:
    cfg = Config.from_env(
        {"PO_COPILOT_WORKSPACE_ID": WORKSPACE_ID, "PO_COPILOT_WORKSPACE_TOKEN": f" {TOKEN} "}
    )
    assert cfg.api_url == "https://po-copilot-api.onrender.com"
    assert cfg.workspace_token == TOKEN


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "Missing PO_COPILOT_WORKSPACE_ID and PO_COPILOT_WORKSPACE_TOKEN"),
        ({"PO_COPILOT_WORKSPACE_ID": WORKSPACE_ID}, "Missing PO_COPILOT_WORKSPACE_TOKEN"),
        (
            {"PO_COPILOT_WORKSPACE_ID": "nope", "PO_COPILOT_WORKSPACE_TOKEN": TOKEN},
            "not a workspace id",
        ),
        (
            {
                "PO_COPILOT_WORKSPACE_ID": WORKSPACE_ID,
                "PO_COPILOT_WORKSPACE_TOKEN": TOKEN,
                "PO_COPILOT_API_URL": "http://api.example.test",
            },
            "must use https",
        ),
    ],
)
def test_bad_config_is_explained(env: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        Config.from_env(env)


def test_local_http_is_allowed_for_development() -> None:
    cfg = Config.from_env(
        {
            "PO_COPILOT_WORKSPACE_ID": WORKSPACE_ID,
            "PO_COPILOT_WORKSPACE_TOKEN": TOKEN,
            "PO_COPILOT_API_URL": "http://localhost:8000/",
        }
    )
    assert cfg.api_url == "http://localhost:8000"


# --- the real stdio entry point --------------------------------------------------------------


def test_stdio_entry_point_lists_tools_and_explains_missing_config() -> None:
    script = Path(__file__).resolve().parents[1] / "run_server.py"
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_backlog", "arguments": {}},
        },
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith("PO_COPILOT_")}
    completed = subprocess.run(
        [sys.executable, str(script)],
        input="\n".join(json.dumps(m) for m in messages) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
        check=True,
    )
    answers = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [a["id"] for a in answers] == [0, 1, 2]
    assert len(answers[1]["result"]["tools"]) == len(TOOLS)
    error = answers[2]["result"]
    assert error["isError"] is True
    assert "Missing PO_COPILOT_WORKSPACE_ID" in error["content"][0]["text"]
    assert "started" in completed.stderr
