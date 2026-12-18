"""Itens de backlog: campos, proveniencia e importacao de CSV (F4-S1, US-065).

Logica pura, sem banco: o que entra, como se valida e de onde veio cada valor.
O banco fica em app/backlog_store.py.

Proveniencia por campo (plano F4, "decisao central"): cada campo preenchido diz
de onde veio o valor -- `human` (digitado ou confirmado na tela), `imported`
(CSV, story ou oportunidade) ou `ai_suggested` (a sugestao da F4-S2, ate o
usuario confirmar). Campo vazio nao tem proveniencia. A IA nunca sobrescreve um
valor `human` (regra de app/backlog_store.py, usada pela S2).

As escalas seguem o RICE de sempre: Reach e um numero de pessoas ou eventos por
periodo; Impact e um de 0.25 / 0.5 / 1 / 2 / 3 (minimo a massivo); Confidence e
uma porcentagem (0 a 100); Effort e pessoa-mes (maior que zero). Os passos de
Impact sao a base da sensibilidade da F4-S3 ("um passo para cima e para baixo").
"""

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app import limits

Provenance = Literal["human", "ai_suggested", "imported"]
Risk = Literal["low", "medium", "high"]
Status = Literal["new", "ready", "in_progress", "done", "dropped"]
# F5-S1 (US-071): o roadmap e uma visao do backlog; Now/Next/Later e campo do item.
Horizon = Literal["now", "next", "later"]
EvidenceKind = Literal["story", "opportunity", "feedback", "url"]

RISKS: tuple[str, ...] = get_args(Risk)
STATUSES: tuple[str, ...] = get_args(Status)
HORIZONS: tuple[str, ...] = get_args(Horizon)

# Os campos que a tela edita e que tem proveniencia, na ordem da tela.
FIELDS: tuple[str, ...] = (
    "title",
    "description",
    "reach",
    "impact",
    "confidence",
    "effort",
    "business_value",
    "time_criticality",
    "risk_reduction",
    "risk",
    "dependencies",
    "estimated_cost",
    "evidence",
    "status",
    "horizon",
    "objective_id",
    "metric_id",
)
# As entradas do WSJF (F4-S2): escala de Fibonacci modificada do SAFe.
WSJF_FIELDS: tuple[str, ...] = ("business_value", "time_criticality", "risk_reduction")
WSJF_STEPS: tuple[float, ...] = (1.0, 2.0, 3.0, 5.0, 8.0, 13.0, 20.0)
# Os que nao aceitam null num PATCH (tem valor sempre).
REQUIRED_FIELDS = frozenset({"title", "description", "dependencies", "evidence", "status"})

IMPACT_STEPS: tuple[float, ...] = (0.25, 0.5, 1.0, 2.0, 3.0)
IMPACT_WORDS: dict[str, float] = {
    "minimal": 0.25,
    "low": 0.5,
    "medium": 1.0,
    "high": 2.0,
    "massive": 3.0,
}

MAX_TITLE_CHARS = 160
MAX_DESCRIPTION_CHARS = 2000
# Titulo de objetivo e nome de metrica (F5-S1): o CSV liga o item pelo texto.
# O texto livre da F4 (US-069) virou objetivo na migracao 012.
MAX_OBJECTIVE_CHARS = 200
MAX_DEPENDENCIES = 50
MAX_EVIDENCE_LINKS = 30
MAX_REACH = 1_000_000_000
MAX_EFFORT = 10_000
MAX_COST = 1_000_000_000_000

# Tetos por workspace e por importacao. 200 itens x ~4 KB (descricao e links no
# teto) = ~0,8 MB por workspace, na mesma ordem das stories (app/stories.py).
MAX_ITEMS_PER_WORKSPACE = limits.MAX_BACKLOG_ITEMS_PER_WORKSPACE
MAX_ROWS_PER_IMPORT = MAX_ITEMS_PER_WORKSPACE
MAX_IMPORT_BYTES = limits.MAX_BACKLOG_IMPORT_BYTES
# Erros de linha devolvidos de uma vez: o bastante para corrigir o arquivo sem
# uma resposta enorme.
MAX_REPORTED_ERRORS = 20


