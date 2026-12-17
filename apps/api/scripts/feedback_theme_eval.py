"""Calibracao e rodada dos temas de feedback (F3-S3, US-062/US-063).

Entrada: o dataset sintetico evals/fixtures/feedback/saas_feedback_synthetic.csv,
pelo mesmo caminho do app: parse_csv -> ruido -> duplicatas -> linhas canonicas
-> vetores da Voyage -> clusterizacao -> (com --run) uma chamada por tema.

O gabarito (saas_feedback_labels.csv) so e lido AQUI, para medir; nunca vai ao
app nem ao modelo.

Uso (da raiz do repo):
    # Vetores da Voyage (tokens gratis), guardados em cache fora do git:
    apps/api/.venv/Scripts/python.exe apps/api/scripts/feedback_theme_eval.py --embed
    # Gratuito, offline: varre limiares e mostra quantos temas plantados batem.
    apps/api/.venv/Scripts/python.exe apps/api/scripts/feedback_theme_eval.py --sweep
    # Pago, UMA vez por sessao (regra do plano): nomeia os temas no Haiku.
    apps/api/.venv/Scripts/python.exe apps/api/scripts/feedback_theme_eval.py --run

As chaves vem do apps/api/.env (a ANTHROPIC_API_KEY do shell e invalida nesta
maquina) e nunca sao impressas.
"""

import argparse
import csv
import json
import sys
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic
import numpy as np
from dotenv import dotenv_values

API_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = API_DIR.parent.parent
sys.path.insert(0, str(API_DIR))

from app import feedback_story as fs  # noqa: E402
from app import feedback_themes as ft  # noqa: E402
from app.embeddings import VoyageEmbedder, estimated_cost_usd  # noqa: E402
from app.feedback_import import (  # noqa: E402
    ColumnMapping,
    find_duplicates,
    noise_reason,
    parse_csv,
)
from app.providers.anthropic_provider import AnthropicProvider  # noqa: E402
from app.providers.anthropic_provider import estimated_cost_usd as model_cost  # noqa: E402
from app.rag import source_label as rag_source_label  # noqa: E402
from app.story_context import build_user_message, facts_text  # noqa: E402
from app.user_story import (  # noqa: E402
    EvidenceBase,
    InvalidUserStoryError,
    generate_user_story,
)

FIXTURE_DIR = REPO_DIR / "evals" / "fixtures" / "feedback"
DATASET = FIXTURE_DIR / "saas_feedback_synthetic.csv"
LABELS = FIXTURE_DIR / "saas_feedback_labels.csv"
CACHE = FIXTURE_DIR / ".cache" / "voyage-4-lite.npz"
OUT_DIR = REPO_DIR / "docs" / "evals" / "2026-12-feedback-themes"
ENV = dotenv_values(API_DIR / ".env")

# Um tema "acha" um tema plantado quando a maioria das suas linhas e daquele
# tema (pureza >= 60%) e ele cobre pelo menos metade das linhas plantadas.
MIN_PURITY = 0.6
MIN_RECALL = 0.5


def load_rows() -> list[ft.ThemeRow]:
    parsed = parse_csv(
        DATASET.read_text(encoding="utf-8"),
        ColumnMapping(text="text", id="id", date="date", source="source", segment="segment"),
    )
    clean = [r for r in parsed.rows if noise_reason(r.text) is None]
    links = find_duplicates([r.text for r in clean])
    return [
        ft.ThemeRow(
            key=r.original_id or str(r.row_number),
            text=r.text,
            feedback_date=r.feedback_date,
            source=r.source,
            segment=r.segment,
            duplicate_of=(
                (clean[link.canonical].original_id or str(clean[link.canonical].row_number))
                if link is not None
                else None
            ),
        )
        for r, link in zip(clean, links, strict=True)
    ]


def load_labels() -> dict[str, str]:
    with LABELS.open(encoding="utf-8", newline="") as f:
        return {row["id"]: row["label"] for row in csv.DictReader(f)}


def embed(rows: list[ft.ThemeRow]) -> None:
    canon, _ = ft.canonical_rows(rows)
    embedder = VoyageEmbedder(str(ENV.get("VOYAGE_API_KEY") or ""))
    started = time.perf_counter()
    result = embedder.embed([r.text for r in canon], input_type="document")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        CACHE,
        keys=np.array([r.key for r in canon]),
        vectors=np.array(result.vectors, dtype=np.float32),
    )
    print(
        f"embedded {len(canon)} rows: tokens={result.tokens} batches={result.batches}"
        f" retries={result.retries} cost_usd={estimated_cost_usd(result.tokens):.6f}"
        f" seconds={time.perf_counter() - started:.1f}"
    )


def load_vectors(rows: list[ft.ThemeRow]) -> np.ndarray:
    canon, _ = ft.canonical_rows(rows)
    data = np.load(CACHE)
    if [str(k) for k in data["keys"]] != [r.key for r in canon]:
        raise SystemExit("embedding cache does not match the dataset; run --embed again")
    return data["vectors"]


