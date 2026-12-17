"""Roda a semente de evals do RAG (F1-S5) UMA vez e grava o resultado.

O mesmo caminho do app, sem banco (para nao gravar nada no Neon de producao):
chunk_text -> Voyage (document / query) -> top-k por cosseno -> limiar do app
-> rag.answer_question com o modelo do demo (Haiku 5.5) -> citacoes
conferidas. So as perguntas acima do limiar chamam o modelo.

Uso (da raiz do repo; roda uma vez por sessao, regra do plano):
    apps/api/.venv/Scripts/python.exe apps/api/scripts/run_rag_seed.py

As chaves vem do apps/api/.env (a ANTHROPIC_API_KEY do shell e invalida nesta
maquina). Saida: docs/evals/2026-12-rag-seed/run.json.
"""

import json
import math
import sys
import uuid
from pathlib import Path

import anthropic
from dotenv import dotenv_values

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

from app import rag  # noqa: E402
from app.chunking import chunk_text  # noqa: E402
from app.config import settings  # noqa: E402
from app.embeddings import VoyageEmbedder  # noqa: E402
from app.providers.anthropic_provider import AnthropicProvider, estimated_cost_usd  # noqa: E402
from app.rag_seed import Outcome, load_cases, load_documents, score  # noqa: E402

REPO_DIR = API_DIR.parent.parent
OUT = REPO_DIR / "docs" / "evals" / "2026-12-rag-seed" / "run.json"
ENV = dotenv_values(API_DIR / ".env")


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def main() -> None:
    voyage_key = ENV.get("VOYAGE_API_KEY")
    anthropic_key = ENV.get("ANTHROPIC_API_KEY")
    if not voyage_key or not anthropic_key:
        sys.exit("VOYAGE_API_KEY and ANTHROPIC_API_KEY must be in apps/api/.env")

    cases = load_cases()
    docs = load_documents()
    # O "titulo" de cada trecho e o nome do arquivo: e o que a nota confere.
    chunks: list[rag.RetrievedChunk] = []
    for name, text in docs.items():
        document_id = uuid.uuid4()
        for c in chunk_text(text):
            chunks.append(
                rag.RetrievedChunk(uuid.uuid4(), document_id, name, c.position, c.text, 0)
            )

    embedder = VoyageEmbedder(voyage_key, settings.voyage_model)
    doc_result = embedder.embed([c.text for c in chunks], input_type="document")
    q_result = embedder.embed([c.question for c in cases], input_type="query")

    provider = AnthropicProvider(
        client=anthropic.Anthropic(api_key=anthropic_key), model=settings.demo_model
    )
    threshold = settings.rag_min_similarity
    rows = []
    total_cost = 0.0
    for case, qvec in zip(cases, q_result.vectors, strict=True):
        retrieved = sorted(
            (
                rag.RetrievedChunk(
                    c.id, c.document_id, c.document_title, c.position, c.text, cosine(qvec, v)
                )
                for c, v in zip(chunks, doc_result.vectors, strict=True)
            ),
            key=lambda c: c.similarity,
            reverse=True,
        )[: rag.TOP_K]
        sources = rag.passes_threshold(retrieved, threshold)
        row: dict = {
            "id": case.id,
            "question": case.question,
            "expected": case.expected,
            "top_similarity": round(retrieved[0].similarity, 4),
            "top_document": retrieved[0].document_title,
            "sources_over_threshold": len(sources),
        }
        if not sources:
            result = rag.not_found("below_threshold", retrieved)
        else:
            try:
                result = rag.answer_question(case.question, retrieved, sources, provider)
            except rag.InvalidAnswerError as exc:
                row.update({"invalid": str(exc), "passed": False, "reason": "invalid answer"})
                rows.append(row)
                continue
        completion = result.completion
        cost = (
            estimated_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
            or 0.0
            if completion
            else 0.0
        )
        total_cost += cost
        verdict = score(
            case,
            Outcome(
                not_found=result.not_found,
                answer=result.answer,
                cited_documents=tuple(c.chunk.document_title for c in result.citations),
            ),
        )
        row.update(
            {
                "model_called": completion is not None,
                "model": completion.model if completion else None,
                "input_tokens": completion.input_tokens if completion else None,
                "output_tokens": completion.output_tokens if completion else None,
                "latency_ms": completion.latency_ms if completion else None,
                "estimated_cost_usd": round(cost, 6),
                "not_found": result.not_found,
                "not_found_reason": result.not_found_reason,
                "answer": result.answer,
                "confidence": result.confidence.model_dump() if result.confidence else None,
                "citations": [
                    {"document": c.chunk.document_title, "quote": c.quote} for c in result.citations
                ],
                "citations_removed": result.citations_removed,
                "conflicts": [c.description for c in result.conflicts],
                "passed": verdict.passed,
                "reason": verdict.reason,
            }
        )
        rows.append(row)

    passed = sum(r["passed"] for r in rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "voyage_model": settings.voyage_model,
                "demo_model": settings.demo_model,
                "prompt": rag.PROMPT_NAME,
                "threshold": threshold,
                "top_k": rag.TOP_K,
                "documents": list(docs),
                "chunks": len(chunks),
                "voyage_tokens": doc_result.tokens + q_result.tokens,
                "passed": passed,
                "total": len(rows),
                "anthropic_cost_usd": round(total_cost, 6),
                "cases": rows,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    for r in rows:
        print(
            f"{'PASS' if r['passed'] else 'FAIL'}  {r['id']:<24} top={r['top_similarity']:.4f}"
            f" model={r.get('model_called')} reason={r.get('not_found_reason')} — {r['reason']}"
        )
    print(
        f"{passed}/{len(rows)} passed; voyage tokens={doc_result.tokens + q_result.tokens};"
        f" anthropic cost=US${total_cost:.6f}"
    )


if __name__ == "__main__":
    main()
