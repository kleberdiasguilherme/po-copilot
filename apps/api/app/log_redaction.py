"""Mascara chaves (Anthropic, Linear, OpenAI, Gemini) em todo registro de log
(US-045, US-081, US-085).

Com o "Traga sua IA", a chave do visitante passa pelo servidor a cada geracao.
Ela nao pode parar em log nenhum — nem numa mensagem nossa, nem numa excecao do
SDK, nem num log do uvicorn. Por isso o filtro nao fica num handler ou num
logger especifico: ele troca a fabrica de LogRecord do processo, e todo
registro, de qualquer logger, nasce ja mascarado. Handlers instalados depois
(o caplog dos testes, os do uvicorn) recebem o texto limpo.
"""

import logging
import re
import traceback

# sk-ant-api03-..., sk-ant-admin01-..., e o formato dos testes (sk-ant-test-123).
KEY_PATTERN = re.compile(r"sk-ant-[A-Za-z0-9_-]+")
MASK = "sk-ant-***"
# A API key pessoal do Linear (F7-S3, US-081): o mesmo tratamento da chave da
# Anthropic. Passa pelo servidor so no cabecalho da exportacao.
LINEAR_KEY_PATTERN = re.compile(r"lin_api_[A-Za-z0-9_-]+")
LINEAR_MASK = "lin_api_***"
# F8-S2 (US-085): OpenAI (sk-..., sk-proj-...) and Gemini (AIza...) keys, ahead of
# the multi-provider "bring your own key" (F8-S5). The OpenAI pattern needs a long
# tail so ordinary words ("sk-ant" is handled first; "task-list" never matches
# because of the boundary) are not masked.
OPENAI_KEY_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])sk-(?!ant-|\*)[A-Za-z0-9_-]{16,}")
OPENAI_MASK = "sk-***"
GEMINI_KEY_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{20,}")
GEMINI_MASK = "AIza***"

_PATTERNS = (
    (KEY_PATTERN, MASK),
    (LINEAR_KEY_PATTERN, LINEAR_MASK),
    (OPENAI_KEY_PATTERN, OPENAI_MASK),
    (GEMINI_KEY_PATTERN, GEMINI_MASK),
)


def redact(text: str) -> str:
    """O texto com toda chave mascarada: Anthropic `sk-ant-***`, Linear
    `lin_api_***`, OpenAI `sk-***` e Gemini `AIza***`."""
    for pattern, mask in _PATTERNS:
        text = pattern.sub(mask, text)
    return text


def _has_key(text: str) -> bool:
    return any(pattern.search(text) for pattern, _ in _PATTERNS)


def _redact_value(value: object) -> object:
    # Numeros e None passam intactos: formatters como o de acesso do uvicorn
    # leem os args pelo tipo (o status e int). Qualquer outro valor cuja forma
    # de texto tem uma chave (uma string, uma excecao do SDK) vira o texto
    # mascarado.
    if value is None or isinstance(value, int | float):
        return value
    text = str(value)
    return redact(text) if _has_key(text) else value


def _redact_record(record: logging.LogRecord) -> None:
    # Mascara msg e cada arg, sem juntar os dois: ha formatters que leem
    # record.args diretamente (o de acesso do uvicorn desempacota a tupla).
    record.msg = _redact_value(record.msg)
    if isinstance(record.args, tuple):
        record.args = tuple(_redact_value(arg) for arg in record.args)
    elif isinstance(record.args, dict):
        record.args = {key: _redact_value(arg) for key, arg in record.args.items()}

    # A excecao vira texto aqui, mascarado. O Formatter usa exc_text quando ja
    # existe, entao o traceback original (com a mensagem crua) nunca e impresso.
    if record.exc_info and record.exc_info[0] is not None:
        record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip())
    elif record.exc_text:
        record.exc_text = redact(record.exc_text)
    if record.stack_info:
        record.stack_info = redact(record.stack_info)


_installed = False


def install_key_redaction() -> None:
    """Instala a mascara na fabrica de LogRecord. Idempotente."""
    global _installed
    if _installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args: object, **kwargs: object) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        _redact_record(record)
        return record

    logging.setLogRecordFactory(factory)
    _installed = True
