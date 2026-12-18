"""Abuse limits in one place (F8-S2, US-085, ADR-002).

Every cap that bounds what one visitor can send, store or make the model do
lives here; the modules import it from here instead of keeping their own copy.
`tests/test_limits.py` checks that each module uses these exact values, so a
limit cannot drift in one place and stay old in another.

Three kinds of limit:
- **input size** — what one request may carry (it also caps the cost of one call:
  the text goes whole to the model or to the embedding);
- **stored per workspace** — documents, stories, runs, rows (storage on the free
  Neon plan, ADR-011);
- **calls per flow** — model calls one workflow run may make (cost, ADR-014).

Rate limits per IP and the daily demo quota stay in `config.py`, because the
operator can change them in the Render environment without a deploy;
`rate_limits()` lists them next to these for review.

No imports from the app: any module can import this one without a cycle.
"""

# --- Input size per request --------------------------------------------------

# Problem description of a story (generator, workflow, opportunity story).
MAX_DESCRIPTION_CHARS = 4000
# A question to the documents, and a context search (MCP).
MAX_QUESTION_CHARS = 500
# One document, as UTF-8 text.
MAX_DOCUMENT_BYTES = 100 * 1024
# Documents chosen as sources of one story.
MAX_SOURCE_DOCUMENTS_PER_STORY = 10
# One feedback CSV import: rows and bytes.
MAX_FEEDBACK_ROWS_PER_IMPORT = 2000
MAX_FEEDBACK_IMPORT_BYTES = 1024 * 1024
# One backlog CSV import.
MAX_BACKLOG_IMPORT_BYTES = 256 * 1024

# --- Stored per workspace ----------------------------------------------------

MAX_DOCUMENTS_PER_WORKSPACE = 10
MAX_STORIES_PER_WORKSPACE = 20
MAX_BACKLOG_ITEMS_PER_WORKSPACE = 200
MAX_WORKFLOW_RUNS_PER_WORKSPACE = 20

# --- Calls per flow ----------------------------------------------------------

# Model calls in one refinement-package run (two steps call the model; each can
# be generated again once). The run costs one generation of the demo quota.
MAX_MODEL_CALLS_PER_WORKFLOW_RUN = 4


def summary() -> dict[str, int]:
    """Every limit of this module by name, for review and for the tests."""
    return {
        name: value
        for name, value in globals().items()
        if name.startswith("MAX_") and isinstance(value, int)
    }


def rate_limits() -> dict[str, int]:
    """The per-IP rate limits and daily quotas (defaults; env can override)."""
    from app.config import Settings  # local import: config reads the environment

    fields = Settings.model_fields
    return {
        name: int(field.default)
        for name, field in fields.items()
        if name.endswith(("_requests", "_quota"))
    }
