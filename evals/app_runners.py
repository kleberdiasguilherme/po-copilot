"""The product's own path for each module, used by `python -m evals.generate`.

Not standard library: this imports the API app (`apps/api/app`), the Anthropic
SDK and the Voyage client, and reads the keys from `apps/api/.env` (the
`ANTHROPIC_API_KEY` of the shell may be stale on the dev machine). The keys are
never printed or written to a run.

Nothing here touches a database: the synthetic documents are chunked and
embedded in memory, like the earlier eval scripts in `apps/api/scripts/`.

What a run records as `output`:
- story: the JSON **as the model wrote it** (validated against the prompt's
  schema). The app then marks unmarked assumptions and downgrades quotes it
  cannot find; measuring after that would hide what the prompt does. The app's
  verdict is kept next to it in `evidence_check`.
- rag: what the app returns (citations already verified, `citations_removed`
  counts what it dropped): the model's answer is not shown without that step.
"""

import json
import math
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from evals.generate import load_documents

REPO_DIR = Path(__file__).resolve().parent.parent
API_DIR = REPO_DIR / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

import anthropic  # noqa: E402
from app import rag  # noqa: E402
from app.chunking import chunk_text  # noqa: E402
from app.config import settings  # noqa: E402
from app.providers import registry  # noqa: E402
from app.providers.anthropic_provider import (  # noqa: E402
    AnthropicProvider,
    Completion,
    estimated_cost_usd,
)
from app.providers.base import Provider  # noqa: E402
from app.story_context import StoryContext, build_user_message, facts_text  # noqa: E402
from app.user_story import (  # noqa: E402
    EvidenceBase,
    InvalidUserStoryError,
    UserStoryV3,
    load_prompt,
    parse_user_story,
    schema_for,
    verify_evidence,
)
from dotenv import dotenv_values  # noqa: E402

RAW_LIMIT = 4000  # characters of a broken output kept for the report


class Embedder(Protocol):
    def embed(self, texts: list[str], input_type: str) -> Any: ...


def _env() -> dict[str, str | None]:
    return dotenv_values(API_DIR / ".env")


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


class Corpus:
    """The synthetic documents, chunked as the app does and embedded once
    (lazily: a run without documents never calls Voyage).

    Voyage's free tier allows only a few requests per minute (a 2026-12-17 run
    got HTTP 429 on the fourth): the documents and every known query go in two
    calls, the first time a search is needed, and the query vectors are kept."""

    def __init__(
        self,
        embedder_factory: Callable[[], Embedder],
        names: set[str],
        queries: list[str] | None = None,
    ):
        self._queries = list(dict.fromkeys(queries or []))
        self._query_vectors: dict[str, list[float]] = {}
        self._factory = embedder_factory
        self._embedder: Embedder | None = None
        docs = load_documents()
        self.chunks: list[rag.RetrievedChunk] = []
        for name in sorted(names):
            document_id = uuid.uuid4()
            for c in chunk_text(docs[name]):
                self.chunks.append(
                    rag.RetrievedChunk(uuid.uuid4(), document_id, name, c.position, c.text, 0)
                )
        self._vectors: list[list[float]] | None = None
        self.voyage_tokens = 0

    def _ensure(self) -> Embedder:
        if self._embedder is None:
            self._embedder = self._factory()
        if self._vectors is None:
            result = self._embedder.embed([c.text for c in self.chunks], input_type="document")
            self._vectors = result.vectors
            self.voyage_tokens += result.tokens
            if self._queries:
                result = self._embedder.embed(self._queries, input_type="query")
                self._query_vectors = dict(zip(self._queries, result.vectors, strict=True))
                self.voyage_tokens += result.tokens
        return self._embedder

    def search(self, query: str, documents: list[str]) -> list[rag.RetrievedChunk]:
        """Top-k by cosine, only in the case's documents (the app's top-k)."""
        embedder = self._ensure()
        if query not in self._query_vectors:
            result = embedder.embed([query], input_type="query")
            self.voyage_tokens += result.tokens
            self._query_vectors[query] = result.vectors[0]
        qvec = self._query_vectors[query]
        assert self._vectors is not None
        scored = [
            rag.RetrievedChunk(
                c.id, c.document_id, c.document_title, c.position, c.text, _cosine(qvec, v)
            )
            for c, v in zip(self.chunks, self._vectors, strict=True)
            if c.document_title in documents
        ]
        return sorted(scored, key=lambda c: c.similarity, reverse=True)[: rag.TOP_K]


def _usage(completion: Completion) -> dict[str, Any]:
    cost = estimated_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
    return {
        "model": completion.model,
        "input_tokens": completion.input_tokens,
        "output_tokens": completion.output_tokens,
        "latency_ms": completion.latency_ms,
        "first_token_ms": completion.first_token_ms,
        "stop_reason": completion.stop_reason,
        "cost_usd": round(cost or 0.0, 6),
    }


def _retrieval(retrieved: list[rag.RetrievedChunk], sent: list[rag.RetrievedChunk]) -> list:
    return [
        {"document": c.document_title, "similarity": round(c.similarity, 4), "sent": c in sent}
        for c in retrieved
    ]


