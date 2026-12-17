"""A semente de evals do RAG (F1-S5): os casos e a nota de cada um.

Os casos ficam em evals/cases/rag_seed.jsonl, sobre os documentos sinteticos de
evals/fixtures/rag_docs/. Cada caso espera:
- `answer`: a resposta sai (not_found false), com pelo menos uma citacao
  conferida do documento esperado, e o texto traz um dos fatos esperados;
- `not_found`: a resposta e "not enough evidence" (com ou sem modelo).

Este modulo so le e da nota: quem roda (e gasta) e o
scripts/run_rag_seed.py, uma vez por sessao. A CI confere so o formato.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPO_DIR = Path(__file__).resolve().parents[3]
CASES_FILE = REPO_DIR / "evals" / "cases" / "rag_seed.jsonl"
DOCS_DIR = REPO_DIR / "evals" / "fixtures" / "rag_docs"

Expected = Literal["answer", "not_found"]


@dataclass(frozen=True)
class SeedCase:
    id: str
    question: str
    expected: Expected
    # So nos casos "answer": o arquivo que deve ser citado e os fatos aceitos.
    document: str | None = None
    facts_any: tuple[str, ...] = ()


def load_cases(path: Path = CASES_FILE) -> list[SeedCase]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        cases.append(
            SeedCase(
                id=raw["id"],
                question=raw["question"],
                expected=raw["expected"],
                document=raw.get("document"),
                facts_any=tuple(raw.get("facts_any", ())),
            )
        )
    return cases


def load_documents(directory: Path = DOCS_DIR) -> dict[str, str]:
    """Nome do arquivo -> texto, em ordem de nome."""
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.md"))}


@dataclass(frozen=True)
class Outcome:
    """O que o pipeline devolveu para um caso, so o que a nota precisa."""

    not_found: bool
    answer: str
    # O arquivo de cada citacao conferida.
    cited_documents: tuple[str, ...]


@dataclass(frozen=True)
class Score:
    passed: bool
    reason: str


def score(case: SeedCase, outcome: Outcome) -> Score:
    if case.expected == "not_found":
        if outcome.not_found:
            return Score(True, "not found, as expected")
        return Score(False, "answered a question the documents do not answer")
    if outcome.not_found:
        return Score(False, "not found, but the documents answer it")
    if case.document not in outcome.cited_documents:
        return Score(False, f"no verified citation from {case.document}")
    lowered = outcome.answer.lower()
    if not any(fact.lower() in lowered for fact in case.facts_any):
        return Score(False, f"answer has none of {list(case.facts_any)}")
    return Score(True, "answered from the right document, with the expected fact")
