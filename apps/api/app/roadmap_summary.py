"""Resumo executivo do roadmap, conferido contra os dados (F5-S3, US-073).

Decisao do plano F5: o impacto e as dependencias sao do codigo; o modelo so
escreve o resumo executivo, a partir dos dados, e o codigo confere que todo
item citado existe.

Como a conferencia funciona: a tabela manda cada item, objetivo, metrica e
risco com um rotulo (I1, O1, M1, K1). O prompt pede que o modelo cite as
coisas **so pelo rotulo entre colchetes** ([I2]) e nunca escreva um titulo.
No codigo, cada frase:
1. precisa citar pelo menos um rotulo;
2. so pode citar rotulos que existem na tabela (com ou sem colchete);
3. nao pode trazer texto entre aspas que nao seja o titulo de algo da tabela
   (um titulo inventado entre aspas e recusado).
Frase que falha e pedida de novo **uma vez**; se falhar de novo, sai. Os
rotulos viram os titulos verdadeiros no codigo, entao o que a tela mostra so
nomeia coisas que existem. Se nenhuma frase passar, fica o resumo escrito
pelo codigo (code_summary), que vale sempre.

Limite conhecido: um nome escrito sem aspas e sem rotulo ("the export
feature") nao e conferido; o prompt proibe, e a regra 1 obriga cada frase a
se apoiar em pelo menos um rotulo verdadeiro.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.providers.anthropic_provider import AnthropicProvider, Completion

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPT_NAME = "roadmap_summary_v1"

# Tetos: o custo nao cresce com o backlog.
MAX_SUMMARY_ITEMS = 30
MAX_SUMMARY_RISKS = 15
MAX_SUMMARY_DECISIONS = 5
MAX_BULLETS = 6
MAX_BULLET_CHARS = 400
SUMMARY_MAX_TOKENS = 900

HORIZON_LABEL = {"now": "Now", "next": "Next", "later": "Later"}


class ModelBullet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(description="One sentence; cite things only by their [label]")


class ModelSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bullets: list[ModelBullet] = Field(description="3 to 6 bullets")


SUMMARY_SCHEMA: dict[str, Any] = transform_schema(ModelSummary)


# --- A tabela ----------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """Uma coisa citavel: item, objetivo, metrica ou risco."""

    label: str
    kind: str  # item | objective | metric | risk
    title: str
    detail: str = ""


@dataclass
class SummaryTable:
    entries: list[Entry]
    decisions: list[str] = field(default_factory=list)

    def by_label(self) -> dict[str, Entry]:
        return {e.label: e for e in self.entries}

    def titles(self) -> set[str]:
        return {_fold(e.title) for e in self.entries}

    @property
    def items(self) -> list[Entry]:
        return [e for e in self.entries if e.kind == "item"]


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def build_table(
    view: dict[str, Any],
    objectives: list[dict[str, Any]],
    metrics: list[dict[str, Any]],
    risks: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
) -> SummaryTable:
    """Os dados do roadmap com rotulos. So o que esta no roadmap (Now, Next,
    Later), os riscos abertos e as ultimas decisoes."""
    entries: list[Entry] = []
    objective_label: dict[str, str] = {}
    for n, o in enumerate(objectives, start=1):
        label = f"O{n}"
        objective_label[str(o["objective_id"])] = label
        detail = f"period {o['period']}" if o.get("period") else ""
        entries.append(Entry(label, "objective", o["title"], detail))
    metric_label: dict[str, str] = {}
    for n, m in enumerate(metrics, start=1):
        label = f"M{n}"
        metric_label[str(m["metric_id"])] = label
        parts = []
        if m.get("baseline"):
            parts.append(f"baseline {m['baseline']}")
        if m.get("target"):
            parts.append(f"target {m['target']}")
        if m.get("objective_id") and str(m["objective_id"]) in objective_label:
            parts.append(f"serves {objective_label[str(m['objective_id'])]}")
        entries.append(Entry(label, "metric", m["name"], ", ".join(parts)))
    item_label: dict[str, str] = {}
    cards = [c for col in view["columns"] for c in col["cards"]][:MAX_SUMMARY_ITEMS]
    for n, card in enumerate(cards, start=1):
        item_label[str(card["item_id"])] = f"I{n}"
    for card in cards:
        label = item_label[str(card["item_id"])]
        parts = [f"horizon {HORIZON_LABEL.get(card['horizon'], card['horizon'])}"]
        parts.append(f"status {card['status']}")
        obj = card.get("objective")
        parts.append(
            f"objective {objective_label.get(str(obj['objective_id']), 'linked')}"
            if obj
            else "not linked to an objective"
        )
        met = card.get("metric")
        parts.append(
            f"metric {metric_label.get(str(met['metric_id']), 'linked')}" if met else "no metric"
        )
        blockers = [
            item_label.get(str(b["item_id"]), "an item not on the roadmap")
            for b in card.get("blocked_by", [])
        ]
        if blockers:
            parts.append("blocked by " + ", ".join(blockers))
        entries.append(Entry(label, "item", card["title"], "; ".join(parts)))
    open_risks = [r for r in risks if r.get("status") == "open"][:MAX_SUMMARY_RISKS]
    for n, r in enumerate(open_risks, start=1):
        parts = [r["kind"], f"owner {r['owner']}" if r.get("owner") else "no owner"]
        if r.get("item_id") and str(r["item_id"]) in item_label:
            parts.append(f"on {item_label[str(r['item_id'])]}")
        entries.append(Entry(f"K{n}", "risk", r["title"], ", ".join(parts)))
    lines = []
    for d in decisions[:MAX_SUMMARY_DECISIONS]:
        target = item_label.get(str(d.get("item_id")), None)
        if target is None:
            continue  # So decisoes sobre itens que estao na tabela.
        lines.append(f"{target}: {d['text']}")
    return SummaryTable(entries=entries, decisions=lines)


_FRAME_TAG = re.compile(r"<(/?)(roadmap|entry|decisions|retry)\b", re.IGNORECASE)


def _neutralize(text: str) -> str:
    return _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


def build_user_message(table: SummaryTable, retry: list[str] | None = None) -> str:
    parts = ["<roadmap>"]
    for e in table.entries:
        parts.append(
            f"<entry label={quoteattr(e.label)} kind={quoteattr(e.kind)}"
            f" title={quoteattr(_neutralize(e.title))}>{_neutralize(e.detail)}</entry>"
        )
    parts.append("</roadmap>")
    if table.decisions:
        parts.append("<decisions>")
        parts.extend(_neutralize(line) for line in table.decisions)
        parts.append("</decisions>")
    if retry:
        parts.append("<retry>")
        parts.append(
            f"Write {len(retry)} new bullet(s) to replace the ones that failed the check."
            " Last time:"
        )
        parts.extend(retry)
        parts.append("</retry>")
    return "\n".join(parts)


def load_prompt(name: str = PROMPT_NAME) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def parse_bullets(completion: Completion) -> list[str]:
    if completion.stop_reason in ("refusal", "max_tokens"):
        return []
    try:
        model = ModelSummary.model_validate_json(completion.text)
    except ValidationError:
        return []
    return [" ".join(b.text.split()) for b in model.bullets if b.text.strip()]


# --- Conferencia -------------------------------------------------------------

_LABEL = re.compile(r"\[?\b([IOMK])(\d+)\b\]?")
_QUOTED = re.compile(r"[“\"]([^”\"]{2,})[”\"]")


def verify(text: str, table: SummaryTable) -> list[str]:
    """O que nao bate na frase (lista vazia: confere)."""
    problems: list[str] = []
    known = table.by_label()
    cited = [f"{m.group(1)}{m.group(2)}" for m in _LABEL.finditer(text)]
    for label in cited:
        if label not in known:
            problems.append(f"cited {label}, which is not in the roadmap")
    if not any(label in known for label in cited):
        problems.append("did not cite any [label] from the roadmap")
    titles = table.titles()
    for m in _QUOTED.finditer(text):
        if _fold(m.group(1)) not in titles:
            problems.append(f"named “{m.group(1)}”, which is not in the roadmap")
    if len(text) > MAX_BULLET_CHARS:
        problems.append(f"longer than {MAX_BULLET_CHARS} characters")
    return list(dict.fromkeys(problems))


def readable(text: str, table: SummaryTable) -> str:
    """Troca os rotulos pelo titulo verdadeiro.

    Na rodada paga (docs/evals/2026-12-roadmap-summary.md) o modelo escreveu
    o rotulo e repetiu o titulo logo depois ("[I1] SSO with SAML is ..."),
    apesar do prompt. A repeticao exata, logo depois do rotulo, sai aqui."""
    known = table.by_label()

    def swap(m: re.Match[str]) -> str:
        entry = known.get(f"{m.group(1)}{m.group(2)}")
        if entry is None:
            return m.group(0)
        return f"“{entry.title}”"

    out = _LABEL.sub(swap, text)
    for entry in sorted(known.values(), key=lambda e: len(e.title), reverse=True):
        repeated = re.compile(rf"(“{re.escape(entry.title)}”)\s+{re.escape(entry.title)}\b", re.I)
        out = repeated.sub(r"\1", out)
    return out


def named_items(text: str, table: SummaryTable) -> list[str]:
    """Os itens (do backlog) que a frase cita, pelo rotulo."""
    known = table.by_label()
    out: list[str] = []
    for m in _LABEL.finditer(text):
        entry = known.get(f"{m.group(1)}{m.group(2)}")
        if entry and entry.kind == "item" and entry.title not in out:
            out.append(entry.title)
    return out


# --- Geracao -----------------------------------------------------------------


@dataclass
class Bullet:
    text: str
    items: list[str]


@dataclass
class SummaryResult:
    bullets: list[Bullet]
    completions: list[Completion]
    discarded: int
    first_try_verified: int
    first_try_total: int
    source: str  # "model" | "code"
    # O que nao bateu (texto do modelo, nao do visitante): so para a eval.
    problems: list[str] = field(default_factory=list)

    @property
    def retried(self) -> bool:
        return len(self.completions) > 1


def _call(provider: AnthropicProvider, prompt: str, message: str) -> tuple[list[str], Completion]:
    completion = provider.complete(
        system=prompt,
        messages=[{"role": "user", "content": message}],
        output_schema=SUMMARY_SCHEMA,
        max_tokens=SUMMARY_MAX_TOKENS,
    )
    return parse_bullets(completion), completion


def generate(
    table: SummaryTable,
    fallback: list[str],
    provider: AnthropicProvider,
    prompt: str | None = None,
) -> SummaryResult:
    """Uma chamada; uma segunda so para repor as frases que falharam.
    Erro da API sobe (quem chama decide a mensagem)."""
    prompt = prompt or load_prompt()
    completions: list[Completion] = []
    kept: list[str] = []
    discarded = 0
    problems: list[str] = []
    # O modelo cita pelo rotulo; o _LABEL acha [I2] e I2.
    texts, completion = _call(provider, prompt, build_user_message(table))
    completions.append(completion)
    failed: list[str] = []
    first_ok = 0
    for text in texts[:MAX_BULLETS]:
        found = verify(text, table)
        if found:
            failed.append(f"- “{text}”: {'; '.join(found)}")
            problems.extend(found)
        else:
            kept.append(text)
            first_ok += 1
    first_total = min(len(texts), MAX_BULLETS)
    if not texts:
        failed.append("- no valid bullets were returned")
    if failed:
        texts, completion = _call(provider, prompt, build_user_message(table, retry=failed))
        completions.append(completion)
        room = max(MAX_BULLETS - len(kept), 0)
        for text in texts[: max(len(failed), 1)][:room]:
            found = verify(text, table)
            if found:
                problems.extend(found)
            else:
                kept.append(text)
        # Frases da 1a tentativa que falharam e nao ganharam substituta.
        discarded = max(first_total - first_ok - (len(kept) - first_ok), 0)
    if not kept:
        return SummaryResult(
            bullets=[Bullet(line, []) for line in fallback],
            completions=completions,
            discarded=discarded,
            first_try_verified=first_ok,
            first_try_total=first_total,
            source="code",
            problems=problems,
        )
    return SummaryResult(
        bullets=[Bullet(readable(t, table), named_items(t, table)) for t in kept],
        completions=completions,
        discarded=discarded,
        first_try_verified=first_ok,
        first_try_total=first_total,
        source="model",
        problems=problems,
    )


# --- O resumo escrito pelo codigo ---------------------------------------------


def code_summary(
    view: dict[str, Any],
    objectives: list[dict[str, Any]],
    risks: list[dict[str, Any]],
) -> list[str]:
    """O resumo que vale sempre (sem modelo): o que esta em cada horizonte, o
    que falta ligar, o que esta bloqueado e os riscos abertos."""
    lines: list[str] = []
    for col in view["columns"]:
        cards = col["cards"]
        if not cards:
            lines.append(f"{col['label']}: nothing planned.")
            continue
        titles = ", ".join(f"“{c['title']}”" for c in cards[:5])
        more = f" and {len(cards) - 5} more" if len(cards) > 5 else ""
        flags = []
        no_metric = sum(1 for c in cards if "no metric" in c["alerts"])
        if no_metric:
            flags.append(f"{no_metric} without a metric")
        blocked = sum(1 for c in cards if c["blocked_by"])
        if blocked:
            flags.append(f"{blocked} blocked")
        tail = f" ({'; '.join(flags)})" if flags else ""
        lines.append(f"{col['label']}: {len(cards)} item(s) — {titles}{more}{tail}.")
    now = next((c["cards"] for c in view["columns"] if c["horizon"] == "now"), [])
    served = {str(c["objective"]["objective_id"]) for c in now if c.get("objective")}
    uncovered = [o["title"] for o in objectives if str(o["objective_id"]) not in served]
    if objectives and uncovered:
        lines.append(
            "Objectives with no item in Now: " + ", ".join(f"“{t}”" for t in uncovered) + "."
        )
    open_risks = [r for r in risks if r.get("status") == "open"]
    if open_risks:
        lines.append(
            f"{len(open_risks)} open risk(s), blocker(s) or pending decision(s): "
            + ", ".join(f"“{r['title']}”" for r in open_risks[:5])
            + ("…" if len(open_risks) > 5 else "")
            + "."
        )
    return lines