class EvidenceLink(BaseModel):
    """Um link de evidencia: a story, a oportunidade, uma linha de feedback ou
    uma URL. `ref` e o id (ou a URL); `label` e o que a tela mostra."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: EvidenceKind
    ref: str = Field(min_length=1, max_length=500)
    label: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _url_is_http(self) -> "EvidenceLink":
        if self.kind == "url" and not re.match(r"^https?://\S+$", self.ref):
            raise ValueError("an evidence URL must start with http:// or https://")
        return self


def check_impact(value: float | None) -> float | None:
    if value is not None and float(value) not in IMPACT_STEPS:
        steps = ", ".join(f"{s:g}" for s in IMPACT_STEPS)
        raise ValueError(f"impact must be one of {steps}")
    return value


def check_wsjf(value: float | None) -> float | None:
    if value is not None and float(value) not in WSJF_STEPS:
        steps = ", ".join(f"{s:g}" for s in WSJF_STEPS)
        raise ValueError(f"WSJF inputs must be one of {steps}")
    return value


class ItemFields(BaseModel):
    """Os campos de um item. Na criacao, `title` e obrigatorio (ItemCreate);
    num PATCH, so os campos enviados mudam, e null apaga um valor opcional."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=MAX_TITLE_CHARS)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION_CHARS)
    reach: float | None = Field(default=None, ge=0, le=MAX_REACH)
    impact: float | None = None
    confidence: float | None = Field(default=None, ge=0, le=100)
    effort: float | None = Field(default=None, gt=0, le=MAX_EFFORT)
    business_value: float | None = None
    time_criticality: float | None = None
    risk_reduction: float | None = None
    risk: Risk | None = None
    dependencies: list[uuid.UUID] | None = Field(default=None, max_length=MAX_DEPENDENCIES)
    estimated_cost: float | None = Field(default=None, ge=0, le=MAX_COST)
    evidence: list[EvidenceLink] | None = Field(default=None, max_length=MAX_EVIDENCE_LINKS)
    status: Status | None = None
    # F5-S1: ligacoes (conferidas no banco: tem de ser deste workspace).
    horizon: Horizon | None = None
    objective_id: uuid.UUID | None = None
    metric_id: uuid.UUID | None = None

    @field_validator("impact")
    @classmethod
    def _impact(cls, value: float | None) -> float | None:
        return check_impact(value)

    @field_validator("business_value", "time_criticality", "risk_reduction")
    @classmethod
    def _wsjf(cls, value: float | None) -> float | None:
        return check_wsjf(value)

    @field_validator("dependencies")
    @classmethod
    def _unique_dependencies(cls, value: list[uuid.UUID] | None) -> list[uuid.UUID] | None:
        return list(dict.fromkeys(value)) if value is not None else None


class ItemCreate(ItemFields):
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)  # type: ignore[assignment]


class ItemPatch(ItemFields):
    @model_validator(mode="after")
    def _required_not_null(self) -> "ItemPatch":
        cleared = sorted(
            f for f in self.model_fields_set & REQUIRED_FIELDS if getattr(self, f) is None
        )
        if cleared:
            raise ValueError(f"these fields cannot be empty: {', '.join(cleared)}")
        return self


def has_value(value: Any) -> bool:
    """Campo com valor tem proveniencia; vazio ("" ou lista vazia) nao tem."""
    return value is not None and value != "" and value != []


def values_of(fields: ItemFields, names: set[str] | None = None) -> dict[str, Any]:
    """Os campos como vao para o banco (links como dict, ids como UUID)."""
    names = names if names is not None else set(fields.model_fields_set)
    out: dict[str, Any] = {}
    for name in FIELDS:
        if name not in names:
            continue
        value = getattr(fields, name)
        if name == "evidence" and value is not None:
            value = [link.model_dump() for link in value]
        out[name] = value
    return out


def provenance_for(values: dict[str, Any], source: Provenance) -> dict[str, str]:
    """A proveniencia dos campos preenchidos, todos da mesma origem."""
    return {name: source for name, value in values.items() if has_value(value)}


def find_cycle(edges: dict[uuid.UUID, list[uuid.UUID]]) -> list[uuid.UUID] | None:
    """Um ciclo de dependencias (A depende de B que depende de A), ou None.
    Um ciclo impediria qualquer ordem de entrega, entao e recusado na entrada."""
    state: dict[uuid.UUID, int] = {}  # 1 = no caminho atual, 2 = visitado

    def visit(node: uuid.UUID, path: list[uuid.UUID]) -> list[uuid.UUID] | None:
        state[node] = 1
        path.append(node)
        for nxt in edges.get(node, []):
            if state.get(nxt) == 1:
                return path[path.index(nxt) :] + [nxt]
            if state.get(nxt) is None:
                found = visit(nxt, path)
                if found:
                    return found
        path.pop()
        state[node] = 2
        return None

    for start in edges:
        if state.get(start) is None:
            found = visit(start, [])
            if found:
                return found
    return None


