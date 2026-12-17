"""Entrada da ingestao: texto colado ou um arquivo .txt/.md/.csv (US-050).

Tudo aqui roda antes de qualquer custo: tamanho, formato, codificacao e titulo
sao conferidos sem abrir o banco nem chamar a Voyage. Os erros levam mensagem
fixa e nunca repetem o texto recebido (o FastAPI, por padrao, devolveria o
campo inteiro num 422).
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import PurePath

from fastapi import Request, status
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.workspaces import MAX_DOCUMENT_BYTES

FILE_FORMATS = {".txt": "txt", ".md": "md", ".markdown": "md", ".csv": "csv"}
MAX_TITLE_CHARS = 200
# O corpo pode ser maior que o documento: o JSON escapa quebras de linha e
# acentos (é sao 6 bytes para 2), e o multipart tem cabecalhos. O limite
# do documento e conferido de novo depois de decodificar.
MAX_REQUEST_BYTES = 3 * MAX_DOCUMENT_BYTES + 16 * 1024

TOO_LARGE_DETAIL = f"Documents are limited to {MAX_DOCUMENT_BYTES // 1024} KB of text."
FORMAT_DETAIL = (
    "Only .txt, .md and .csv files, or pasted text, are supported. PDF is not supported yet."
)
ENCODING_DETAIL = "The file must be UTF-8 text."
EMPTY_DETAIL = "The document is empty."
TITLE_DETAIL = f"The title must have 1 to {MAX_TITLE_CHARS} characters."
PASTE_DETAIL = 'Send JSON {"title": "...", "text": "..."} or a multipart form with one "file".'


class IngestionError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class DocumentInput:
    title: str
    source_format: str
    text: str


class PasteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    text: str


def normalize_text(raw: str) -> str:
    """Sem BOM e com quebras de linha \\n: o mesmo arquivo salvo no Windows ou
    no Mac vira o mesmo texto (e o mesmo sha256)."""
    text = raw.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in text:
        # Arquivo binario renomeado, e o Postgres nao aceita NUL em text.
        raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, ENCODING_DETAIL)
    if not text.strip():
        raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, EMPTY_DETAIL)
    if len(text.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise IngestionError(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE_DETAIL)
    return text


def clean_title(raw: str) -> str:
    title = " ".join(raw.split())
    if not 1 <= len(title) <= MAX_TITLE_CHARS:
        raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, TITLE_DETAIL)
    return title


def document_from_json(body: bytes) -> DocumentInput:
    try:
        paste = PasteRequest.model_validate_json(body)
    except ValidationError as exc:
        raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, PASTE_DETAIL) from exc
    return DocumentInput(clean_title(paste.title), "paste", normalize_text(paste.text))


def document_from_file(filename: str, data: bytes, title: str | None = None) -> DocumentInput:
    source_format = FILE_FORMATS.get(PurePath(filename).suffix.lower())
    if source_format is None:
        raise IngestionError(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, FORMAT_DETAIL)
    if len(data) > MAX_DOCUMENT_BYTES + 3:  # + BOM
        raise IngestionError(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE_DETAIL)
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, ENCODING_DETAIL) from exc
    name = title if title and title.strip() else PurePath(filename).name
    return DocumentInput(clean_title(name[:MAX_TITLE_CHARS]), source_format, normalize_text(raw))


async def _read_capped(request: Request) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_REQUEST_BYTES:
        raise IngestionError(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE_DETAIL)
    parts: list[bytes] = []
    size = 0
    # Lido aos pedacos: um corpo enorme sem Content-Length para no limite, e
    # nao depois de inteiro na memoria (o servidor tem 512 MB).
    async for part in request.stream():
        size += len(part)
        if size > MAX_REQUEST_BYTES:
            raise IngestionError(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE_DETAIL)
        parts.append(part)
    return b"".join(parts)


async def _single(body: bytes) -> AsyncIterator[bytes]:
    yield body


async def read_document(request: Request) -> DocumentInput:
    """O documento da requisicao: JSON (colado) ou multipart (arquivo)."""
    content_type = request.headers.get("content-type", "").lower()
    body = await _read_capped(request)
    if content_type.startswith("application/json"):
        return document_from_json(body)
    if content_type.startswith("multipart/form-data"):
        try:
            form = await MultiPartParser(
                request.headers,
                _single(body),  # type: ignore[arg-type]
                max_files=1,
                max_fields=2,
                max_part_size=4 * 1024,
            ).parse()
        except MultiPartException as exc:
            raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, PASTE_DETAIL) from exc
        upload = form.get("file")
        title = form.get("title")
        if not isinstance(upload, UploadFile) or not upload.filename:
            raise IngestionError(status.HTTP_422_UNPROCESSABLE_CONTENT, PASTE_DETAIL)
        data = await upload.read()
        await form.close()
        return document_from_file(upload.filename, data, title if isinstance(title, str) else None)
    raise IngestionError(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, FORMAT_DETAIL)


_KIND_NAMES = {
    "email": ("e-mail address", "e-mail addresses"),
    "cpf": ("CPF number", "CPF numbers"),
    "phone": ("phone number", "phone numbers"),
}


def personal_data_warning(found: dict[str, int], subject: str = "This document") -> str | None:
    """O aviso para a tela, com tipos e contagens, nunca os valores."""
    if not found:
        return None
    parts = [
        f"{count} {_KIND_NAMES[kind][0 if count == 1 else 1]}" for kind, count in found.items()
    ]
    return (
        f"{subject} seems to contain personal data ({', '.join(parts)}). "
        "It was stored anyway; if this is real data, replace it with a synthetic version."
    )


def personal_data_summary(found: dict[str, int]) -> str:
    """Para o log, sem os valores: "email:2,cpf:1"."""
    return ",".join(f"{kind}:{count}" for kind, count in found.items()) or "none"
