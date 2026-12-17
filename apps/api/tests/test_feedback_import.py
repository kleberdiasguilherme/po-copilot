"""Importacao e limpeza de feedback, sem banco (F3, US-061).

O dataset sintetico da F3-S1 tem gabarito: 30 linhas de ruido e 13
duplicatas exatas. A limpeza tem de achar exatamente essas, sem marcar
nenhuma linha de tema como ruido nem juntar textos diferentes.
"""

import csv
import tracemalloc
from datetime import date
from pathlib import Path

import pytest

from app.feedback_import import (
    MAX_CONTENT_BYTES,
    MAX_ROWS_PER_IMPORT,
    ColumnMapping,
    DuplicateLink,
    FeedbackImportError,
    FeedbackTooLargeError,
    ImportRequest,
    find_duplicates,
    noise_reason,
    parse_csv,
    parse_paste,
    parse_request,
)

FIXTURES = Path(__file__).resolve().parents[3] / "evals" / "fixtures" / "feedback"
DATASET = FIXTURES / "saas_feedback_synthetic.csv"
LABELS = FIXTURES / "saas_feedback_labels.csv"
FULL_MAPPING = ColumnMapping(text="text", id="id", date="date", source="source", segment="segment")


def labels() -> dict[str, tuple[str, str]]:
    with LABELS.open(encoding="utf-8", newline="") as f:
        return {r["id"]: (r["label"], r["duplicate_of"]) for r in csv.DictReader(f)}


def dataset_rows():
    return parse_csv(DATASET.read_text(encoding="utf-8"), FULL_MAPPING).rows


# --- Dataset sintetico (gabarito da F3-S1) -------------------------------------


def test_synthetic_dataset_imports_every_row_with_its_original_id() -> None:
    parsed = parse_csv(DATASET.read_text(encoding="utf-8"), FULL_MAPPING)

    assert len(parsed.rows) == 300
    assert parsed.skipped_empty == 0
    assert parsed.invalid_dates == 0
    first = parsed.rows[0]
    assert first.row_number == 1
    assert first.original_id == "FB-0001"
    assert first.feedback_date == date(2026, 10, 1)
    assert first.source == "ticket"
    assert first.segment == "mid-market"
    assert first.text == "The export ignores the filters I applied."


def test_noise_flags_exactly_the_labelled_noise_rows() -> None:
    gold = labels()

    flagged = {r.original_id for r in dataset_rows() if noise_reason(r.text)}

    expected = {id_ for id_, (label, _) in gold.items() if label == "noise"}
    assert flagged == expected
    assert len(flagged) == 30


def test_duplicates_match_the_labelled_groups_and_nothing_else() -> None:
    gold = labels()
    rows = [r for r in dataset_rows() if not noise_reason(r.text)]

    links = find_duplicates([r.text for r in rows])

    found = {
        rows[i].original_id: rows[link.canonical].original_id
        for i, link in enumerate(links)
        if link is not None
    }
    expected = {id_: dup for id_, (_, dup) in gold.items() if dup}
    assert found == expected
    assert len(found) == 13
    assert all(link is None or link.kind == "exact" for link in links)


# --- Gherkin: duplicatas agrupadas, nao apagadas -------------------------------


def test_two_identical_rows_are_one_group_of_two_and_both_ids_stay() -> None:
    content = (
        "id,text\n"
        "A-1,The export to PDF fails every time.\n"
        "A-2,the export to PDF   fails every time.\n"
    )

    parsed = parse_csv(content, ColumnMapping(text="text", id="id"))
    links = find_duplicates([r.text for r in parsed.rows])

    assert [r.original_id for r in parsed.rows] == ["A-1", "A-2"]
    assert links == [None, DuplicateLink(canonical=0, kind="exact")]
    group = [i for i, link in enumerate(links) if link is None or link.canonical == 0]
    assert len(group) == 2


# --- Duplicatas quase iguais ---------------------------------------------------


def test_long_sentence_with_one_word_changed_is_a_near_duplicate() -> None:
    base = (
        "Every time I open the monthly revenue report with more than ten projects selected "
        "the page freezes for almost a minute and then shows a timeout error message"
    )
    texts = [base, base.replace("almost", "nearly"), "Something completely different here."]

    links = find_duplicates(texts)

    assert links[0] is None
    assert links[1] == DuplicateLink(canonical=0, kind="near")
    assert links[2] is None


def test_short_sentences_with_one_word_changed_are_not_duplicates() -> None:
    links = find_duplicates(["I was charged twice this month.", "I was charged twice last month."])

    assert links == [None, None]


def test_paraphrase_is_not_a_duplicate() -> None:
    # Mesmo tema, outras palavras: isso e da clusterizacao (sessao 3).
    links = find_duplicates(["The app is very slow.", "Loading takes forever on every page."])

    assert links == [None, None]


def test_groups_point_to_the_first_row_even_when_linked_through_a_later_one() -> None:
    base = "the dashboard takes more than thirty seconds to load whenever i open it in the morning"
    texts = ["Unrelated row about billing and invoices.", base, base.upper(), base + "!"]

    links = find_duplicates(texts)

    assert links[0] is None and links[1] is None
    assert links[2] == DuplicateLink(1, "exact")
    assert links[3] is not None and links[3].canonical == 1


def test_find_duplicates_handles_empty_and_single_inputs() -> None:
    assert find_duplicates([]) == []
    assert find_duplicates(["only one"]) == [None]


