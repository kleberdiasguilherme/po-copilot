"""Itens de backlog sem banco: campos, proveniencia, CSV e ligacoes (F4-S1, US-065)."""

import uuid

import pytest
from pydantic import ValidationError

from app.backlog import (
    IMPACT_STEPS,
    MAX_ROWS_PER_IMPORT,
    BacklogImportError,
    ItemCreate,
    ItemPatch,
    find_cycle,
    from_opportunity,
    from_story,
    parse_csv,
    provenance_for,
    values_of,
)

HEADER = "id,title,description,reach,impact,confidence,effort,risk,depends_on,cost,status,evidence"


# --- Campos e proveniencia ---------------------------------------------------


def test_filled_fields_get_provenance_and_empty_ones_do_not() -> None:
    fields = ItemCreate(title="Faster login", reach=800, effort=2, description="")

    provenance = provenance_for(values_of(fields), "human")

    assert provenance == {"title": "human", "reach": "human", "effort": "human"}


@pytest.mark.parametrize("impact", IMPACT_STEPS)
def test_impact_accepts_the_rice_steps(impact: float) -> None:
    assert ItemCreate(title="x", impact=impact).impact == impact


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("impact", 1.5),
        ("confidence", 120),
        ("confidence", -1),
        ("effort", 0),
        ("reach", -5),
        ("risk", "huge"),
        ("status", "later"),
    ],
)
def test_values_outside_the_scales_are_rejected(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        ItemCreate.model_validate({"title": "x", field: value})


def test_title_is_required_and_trimmed() -> None:
    with pytest.raises(ValidationError):
        ItemCreate.model_validate({"title": "   "})
    assert ItemCreate(title="  Export to CSV  ").title == "Export to CSV"


def test_evidence_url_must_be_http() -> None:
    with pytest.raises(ValidationError):
        ItemCreate.model_validate(
            {
                "title": "x",
                "evidence": [{"kind": "url", "ref": "javascript:alert(1)", "label": "x"}],
            }
        )
    ok = ItemCreate.model_validate(
        {"title": "x", "evidence": [{"kind": "url", "ref": "https://example.com/a", "label": "a"}]}
    )
    assert ok.evidence is not None and ok.evidence[0].ref == "https://example.com/a"


def test_patch_only_carries_the_fields_sent_and_null_clears_optional_ones() -> None:
    patch = ItemPatch.model_validate({"effort": None, "reach": 300})

    assert values_of(patch) == {"reach": 300, "effort": None}


def test_patch_cannot_clear_a_required_field() -> None:
    with pytest.raises(ValidationError, match="title"):
        ItemPatch.model_validate({"title": None})


def test_dependencies_are_deduplicated() -> None:
    a = uuid.uuid4()
    assert ItemCreate(title="x", dependencies=[a, a]).dependencies == [a]


def test_find_cycle() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    assert find_cycle({a: [b], b: [c], c: []}) is None
    cycle = find_cycle({a: [b], b: [c], c: [a]})
    assert cycle is not None and cycle[0] == cycle[-1]


# --- CSV ---------------------------------------------------------------------


def test_csv_with_the_documented_columns() -> None:
    content = "\n".join(
        [
            HEADER,
            "A-1,Faster login,Cut login time,800,2,80%,2,low,,1500,ready,https://example.com/t/1",
            "A-2,SSO for teams,,120,massive,50,5,high,A-1,,in progress,",
        ]
    )

    parsed = parse_csv(content)

    assert [r.external_id for r in parsed.rows] == ["A-1", "A-2"]
    first, second = parsed.rows[0].fields, parsed.rows[1].fields
    assert (first.reach, first.impact, first.confidence, first.effort) == (800, 2, 80, 2)
    assert first.estimated_cost == 1500 and first.status == "ready" and first.risk == "low"
    assert first.evidence is not None and first.evidence[0].kind == "url"
    assert second.impact == 3.0 and second.status == "in_progress"
    assert parsed.rows[1].depends_on == ["A-1"]
    assert parsed.ignored_columns == []


def test_csv_only_needs_a_title_and_ignores_unknown_columns() -> None:
    parsed = parse_csv("Title,Owner\nDark mode,Ana\n\nOffline mode,Bea\n")

    assert [r.fields.title for r in parsed.rows] == ["Dark mode", "Offline mode"]
    assert parsed.ignored_columns == ["Owner"]
    assert parsed.skipped_empty == 1
    assert parsed.rows[0].fields.reach is None


def test_semicolon_csv_accepts_decimal_comma() -> None:
    parsed = parse_csv("title;effort;impact\nDark mode;1,5;0,5\n")

    assert parsed.rows[0].fields.effort == 1.5
    assert parsed.rows[0].fields.impact == 0.5


def test_comma_csv_rejects_ambiguous_numbers() -> None:
    with pytest.raises(BacklogImportError) as raised:
        parse_csv('title,reach\nDark mode,"1,200"\n')

    assert raised.value.errors == ["Row 1: reach must be a number (got '1,200')"]


def test_invalid_rows_reject_the_whole_file_with_row_numbers() -> None:
    content = "\n".join([HEADER, "A-1,,x,1,1,1,1,,,,,", "A-2,Ok,,1,7,1,1,,,,,"])

    with pytest.raises(BacklogImportError, match="nothing was imported") as raised:
        parse_csv(content)

    assert raised.value.errors[0] == "Row 1: title is empty"
    assert raised.value.errors[1].startswith("Row 2: impact")


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (["A,One,A"], "cannot depend on itself"),
        (["A,One,B"], "'B' is not an id in this file"),
        (["A,One,", "A,Two,"], "repeats row 1"),
        (["A,One,B", "B,Two,A"], "Dependency cycle"),
    ],
)
def test_dependency_problems_in_the_file(rows: list[str], message: str) -> None:
    with pytest.raises(BacklogImportError) as raised:
        parse_csv("\n".join(["id,title,depends_on", *rows]))

    assert any(message in e for e in raised.value.errors)