def score(plan: ft.ThemePlan, labels: dict[str, str]) -> dict:
    planted = Counter(v for v in labels.values() if v.startswith("T"))
    found: dict[str, dict] = {}
    themes = []
    for index, theme in enumerate(plan.themes):
        counts = Counter(labels[k] for k in theme.row_keys)
        label, hits = counts.most_common(1)[0]
        purity = hits / theme.row_count
        recall = hits / planted[label] if label in planted else 0.0
        matched = label in planted and purity >= MIN_PURITY and recall >= MIN_RECALL
        if matched and (label not in found or found[label]["recall"] < recall):
            found[label] = {"theme": index, "purity": purity, "recall": recall}
        themes.append(
            {
                "position": index + 1,
                "rows": theme.row_count,
                "unique": theme.unique_count,
                "majority": label,
                "purity": round(purity, 3),
                "recall": round(recall, 3),
                "matched": matched,
                "labels": dict(counts.most_common()),
                "trend": theme.trend.direction if theme.trend else None,
                "strength": theme.evidence.strength,
            }
        )
    return {
        "found": sorted(found),
        "found_count": len(found),
        "themes": themes,
        "unclustered": plan.unclustered,
    }


def sweep(rows: list[ft.ThemeRow], labels: dict[str, str]) -> None:
    vectors = load_vectors(rows)
    for threshold in np.arange(0.05, 0.71, 0.025):
        plan = ft.plan_themes(rows, vectors, threshold=float(threshold))
        result = score(plan, labels)
        spurious = sum(1 for t in result["themes"] if not t["majority"].startswith("T"))
        print(
            f"threshold={threshold:.3f} themes={len(plan.themes)} found={result['found_count']}"
            f" spurious={spurious} unclustered={plan.unclustered} found={result['found']}"
        )


def out_dir(prompt_name: str) -> Path:
    """A pasta do relatorio: a da S3 para o v1, uma com sufixo para os outros."""
    if prompt_name == "feedback_theme_v1":
        return OUT_DIR
    return OUT_DIR.with_name(f"{OUT_DIR.name}-{prompt_name.rsplit('_', 1)[-1]}")


# F3-S4: as oportunidades que viram story na rodada paga. A primeira
# oportunidade do tema que acha cada um destes temas plantados: T1 (o maior) e
# T5 (o que ficou sem oportunidade com o v1).
STORY_LABELS = ("T1", "T5")


def opportunity_source(theme: ft.Theme, by_key: dict[str, ft.ThemeRow]) -> fs.OpportunitySource:
    """O mesmo OpportunitySource que o app monta do banco, com as amostras do
    tema na ordem de importacao (a do banco). O id da linha e um uuid5 da chave."""
    order = {key: index for index, key in enumerate(by_key)}
    samples = sorted(theme.sample_keys, key=order.__getitem__)
    opportunity = theme.opportunities[0]
    return fs.OpportunitySource(
        opportunity_id=uuid.uuid5(uuid.NAMESPACE_URL, f"opportunity:{opportunity.title}"),
        title=opportunity.title,
        hypothesis=opportunity.hypothesis,
        theme_id=uuid.uuid5(uuid.NAMESPACE_URL, f"theme:{theme.member_keys[0]}"),
        theme_name=theme.name,
        row_count=theme.row_count,
        strength=theme.evidence.strength,
        strength_reason=theme.evidence.reason,
        rows=[
            fs.FeedbackRow(
                item_id=uuid.uuid5(uuid.NAMESPACE_URL, f"row:{key}"),
                original_id=key,
                row_number=order[key] + 1,
                text=by_key[key].text,
                feedback_date=by_key[key].feedback_date,
                source=by_key[key].source,
                segment=by_key[key].segment,
            )
            for key in samples
        ],
    )


def story_from_opportunity(
    source: fs.OpportunitySource, provider: AnthropicProvider, labels: dict[str, str]
) -> dict:
    """A story gerada como o app gera: descricao preenchida, linhas como fontes
    (S1, S2...), conferencia das citacoes contra as linhas."""
    description = fs.story_description(source)
    passages = fs.feedback_passages(source.theme_id, source.rows)
    message = build_user_message(description, None, passages, feedback_rows=len(passages))
    entry: dict = {
        "opportunity": source.title,
        "theme": source.theme_name,
        "description": description,
        "sources": [p.document_title for p in passages],
    }
    try:
        generation = generate_user_story(
            message,
            provider,
            evidence=EvidenceBase(facts=facts_text(description), passages=passages),
        )
    except InvalidUserStoryError as exc:
        entry.update({"valid": False, "error": str(exc)[:300]})
        return entry
    story = generation.story
    check = generation.evidence_check
    by_label = {rag_source_label(i): p for i, p in enumerate(passages)}
    cited = [
        c.citation.source_id
        for c in getattr(story, "problem_and_evidence", [])
        if c.kind == "evidence" and c.citation is not None
    ]
    cited_rows = [by_label[s].document_title for s in cited if s in by_label]
    c = generation.completion
    entry.update(
        {
            "valid": True,
            "prompt": generation.prompt_version,
            "story": story.model_dump(),
            "evidence": check.evidence if check else 0,
            "from_feedback_rows": check.from_sources if check else 0,
            "downgraded": check.downgraded if check else 0,
            "assumption_claims": check.assumptions if check else 0,
            "cited_rows": cited_rows,
            "cited_row_labels": [
                labels.get(t.split(" · ")[0].removeprefix("Feedback "), "?") for t in cited_rows
            ],
            "input_tokens": c.input_tokens,
            "output_tokens": c.output_tokens,
            "latency_ms": c.latency_ms,
            "estimated_cost_usd": round(
                model_cost(c.model, c.input_tokens, c.output_tokens) or 0.0, 6
            ),
        }
    )
    return entry


