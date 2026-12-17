"""Comparacao v2.1 x v3 (F2-S2, US-055): 5 casos com fontes/contexto e 5 sem.

O mesmo caminho do app, sem banco (nada grava no Neon de producao):
chunk_text -> Voyage (document / query) -> top-k por cosseno, so nos
documentos escolhidos -> limiar do app -> build_user_message -> modelo do demo
(Haiku 5.5) -> parse -> conferencia das citacoes (v3).

Chamadas pagas: os 5 casos com contexto nos dois prompts (10) e os 5 sem
contexto so no v3 (5). O v2.1 dos 5 sem contexto ja foi medido com o mesmo
modelo, prompt e raciocinio desligado em docs/evals/2026-12-thinking-disabled/
e e lido de la — nao roda de novo.

Uso (da raiz do repo):
    # Gratuito: confere a chave (models.list) e monta as mensagens sem chamar
    # o modelo nem a Voyage.
    apps/api/.venv/Scripts/python.exe apps/api/scripts/compare_v3_evidence.py --dry-run
    # Pago, UMA vez por sessao (regra do plano):
    apps/api/.venv/Scripts/python.exe apps/api/scripts/compare_v3_evidence.py --run

As chaves vem do apps/api/.env (a ANTHROPIC_API_KEY do shell e invalida nesta
maquina) e nunca sao impressas. Saida: docs/evals/2026-12-story-v3-evidence/.
"""

import argparse
import json
import math
import re
import sys
import uuid
from pathlib import Path

import anthropic
from dotenv import dotenv_values

API_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = API_DIR.parent.parent
sys.path.insert(0, str(API_DIR))

from app import rag  # noqa: E402
from app.chunking import chunk_text  # noqa: E402
from app.config import settings  # noqa: E402
from app.embeddings import VoyageEmbedder  # noqa: E402
from app.providers.anthropic_provider import (  # noqa: E402
    AnthropicProvider,
    Completion,
    estimated_cost_usd,
)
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

CASES_FILE = REPO_DIR / "evals" / "cases" / "user_story_evidence.jsonl"
SEED_FILE = REPO_DIR / "evals" / "cases" / "user_story_seed.jsonl"
DOCS_DIR = REPO_DIR / "evals" / "fixtures" / "story_docs"
V21_BASELINE_DIR = REPO_DIR / "docs" / "evals" / "2026-12-thinking-disabled"
OUT_DIR = REPO_DIR / "docs" / "evals" / "2026-12-story-v3-evidence"

# Os 5 casos sem contexto: um de cada tipo da semente (baseline, portugues,
# vago com dependencia escondida, grande demais, ferramenta interna).
NO_CONTEXT_CASES = [
    "s01-sales-report",
    "s05-overdue-pt",
    "s06-english-study-pt",
    "s07-too-big",
    "s10-internal-approval",
]
V21, V3 = "user_story_v2_1", "user_story_v3"
ENV = dotenv_values(API_DIR / ".env")

# Heuristica de idioma: palavras funcionais frequentes de cada lingua.
_WORDS = re.compile(r"[a-zà-ú]+")
_EN = {"the", "and", "to", "of", "is", "when", "with", "for", "that", "are"}
_PT = {"o", "a", "de", "que", "e", "para", "com", "não", "os", "do", "da", "em", "é"}


def language_of(story: dict) -> str:
    """'en', 'pt' ou 'mixed', pelos campos de texto (sem as citacoes, que
    ficam na lingua da fonte)."""
    data = dict(story)
    data.pop("problem_and_evidence", None)
    words = _WORDS.findall(json.dumps(data, ensure_ascii=False).lower())
    en = sum(w in _EN for w in words)
    pt = sum(w in _PT for w in words)
    if en > 2 * pt:
        return "en"
    if pt > 2 * en:
        return "pt"
    return "mixed"


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def anthropic_client() -> anthropic.Anthropic:
    key = ENV.get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit("ANTHROPIC_API_KEY missing in apps/api/.env")
    return anthropic.Anthropic(api_key=key)


