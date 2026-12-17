"""Temas e oportunidades a partir do feedback importado (F3, US-062, US-063).

O caminho, sem banco aqui (o banco fica em feedback_theme_store.py):
1. as linhas limpas (sem ruido e sem as copias de duplicata) viram vetores
   da Voyage, em lote;
2. a clusterizacao e no codigo: aglomerativa, ligacao media por cosseno, em
   numpy. O modelo nunca ve todas as linhas (ADR-012);
3. por tema: volume (as copias de duplicata contam), distribuicao por segmento
   e fonte, e tendencia (o mes mais recente contra o anterior);
4. uma chamada ao modelo por tema, com 8 a 12 amostras: as mais proximas do
   centro e 2 das bordas. Ele devolve nome, sentimento, ate 3 citacoes e
   hipoteses de oportunidade. As citacoes sao conferidas palavra por palavra
   contra as linhas, como na F1;
5. a forca da evidencia e calculada aqui, nunca pelo modelo.

O custo nao cresce com o numero de linhas: no maximo MAX_THEMES chamadas, cada
uma com no maximo MAX_SAMPLES amostras.

Memoria com 2.000 linhas: os vetores (2.000 x 1.024 float32 = 8 MB) e a matriz
de similaridade (2.000 x 2.000 float32 = 16 MB). O teste mede o pico.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import quoteattr

import numpy as np
from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.rag import normalize, quote_in_chunk

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
# O v2 (oportunidades em todo grupo com assunto majoritario) foi medido na
# F3-S4 e nao passou na regra commitada: o tema de integracoes continuou sem
# oportunidade (docs/evals/2026-12-feedback-themes-v2.md). O v1 segue no ar.
PROMPT_NAME = "feedback_theme_v1"

# Similaridade media minima (cosseno dos vetores centralizados, ligacao media)
# para juntar dois grupos. Calibrada no dataset sintetico com os vetores do
# voyage-4-lite (docs/evals/2026-12-feedback-themes.md): 0,075-0,125 acham 7-8
# dos 8 temas plantados; trocar e decisao com medicao.
CLUSTER_THRESHOLD = 0.10
# Um grupo vira tema com pelo menos 3 linhas distintas (sem contar copias).
MIN_THEME_ITEMS = 3
# Teto de temas, e portanto de chamadas ao modelo por geracao.
MAX_THEMES = 12
CENTRAL_SAMPLES = 10
EDGE_SAMPLES = 2
MAX_SAMPLES = CENTRAL_SAMPLES + EDGE_SAMPLES
MAX_QUOTES = 3
MAX_OPPORTUNITIES = 3
# A amostra vai inteira ao modelo ate este tamanho (a linha tem ate 2.000).
SAMPLE_MAX_CHARS = 600
# Nome, resumo, 3 citacoes curtas e ate 3 hipoteses: ~400-700 tokens.
THEME_MAX_TOKENS = 1200
# Citacao de reserva (quando nenhuma do modelo confere): o comeco da linha
# mais central, palavra por palavra.
FALLBACK_QUOTE_CHARS = 280

# Forca da evidencia (plano da F3, sessao 3).
STRONG_MIN_ROWS = 15
STRONG_MIN_SOURCES = 2
WEAK_MAX_ROWS = 4

# Tendencia: mudanca minima, relativa e absoluta, para nao chamar de alta uma
# diferenca de 2 para 3.
TREND_RATIO = 0.3
TREND_MIN_DELTA = 3

Sentiment = Literal["negative", "mixed", "neutral", "positive"]
Strength = Literal["strong", "medium", "weak"]
TrendDirection = Literal["rising", "falling", "stable", "new"]
QuoteOrigin = Literal["model", "central"]


# --- Entrada -----------------------------------------------------------------


@dataclass(frozen=True)
class ThemeRow:
    """Uma linha de feedback que entra nos temas (ruido ja fora)."""

    key: str
    text: str
    feedback_date: date | None
    source: str | None
    segment: str | None
    # A linha canonica, quando esta e copia de duplicata.
    duplicate_of: str | None = None


# --- Clusterizacao -----------------------------------------------------------


def normalize_rows(vectors: np.ndarray) -> np.ndarray:
    """Cada vetor com norma 1 (float32, no lugar): o produto escalar vira o
    cosseno."""
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.sqrt(np.einsum("ij,ij->i", matrix, matrix))[:, None]
    np.divide(matrix, norms, out=matrix, where=norms > 0)
    return matrix


def center_rows(vectors: np.ndarray) -> np.ndarray:
    """Tira o vetor medio do conjunto e normaliza de novo.

    Os vetores de embedding tem uma componente comum a todos (todo feedback de
    software "parece" com todo feedback de software): sem centralizar, quase
    todo par fica acima de 0,3 e os temas se fundem. Centralizado, o cosseno
    mede o que distingue uma linha das outras deste conjunto."""
    matrix = normalize_rows(np.array(vectors, dtype=np.float32))
    matrix -= matrix.mean(axis=0)
    return normalize_rows(matrix)


def agglomerate(vectors: np.ndarray, threshold: float = CLUSTER_THRESHOLD) -> list[list[int]]:
    """Aglomerativa com ligacao media por cosseno, ate nenhum par de grupos
    passar do limiar. `vectors` ja normalizados.

    Com vetores de norma 1, a similaridade media entre dois grupos se atualiza
    pela formula de Lance-Williams: s(A+B, K) = (|A| s(A,K) + |B| s(B,K)) / (|A|+|B|).
    Cada linha guarda o vizinho mais proximo; so as linhas cujo vizinho mudou
    sao recalculadas. Deterministica: empate vai para o menor indice.
    """
    n = len(vectors)
    if n == 0:
        return []
    if n == 1:
        return [[0]]
    sim = vectors @ vectors.T
    np.fill_diagonal(sim, -np.inf)
    size = np.ones(n, dtype=np.float32)
    members: list[list[int]] = [[i] for i in range(n)]
    active = np.ones(n, dtype=bool)
    best_j = np.argmax(sim, axis=1)
    best = sim[np.arange(n), best_j]
    while True:
        i = int(np.argmax(best))
        if not best[i] >= threshold:
            break
        j = int(best_j[i])
        merged = (size[i] * sim[i] + size[j] * sim[j]) / (size[i] + size[j])
        sim[i] = merged
        sim[:, i] = merged
        sim[i, i] = -np.inf
        sim[j] = -np.inf
        sim[:, j] = -np.inf
        size[i] += size[j]
        members[i].extend(members[j])
        members[j] = []
        active[j] = False
        best[j] = -np.inf
        stale = np.nonzero(active & ((best_j == i) | (best_j == j)))[0].tolist()
        for k in {*stale, i}:
            best_j[k] = int(np.argmax(sim[k]))
            best[k] = sim[k, best_j[k]]
        better = active & (sim[:, i] > best)
        best_j[better] = i
        best[better] = sim[better, i]
    del sim
    return [sorted(m) for m in members if m]


@dataclass(frozen=True)
class Cluster:
    # Indices nas linhas canonicas, do mais central ao menos.
    members: list[int]
    # Similaridade de cada membro com o centro, na mesma ordem.
    centrality: list[float]


def rank_members(vectors: np.ndarray, members: list[int]) -> Cluster:
    centroid = vectors[members].mean(axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm > 0:
        centroid = centroid / norm
    scores = vectors[members] @ centroid
    order = sorted(range(len(members)), key=lambda k: (-float(scores[k]), members[k]))
    return Cluster([members[k] for k in order], [float(scores[k]) for k in order])


def pick_samples(cluster: Cluster) -> list[int]:
    """As amostras que vao ao modelo: as mais proximas do centro e as das
    bordas (as mais distantes), sem repetir. Grupo pequeno vai inteiro."""
    members = cluster.members
    if len(members) <= MAX_SAMPLES:
        return list(members)
    return members[:CENTRAL_SAMPLES] + members[-EDGE_SAMPLES:]


# --- Estatisticas ------------------------------------------------------------


@dataclass(frozen=True)
class Trend:
    current_period: str
    previous_period: str
    current: int
    previous: int
    direction: TrendDirection


def month_label(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def periods(rows: Sequence[ThemeRow]) -> tuple[str, str] | None:
    """(mes atual, mes anterior): o mes da data mais recente e o anterior.
    None se nenhuma linha tem data."""
    dates = [r.feedback_date for r in rows if r.feedback_date is not None]
    if not dates:
        return None
    last = max(dates)
    prev_year, prev_month = (last.year, last.month - 1) if last.month > 1 else (last.year - 1, 12)
    return month_label(last.year, last.month), month_label(prev_year, prev_month)


def trend_direction(current: int, previous: int) -> TrendDirection:
    if previous == 0:
        return "new" if current >= TREND_MIN_DELTA else "stable"
    if current - previous >= TREND_MIN_DELTA and current >= previous * (1 + TREND_RATIO):
        return "rising"
    if previous - current >= TREND_MIN_DELTA and current <= previous * (1 - TREND_RATIO):
        return "falling"
    return "stable"


def theme_trend(rows: Sequence[ThemeRow], window: tuple[str, str] | None) -> Trend | None:
    if window is None:
        return None
    current_label, previous_label = window
    months = Counter(
        month_label(r.feedback_date.year, r.feedback_date.month)
        for r in rows
        if r.feedback_date is not None
    )
    current, previous = months[current_label], months[previous_label]
    return Trend(
        current_label, previous_label, current, previous, trend_direction(current, previous)
    )


def distribution(values: Sequence[str | None]) -> dict[str, int]:
    """Contagem por valor, do maior ao menor; sem valor conta como "unknown"."""
    counts = Counter(v or "unknown" for v in values)
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


@dataclass(frozen=True)
class Evidence:
    strength: Strength
    reason: str


def evidence_strength(row_count: int, sources: dict[str, int]) -> Evidence:
    """Forte: >= 15 linhas e >= 2 fontes. Fraca ("weak hypothesis"): < 5
    linhas, ou uma fonte so (fonte desconhecida nao conta como segunda)."""
    known = [s for s in sources if s != "unknown"]
    rows = f"{row_count} row{'s' if row_count != 1 else ''}"
    if not known:
        where = "source unknown"
    else:
        where = f"{len(known)} source{'s' if len(known) != 1 else ''}"
    reason = f"{rows}, {where}"
    if row_count <= WEAK_MAX_ROWS or len(known) <= 1:
        return Evidence("weak", reason)
    if row_count >= STRONG_MIN_ROWS and len(known) >= STRONG_MIN_SOURCES:
        return Evidence("strong", reason)
    return Evidence("medium", reason)


# --- O que o modelo devolve --------------------------------------------------
# As descricoes viram o schema enviado ao modelo, por isso em ingles.


class ModelQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: str = Field(description="The id of the quoted sample, e.g. F3")
    quote: str = Field(description="Words copied verbatim from that sample")


class ModelOpportunity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="A short name for the opportunity, under 10 words")
    hypothesis: str = Field(
        description="One sentence: 'If we <change>, then <outcome>, because <evidence>.'"
    )


class ModelTheme(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coherent: bool = Field(
        description="True when most samples are about the same problem or request"
    )
    name: str = Field(description="The theme in 2 to 6 words, in English")
    summary: str = Field(description="One sentence on what these customers report, in English")
    sentiment: Sentiment
    quotes: list[ModelQuote] = Field(description="Up to 3 representative quotes")
    opportunities: list[ModelOpportunity] = Field(description="1 to 3 opportunity hypotheses")


THEME_SCHEMA: dict[str, Any] = transform_schema(ModelTheme)


class InvalidThemeError(Exception):
    """A resposta do modelo nao valida contra o schema, ou parou no meio."""


# --- Prompt ------------------------------------------------------------------

_FRAME_TAG = re.compile(r"<(/?)(sample|samples|theme_stats)\b", re.IGNORECASE)


def _neutralize(text: str) -> str:
    # Uma linha com "</sample>" fecharia a tag e poderia se passar por
    # instrucao: o "<" das tags da moldura vira entidade so no que o modelo le.
    return _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", text)


def sample_label(index: int) -> str:
    return f"F{index + 1}"


def sample_text(text: str) -> str:
    return text if len(text) <= SAMPLE_MAX_CHARS else text[:SAMPLE_MAX_CHARS]


def build_user_message(
    samples: Sequence[ThemeRow], row_count: int, sources: dict[str, int], segments: dict[str, int]
) -> str:
    def fmt(counts: dict[str, int]) -> str:
        return ", ".join(f"{k}: {v}" for k, v in counts.items())

    parts = [
        "<theme_stats>",
        f"rows: {row_count}",
        f"sources: {fmt(sources)}",
        f"segments: {fmt(segments)}",
        "</theme_stats>",
        "<samples>",
    ]
    for i, row in enumerate(samples):
        body = _neutralize(sample_text(row.text))
        parts.append(f"<sample id={quoteattr(sample_label(i))}>\n{body}\n</sample>")
    parts.append("</samples>")
    return "\n".join(parts)


def load_prompt(name: str = PROMPT_NAME) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def parse_theme(completion: Completion) -> ModelTheme:
    if completion.stop_reason in ("refusal", "max_tokens"):
        raise InvalidThemeError(f"theme stopped early: stop_reason={completion.stop_reason}")
    try:
        return ModelTheme.model_validate_json(completion.text)
    except ValidationError as exc:
        raise InvalidThemeError(str(exc)) from exc


# --- Conferencia -------------------------------------------------------------


@dataclass(frozen=True)
class ThemeQuote:
    row_key: str
    quote: str
    origin: QuoteOrigin


def verify_quotes(model: ModelTheme, samples: Sequence[ThemeRow]) -> tuple[list[ThemeQuote], int]:
    """As citacoes que existem, palavra por palavra, na amostra citada (no
    maximo 3, sem repetir) e quantas sairam."""
    by_label = {sample_label(i): row for i, row in enumerate(samples)}
    kept: list[ThemeQuote] = []
    seen: set[tuple[str, str]] = set()
    removed = 0
    for item in model.quotes:
        row = by_label.get(item.sample_id.strip())
        if row is None or not quote_in_chunk(item.quote, sample_text(row.text)):
            removed += 1
            continue
        key = (row.key, normalize(item.quote))
        if key in seen:
            continue
        seen.add(key)
        if len(kept) < MAX_QUOTES:
            kept.append(ThemeQuote(row.key, item.quote.strip().strip("\"'“”‘’").strip(), "model"))
    return kept, removed


def fallback_quote(row: ThemeRow) -> ThemeQuote:
    """O comeco da linha mais central, cortado num espaco: continua sendo um
    trecho literal da linha."""
    text = row.text.strip()
    if len(text) > FALLBACK_QUOTE_CHARS:
        cut = text[:FALLBACK_QUOTE_CHARS]
        text = cut[: cut.rfind(" ")] if " " in cut else cut
    return ThemeQuote(row.key, text, "central")


# --- Montagem ----------------------------------------------------------------


@dataclass(frozen=True)
class Opportunity:
    title: str
    hypothesis: str


@dataclass
class Theme:
    # Linhas canonicas, da mais central a menos, e todas as linhas do tema
    # (as copias de duplicata inclusas).
    member_keys: list[str]
    row_keys: list[str]
    sample_keys: list[str]
    row_count: int
    unique_count: int
    segments: dict[str, int]
    sources: dict[str, int]
    trend: Trend | None
    evidence: Evidence
    name: str = ""
    summary: str = ""
    sentiment: Sentiment | None = None
    quotes: list[ThemeQuote] = field(default_factory=list)
    opportunities: list[Opportunity] = field(default_factory=list)
    quotes_removed: int = 0
    named: bool = False
    # False quando o modelo diz que as amostras nao falam de uma coisa so
    # (grupo de linhas avulsas). So informativo: a tela mostra um selo.
    coherent: bool = True
    completion: Completion | None = None


@dataclass(frozen=True)
class ThemePlan:
    """Os temas antes do modelo: tudo o que sai do codigo."""

    themes: list[Theme]
    # Linhas canonicas que ficaram fora de todo tema (grupos pequenos).
    unclustered: int
    clustered_rows: int
    window: tuple[str, str] | None


def canonical_rows(rows: Sequence[ThemeRow]) -> tuple[list[ThemeRow], dict[str, list[ThemeRow]]]:
    """As linhas que vao para a clusterizacao (as canonicas) e, para cada uma,
    as suas copias."""
    keys = {r.key for r in rows}
    copies: dict[str, list[ThemeRow]] = {}
    canon: list[ThemeRow] = []
    for row in rows:
        # Copia de uma canonica que nao esta aqui (ruido, por exemplo) conta
        # como linha propria.
        if row.duplicate_of is not None and row.duplicate_of in keys:
            copies.setdefault(row.duplicate_of, []).append(row)
        else:
            canon.append(row)
    return canon, copies


def plan_themes(
    rows: Sequence[ThemeRow],
    vectors: np.ndarray,
    *,
    threshold: float = CLUSTER_THRESHOLD,
    center: bool = True,
) -> ThemePlan:
    """Agrupa as linhas canonicas (`vectors` na mesma ordem de
    canonical_rows(rows)[0]) e monta os temas, ordenados por volume."""
    canon, copies = canonical_rows(rows)
    if len(canon) != len(vectors):
        raise ValueError("one vector per canonical row")
    window = periods(rows)
    matrix = center_rows(vectors) if center else normalize_rows(vectors)
    themes: list[Theme] = []
    unclustered = 0
    for group in agglomerate(matrix, threshold):
        if len(group) < MIN_THEME_ITEMS:
            unclustered += len(group)
            continue
        cluster = rank_members(matrix, group)
        members = [canon[i] for i in cluster.members]
        all_rows = [r for m in members for r in (m, *copies.get(m.key, []))]
        sources = distribution([r.source for r in all_rows])
        themes.append(
            Theme(
                member_keys=[m.key for m in members],
                row_keys=[r.key for r in all_rows],
                sample_keys=[canon[i].key for i in pick_samples(cluster)],
                row_count=len(all_rows),
                unique_count=len(members),
                segments=distribution([r.segment for r in all_rows]),
                sources=sources,
                trend=theme_trend(all_rows, window),
                evidence=evidence_strength(len(all_rows), sources),
            )
        )
    themes.sort(key=lambda t: (-t.row_count, -t.unique_count, t.member_keys[0]))
    dropped = themes[MAX_THEMES:]
    themes = themes[:MAX_THEMES]
    unclustered += sum(t.unique_count for t in dropped)
    return ThemePlan(themes, unclustered, sum(t.row_count for t in themes), window)


def name_theme(
    theme: Theme,
    rows_by_key: dict[str, ThemeRow],
    provider: AnthropicProvider,
    prompt: str | None = None,
) -> Theme:
    """Uma chamada ao modelo para o tema. Resposta invalida nao derruba a
    geracao: o tema fica sem nome do modelo, com a citacao de reserva.
    Erro da API sobe (quem chama decide a mensagem)."""
    samples = [rows_by_key[k] for k in theme.sample_keys]
    completion = provider.complete(
        system=prompt or load_prompt(),
        messages=[
            {
                "role": "user",
                "content": build_user_message(
                    samples, theme.row_count, theme.sources, theme.segments
                ),
            }
        ],
        output_schema=THEME_SCHEMA,
        max_tokens=THEME_MAX_TOKENS,
    )
    theme.completion = completion
    try:
        model = parse_theme(completion)
    except InvalidThemeError:
        apply_fallback(theme, rows_by_key)
        return theme
    quotes, removed = verify_quotes(model, samples)
    theme.name = " ".join(model.name.split())[:80] or "Unnamed theme"
    theme.summary = " ".join(model.summary.split())[:400]
    theme.sentiment = model.sentiment
    theme.quotes = quotes or [fallback_quote(rows_by_key[theme.member_keys[0]])]
    theme.quotes_removed = removed
    # So um selo na tela. Nao mexe na forca nem na ordem: na rodada da F3-S3 o
    # modelo marcou como misturados dois temas puros (SSO, integracoes), e a
    # forca da evidencia e calculada no codigo (docs/evals/2026-12-feedback-themes.md).
    theme.coherent = model.coherent
    theme.opportunities = [
        Opportunity(" ".join(o.title.split())[:120], " ".join(o.hypothesis.split())[:500])
        for o in model.opportunities
        if o.title.strip() and o.hypothesis.strip()
    ][:MAX_OPPORTUNITIES]
    theme.named = True
    return theme


def order_themes(themes: list[Theme]) -> list[Theme]:
    """Por volume (linhas, copias inclusas)."""
    return sorted(themes, key=lambda t: (-t.row_count, -t.unique_count, t.member_keys[0]))


def apply_fallback(theme: Theme, rows_by_key: dict[str, ThemeRow]) -> None:
    theme.name = "Unnamed theme"
    theme.summary = "The model response for this theme was not valid; the rows are still grouped."
    theme.quotes = [fallback_quote(rows_by_key[theme.member_keys[0]])]
    theme.named = False
