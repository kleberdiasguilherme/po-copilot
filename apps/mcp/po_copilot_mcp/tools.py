"""The three read-only tools and how their results are shaped.

Every tool is annotated `readOnlyHint: true` and only calls the read methods of
`PoCopilotClient` (which also refuses anything outside its allow-list). The
results are JSON text, plus `structuredContent` for clients that read it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from .client import PoCopilotClient

READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    # Only the user's own PO Copilot workspace, not the open web.
    "openWorldHint": False,
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_context",
        "title": "Search workspace documents",
        "description": (
            "Search the documents of the user's PO Copilot workspace and return the closest "
            "passages, most similar first, with the document title and similarity. Read-only: "
            "no model is called and nothing is stored. Passages with above_threshold=false "
            "are the closest ones, not sufficient evidence: do not state them as facts. "
            "Cite the document title when you use a passage."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 3,
                    "maxLength": 500,
                    "description": "What to look for, in natural language.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 6,
                    "description": "How many passages to return.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": {"title": "Search workspace documents", **READ_ONLY},
    },
    {
        "name": "get_story",
        "title": "Get a saved user story",
        "description": (
            "Get a user story saved in the PO Copilot workspace: the latest one, or the one "
            "with the given story_id. Returns the story sections (assumptions marked "
            "[confirm] are NOT confirmed facts), the sources it cites, which sections the "
            "user edited, and the list of other saved stories (id and title). Read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "story_id": {
                    "type": "string",
                    "description": "The story id (generation_id). Omit for the latest story.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {"title": "Get a saved user story", **READ_ONLY},
    },
    {
        "name": "list_backlog",
        "title": "List the ranked backlog",
        "description": (
            "List the backlog items of the PO Copilot workspace in ranked order. Positions "
            "and scores are computed in code (RICE or WSJF) and include the user's own "
            "decisions (pinned or rejected items, with the reason). Each item has its status, "
            "Now/Next/Later horizon, linked objective and metric. Read-only: nothing is "
            "re-ranked or saved."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {
                    "type": "string",
                    "enum": ["rice", "wsjf"],
                    "default": "rice",
                    "description": "Prioritization model of the computed ranking.",
                },
                "include_description": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include each item's description.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {"title": "List the ranked backlog", **READ_ONLY},
    },
]

TOOL_NAMES = frozenset(t["name"] for t in TOOLS)


class ToolInputError(Exception):
    """The arguments do not match the tool's input schema."""


