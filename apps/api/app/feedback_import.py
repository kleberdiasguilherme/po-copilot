"""Importacao e limpeza de feedback bruto (F3, US-061). Logica pura, sem banco.

Entrada: um CSV com o mapeamento de colunas escolhido na tela (texto, id,
data, fonte, segmento) ou texto colado, um item por linha. Tudo aqui roda
antes de gravar e sem chamar API nenhuma.

Limpeza, sem apagar nada:
- ruido: texto curto demais (menos de 3 palavras) ou de enchimento ("ok",
  "teste", "lorem ipsum") ganha um motivo; a linha continua la;
- duplicatas: texto identico (sem diferenca de maiusculas e espacos) ou
  cosseno >= 0,95 apontam para a primeira linha do grupo, que conta quantas
  tem.

O cosseno aqui e lexical (palavras e pares de palavras, num vetor de tamanho
fixo com hashing, em numpy), nao de embeddings: acha a mesma frase com uma
palavra trocada ou outra pontuacao, sem chamar a Voyage na importacao (que
fica rapida, gratis e deterministica). Parafrase com outras palavras nao e
duplicata: e o mesmo tema, e isso e trabalho da clusterizacao da sessao 3.

Memoria: 2.000 linhas x 4.096 dimensoes em float32 = 32 MB, e a similaridade
e calculada em blocos de 256 linhas (2 MB por bloco). O teste mede o pico.
"""

import csv
import io
import re
import zlib
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from app import limits

MAX_ROWS_PER_IMPORT = limits.MAX_FEEDBACK_ROWS_PER_IMPORT
# Soma do texto de todas as linhas de um workspace (ver feedback_store.py).
MAX_CONTENT_BYTES = limits.MAX_FEEDBACK_IMPORT_BYTES
MAX_TEXT_CHARS = 2000
MAX_ID_CHARS = 128
MAX_LABEL_CHARS = 64
NEAR_DUPLICATE_THRESHOLD = 0.95
MIN_WORDS = 3

HASH_DIMENSIONS = 4096
BLOCK_ROWS = 256

NoiseReason = Literal["too_short", "placeholder"]
DuplicateKind = Literal["exact", "near"]


class FeedbackImportError(Exception):
    """Entrada invalida. A mensagem e fixa e nunca repete o conteudo enviado."""


class FeedbackTooLargeError(FeedbackImportError):
    """Texto demais ou linhas demais numa importacao (a API responde 413)."""