# --- Importacao de CSV -------------------------------------------------------

# O modelo de colunas (docs/backlog-import.md). Os nomes valem sem diferenca de
# maiusculas e com estes apelidos.
COLUMN_ALIASES: dict[str, str] = {
    "id": "id",
    "key": "id",
    "title": "title",
    "summary": "title",
    "description": "description",
    "reach": "reach",
    "impact": "impact",
    "confidence": "confidence",
    "effort": "effort",
    "business_value": "business_value",
    "time_criticality": "time_criticality",
    "risk_reduction": "risk_reduction",
    "rr_oe": "risk_reduction",
    "risk": "risk",
    "depends_on": "depends_on",
    "dependencies": "depends_on",
    "estimated_cost": "estimated_cost",
    "cost": "estimated_cost",
    "status": "status",
    "evidence": "evidence",
    "objective": "objective",
    "objective_metric": "objective",
    "metric": "metric",
    "horizon": "horizon",
    "roadmap": "horizon",
}

HORIZON_WORDS: dict[str, str] = {"now": "now", "next": "next", "later": "later"}

STATUS_WORDS: dict[str, str] = {
    "new": "new",
    "ready": "ready",
    "in progress": "in_progress",
    "in_progress": "in_progress",
    "doing": "in_progress",
    "done": "done",
    "dropped": "dropped",
}


