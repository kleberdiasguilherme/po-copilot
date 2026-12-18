"""Votos "not useful" que viram casos candidatos de eval (F6-S4, US-079).

Duas fontes:
- `feedback`: o voto numa story. Tem motivos; com consentimento, a descricao
  (ja anonimizada ao gravar).
- `rag_queries`: o voto numa resposta do RAG. A pergunta ja esta gravada; o
  consentimento so a libera.

Regras:
- **So com consentimento.** Voto sem a caixa marcada aparece na listagem (so
  metadados: data, prompt/modelo, motivos), mas nunca vira caso, e o texto dele
  nem e lido.
- **Anonimizado de novo** pelo detector de dado pessoal na hora de propor,
  mesmo que tenha sido anonimizado ao gravar: se o detector melhorar, o texto
  antigo tambem passa pelo novo.
- **Quem decide e um humano.** O caso sai no formato do dataset
  (`evals/cases.py`), mas vai para `evals/candidates/`, fora do dataset. Entra
  em `evals/cases/<modulo>.jsonl` so num PR, depois de alguem conferir o texto e
  o `expected`.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import psycopg

from app.personal_data import anonymize_personal_data

Source = Literal["story", "rag"]

# Os documentos do visitante nao estao disponiveis (sao dele e somem com o
# workspace): a pergunta candidata roda contra os documentos sinteticos do
# dataset, e o humano confere o `expected` antes de aceitar.
RAG_FIXTURE_DOCUMENTS = ["subscription-policy.md", "data-retention.md", "mobile-release-4-3.md"]

CANDIDATE_NOTE = (
    "Candidate from a 'not useful' vote with the user's consent, anonymized by the"
    " personal data detector (e-mail, CPF, phone only). A human must check the text"
    " for anything else personal and set `expected` before moving it into evals/cases/."
)


@dataclass(frozen=True)
class NegativeVote:
    source: Source
    vote_id: str
    created_at: datetime | None
    # Versao do prompt (story) ou modelo (rag): de onde veio a saida ruim.
    produced_by: str | None
    reasons: list[str] = field(default_factory=list)
    consent: bool = False
    # So preenchido com consentimento; sem ele, a consulta nem traz o texto.
    text: str | None = None


def list_negative_votes(conn: psycopg.Connection) -> list[NegativeVote]:
    """Todos os votos "not_useful", do mais novo para o mais velho. O texto so
    vem quando houve consentimento (a consulta faz o filtro, nao o Python)."""
    votes: list[NegativeVote] = []
    rows = conn.execute(
        "SELECT id, created_at, prompt_version, reasons, example_consent,"
        " CASE WHEN example_consent THEN example_text END"
        " FROM feedback WHERE vote = 'not_useful' ORDER BY created_at DESC, id DESC"
    ).fetchall()
    for vote_id, created_at, prompt, reasons, consent, text in rows:
        votes.append(
            NegativeVote("story", str(vote_id), created_at, prompt, list(reasons), consent, text)
        )
    rows = conn.execute(
        "SELECT id, created_at, model, example_consent,"
        " CASE WHEN example_consent THEN question END"
        " FROM rag_queries WHERE vote = 'not_useful' ORDER BY created_at DESC, id"
    ).fetchall()
    for vote_id, created_at, model, consent, text in rows:
        votes.append(NegativeVote("rag", str(vote_id), created_at, model, [], consent, text))
    return votes


def _case_id(vote: NegativeVote, text: str) -> str:
    # Estavel para o mesmo voto e texto: rodar o script de novo nao duplica.
    digest = hashlib.sha256(f"{vote.source}:{vote.vote_id}:{text}".encode()).hexdigest()[:8]
    prefix = "uf-s" if vote.source == "story" else "uf-rag"
    return f"{prefix}-{digest}"


def propose_case(vote: NegativeVote) -> dict[str, Any] | None:
    """O caso candidato de um voto, ou None se ele nao pode virar caso: sem
    consentimento, sem texto, ou com texto vazio depois de anonimizar."""
    if not vote.consent or not vote.text:
        return None
    text, found = anonymize_personal_data(vote.text.strip())
    text = text.strip()
    if not text:
        return None
    tags = ["from-user-feedback", *vote.reasons]
    if found:
        tags.append("anonymized")
    origin = f"user-feedback:{vote.source}:{vote.vote_id}"
    if vote.source == "story":
        case: dict[str, Any] = {
            "id": _case_id(vote, text),
            "module": "story",
            "input": {"description": text, "documents": [], "context": None},
            # Uma descricao solta nao traz fatos: premissas sao obrigatorias
            # (a mesma regra dos casos da F0B). O resto o humano completa.
            "expected": {"assumptions_required": True},
        }
    else:
        case = {
            "id": _case_id(vote, text),
            "module": "rag",
            "input": {"question": text, "documents": list(RAG_FIXTURE_DOCUMENTS)},
            # Palpite conservador: contra os documentos sinteticos, o certo e
            # "not found" ate o humano mostrar o contrario.
            "expected": {"not_found": True},
        }
    case.update(
        {
            "tags": tags,
            "difficulty": "medium",
            "origin": origin,
            "note": CANDIDATE_NOTE,
        }
    )
    return case


def propose_cases(votes: list[NegativeVote]) -> list[dict[str, Any]]:
    """Os casos candidatos, so dos votos com consentimento, sem repetir texto
    no mesmo modulo."""
    cases: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for vote in votes:
        case = propose_case(vote)
        if case is None:
            continue
        key = (case["module"], str(case["input"].get("description") or case["input"]["question"]))
        if key in seen:
            continue
        seen.add(key)
        cases.append(case)
    return cases


def describe(vote: NegativeVote) -> str:
    """Uma linha da listagem: so metadados, nunca o texto."""
    when = vote.created_at.date().isoformat() if vote.created_at else "?"
    reasons = ", ".join(vote.reasons) if vote.reasons else "—"
    consent = "consented" if vote.consent else "no consent"
    return f"{when}  {vote.source:<5}  {vote.produced_by or '?':<24}  {consent:<10}  {reasons}"
