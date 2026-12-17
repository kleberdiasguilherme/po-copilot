"""Chunking da ingestao (US-050). Escritos antes do codigo."""

import pytest

from app.chunking import (
    MAX_CHARS,
    MIN_CHARS,
    OVERLAP_CHARS,
    Chunk,
    chunk_text,
    estimate_tokens,
    rebuild_text,
)


def paragraphs(n: int, size: int = 400) -> str:
    # Paragrafos de ~size caracteres, cada um com frases e um numero proprio.
    out = []
    for i in range(n):
        sentence = f"Paragraph {i} says the refund window is {i} days for this plan. "
        body = (sentence * (size // len(sentence) + 1))[:size].rstrip()
        out.append(body + ".")
    return "\n\n".join(out)


def test_short_text_is_one_chunk() -> None:
    chunks = chunk_text("The refund window is 30 days.")

    assert chunks == [
        Chunk(position=0, text="The refund window is 30 days.", char_start=0, char_end=29)
    ]


def test_chunks_stay_between_500_and_800_tokens_except_the_last() -> None:
    chunks = chunk_text(paragraphs(60))

    assert len(chunks) > 3
    for chunk in chunks[:-1]:
        assert MIN_CHARS <= len(chunk.text) <= MAX_CHARS
        assert 500 <= estimate_tokens(chunk.text) <= 800
    assert len(chunks[-1].text) <= MAX_CHARS


def test_consecutive_chunks_overlap_by_about_80_tokens() -> None:
    chunks = chunk_text(paragraphs(60))

    for previous, current in zip(chunks, chunks[1:], strict=False):
        overlap = previous.char_end - current.char_start
        # O comeco do proximo e empurrado ate o fim de uma palavra.
        assert OVERLAP_CHARS - 40 <= overlap <= OVERLAP_CHARS
        assert previous.text.endswith(current.text[:overlap])


def test_positions_are_sequential_and_offsets_match_the_text() -> None:
    text = paragraphs(30)
    chunks = chunk_text(text)

    assert [c.position for c in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert text[chunk.char_start : chunk.char_end] == chunk.text
    assert chunks[0].char_start == 0
    assert chunks[-1].char_end == len(text)


def test_prefers_to_break_between_paragraphs() -> None:
    chunks = chunk_text(paragraphs(30))

    for chunk in chunks[:-1]:
        assert chunk.text.endswith(".")


def test_text_without_spaces_is_cut_hard_and_still_covered() -> None:
    text = "x" * 7000
    chunks = chunk_text(text)

    assert all(len(c.text) <= MAX_CHARS for c in chunks)
    assert rebuild_text(chunks) == text


def test_csv_breaks_on_line_ends() -> None:
    rows = "\n".join(f"{i},customer {i},refund requested,{i * 3} days" for i in range(400))
    chunks = chunk_text("id,name,status,age\n" + rows)

    for chunk in chunks[:-1]:
        assert chunk.text.endswith("days")


@pytest.mark.parametrize("n", [1, 7, 30, 90])
def test_the_document_can_be_rebuilt_from_its_chunks(n: int) -> None:
    # A sessao 5 reindexa sem guardar o documento duas vezes.
    text = paragraphs(n, size=513)

    assert rebuild_text(chunk_text(text)) == text


def test_100_kb_document_stays_within_the_storage_estimate() -> None:
    # ADR-011 conta ~40 trechos por documento cheio (400 por workspace).
    text = paragraphs(250, size=409)
    chunks = chunk_text(text)

    assert len(text.encode("utf-8")) >= 100_000
    assert len(chunks) <= 45


def test_estimate_tokens_is_about_four_characters_each() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