def test_csv_without_title_column_is_rejected() -> None:
    with pytest.raises(BacklogImportError, match="title column"):
        parse_csv("name,reach\nx,1\n")


def test_csv_row_limit() -> None:
    content = "title\n" + "\n".join(f"Item {i}" for i in range(MAX_ROWS_PER_IMPORT + 1))

    with pytest.raises(BacklogImportError, match="limited to"):
        parse_csv(content)


# --- A partir de story e de oportunidade -------------------------------------


def test_item_from_a_story_links_story_opportunity_and_cited_rows() -> None:
    opp_id = uuid.uuid4()
    row_id = uuid.uuid4()
    story = {
        "title": "Faster refunds",
        "as_a": "support agent",
        "i_want": "to refund in one click",
        "so_that": "customers wait less",
    }
    sources = [
        {
            "kind": "feedback",
            "chunk_id": str(row_id),
            "document_title": "Feedback FB-0014 · ticket",
        },
        {"kind": "document", "chunk_id": str(uuid.uuid4()), "document_title": "Policy"},
    ]
    opportunity = {
        "opportunity_id": str(opp_id),
        "title": "One-click refunds",
        "theme_id": str(uuid.uuid4()),
        "theme_name": "Slow refunds",
    }

    linked = from_story("a" * 32, story, sources, opportunity, opportunity_linked=True)

    assert linked.fields.title == "Faster refunds"
    assert linked.fields.description == (
        "As a support agent, I want to refund in one click, so that customers wait less."
    )
    kinds = [(e.kind, e.ref) for e in linked.fields.evidence or []]
    assert kinds == [("story", "a" * 32), ("opportunity", str(opp_id)), ("feedback", str(row_id))]
    assert linked.opportunity_id == opp_id
    assert linked.story == {"generation_id": "a" * 32, "title": "Faster refunds"}


def test_item_from_a_story_whose_opportunity_is_gone_keeps_only_the_snapshot() -> None:
    opportunity = {
        "opportunity_id": str(uuid.uuid4()),
        "title": "x",
        "theme_id": str(uuid.uuid4()),
        "theme_name": "y",
    }
    story = {"title": "t", "as_a": "an admin", "i_want": "a", "so_that": "b"}

    linked = from_story("b" * 32, story, None, opportunity, opportunity_linked=False)

    assert linked.opportunity_id is None
    assert linked.opportunity == opportunity
    assert linked.fields.description.startswith("As an admin,")


def test_item_from_an_opportunity_cites_theme_size_and_sample_rows() -> None:
    opp_id, theme_id, row_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    linked = from_opportunity(
        opp_id,
        "Faster dashboard",
        "If the dashboard loads in under 2 s, fewer admins open tickets.",
        theme_id,
        "Slow dashboard",
        44,
        "strong",
        [(row_id, "Feedback FB-0001 · ticket · 2026-11-03")],
    )

    assert linked.fields.title == "Faster dashboard"
    assert linked.fields.description.startswith("If the dashboard")
    evidence = linked.fields.evidence or []
    assert evidence[0].kind == "opportunity"
    assert "44 feedback rows" in evidence[0].label and "strong evidence" in evidence[0].label
    assert (evidence[1].kind, evidence[1].ref) == ("feedback", str(row_id))
    assert linked.opportunity_id == opp_id
    assert linked.opportunity is not None and linked.opportunity["row_count"] == 44