def run(rows: list[ft.ThemeRow], labels: dict[str, str], prompt_name: str) -> None:
    vectors = load_vectors(rows)
    plan = ft.plan_themes(rows, vectors)
    by_key = {r.key: r for r in rows}
    key = str(ENV.get("ANTHROPIC_API_KEY") or "")
    provider = AnthropicProvider(client=anthropic.Anthropic(api_key=key), model="claude-haiku-5-5")
    prompt = ft.load_prompt(prompt_name)
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda t: ft.name_theme(t, by_key, provider, prompt), plan.themes))
    seconds = time.perf_counter() - started
    result = score(plan, labels)
    total_cost = 0.0
    target = out_dir(prompt_name)
    target.mkdir(parents=True, exist_ok=True)
    for entry, theme in zip(result["themes"], plan.themes, strict=True):
        c = theme.completion
        cost = model_cost(c.model, c.input_tokens, c.output_tokens) if c else None
        total_cost += cost or 0.0
        entry.update(
            {
                "name": theme.name,
                "summary": theme.summary,
                "sentiment": theme.sentiment,
                "named": theme.named,
                "coherent": theme.coherent,
                "segments": theme.segments,
                "sources": theme.sources,
                "trend": theme.trend.__dict__ if theme.trend else None,
                "evidence": theme.evidence.__dict__,
                "quotes": [q.__dict__ for q in theme.quotes],
                "quotes_removed": theme.quotes_removed,
                "opportunities": [o.__dict__ for o in theme.opportunities],
                "samples": theme.sample_keys,
                "input_tokens": c.input_tokens if c else None,
                "output_tokens": c.output_tokens if c else None,
                "latency_ms": c.latency_ms if c else None,
                "estimated_cost_usd": round(cost, 6) if cost is not None else None,
            }
        )
    found = result["found"]
    found_themes = {
        entry["majority"]: theme
        for entry, theme in zip(result["themes"], plan.themes, strict=True)
        if entry["matched"]
    }
    result["found_with_opportunities"] = sorted(
        label for label, theme in found_themes.items() if theme.opportunities
    )
    result["other_groups_incoherent"] = [
        not theme.coherent
        for entry, theme in zip(result["themes"], plan.themes, strict=True)
        if not entry["majority"].startswith("T")
    ]
    # F3-S4: oportunidade -> story, pelo mesmo caminho do app.
    stories = []
    for label in STORY_LABELS:
        theme = found_themes.get(label)
        if theme is None or not theme.opportunities:
            stories.append({"planted": label, "skipped": "theme not found or no opportunity"})
            continue
        entry = story_from_opportunity(opportunity_source(theme, by_key), provider, labels)
        stories.append({"planted": label, **entry})
        total_cost += entry.get("estimated_cost_usd", 0.0)
    result.update(
        {
            "prompt": prompt_name,
            "model": "claude-haiku-5-5",
            "threshold": ft.CLUSTER_THRESHOLD,
            "calls": len(plan.themes) + sum(1 for s in stories if "valid" in s),
            "wall_seconds": round(seconds, 1),
            "estimated_cost_usd": round(total_cost, 6),
            "stories": stories,
        }
    )
    out = target / "run.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"themes={len(plan.themes)} found={result['found_count']} {found}"
        f" with_opportunities={result['found_with_opportunities']}"
        f" other_incoherent={result['other_groups_incoherent']}"
        f" stories={[(s['planted'], s.get('valid'), s.get('from_feedback_rows')) for s in stories]}"
        f" cost_usd={total_cost:.4f} seconds={seconds:.1f} -> {out.relative_to(REPO_DIR)}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--embed", action="store_true")
    group.add_argument("--sweep", action="store_true")
    group.add_argument("--plan", action="store_true", help="print the plan at the chosen threshold")
    group.add_argument("--run", action="store_true")
    parser.add_argument("--threshold", type=float, default=ft.CLUSTER_THRESHOLD)
    parser.add_argument("--prompt", default=ft.PROMPT_NAME, help="theme prompt for --run")
    args = parser.parse_args()
    rows = load_rows()
    labels = load_labels()
    if args.embed:
        embed(rows)
    elif args.sweep:
        sweep(rows, labels)
    elif args.plan:
        plan = ft.plan_themes(rows, load_vectors(rows), threshold=args.threshold)
        for t in score(plan, labels)["themes"]:
            print(t["position"], t["rows"], t["majority"], t["purity"], t["recall"], t["labels"])
        print("unclustered", plan.unclustered)
    else:
        run(rows, labels, args.prompt)


if __name__ == "__main__":
    main()