# --- Ruido ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("ok", "placeholder"),
        ("teste", "placeholder"),
        ("lorem ipsum", "placeholder"),
        ("sem comentários", "placeholder"),
        ("test test test test", "placeholder"),
        ("-", "too_short"),
        ("10", "too_short"),
        ("App crashes", "too_short"),
        ("Falta modo escuro.", None),
        ("I was charged twice this month.", None),
    ],
)
def test_noise_reason(text: str, reason: str | None) -> None:
    assert noise_reason(text) == reason


# --- Entrada -------------------------------------------------------------------


def test_paste_makes_one_item_per_non_empty_line_with_its_line_number() -> None:
    parsed = parse_paste("﻿First complaint here please\r\n\r\n  Second one about billing  \n")

    assert [(r.row_number, r.text) for r in parsed.rows] == [
        (1, "First complaint here please"),
        (3, "Second one about billing"),
    ]
    assert parsed.source_format == "paste"
    assert all(r.original_id is None for r in parsed.rows)


def test_csv_with_semicolon_quotes_and_missing_cells() -> None:
    content = (
        'Comentário;Origem;Quando\n"Lento, muito lento; trava";Ticket ;2026-11-03T10:00\nSó isso\n'
    )

    parsed = parse_csv(
        content, ColumnMapping(text="Comentário", source="Origem", date="Quando"), ";"
    )

    assert parsed.rows[0].text == "Lento, muito lento; trava"
    assert parsed.rows[0].source == "ticket"
    assert parsed.rows[0].feedback_date == date(2026, 11, 3)
    assert parsed.rows[1].text == "Só isso"
    assert parsed.rows[1].source is None


def test_invalid_dates_are_counted_and_left_empty() -> None:
    parsed = parse_csv(
        "text,date\nslow page load today,03/11/2026\n", ColumnMapping(text="text", date="date")
    )

    assert parsed.invalid_dates == 1
    assert parsed.rows[0].feedback_date is None


def test_rows_without_text_are_skipped_and_counted() -> None:
    parsed = parse_csv(
        "id,text\n1,\n2,   \n3,real feedback text\n", ColumnMapping(text="text", id="id")
    )

    assert parsed.skipped_empty == 2
    assert [r.row_number for r in parsed.rows] == [3]


def test_long_text_is_truncated_and_counted() -> None:
    parsed = parse_paste("word " * 1000)

    assert len(parsed.rows[0].text) == 2000
    assert parsed.truncated == 1


def test_mapping_to_a_missing_column_is_an_error_without_echoing_content() -> None:
    with pytest.raises(FeedbackImportError) as exc:
        parse_csv("comment\nsecret customer text\n", ColumnMapping(text="text"))

    assert "secret" not in str(exc.value)
    assert '"text"' in str(exc.value)


def test_repeated_header_names_are_an_error() -> None:
    with pytest.raises(FeedbackImportError):
        parse_csv("text,text\na,b\n", ColumnMapping(text="text"))


def test_csv_without_text_rows_is_an_error() -> None:
    with pytest.raises(FeedbackImportError):
        parse_csv("text\n\n", ColumnMapping(text="text"))


def test_more_than_2000_rows_is_too_large() -> None:
    content = "text\n" + "".join(
        f"feedback row number {i}\n" for i in range(MAX_ROWS_PER_IMPORT + 1)
    )

    with pytest.raises(FeedbackTooLargeError):
        parse_csv(content, ColumnMapping(text="text"))


def test_exactly_2000_rows_is_accepted() -> None:
    content = "text\n" + "".join(f"feedback row number {i}\n" for i in range(MAX_ROWS_PER_IMPORT))

    assert len(parse_csv(content, ColumnMapping(text="text")).rows) == MAX_ROWS_PER_IMPORT


def test_content_over_the_byte_limit_is_too_large() -> None:
    with pytest.raises(FeedbackTooLargeError):
        parse_paste("x" * (MAX_CONTENT_BYTES + 1))


def test_empty_content_and_nul_bytes_are_errors() -> None:
    with pytest.raises(FeedbackImportError):
        parse_paste("  \n ")
    with pytest.raises(FeedbackImportError):
        parse_paste("abc\x00def")


def test_csv_request_without_mapping_is_an_error() -> None:
    with pytest.raises(FeedbackImportError):
        parse_request(ImportRequest(format="csv", content="text\nabc def ghi\n"))


# --- Memoria (Render free: 512 MB) ---------------------------------------------


def test_peak_memory_of_parsing_and_cleaning_2000_rows() -> None:
    # 2.000 linhas reais do dataset (repetidas com um sufixo, para nao virarem
    # todas duplicatas exatas), no tamanho maximo de uma importacao.
    base = [r.text for r in dataset_rows()]
    lines = [f'"{base[i % len(base)]} (case {i})"' for i in range(MAX_ROWS_PER_IMPORT)]
    content = "text\n" + "\n".join(lines) + "\n"

    tracemalloc.start()
    try:
        parsed = parse_csv(content, ColumnMapping(text="text"))
        texts = [r.text for r in parsed.rows if not noise_reason(r.text)]
        find_duplicates(texts)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    print(f"peak memory for {MAX_ROWS_PER_IMPORT} rows: {peak / 1024 / 1024:.1f} MB")
    # Medido em 17/12: ~32 MB (a matriz 2.000 x 4.096 em float32).
    assert peak < 48 * 1024 * 1024
