"""Abuse limits in one place (F8-S2, US-085): every module uses app/limits.py."""

from app import (
    backlog,
    feedback_import,
    limits,
    main,
    stories,
    story_context,
    workflow,
    workspaces,
)


def max_length(model: type, field: str) -> int:
    for meta in model.model_fields[field].metadata:
        if hasattr(meta, "max_length"):
            return meta.max_length
    raise AssertionError(f"{model.__name__}.{field} has no max_length")


def test_modules_use_the_central_limits() -> None:
    assert workspaces.MAX_DOCUMENTS == limits.MAX_DOCUMENTS_PER_WORKSPACE
    assert workspaces.MAX_DOCUMENT_BYTES == limits.MAX_DOCUMENT_BYTES
    assert stories.MAX_STORIES == limits.MAX_STORIES_PER_WORKSPACE
    assert workflow.MAX_MODEL_CALLS == limits.MAX_MODEL_CALLS_PER_WORKFLOW_RUN
    assert workflow.MAX_RUNS_PER_WORKSPACE == limits.MAX_WORKFLOW_RUNS_PER_WORKSPACE
    assert feedback_import.MAX_ROWS_PER_IMPORT == limits.MAX_FEEDBACK_ROWS_PER_IMPORT
    assert feedback_import.MAX_CONTENT_BYTES == limits.MAX_FEEDBACK_IMPORT_BYTES
    assert backlog.MAX_ITEMS_PER_WORKSPACE == limits.MAX_BACKLOG_ITEMS_PER_WORKSPACE
    assert backlog.MAX_IMPORT_BYTES == limits.MAX_BACKLOG_IMPORT_BYTES


def test_request_models_use_the_central_input_limits() -> None:
    assert max_length(main.UserStoryRequest, "description") == limits.MAX_DESCRIPTION_CHARS
    assert max_length(workflow.StartRequest, "description") == limits.MAX_DESCRIPTION_CHARS
    assert max_length(main.AskRequest, "question") == limits.MAX_QUESTION_CHARS
    assert max_length(main.ContextSearchRequest, "query") == limits.MAX_QUESTION_CHARS
    assert max_length(story_context.SourceSelection, "document_ids") == (
        limits.MAX_SOURCE_DOCUMENTS_PER_STORY
    )
    # Sources of a story can name every document of a workspace, no more.
    assert limits.MAX_SOURCE_DOCUMENTS_PER_STORY == limits.MAX_DOCUMENTS_PER_WORKSPACE


def test_summary_lists_every_limit_and_rate_limits_come_from_config() -> None:
    summary = limits.summary()
    assert summary["MAX_DOCUMENTS_PER_WORKSPACE"] == 10
    assert summary["MAX_MODEL_CALLS_PER_WORKFLOW_RUN"] == 4
    assert all(value > 0 for value in summary.values())
    rates = limits.rate_limits()
    # ADR-016 (revisao de 20/12): 10 por IP por hora, 40 por dia no total.
    assert rates["rate_limit_requests"] == 10
    assert rates["daily_generation_quota"] == 40
    assert rates["ask_rate_limit_requests"] == 60
