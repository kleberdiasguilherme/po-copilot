"""Justificativa do ranking, conferida contra a tabela (F4-S2, US-066).

Uma chamada por ranking: o codigo calcula a tabela (app/prioritization.py) e a
manda inteira ao modelo, que escreve um paragrafo por item citando os numeros.

Conferencia, no codigo, de cada paragrafo:
1. todo numero citado existe na tabela (as entradas, os scores, os fatores de
   risco e as contagens de evidencia de qualquer item; posicoes so como "#3"
   ou "3rd", entre 1 e o total ranqueado);
2. o paragrafo cita as entradas do proprio item (no RICE: Reach, Impact,
   Confidence e Effort).

Paragrafo que falha e descartado e pedido de novo **uma vez**, so para os itens
que falharam, dizendo o que nao bateu. Falhou de novo: descartado de vez, e a
tela fica so com a conta escrita pelo codigo (prioritization.explain), que vale
sempre.

Os titulos dos itens saem do texto antes de procurar numeros ("Export in 2
clicks" nao conta como citar 2). Numero escrito por extenso ("two") nao e
conferido, e o prompt pede algarismos.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.prioritization import (
    INPUT_LABELS,
    PriorityConfig,
    RankedRow,
    Ranking,
    format_number,
    model_inputs,
)
from app.providers.anthropic_provider import AnthropicProvider, Completion

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPT_NAME = "backlog_rationale_v1"

# So os primeiros do ranking ganham paragrafo: o custo nao cresce com o backlog.
MAX_RATIONALE_ITEMS = 12
RATIONALE_BASE_TOKENS = 300
RATIONALE_TOKENS_PER_ITEM = 180
MAX_RATIONALE_CHARS = 900


class ModelRationale(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: str = Field(description="The item label from the table, e.g. R2")
    text: str = Field(description="The rationale paragraph for that item")


class ModelRationales(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rationales: list[ModelRationale] = Field(description="One entry per item in the table")


RATIONALE_SCHEMA: dict[str, Any] = transform_schema(ModelRationales)


class InvalidRationaleError(Exception):
    """A resposta nao valida contra o schema, ou parou no meio."""


@dataclass(frozen=True)
class EvidenceNote:
    """O que a tabela diz da evidencia de um item (numeros do codigo)."""

    theme_name: str | None = None
    theme_rows: int | None = None
    strength: str | None = None
    feedback_rows: int = 0
    story: bool = False


def label(row: RankedRow) -> str:
    assert row.position is not None
    return f"R{row.position}"


# --- Tabela ------------------------------------------------------------------

_FRAME_TAG = re.compile(r"<(/?)(ranking|item|retry)\b", re.IGNORECASE)


def _neutralize(text: str) -> str:
    return _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


def table_rows(ranking: Ranking) -> list[RankedRow]:
    return ranking.ranked[:MAX_RATIONALE_ITEMS]


def _evidence_text(note: EvidenceNote | None) -> str:
    if note is None:
        return "none linked"
    parts: list[str] = []
    if note.theme_name:
        theme = f"feedback theme “{note.theme_name}”"
        if note.theme_rows is not None:
            theme += f" with {note.theme_rows} rows"
        if note.strength:
            theme += f", {note.strength} evidence"
        parts.append(theme)
    if note.feedback_rows:
        parts.append(f"{note.feedback_rows} linked feedback rows")
    if note.story:
        parts.append("a generated story")
    return "; ".join(parts) or "none linked"


def build_user_message(
    ranking: Ranking,
    titles: dict[str, str],
    evidence: dict[str, EvidenceNote],
    retry: dict[str, list[str]] | None = None,
) -> str:
    """A tabela calculada. Com `retry`, pede de novo so os itens listados,
    com o que nao bateu da primeira vez."""
    config = ranking.config
    rows = table_rows(ranking)
    by_id = {r.item_id: r for r in ranking.ranked}
    formula = (
        "Reach × Impact × Confidence% ÷ Effort"
        if config.model == "rice"
        else "(Business value + Time criticality + Risk reduction) ÷ Effort"
    )
    rules = [f"model: {config.model.upper()} = {formula}"]
    if config.risk_penalty:
        m = config.risk_multipliers
        rules.append(
            "risk lowers the score: low × "
            f"{format_number(m.low)}, medium × {format_number(m.medium)}, high × "
            f"{format_number(m.high)}"
        )
    else:
        rules.append("risk does not change the score")
    rules.append(
        "dependencies block: an item comes after the open items it depends on"
        if config.dependencies_block
        else "dependencies do not change the order"
    )
    parts = [
        f"<ranking items_ranked={quoteattr(str(len(ranking.ranked)))}>",
        *rules,
    ]
    for row in rows:
        assert row.score is not None and row.base_score is not None
        cells = [f"#{row.position}"]
        for name in model_inputs(config.model):
            value = row.inputs[name]
            assert value is not None
            text = format_number(value)
            if name == "confidence":
                text += "%"
            cells.append(f"{INPUT_LABELS[name]} {text}")
        cells.append(f"score before risk {format_number(row.base_score)}")
        if row.risk_multiplier != 1.0:
            cells.append(f"risk factor {format_number(row.risk_multiplier)}")
        cells.append(f"final score {format_number(row.score)}")
        if row.waits_for:
            deps = ", ".join(
                label(by_id[d]) if d in by_id else f"“{titles.get(d, 'an unscored item')}”"
                for d in row.waits_for
            )
            cells.append(f"depends on {deps}")
        if row.held_back:
            cells.append("placed lower than its score because of a dependency")
        cells.append(f"evidence: {_evidence_text(evidence.get(row.item_id))}")
        parts.append(
            f"<item id={quoteattr(label(row))} title={quoteattr(_neutralize(row.title))}>"
            f"\n{' | '.join(cells)}\n</item>"
        )
    parts.append("</ranking>")
    if retry:
        parts.append("<retry>")
        parts.append(
            "Write the paragraph again only for these items. Last time the numbers did not"
            " match the table:"
        )
        for item_label, problems in retry.items():
            parts.append(f"{item_label}: {'; '.join(problems)}")
        parts.append("</retry>")
    return "\n".join(parts)


def load_prompt(name: str = PROMPT_NAME) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def parse_rationales(completion: Completion) -> dict[str, str]:
    if completion.stop_reason in ("refusal", "max_tokens"):
        raise InvalidRationaleError(f"stopped early: stop_reason={completion.stop_reason}")
    try:
        model = ModelRationales.model_validate_json(completion.text)
    except ValidationError as exc:
        raise InvalidRationaleError(str(exc)) from exc
    out: dict[str, str] = {}
    for entry in model.rationales:
        key = entry.item.strip().upper()
        if key not in out:
            out[key] = " ".join(entry.text.split())
    return out


# --- Conferencia -------------------------------------------------------------

_POSITION = re.compile(r"#\s?(\d+)\b|\b(\d+)(?:st|nd|rd|th)\b", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.,#])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?!\.?\w)")


def _numbers(text: str) -> list[float]:
    return [float(m.group(1).replace(",", "") + (m.group(2) or "")) for m in _NUMBER.finditer(text)]


def _matches(written: float, value: float) -> bool:
    if abs(written - value) < 1e-9:
        return True
    return any(abs(written - round(value, d)) < 1e-9 for d in (0, 1, 2))


def _allowed_values(rows: Sequence[RankedRow], evidence: dict[str, EvidenceNote]) -> list[float]:
    allowed: list[float] = []
    for row in rows:
        for name, value in row.inputs.items():
            if value is None:
                continue
            allowed.append(value)
            if name == "confidence":
                allowed.append(value / 100)
        if row.base_score is not None:
            allowed.append(row.base_score)
        if row.score is not None:
            allowed.append(row.score)
        if row.risk_multiplier != 1.0:
            allowed.extend([row.risk_multiplier, row.risk_multiplier * 100])
        note = evidence.get(row.item_id)
        if note:
            if note.theme_rows is not None:
                allowed.append(note.theme_rows)
            if note.feedback_rows:
                allowed.append(note.feedback_rows)
    return allowed


def verify(
    text: str,
    row: RankedRow,
    ranking: Ranking,
    titles: dict[str, str],
    evidence: dict[str, EvidenceNote],
) -> list[str]:
    """O que nao bate no paragrafo (lista vazia: confere)."""
    problems: list[str] = []
    cleaned = text
    for title in sorted(set(titles.values()), key=len, reverse=True):
        if title:
            cleaned = re.sub(re.escape(title), " ", cleaned, flags=re.IGNORECASE)
    total = len(ranking.ranked)
    for m in _POSITION.finditer(cleaned):
        position = int(m.group(1) or m.group(2))
        if not 1 <= position <= total:
            problems.append(f"cited position {position}, but only {total} items are ranked")
    cleaned = _POSITION.sub(" ", cleaned)
    written = _numbers(cleaned)
    rows = table_rows(ranking)
    allowed = _allowed_values(rows, evidence) + [float(total)]
    for number in written:
        if not any(_matches(number, v) for v in allowed):
            problems.append(f"cited {format_number(number, 4)}, which is not in the table")
    for name, value in row.inputs.items():
        if value is None:
            continue
        candidates = [value, value / 100] if name == "confidence" else [value]
        quoted = _quoted_after_label(cleaned, INPUT_LABELS[name])
        if not any(_matches(w, c) for w in quoted for c in candidates):
            problems.append(f"did not quote its own {INPUT_LABELS[name]} ({format_number(value)})")
    return list(dict.fromkeys(problems))


def _quoted_after_label(text: str, input_label: str) -> list[float]:
    """Os numeros escritos logo depois do nome da entrada ("Reach 800",
    "an effort of 2"): o valor precisa estar junto do nome, senao Impact 2 e
    Effort 2 se confundem."""
    pattern = re.compile(
        rf"\b{re.escape(input_label)}\b[^\d#.;]{{0,20}}?(\d{{1,3}}(?:,\d{{3}})+|\d+)(\.\d+)?",
        re.IGNORECASE,
    )
    return [float(m.group(1).replace(",", "") + (m.group(2) or "")) for m in pattern.finditer(text)]


# --- Geracao -----------------------------------------------------------------


@dataclass
class ItemRationale:
    item_id: str
    position: int
    text: str | None
    verified: bool
    # O que nao bateu (da ultima tentativa), para o log e para a tela.
    problems: list[str] = field(default_factory=list)
    attempts: int = 0


@dataclass
class RationaleResult:
    items: list[ItemRationale]
    completions: list[Completion]
    retried: bool

    @property
    def discarded(self) -> int:
        return sum(not i.verified for i in self.items)


def _call(
    provider: AnthropicProvider, prompt: str, message: str, count: int
) -> tuple[dict[str, str], Completion]:
    completion = provider.complete(
        system=prompt,
        messages=[{"role": "user", "content": message}],
        output_schema=RATIONALE_SCHEMA,
        max_tokens=RATIONALE_BASE_TOKENS + RATIONALE_TOKENS_PER_ITEM * count,
    )
    try:
        return parse_rationales(completion), completion
    except InvalidRationaleError:
        return {}, completion


def generate(
    ranking: Ranking,
    titles: dict[str, str],
    evidence: dict[str, EvidenceNote],
    provider: AnthropicProvider,
    prompt: str | None = None,
) -> RationaleResult:
    """Uma chamada para a tabela; uma segunda so se algum paragrafo falhou.
    Erro da API sobe (quem chama decide a mensagem)."""
    prompt = prompt or load_prompt()
    rows = table_rows(ranking)
    results = {r.item_id: ItemRationale(r.item_id, r.position or 0, None, False) for r in rows}
    completions: list[Completion] = []
    pending = list(rows)
    retry: dict[str, list[str]] | None = None
    for _attempt in range(2):
        texts, completion = _call(
            provider,
            prompt,
            build_user_message(ranking, titles, evidence, retry),
            len(pending),
        )
        completions.append(completion)
        failed: dict[str, list[str]] = {}
        for row in pending:
            entry = results[row.item_id]
            entry.attempts += 1
            text = texts.get(label(row))
            if not text:
                entry.problems = ["no paragraph was returned for this item"]
            else:
                text = text[:MAX_RATIONALE_CHARS]
                entry.problems = verify(text, row, ranking, titles, evidence)
                if not entry.problems:
                    entry.text, entry.verified = readable_labels(text, ranking), True
            if not entry.verified:
                failed[label(row)] = entry.problems
        pending = [r for r in pending if not results[r.item_id].verified]
        if not pending:
            break
        retry = failed
    return RationaleResult(
        items=[results[r.item_id] for r in rows],
        completions=completions,
        retried=len(completions) > 1,
    )


_LABEL = re.compile(r"\bR(\d+)\b")


def readable_labels(text: str, ranking: Ranking) -> str:
    """Troca os rotulos internos da tabela ("depends on R5") pelo titulo do
    item, que e o que a tela mostra. Na rodada da F4-S2 o modelo usou os
    rotulos apesar do prompt (docs/evals/2026-12-backlog-rationale.md)."""
    by_position = {r.position: r.title for r in table_rows(ranking)}

    def swap(m: re.Match[str]) -> str:
        title = by_position.get(int(m.group(1)))
        return f"“{title}” (#{m.group(1)})" if title else m.group(0)

    return _LABEL.sub(swap, text)


def fingerprint(ranking: Ranking) -> str:
    """Muda quando a tabela muda (regra, posicoes, entradas, titulos): a
    justificativa guardada fica desatualizada."""
    payload = {
        "config": ranking.config.model_dump(),
        "rows": [
            [r.item_id, r.position, r.title, r.inputs, r.risk_multiplier, r.waits_for]
            for r in table_rows(ranking)
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]


def config_of(data: dict[str, Any]) -> PriorityConfig:
    return PriorityConfig.model_validate(data)