def document_chunks() -> list[rag.RetrievedChunk]:
    chunks = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        document_id = uuid.uuid4()
        for c in chunk_text(path.read_text(encoding="utf-8")):
            chunks.append(
                rag.RetrievedChunk(uuid.uuid4(), document_id, path.name, c.position, c.text, 0)
            )
    return chunks


def call(provider: AnthropicProvider, prompt_name: str, message: str) -> Completion:
    prompt = load_prompt(prompt_name)
    completion = None
    for chunk in provider.stream(
        system=prompt.text,
        messages=[{"role": "user", "content": message}],
        output_schema=schema_for(prompt.version),
    ):
        if isinstance(chunk, Completion):
            completion = chunk
    assert completion is not None
    return completion


def record_for(completion: Completion, prompt_name: str, evidence: EvidenceBase) -> dict:
    cost = estimated_cost_usd(completion.model, completion.input_tokens, completion.output_tokens)
    record: dict = {
        "prompt": prompt_name,
        "model": completion.model,
        "input_tokens": completion.input_tokens,
        "output_tokens": completion.output_tokens,
        "latency_ms": completion.latency_ms,
        "first_token_ms": completion.first_token_ms,
        "stop_reason": completion.stop_reason,
        "cost_usd": round(cost or 0.0, 6),
    }
    if completion.stop_reason in ("max_tokens", "refusal"):
        record.update(schema_valid=False, schema_error=f"stop_reason={completion.stop_reason}")
        record["output_raw"] = completion.text
        return record
    try:
        story = parse_user_story(completion.text, prompt_name)
    except InvalidUserStoryError as exc:
        record.update(schema_valid=False, schema_error=str(exc)[:2000], output_raw=completion.text)
        return record
    record["schema_valid"] = True
    if isinstance(story, UserStoryV3):
        raw = story.model_dump()
        story, check = verify_evidence(story, evidence)
        record["evidence_check"] = {
            "evidence": check.evidence,
            "from_sources": check.from_sources,
            "assumption_claims": check.assumptions,
            "downgraded": check.downgraded,
        }
        record["claims_as_written"] = raw["problem_and_evidence"]
    output = story.model_dump()
    record["output"] = output
    record["language"] = language_of(output)
    text = json.dumps(output, ensure_ascii=False).lower()
    record["mentions_friday_or_approved"] = "friday" in text or "approved by" in text
    size = output["size_warning"]
    record["too_big"] = size["too_big"]
    record["splits"] = len(size.get("split_suggestion") or size.get("suggested_splits") or [])
    return record


