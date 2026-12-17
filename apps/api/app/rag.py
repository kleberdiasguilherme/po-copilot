"""Pergunta com fontes (US-051): busca, limiar, resposta e citacoes conferidas.

O caminho de uma pergunta:
1. a pergunta vira um vetor (Voyage, `input_type: query`);
2. os k trechos mais proximos do workspace saem do Postgres (distancia de
   cosseno, ADR-001);
3. se o melhor fica abaixo do limiar, a resposta e "not enough evidence" com os
   trechos mais proximos — **sem chamar o modelo**;
4. senao o modelo responde com structured output, e cada citacao e conferida
   contra o texto do trecho citado. Citacao que nao confere sai; sem nenhuma
   valida, a resposta vira not_found.

Os trechos vao ao modelo como dado, entre tags, nunca como instrucao
(prompts/rag_answer_v1.md). Neste modulo nada loga a pergunta nem os trechos:
sao do visitante.
"""

import re
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import quoteattr

import psycopg
from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.providers.anthropic_provider import AnthropicProvider, Completion

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPT_NAME = "rag_answer_v1"

# Trechos que a busca traz (plano da F1, sessao 4).
TOP_K = 6
# A resposta e curta (2-5 frases e algumas citacoes); o teto limita o custo.
ANSWER_MAX_TOKENS = 1500

NOT_FOUND_ANSWER = "Not enough evidence in your documents to answer this question."

NotFoundReason = Literal["no_documents", "below_threshold", "model_not_found", "unverified"]
ConfidenceLevel = Literal["low", "medium", "high"]


# --- O que o modelo devolve --------------------------------------------------
# As descricoes viram o schema enviado ao modelo, por isso em ingles.


class ModelCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(description="The id of the cited source, e.g. S1")
    quote: str = Field(description="Words copied verbatim from that source")


class Confidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: ConfidenceLevel
    reason: str = Field(description="One sentence that names the sources")


class ModelConflict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(description="What the sources disagree on")
    source_ids: list[str] = Field(description="The ids of the sources that disagree")


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    citations: list[ModelCitation]
    confidence: Confidence
    conflicts: list[ModelConflict]
    not_found: bool = Field(description="True when the sources do not answer the question")


ANSWER_SCHEMA: dict[str, Any] = transform_schema(ModelAnswer)


class InvalidAnswerError(Exception):
    """A resposta do modelo nao valida contra o schema, ou parou no meio."""


# --- Busca -------------------------------------------------------------------


@dataclass(frozen=True)
class RetrievedChunk:
    id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    position: int
    text: str
    # 1 - distancia de cosseno: 1 e identico, 0 e sem relacao.
    similarity: float