class BacklogImportError(Exception):
    """O arquivo nao serve. `errors` traz uma linha por problema ("Row 3: ...")."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1)


@dataclass
class ImportedRow:
    row_number: int
    external_id: str | None
    fields: ItemCreate
    depends_on: list[str] = field(default_factory=list)
    # F5-S1: o objetivo e a metrica pelo titulo (criados se ainda nao existem).
    objective_title: str | None = None
    metric_name: str | None = None


@dataclass
class ParsedBacklogImport:
    rows: list[ImportedRow]
    ignored_columns: list[str]
    skipped_empty: int


def _delimiter(header_line: str) -> str:
    counts = {d: header_line.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def _number(raw: str, name: str, delimiter: str) -> float:
    text = raw.strip().removesuffix("%").strip() if name == "confidence" else raw.strip()
    # Virgula decimal so quando o separador do arquivo nao e a virgula: "1,200"
    # num CSV com virgula seria ambiguo (mil e duzentos ou 1,2?).
    if delimiter != "," and re.match(r"^-?\d+,\d+$", text):
        text = text.replace(",", ".")
    if not _NUMBER.match(text):
        raise ValueError(f"{name} must be a number (got {raw.strip()[:30]!r})")
    return float(text)


def _parse_row(
    cells: dict[str, str], row_number: int, delimiter: str
) -> ImportedRow:  # levanta ValueError com a mensagem da linha
    data: dict[str, Any] = {}
    title = cells.get("title", "").strip()
    if not title:
        raise ValueError("title is empty")
    if len(title) > MAX_TITLE_CHARS:
        raise ValueError(f"title is longer than {MAX_TITLE_CHARS} characters")
    data["title"] = title
    description = cells.get("description", "").strip()
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise ValueError(f"description is longer than {MAX_DESCRIPTION_CHARS} characters")
    if description:
        data["description"] = description
    objective = " ".join(cells.get("objective", "").split())
    if len(objective) > MAX_OBJECTIVE_CHARS:
        raise ValueError(f"objective is longer than {MAX_OBJECTIVE_CHARS} characters")
    metric = " ".join(cells.get("metric", "").split())
    if len(metric) > MAX_OBJECTIVE_CHARS:
        raise ValueError(f"metric is longer than {MAX_OBJECTIVE_CHARS} characters")
    raw_horizon = cells.get("horizon", "").strip().lower()
    if raw_horizon:
        if raw_horizon not in HORIZON_WORDS:
            raise ValueError("horizon must be now, next or later")
        data["horizon"] = HORIZON_WORDS[raw_horizon]
    for name in ("reach", "confidence", "effort", "estimated_cost", *WSJF_FIELDS):
        raw = cells.get(name, "").strip()
        if raw:
            data[name] = _number(raw, name, delimiter)
    raw_impact = cells.get("impact", "").strip()
    if raw_impact:
        word = IMPACT_WORDS.get(raw_impact.lower())
        data["impact"] = word if word is not None else _number(raw_impact, "impact", delimiter)
    raw_risk = cells.get("risk", "").strip().lower()
    if raw_risk:
        if raw_risk not in RISKS:
            raise ValueError("risk must be low, medium or high")
        data["risk"] = raw_risk
    raw_status = cells.get("status", "").strip().lower()
    if raw_status:
        if raw_status not in STATUS_WORDS:
            raise ValueError("status must be new, ready, in progress, done or dropped")
        data["status"] = STATUS_WORDS[raw_status]
    urls = [u for u in re.split(r"[\s|]+", cells.get("evidence", "").strip()) if u]
    if urls:
        data["evidence"] = [{"kind": "url", "ref": u, "label": u[:200]} for u in urls]
    try:
        fields = ItemCreate.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()) if not isinstance(p, int))
        message = str(first.get("msg", "invalid value")).removeprefix("Value error, ")
        raise ValueError(f"{where}: {message}" if where else message) from exc
    external_id = cells.get("id", "").strip() or None
    if external_id and len(external_id) > 64:
        raise ValueError("id is longer than 64 characters")
    depends_on = [d for d in re.split(r"[\s|;,]+", cells.get("depends_on", "").strip()) if d]
    return ImportedRow(
        row_number,
        external_id,
        fields,
        list(dict.fromkeys(depends_on)),
        objective_title=objective or None,
        metric_name=metric or None,
    )


def parse_csv(content: str) -> ParsedBacklogImport:
    """Le o CSV inteiro ou nada: qualquer linha invalida recusa o arquivo, com
    o numero da linha (a primeira linha de dados e a Row 1)."""
    if len(content.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise BacklogImportError(f"Backlog imports are limited to {MAX_IMPORT_BYTES // 1024} KB.")
    text = content.removeprefix("﻿")
    first_line = text.split("\n", 1)[0]
    delimiter = _delimiter(first_line)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise BacklogImportError("The file is empty.") from exc
    columns: list[str | None] = []
    ignored: list[str] = []
    for name in header:
        key = COLUMN_ALIASES.get(name.strip().lower().replace(" ", "_"))
        if key is None or key in columns:
            if name.strip():
                ignored.append(name.strip()[:40])
            columns.append(None)
        else:
            columns.append(key)
    if "title" not in columns:
        raise BacklogImportError(
            "The file needs a header row with a title column. See the column model in "
            "docs/backlog-import.md."
        )

    rows: list[ImportedRow] = []
    errors: list[str] = []
    skipped = 0
    try:
        for row_number, record in enumerate(reader, start=1):
            if not any(cell.strip() for cell in record):
                skipped += 1
                continue
            if len(rows) + len(errors) >= MAX_ROWS_PER_IMPORT:
                raise BacklogImportError(
                    f"Backlog imports are limited to {MAX_ROWS_PER_IMPORT} rows."
                )
            cells = {key: record[i] for i, key in enumerate(columns) if key and i < len(record)}
            try:
                rows.append(_parse_row(cells, row_number, delimiter))
            except ValueError as exc:
                errors.append(f"Row {row_number}: {exc}")
    except csv.Error as exc:
        raise BacklogImportError(f"The file is not a valid CSV: {exc}") from exc

    errors.extend(_dependency_errors(rows))
    if errors:
        shown = errors[:MAX_REPORTED_ERRORS]
        more = len(errors) - len(shown)
        raise BacklogImportError(
            f"{len(errors)} problem{'s' if len(errors) != 1 else ''} in the file;"
            " nothing was imported." + (f" Showing the first {len(shown)}." if more else ""),
            shown,
        )
    if not rows:
        raise BacklogImportError("The file has a header but no items.")
    return ParsedBacklogImport(rows, ignored, skipped)


def _dependency_errors(rows: list[ImportedRow]) -> list[str]:
    errors: list[str] = []
    seen: dict[str, int] = {}
    for row in rows:
        if row.external_id is None:
            continue
        if row.external_id in seen:
            errors.append(
                f"Row {row.row_number}: id {row.external_id!r} repeats row {seen[row.external_id]}"
            )
        else:
            seen[row.external_id] = row.row_number
    for row in rows:
        for dep in row.depends_on:
            if dep == row.external_id:
                errors.append(f"Row {row.row_number}: an item cannot depend on itself")
            elif dep not in seen:
                errors.append(f"Row {row.row_number}: depends_on {dep!r} is not an id in this file")
    if errors:
        return errors
    # Ids temporarios so para procurar ciclo dentro do arquivo.
    keys = {row.external_id: uuid.uuid4() for row in rows if row.external_id}
    edges = {keys[r.external_id]: [keys[d] for d in r.depends_on] for r in rows if r.external_id}
    cycle = find_cycle(edges)
    if cycle:
        names = {v: k for k, v in keys.items()}
        return ["Dependency cycle: " + " -> ".join(str(names[c]) for c in cycle)]
    return []


# --- Item a partir de uma story ou de uma oportunidade -----------------------


@dataclass(frozen=True)
class LinkedItem:
    """O item pronto para gravar, com as ligacoes e os retratos."""

    fields: ItemCreate
    story_generation_id: str | None = None
    story: dict[str, Any] | None = None
    opportunity_id: uuid.UUID | None = None
    opportunity: dict[str, Any] | None = None


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _article(role: str) -> str:
    role = role.strip()
    if re.match(r"^(a|an|the)\s", role, re.IGNORECASE):
        return role
    return ("an " if role[:1].lower() in "aeiou" else "a ") + role


def opportunity_label(snapshot: dict[str, Any]) -> str:
    label = f"Opportunity: {snapshot['title']} — theme “{snapshot['theme_name']}”"
    if snapshot.get("row_count"):
        label += f", {snapshot['row_count']} feedback rows"
    if snapshot.get("strength"):
        label += f", {snapshot['strength']} evidence"
    return _clip(label, 200)


def from_story(
    generation_id: str,
    story: dict[str, Any],
    sources: list[dict[str, Any]] | None,
    opportunity: dict[str, Any] | None,
    opportunity_linked: bool,
) -> LinkedItem:
    """O item de uma story guardada: titulo, a frase da story e os links para
    a story, a oportunidade de origem (se houver) e as linhas de feedback que
    ela citou."""
    title = _clip(str(story.get("title") or "Untitled story"), MAX_TITLE_CHARS)
    description = _clip(
        f"As {_article(str(story.get('as_a', 'user')))}, I want {story.get('i_want', '')},"
        f" so that {story.get('so_that', '')}.",
        MAX_DESCRIPTION_CHARS,
    )
    evidence: list[dict[str, str]] = [
        {"kind": "story", "ref": generation_id, "label": _clip(f"Story: {title}", 200)}
    ]
    if opportunity:
        evidence.append(
            {
                "kind": "opportunity",
                "ref": str(opportunity["opportunity_id"]),
                "label": opportunity_label(opportunity),
            }
        )
    for source in sources or []:
        if source.get("kind") != "feedback" or len(evidence) >= MAX_EVIDENCE_LINKS:
            continue
        ref = str(source.get("chunk_id", ""))
        if ref and all(e["ref"] != ref for e in evidence):
            evidence.append(
                {
                    "kind": "feedback",
                    "ref": ref,
                    "label": _clip(str(source.get("document_title") or "Feedback row"), 200),
                }
            )
    fields = ItemCreate.model_validate(
        {"title": title, "description": description, "evidence": evidence}
    )
    return LinkedItem(
        fields=fields,
        story_generation_id=generation_id,
        story={"generation_id": generation_id, "title": title},
        opportunity_id=(
            uuid.UUID(str(opportunity["opportunity_id"]))
            if opportunity and opportunity_linked
            else None
        ),
        opportunity=opportunity,
    )


def from_opportunity(
    opportunity_id: uuid.UUID,
    title: str,
    hypothesis: str,
    theme_id: uuid.UUID,
    theme_name: str,
    row_count: int,
    strength: str,
    rows: list[tuple[uuid.UUID, str]],
) -> LinkedItem:
    """O item de uma oportunidade: titulo, hipotese e os links para ela e para
    as linhas de amostra do tema (`rows`: id e rotulo de cada linha)."""
    snapshot = {
        "opportunity_id": str(opportunity_id),
        "title": title,
        "theme_id": str(theme_id),
        "theme_name": theme_name,
        "row_count": row_count,
        "strength": strength,
    }
    evidence = [
        {"kind": "opportunity", "ref": str(opportunity_id), "label": opportunity_label(snapshot)}
    ]
    for item_id, label in rows[: MAX_EVIDENCE_LINKS - 1]:
        evidence.append({"kind": "feedback", "ref": str(item_id), "label": _clip(label, 200)})
    fields = ItemCreate.model_validate(
        {
            "title": _clip(title, MAX_TITLE_CHARS),
            "description": _clip(hypothesis, MAX_DESCRIPTION_CHARS),
            "evidence": evidence,
        }
    )
    return LinkedItem(fields=fields, opportunity_id=opportunity_id, opportunity=snapshot)
