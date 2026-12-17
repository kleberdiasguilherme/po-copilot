"""Divide um documento em trechos para os embeddings (US-050).

Trechos de ~500 a 800 tokens com ~80 de sobreposicao, como pede a F1. Sem
tokenizador: a Voyage nao publica o dela em Python sem dependencia nova, e a
conta de ~4 caracteres por token em ingles basta para o tamanho do trecho. O
numero exato de tokens vem na resposta da Voyage e vai para o log.

O corte procura, nesta ordem, o fim de um paragrafo, o fim de uma linha (CSV),
o fim de uma frase e um espaco, sempre entre MIN_CHARS e MAX_CHARS. So um
texto sem espacos e cortado no meio.

Cada trecho guarda onde comeca e termina no documento. Com isso o documento
inteiro pode ser remontado dos trechos (rebuild_text), e a sessao 5 reindexa
sem o banco guardar o texto duas vezes (ADR-011 conta o texto uma vez so).
"""

from dataclasses import dataclass

CHARS_PER_TOKEN = 4
MIN_CHARS = 500 * CHARS_PER_TOKEN
MAX_CHARS = 800 * CHARS_PER_TOKEN
OVERLAP_CHARS = 80 * CHARS_PER_TOKEN

_SENTENCE_ENDS = (". ", "? ", "! ", ".\t", "?\t", "!\t")


@dataclass(frozen=True)
class Chunk:
    position: int
    text: str
    char_start: int
    char_end: int


def estimate_tokens(text: str) -> int:
    """Tokens estimados (~4 caracteres cada), arredondando para cima."""
    return -(-len(text) // CHARS_PER_TOKEN)


def _break_at(text: str, start: int) -> int:
    """Onde termina o trecho que comeca em `start` (exclusivo)."""
    if len(text) - start <= MAX_CHARS:
        return len(text)
    lo, hi = start + MIN_CHARS, start + MAX_CHARS
    window = text[lo:hi]
    for separator in ("\n\n", "\n"):
        idx = window.rfind(separator)
        if idx > 0:
            return lo + idx
    sentence = max(window.rfind(end) for end in _SENTENCE_ENDS)
    if sentence >= 0:
        return lo + sentence + 1
    space = max(window.rfind(" "), window.rfind("\t"))
    if space > 0:
        return lo + space
    return hi


def _next_start(text: str, end: int) -> int:
    """Comeco do proximo trecho: OVERLAP_CHARS antes de `end`, empurrado para
    o comeco de uma palavra, para o trecho nao abrir com meia palavra."""
    start = end - OVERLAP_CHARS
    for i in range(start, end):
        if text[i - 1].isspace() and not text[i].isspace():
            return i
    return start


def chunk_text(text: str) -> list[Chunk]:
    """Os trechos do documento, em ordem. Texto vazio da lista vazia."""
    chunks: list[Chunk] = []
    start = 0
    while start < len(text):
        end = _break_at(text, start)
        chunks.append(Chunk(len(chunks), text[start:end], start, end))
        if end >= len(text):
            break
        start = _next_start(text, end)
    return chunks


def rebuild_text(chunks: list[Chunk]) -> str:
    """O documento original, remontado dos trechos e das posicoes."""
    text = ""
    for chunk in sorted(chunks, key=lambda c: c.position):
        text += chunk.text[len(text) - chunk.char_start :]
    return text