def vector_literal(vector: list[float]) -> str:
    """O formato de texto do pgvector, o mesmo da ingestao."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def search_chunks(
    conn: psycopg.Connection,
    workspace_id: uuid.UUID,
    vector: list[float],
    k: int = TOP_K,
    document_ids: list[uuid.UUID] | None = None,
) -> list[RetrievedChunk]:
    """Os k trechos do workspace mais proximos do vetor, do mais proximo ao
    menos. Varredura filtrada, sem indice (ADR-001): exata nesta escala.

    `document_ids`: so os trechos desses documentos (o seletor de fontes do
    gerador, F2-S1). None e o workspace inteiro."""
    literal = vector_literal(vector)
    only = " AND c.document_id = ANY(%s)" if document_ids is not None else ""
    params: tuple[Any, ...] = (literal, workspace_id)
    if document_ids is not None:
        params += (list(document_ids),)
    rows = conn.execute(
        "SELECT c.id, c.document_id, c.source_title, c.position, c.text,"
        " 1 - (c.embedding <=> %s::vector) AS similarity"
        " FROM chunks c"
        f" WHERE c.workspace_id = %s AND c.embedding IS NOT NULL{only}"
        " ORDER BY c.embedding <=> %s::vector, c.id"
        " LIMIT %s",
        (*params, literal, k),
    ).fetchall()
    return [RetrievedChunk(r[0], r[1], r[2], int(r[3]), r[4], float(r[5])) for r in rows]


def passes_threshold(chunks: list[RetrievedChunk], threshold: float) -> list[RetrievedChunk]:
    """Os trechos que vao ao modelo: so os que passam do limiar."""
    return [c for c in chunks if c.similarity >= threshold]


# --- Prompt ------------------------------------------------------------------

# Um trecho com "</source>" dentro fecharia a tag e poderia se passar por
# instrucao fora dela. O "<" das tags da moldura vira entidade so no que o
# modelo le; a conferencia aceita a citacao contra o texto original ou contra
# o que o modelo leu.
_FRAME_TAG = re.compile(r"<(/?)(source|sources|question)\b", re.IGNORECASE)


def _neutralize(text: str) -> str:
    return _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


def source_label(index: int) -> str:
    return f"S{index + 1}"


def build_user_message(question: str, chunks: list[RetrievedChunk]) -> str:
    parts = ["<sources>"]
    for i, chunk in enumerate(chunks):
        parts.append(
            f"<source id={quoteattr(source_label(i))} title={quoteattr(chunk.document_title)}>\n"
            f"{_neutralize(chunk.text)}\n</source>"
        )
    parts.append("</sources>")
    parts.append(f"<question>\n{_neutralize(question)}\n</question>")
    return "\n".join(parts)


def load_prompt(name: str = PROMPT_NAME) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


# --- Conferencia das citacoes -----------------------------------------------

_SPACES = re.compile(r"\s+")
# Aspas e travessoes "tipograficos" que o modelo as vezes troca: a conferencia
# e de palavras, nao de tipografia.
_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def normalize(text: str) -> str:
    """Espacos (inclusive quebras de linha) colapsados e pontas aparadas."""
    return _SPACES.sub(" ", text.translate(_TYPOGRAPHY)).strip()


def quote_in_chunk(quote: str, chunk_text: str) -> bool:
    """A citacao existe no trecho, palavra por palavra (so espacos e
    tipografia de aspas normalizados). Citacao vazia nunca confere."""
    wanted = normalize(quote).strip("\"'")
    if not wanted:
        return False
    return wanted in normalize(chunk_text) or wanted in normalize(_neutralize(chunk_text))


@dataclass(frozen=True)
class VerifiedCitation:
    chunk: RetrievedChunk
    quote: str


@dataclass(frozen=True)
class VerifiedConflict:
    description: str
    chunk_ids: list[uuid.UUID]


@dataclass(frozen=True)
class Verified:
    citations: list[VerifiedCitation]
    removed: int
    conflicts: list[VerifiedConflict]


def verify(answer: ModelAnswer, sources: list[RetrievedChunk]) -> Verified:
    """Mantem so as citacoes cujo trecho existe e contem a citacao.

    Uma citacao repetida (mesmo trecho, mesmo texto) conta uma vez. Conflitos
    so ficam com os ids de fonte que existem; sem nenhum, o conflito sai.
    """
    by_label = {source_label(i): chunk for i, chunk in enumerate(sources)}
    kept: list[VerifiedCitation] = []
    seen: set[tuple[uuid.UUID, str]] = set()
    removed = 0
    for citation in answer.citations:
        chunk = by_label.get(citation.source_id.strip())
        if chunk is None or not quote_in_chunk(citation.quote, chunk.text):
            removed += 1
            continue
        key = (chunk.id, normalize(citation.quote))
        if key in seen:
            continue
        seen.add(key)
        kept.append(VerifiedCitation(chunk, citation.quote.strip()))
    conflicts = []
    for conflict in answer.conflicts:
        ids = list(
            dict.fromkeys(
                by_label[label.strip()].id
                for label in conflict.source_ids
                if label.strip() in by_label
            )
        )
        if ids and conflict.description.strip():
            conflicts.append(VerifiedConflict(conflict.description.strip(), ids))
    return Verified(kept, removed, conflicts)


# --- Resposta ----------------------------------------------------------------


@dataclass(frozen=True)
class RagResult:
    not_found: bool
    not_found_reason: NotFoundReason | None
    answer: str
    citations: list[VerifiedCitation]
    confidence: Confidence | None
    conflicts: list[VerifiedConflict]
    # Os trechos recuperados (top-k), com a similaridade. Num not_found, sao os
    # "closest, not sufficient".
    passages: list[RetrievedChunk]
    citations_removed: int = 0
    completion: Completion | None = None


def not_found(reason: NotFoundReason, passages: list[RetrievedChunk]) -> RagResult:
    return RagResult(
        not_found=True,
        not_found_reason=reason,
        answer=NOT_FOUND_ANSWER,
        citations=[],
        confidence=None,
        conflicts=[],
        passages=passages,
    )


def parse_answer(completion: Completion) -> ModelAnswer:
    if completion.stop_reason in ("refusal", "max_tokens"):
        raise InvalidAnswerError(f"answer stopped early: stop_reason={completion.stop_reason}")
    try:
        return ModelAnswer.model_validate_json(completion.text)
    except ValidationError as exc:
        raise InvalidAnswerError(str(exc)) from exc


def answer_question(
    question: str,
    retrieved: list[RetrievedChunk],
    sources: list[RetrievedChunk],
    provider: AnthropicProvider,
    prompt: str | None = None,
) -> RagResult:
    """Chama o modelo com os trechos que passaram do limiar e confere as
    citacoes. Quem chama ja decidiu que ha evidencia suficiente para perguntar."""
    completion = provider.complete(
        system=prompt or load_prompt(),
        messages=[{"role": "user", "content": build_user_message(question, sources)}],
        output_schema=ANSWER_SCHEMA,
        max_tokens=ANSWER_MAX_TOKENS,
    )
    model_answer = parse_answer(completion)
    checked = verify(model_answer, sources)
    if model_answer.not_found:
        # O modelo disse que os trechos nao respondem: vale, mesmo com citacao.
        result = not_found("model_not_found", retrieved)
    elif not checked.citations:
        result = not_found("unverified", retrieved)
    else:
        return RagResult(
            not_found=False,
            not_found_reason=None,
            answer=model_answer.answer.strip(),
            citations=checked.citations,
            confidence=model_answer.confidence,
            conflicts=checked.conflicts,
            passages=retrieved,
            citations_removed=checked.removed,
            completion=completion,
        )
    return replace(result, citations_removed=checked.removed, completion=completion)