def line(record: dict) -> str:
    return (
        f"valid={record.get('schema_valid')} ev={record.get('evidence_check')} "
        f"lang={record.get('language')} out={record.get('output_tokens')} "
        f"US${record.get('cost_usd')}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--run", action="store_true")
    args = parser.parse_args()

    cases = load_jsonl(CASES_FILE)
    seeds = {c["id"]: c for c in load_jsonl(SEED_FILE)}
    chunks = document_chunks()
    api = anthropic_client()

    if args.dry_run:
        # models.list e gratuito: confere a chave antes de gastar.
        ids = [m.id for m in api.models.list(limit=100)]
        print(f"key ok, demo model listed: {settings.demo_model in ids}")
        for case in cases:
            context = StoryContext(**case["context"]) if case["context"] else None
            message = build_user_message(case["description"], context, [])
            print(f"{case['id']}: documents={case['documents']} message_chars={len(message)}")
        print(f"chunks={len(chunks)} (all documents)")
        return

    voyage_key = ENV.get("VOYAGE_API_KEY")
    if not voyage_key:
        sys.exit("VOYAGE_API_KEY missing in apps/api/.env")
    embedder = VoyageEmbedder(voyage_key, settings.voyage_model)
    doc_vectors = embedder.embed([c.text for c in chunks], input_type="document")
    query_vectors = embedder.embed([c["description"] for c in cases], input_type="query")
    voyage_tokens = doc_vectors.tokens + query_vectors.tokens

    provider = AnthropicProvider(client=api, model=settings.demo_model)
    threshold = settings.rag_min_similarity
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary: list[dict] = []
    total = 0.0

    for case, qvec in zip(cases, query_vectors.vectors, strict=True):
        selected = [
            rag.RetrievedChunk(
                c.id, c.document_id, c.document_title, c.position, c.text, cosine(qvec, v)
            )
            for c, v in zip(chunks, doc_vectors.vectors, strict=True)
            if c.document_title in case["documents"]
        ]
        retrieved = sorted(selected, key=lambda c: c.similarity, reverse=True)[: rag.TOP_K]
        passages = rag.passes_threshold(retrieved, threshold)
        context = StoryContext(**case["context"]) if case["context"] else None
        message = build_user_message(case["description"], context, passages)
        evidence = EvidenceBase(facts=facts_text(case["description"], context), passages=passages)
        retrieval = [
            {
                "document": c.document_title,
                "similarity": round(c.similarity, 4),
                "sent": c in passages,
            }
            for c in retrieved
        ]
        for prompt_name in (V21, V3):
            record = {
                "case": case["id"],
                "description": case["description"],
                "context": case["context"],
                "retrieval": retrieval,
            }
            try:
                record.update(
                    record_for(call(provider, prompt_name, message), prompt_name, evidence)
                )
            except anthropic.APIError as exc:
                record["error"] = type(exc).__name__
            total += record.get("cost_usd", 0.0)
            suffix = "v2_1" if prompt_name == V21 else "v3"
            (OUT_DIR / f"{case['id']}.{suffix}.json").write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            summary.append(
                {
                    k: v
                    for k, v in record.items()
                    if k
                    not in ("output", "claims_as_written", "output_raw", "description", "retrieval")
                }
            )
            print(f"{case['id']} {suffix} {line(record)}")

    for case_id in NO_CONTEXT_CASES:
        description = seeds[case_id]["description"]
        record = {"case": case_id, "description": description, "context": None}
        try:
            record.update(
                record_for(call(provider, V3, description), V3, EvidenceBase(facts=description))
            )
        except anthropic.APIError as exc:
            record["error"] = type(exc).__name__
        total += record.get("cost_usd", 0.0)
        (OUT_DIR / f"{case_id}.v3.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        baseline = json.loads(
            (V21_BASELINE_DIR / f"{case_id}.haiku.json").read_text(encoding="utf-8")
        )
        summary.append(
            {
                k: v
                for k, v in record.items()
                if k not in ("output", "claims_as_written", "output_raw", "description")
            }
        )
        summary.append(
            {
                "case": case_id,
                "prompt": V21,
                "source": "docs/evals/2026-12-thinking-disabled (same model, prompt and thinking)",
                "schema_valid": baseline.get("schema_valid"),
                "input_tokens": baseline.get("input_tokens"),
                "output_tokens": baseline.get("output_tokens"),
                "cost_usd": baseline.get("cost_usd"),
                "language": language_of(baseline["output"]) if baseline.get("output") else None,
            }
        )
        print(f"{case_id} v3 {line(record)}")

    (OUT_DIR / "summary.json").write_text(
        json.dumps(
            {
                "model": settings.demo_model,
                "thinking": settings.generation_thinking,
                "threshold": threshold,
                "voyage_model": settings.voyage_model,
                "voyage_tokens": voyage_tokens,
                "anthropic_cost_usd": round(total, 6),
                "rows": summary,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"voyage tokens={voyage_tokens}; anthropic cost=US${total:.5f}")


if __name__ == "__main__":
    main()