def _only(arguments: dict[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(arguments) - allowed)
    if extra:
        raise ToolInputError("Unknown argument(s): " + ", ".join(extra))


# --- search_context -------------------------------------------------------------


def search_context(client: PoCopilotClient, arguments: dict[str, Any]) -> dict[str, Any]:
    _only(arguments, {"query", "limit"})
    query = arguments.get("query")
    if not isinstance(query, str) or not 3 <= len(query.strip()) <= 500:
        raise ToolInputError("query must be a text of 3 to 500 characters.")
    limit = arguments.get("limit", 6)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ToolInputError("limit must be an integer from 1 to 10.")
    body = client.search_context(query.strip(), limit)
    passages = [
        {
            "document_title": p.get("document_title"),
            "document_id": p.get("document_id"),
            "chunk_id": p.get("chunk_id"),
            "similarity": p.get("similarity"),
            "above_threshold": p.get("above_threshold"),
            "text": p.get("text"),
        }
        for p in body.get("passages", [])
    ]
    above = sum(1 for p in passages if p["above_threshold"])
    if not passages:
        note = "The workspace has no documents, or none matched."
    elif above == 0:
        note = (
            "No passage reaches the similarity threshold: the documents do not answer this. "
            "The passages below are the closest, not sufficient evidence."
        )
    else:
        note = f"{above} of {len(passages)} passage(s) reach the similarity threshold."
    return {
        "query": query.strip(),
        "threshold": body.get("threshold"),
        "note": note,
        "passages": passages,
    }


# --- get_story --------------------------------------------------------------------


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    story = record.get("story") or {}
    return {
        "story_id": record.get("generation_id"),
        "title": story.get("title") if isinstance(story, dict) else None,
        "updated_at": record.get("updated_at"),
    }


def get_story(client: PoCopilotClient, arguments: dict[str, Any]) -> dict[str, Any]:
    _only(arguments, {"story_id"})
    story_id = arguments.get("story_id")
    if story_id is not None and (not isinstance(story_id, str) or not story_id.strip()):
        raise ToolInputError("story_id must be a non-empty text, or omitted.")
    stories = client.list_stories().get("stories", [])
    if not stories:
        return {"found": False, "note": "No story is saved in this workspace yet.", "stories": []}
    if story_id is None:
        chosen = stories[0]  # the API lists the most recent first
    else:
        matches = [s for s in stories if s.get("generation_id") == story_id.strip()]
        if not matches:
            return {
                "found": False,
                "note": f"No saved story has the id {story_id.strip()!r}.",
                "stories": [_summary(s) for s in stories],
            }
        chosen = matches[0]
    return {
        "found": True,
        "story_id": chosen.get("generation_id"),
        "prompt_version": chosen.get("prompt_version"),
        "created_at": chosen.get("created_at"),
        "updated_at": chosen.get("updated_at"),
        "edited_sections": chosen.get("edited_sections", []),
        "version_count": len(chosen.get("versions") or []),
        "input": chosen.get("input"),
        "story": chosen.get("story"),
        "sources": chosen.get("sources"),
        "opportunity": chosen.get("opportunity") if chosen.get("opportunity_linked") else None,
        "other_stories": [_summary(s) for s in stories if s is not chosen],
    }


# --- list_backlog -------------------------------------------------------------------


def list_backlog(client: PoCopilotClient, arguments: dict[str, Any]) -> dict[str, Any]:
    _only(arguments, {"model", "include_description"})
    model = arguments.get("model", "rice")
    if model not in ("rice", "wsjf"):
        raise ToolInputError('model must be "rice" or "wsjf".')
    include_description = arguments.get("include_description", False)
    if not isinstance(include_description, bool):
        raise ToolInputError("include_description must be true or false.")
    ranking = client.backlog_ranking(model)
    items = {i.get("item_id"): i for i in client.list_backlog().get("items", [])}
    titles = {item_id: i.get("title") for item_id, i in items.items()}

    def order(row: dict[str, Any]) -> tuple[int, int]:
        final = row.get("final_position")
        if final is not None:
            return (0, final)
        computed = row.get("position")
        return (1, computed) if computed is not None else (2, 0)

    rows = sorted(ranking.get("rows", []), key=order)
    out = []
    for row in rows:
        item = items.get(row.get("item_id"), {})
        decision = row.get("decision")
        entry: dict[str, Any] = {
            "item_id": row.get("item_id"),
            "title": row.get("title"),
            "position": row.get("final_position"),
            "computed_position": row.get("position"),
            "score": row.get("score"),
            "explanation": row.get("explanation"),
            "excluded": row.get("excluded"),
            "missing": row.get("missing", []),
            "waits_for": [titles.get(i, i) for i in row.get("waits_for", [])],
            "decision": (
                {
                    "action": decision.get("action"),
                    "position": decision.get("position"),
                    "reason": decision.get("reason"),
                    "decided_by": decision.get("decided_by"),
                }
                if decision
                else None
            ),
            "status": item.get("status"),
            "horizon": item.get("horizon"),
            "objective": item.get("objective_title"),
            "metric": item.get("metric_name"),
        }
        if include_description:
            entry["description"] = item.get("description")
        out.append(entry)
    return {
        "model": model,
        "note": (
            "position is the order after the user's decisions; computed_position is the "
            "code's ranking. A null position means rejected or not ranked (see excluded)."
        ),
        "items": out,
    }


HANDLERS: dict[str, Callable[[PoCopilotClient, dict[str, Any]], dict[str, Any]]] = {
    "search_context": search_context,
    "get_story": get_story,
    "list_backlog": list_backlog,
}


def as_text(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, indent=2)
