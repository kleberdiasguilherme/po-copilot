"""Export and delete confirmation helpers (F8-S3, US-086). No database: the
integration side is in test_workspaces_db.py."""

from app import workspace_data


def test_confirmation_names_the_main_kinds_and_groups_the_rest() -> None:
    counts = {table.name: 0 for table in workspace_data.WORKSPACE_TABLES}
    counts |= {"documents": 2, "chunks": 9, "stories": 1, "story_versions": 3, "audit_log": 4}

    confirmation = workspace_data.confirmation(counts)

    assert confirmation["documents"] == 2
    assert confirmation["passages"] == 9
    assert confirmation["stories"] == 1
    assert confirmation["other records"] == 7
    assert sum(confirmation.values()) == sum(counts.values())


def test_confirmation_labels_are_workspace_tables() -> None:
    names = {table.name for table in workspace_data.WORKSPACE_TABLES}

    assert set(workspace_data.CONFIRMATION_LABELS) <= names


def test_document_text_is_rebuilt_from_its_passages_in_order() -> None:
    documents = [{"id": "d1", "title": "A"}, {"id": "d2", "title": "Empty"}]
    chunks = [
        {"document_id": "d1", "position": 1, "text": "world.", "char_start": 6, "char_end": 12},
        {"document_id": "d1", "position": 0, "text": "Hello ", "char_start": 0, "char_end": 6},
    ]

    rebuilt = workspace_data._with_document_text(documents, chunks)

    assert rebuilt[0]["text"] == "Hello world."
    assert rebuilt[1]["text"] == ""
    assert rebuilt[0]["title"] == "A"


def test_vectors_are_never_exported() -> None:
    chunks = next(t for t in workspace_data.WORKSPACE_TABLES if t.name == "chunks")

    assert "embedding" in chunks.excluded