class ColumnMapping(BaseModel):
    """Qual coluna do CSV (pelo nome no cabecalho) vira cada campo."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=200)
    id: str | None = Field(default=None, max_length=200)
    date: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=200)
    segment: str | None = Field(default=None, max_length=200)


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["csv", "paste"]
    content: str
    mapping: ColumnMapping | None = None
    delimiter: Literal[",", ";", "\t"] = ","


@dataclass(frozen=True)
class FeedbackRow:
    row_number: int
    text: str
    original_id: str | None = None
    feedback_date: date | None = None
    source: str | None = None
    segment: str | None = None


@dataclass(frozen=True)
class ParsedImport:
    source_format: Literal["csv", "paste"]
    rows: list[FeedbackRow]
    skipped_empty: int
    invalid_dates: int
    truncated: int


# --- Entrada -----------------------------------------------------------------


def _normalize(raw: str) -> str:
    text = raw.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in text:
        raise FeedbackImportError("The content must be UTF-8 text.")
    if not text.strip():
        raise FeedbackImportError("The content is empty.")
    if len(text.encode("utf-8")) > MAX_CONTENT_BYTES:
        raise FeedbackTooLargeError(
            f"Feedback imports are limited to {MAX_CONTENT_BYTES // 1024} KB of text."
        )
    return text


def _label(value: str) -> str | None:
    cleaned = " ".join(value.split()).lower()
    return cleaned[:MAX_LABEL_CHARS] or None


def _parse_date(value: str) -> tuple[date | None, bool]:
    """(data, invalida?). Aceita ISO (2026-11-03, ou com hora depois)."""
    cleaned = value.strip()
    if not cleaned:
        return None, False
    try:
        return date.fromisoformat(cleaned[:10]), False
    except ValueError:
        return None, True


def _too_many_rows() -> FeedbackTooLargeError:
    return FeedbackTooLargeError(
        f"An import is limited to {MAX_ROWS_PER_IMPORT} rows."
        " Split the file and import it in parts."
    )


def parse_paste(content: str) -> ParsedImport:
    """Um item por linha nao vazia."""
    text = _normalize(content)
    rows: list[FeedbackRow] = []
    truncated = 0
    for number, line in enumerate(text.split("\n"), start=1):
        cleaned = line.strip()
        if not cleaned:
            continue
        if len(rows) >= MAX_ROWS_PER_IMPORT:
            raise _too_many_rows()
        if len(cleaned) > MAX_TEXT_CHARS:
            cleaned = cleaned[:MAX_TEXT_CHARS]
            truncated += 1
        rows.append(FeedbackRow(row_number=number, text=cleaned))
    return ParsedImport("paste", rows, 0, 0, truncated)


def parse_csv(content: str, mapping: ColumnMapping, delimiter: str = ",") -> ParsedImport:
    """As linhas do CSV, com as colunas mapeadas. A primeira linha e o
    cabecalho; row_number conta as linhas de dados a partir de 1."""
    text = _normalize(content)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header = next(reader)
    except (StopIteration, csv.Error) as exc:
        raise FeedbackImportError("The CSV has no header row.") from exc
    names = [h.strip() for h in header]
    if len(set(names)) != len(names):
        raise FeedbackImportError("The CSV header has repeated column names.")
    positions: dict[str, int] = {}
    for field, column in mapping.model_dump().items():
        if column is None:
            continue
        if column not in names:
            raise FeedbackImportError(f'The column mapped to "{field}" is not in the CSV header.')
        positions[field] = names.index(column)

    rows: list[FeedbackRow] = []
    skipped = invalid_dates = truncated = 0
    try:
        for number, record in enumerate(reader, start=1):

            def cell(field: str, record: list[str] = record) -> str:
                index = positions.get(field)
                return record[index] if index is not None and index < len(record) else ""

            body = " ".join(cell("text").split())
            if not body:
                skipped += 1
                continue
            if len(rows) >= MAX_ROWS_PER_IMPORT:
                raise _too_many_rows()
            if len(body) > MAX_TEXT_CHARS:
                body = body[:MAX_TEXT_CHARS]
                truncated += 1
            when, bad_date = _parse_date(cell("date"))
            invalid_dates += bad_date
            original_id = cell("id").strip()[:MAX_ID_CHARS] or None
            rows.append(
                FeedbackRow(
                    row_number=number,
                    text=body,
                    original_id=original_id,
                    feedback_date=when,
                    source=_label(cell("source")),
                    segment=_label(cell("segment")),
                )
            )
    except csv.Error as exc:
        raise FeedbackImportError(
            "The CSV could not be read (check quotes and delimiter)."
        ) from exc
    if not rows:
        raise FeedbackImportError('No row has text in the column mapped to "text".')
    return ParsedImport("csv", rows, skipped, invalid_dates, truncated)


def parse_request(request: ImportRequest) -> ParsedImport:
    if request.format == "paste":
        return parse_paste(request.content)
    if request.mapping is None:
        raise FeedbackImportError('A CSV import needs a column mapping with at least "text".')
    return parse_csv(request.content, request.mapping, request.delimiter)


# --- Ruido -------------------------------------------------------------------

_WORD = re.compile(r"[^\W\d_]{2,}")
# Palavras que, sozinhas, nao dizem nada sobre o produto (EN e PT).
_PLACEHOLDER_WORDS = frozenset(
    "ok okay okk fine good bom boa nice test teste testing tested asdf qwerty lorem ipsum dolor"
    " sit amet xxx aaa na none nada nothing no não nao sim yes comment comments comentário"
    " comentários comentario comentarios sem idk tudo certo hi oi hello".split()
)


def noise_reason(text: str) -> NoiseReason | None:
    words = [w.casefold() for w in _WORD.findall(text)]
    if words and all(w in _PLACEHOLDER_WORDS for w in words):
        return "placeholder"
    if len(words) < MIN_WORDS:
        return "too_short"
    return None


# --- Duplicatas --------------------------------------------------------------


def exact_key(text: str) -> str:
    return " ".join(text.casefold().split())


def _features(key: str) -> list[str]:
    tokens = re.findall(r"\w+", key)
    return tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:], strict=False)]


def _vectors(keys: list[str]) -> np.ndarray:
    matrix = np.zeros((len(keys), HASH_DIMENSIONS), dtype=np.float32)
    for row, key in enumerate(keys):
        for feature in _features(key):
            # crc32 e estavel entre processos (o hash() do Python nao e).
            matrix[row, zlib.crc32(feature.encode("utf-8")) % HASH_DIMENSIONS] += 1.0
    # einsum nao cria a matriz temporaria de quadrados que o linalg.norm cria
    # (mais 32 MB com 2.000 linhas).
    norms = np.sqrt(np.einsum("ij,ij->i", matrix, matrix))[:, None]
    np.divide(matrix, norms, out=matrix, where=norms > 0)
    return matrix


@dataclass(frozen=True)
class DuplicateLink:
    canonical: int
    kind: DuplicateKind


def find_duplicates(
    texts: list[str], threshold: float = NEAR_DUPLICATE_THRESHOLD
) -> list[DuplicateLink | None]:
    """Para cada texto, a primeira linha do seu grupo de duplicatas (e se e
    copia identica ou quase), ou None se ele e a primeira ou nao tem par."""
    parent = list(range(len(texts)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = root(a), root(b)
        if ra != rb:
            # A raiz e sempre o menor indice: a primeira linha do grupo.
            parent[max(ra, rb)] = min(ra, rb)

    keys = [exact_key(t) for t in texts]
    first: dict[str, int] = {}
    for index, key in enumerate(keys):
        if key in first:
            union(first[key], index)
        else:
            first[key] = index

    representatives = list(first.values())
    if len(representatives) > 1:
        matrix = _vectors([keys[i] for i in representatives])
        for start in range(0, len(representatives), BLOCK_ROWS):
            block = matrix[start : start + BLOCK_ROWS] @ matrix.T
            rows, cols = np.nonzero(block >= threshold)
            for r, c in zip(rows.tolist(), cols.tolist(), strict=True):
                a = start + r
                if c > a:
                    union(representatives[a], representatives[c])
            del block

    links: list[DuplicateLink | None] = []
    for index, key in enumerate(keys):
        canonical = root(index)
        if canonical == index:
            links.append(None)
        else:
            kind: DuplicateKind = "exact" if keys[canonical] == key else "near"
            links.append(DuplicateLink(canonical, kind))
    return links