def story_runner(
    provider: AnthropicProvider, prompt_name: str, corpus: Corpus
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    prompt = load_prompt(prompt_name)
    schema = schema_for(prompt.version)
    threshold = settings.rag_min_similarity

    def run(case: dict[str, Any]) -> dict[str, Any]:
        inp = case["input"]
        context = StoryContext(**inp["context"]) if inp.get("context") else None
        record: dict[str, Any] = {"prompt": prompt_name}
        passages: list[rag.RetrievedChunk] = []
        if inp["documents"]:
            retrieved = corpus.search(inp["description"], inp["documents"])
            passages = rag.passes_threshold(retrieved, threshold)
            record["retrieval"] = _retrieval(retrieved, passages)
        record["sources"] = {rag.source_label(i): c.document_title for i, c in enumerate(passages)}
        message = build_user_message(inp["description"], context, passages)
        completion = None
        for chunk in provider.stream(
            system=prompt.text,
            messages=[{"role": "user", "content": message}],
            output_schema=schema,
        ):
            if isinstance(chunk, Completion):
                completion = chunk
        if completion is None:
            raise RuntimeError("the stream ended without a final message")
        record.update(_usage(completion))
        if completion.stop_reason in ("max_tokens", "refusal"):
            record["error"] = f"stop_reason={completion.stop_reason}"
            record["output_raw"] = completion.text[:RAW_LIMIT]
            return record
        try:
            story = parse_user_story(completion.text, prompt_name)
        except InvalidUserStoryError as exc:
            record["error"] = f"invalid output: {str(exc)[:300]}"
            record["output_raw"] = completion.text[:RAW_LIMIT]
            return record
        record["output"] = json.loads(completion.text)
        if isinstance(story, UserStoryV3):
            base = EvidenceBase(facts=facts_text(inp["description"], context), passages=passages)
            _, check = verify_evidence(story, base)
            record["evidence_check"] = {
                "evidence": check.evidence,
                "from_sources": check.from_sources,
                "assumption_claims": check.assumptions,
                "downgraded": check.downgraded,
            }
        return record

    return run


def rag_runner(
    provider: AnthropicProvider, prompt_name: str, corpus: Corpus
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    prompt_text = rag.load_prompt(prompt_name)
    threshold = settings.rag_min_similarity

    def run(case: dict[str, Any]) -> dict[str, Any]:
        inp = case["input"]
        retrieved = corpus.search(inp["question"], inp["documents"])
        sources = rag.passes_threshold(retrieved, threshold)
        record: dict[str, Any] = {
            "prompt": prompt_name,
            "retrieval": _retrieval(retrieved, sources),
            "sources": {rag.source_label(i): c.document_title for i, c in enumerate(sources)},
        }
        if not sources:
            result = rag.not_found("below_threshold", retrieved)
        else:
            try:
                result = rag.answer_question(
                    inp["question"], retrieved, sources, provider, prompt=prompt_text
                )
            except rag.InvalidAnswerError as exc:
                record["error"] = f"invalid answer: {str(exc)[:300]}"
                return record
        if result.completion is not None:
            record.update(_usage(result.completion))
        else:
            record.update({"model": None, "cost_usd": 0.0, "model_called": False})
        record["output"] = {
            "answer": result.answer,
            "not_found": result.not_found,
            "not_found_reason": result.not_found_reason,
            "citations": [
                {"document": c.chunk.document_title, "quote": c.quote} for c in result.citations
            ],
            "confidence": result.confidence.model_dump() if result.confidence else None,
        }
        record["citations_removed"] = result.citations_removed
        return record

    return run


def _voyage() -> Embedder:
    from app.embeddings import VoyageEmbedder

    key = _env().get("VOYAGE_API_KEY")
    if not key:
        raise RuntimeError("VOYAGE_API_KEY missing in apps/api/.env")
    return VoyageEmbedder(key, settings.voyage_model)


# The key each provider reads from apps/api/.env (F8-S5, ADR-015): the model
# decides the provider, as in the API's "bring your own key".
_PROVIDER_KEYS = {"openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}


def _provider(model: str) -> Provider:
    name = registry.provider_for_model(model)
    if name in _PROVIDER_KEYS:
        variable = _PROVIDER_KEYS[name]
        other_key = _env().get(variable)
        if not other_key:
            raise RuntimeError(f"{variable} missing in apps/api/.env")
        return registry.for_user_key(other_key, model)
    key = _env().get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY missing in apps/api/.env")
    return AnthropicProvider(client=anthropic.Anthropic(api_key=key), model=model)


def documents_of(cases: list[dict[str, Any]]) -> set[str]:
    return {d for c in cases for d in c["input"].get("documents") or []}


def queries_of(cases: list[dict[str, Any]]) -> list[str]:
    """The texts each module searches with, for the cases that search."""
    out = []
    for c in cases:
        inp = c["input"]
        if inp.get("documents"):
            out.append(inp.get("question") or inp.get("description") or "")
    return [q for q in out if q]


def make_runner(
    module: str,
    model: str,
    prompt: str,
    cases: list[dict[str, Any]],
    *,
    provider: AnthropicProvider | None = None,
    embedder_factory: Callable[[], Embedder] | None = None,
) -> tuple[Callable[[dict[str, Any]], dict[str, Any]], dict[str, Any], Corpus]:
    """The runner for one module, the run's settings for the meta file and the
    corpus (its `voyage_tokens` are read at the end)."""
    corpus = Corpus(embedder_factory or _voyage, documents_of(cases), queries_of(cases))
    provider = provider or _provider(model)
    info = {
        "thinking": settings.generation_thinking,
        "rag_min_similarity": settings.rag_min_similarity,
        "top_k": rag.TOP_K,
        "voyage_model": settings.voyage_model,
    }
    if module == "story":
        return story_runner(provider, prompt, corpus), info, corpus
    if module == "rag":
        return rag_runner(provider, prompt, corpus), info, corpus
    raise ValueError(f"no generator for module {module!r} yet")
