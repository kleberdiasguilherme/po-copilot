"""Rodada da sugestao e da justificativa do backlog (F4-S2, US-066).

Entrada 100% sintetica:
- evals/fixtures/backlog/backlog_synthetic.csv: 8 itens com entradas RICE,
  riscos e 2 dependencias (lido pelo mesmo parse_csv do app);
- evals/fixtures/feedback/: as linhas de feedback dos temas T1 e T8 (o
  gabarito so e lido aqui, para montar a evidencia dos casos).

O caminho e o do app: prioritization.rank -> backlog_rationale.generate (com a
conferencia e a nova tentativa) e backlog_suggest.suggest -> plan.

A regra de decisao esta em docs/evals/2026-12-backlog-rationale.md, commitada
antes da rodada.

Uso (da raiz do repo):
    # Gratuito: confere a chave (models.list) e mostra a tabela e as mensagens.
    apps/api/.venv/Scripts/python.exe apps/api/scripts/backlog_eval.py --dry-run
    # Pago, UMA vez por sessao (regra do plano):
    apps/api/.venv/Scripts/python.exe apps/api/scripts/backlog_eval.py --run

A chave vem do apps/api/.env (a ANTHROPIC_API_KEY do shell e invalida nesta
maquina) e nunca e impressa.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import anthropic
from dotenv import dotenv_values

API_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = API_DIR.parent.parent
sys.path.insert(0, str(API_DIR))

from app import backlog_rationale as br  # noqa: E402
from app import backlog_suggest as bs  # noqa: E402
from app.backlog import parse_csv  # noqa: E402
from app.config import settings  # noqa: E402
from app.prioritization import ItemInputs, PriorityConfig, explain, rank  # noqa: E402
from app.providers.anthropic_provider import AnthropicProvider  # noqa: E402
from app.providers.anthropic_provider import estimated_cost_usd as model_cost  # noqa: E402

BACKLOG = REPO_DIR / "evals" / "fixtures" / "backlog" / "backlog_synthetic.csv"
FEEDBACK_DIR = REPO_DIR / "evals" / "fixtures" / "feedback"
OUT_DIR = REPO_DIR / "docs" / "evals" / "2026-12-backlog-rationale"
ENV = dotenv_values(API_DIR / ".env")

# A evidencia de 4 itens, como o app a monta a partir de uma oportunidade.
NOTES = {
    "B-1": br.EvidenceNote(theme_name="Slow dashboard loading", theme_rows=55, strength="strong"),
    "B-2": br.EvidenceNote(theme_name="Confusing invoices", theme_rows=46, strength="strong"),
    "B-5": br.EvidenceNote(theme_name="SSO and login problems", theme_rows=25, strength="strong"),
    "B-7": br.EvidenceNote(
        theme_name="Integration sync failures", theme_rows=15, strength="medium"
    ),
}

# Regra commitada (docs/evals/2026-12-backlog-rationale.md).
MIN_VERIFIED = 7


def load_backlog() -> tuple[list[ItemInputs], dict[str, str]]:
    parsed = parse_csv(BACKLOG.read_text(encoding="utf-8"))
    items = [
        ItemInputs(
            item_id=str(r.external_id),
            title=r.fields.title,
            reach=r.fields.reach,
            impact=r.fields.impact,
            confidence=r.fields.confidence,
            effort=r.fields.effort,
            risk=r.fields.risk,
            dependencies=list(r.depends_on),
        )
        for r in parsed.rows
    ]
    return items, {i.item_id: i.title for i in items}


def theme_rows(label: str, limit: int = bs.MAX_FEEDBACK_ROWS) -> list[bs.EvidenceRow]:
    with (FEEDBACK_DIR / "saas_feedback_labels.csv").open(encoding="utf-8", newline="") as f:
        ids = [r["id"] for r in csv.DictReader(f) if r["label"] == label and not r["duplicate_of"]]
    with (FEEDBACK_DIR / "saas_feedback_synthetic.csv").open(encoding="utf-8", newline="") as f:
        by_id = {r["id"]: r for r in csv.DictReader(f)}
    return [bs.EvidenceRow(f"{i} · {by_id[i]['source']}", by_id[i]["text"]) for i in ids[:limit]]


def suggest_cases() -> list[dict]:
    return [
        {
            "id": "S1",
            "expect": "strong theme",
            "ctx": bs.SuggestContext(
                title="Faster dashboard",
                description="Cut dashboard load time for teams with large projects.",
                opportunity={
                    "title": "Make the dashboard load fast",
                    "theme_name": "Slow dashboard loading",
                    "row_count": 55,
                    "strength": "strong",
                },
                feedback_rows=theme_rows("T1"),
            ),
            "theme_rows": 55,
        },
        {
            "id": "S2",
            "expect": "weak theme (one source)",
            "ctx": bs.SuggestContext(
                title="Dark mode and accessibility",
                description="A dark theme and better contrast.",
                opportunity={
                    "title": "Offer a dark theme",
                    "theme_name": "Dark mode and contrast",
                    "row_count": 10,
                    "strength": "weak",
                },
                feedback_rows=theme_rows("T8"),
            ),
            "theme_rows": 10,
        },
        {
            "id": "S3",
            "expect": "no evidence",
            "ctx": bs.SuggestContext(
                title="Calendar sync with Outlook",
                description="Two-way sync of task due dates with Outlook calendars.",
            ),
            "theme_rows": None,
        },
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--run", action="store_true")
    args = parser.parse_args()

    key = ENV.get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit("ANTHROPIC_API_KEY missing in apps/api/.env")
    api = anthropic.Anthropic(api_key=key)

    items, titles = load_backlog()
    config = PriorityConfig()
    ranking = rank(items, config)

    if args.dry_run:
        api.models.list(limit=1)  # gratuito: so confere a chave
        for row in ranking.rows:
            print(f"#{row.position} {row.item_id}: {explain(row, config, titles)}")
        print(br.build_user_message(ranking, titles, NOTES))
        for case in suggest_cases():
            print(f"--- {case['id']}\n{bs.build_user_message(case['ctx'])[:600]}")
        print("key ok; nothing was sent to the model")
        return

    provider = AnthropicProvider(client=api, model=settings.demo_model)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    total_cost = 0.0

    # 1. Justificativa: uma geracao (com a nova tentativa, se precisar).
    result = br.generate(ranking, titles, NOTES, provider)
    calls = []
    for c in result.completions:
        cost = model_cost(c.model, c.input_tokens, c.output_tokens) or 0.0
        total_cost += cost
        calls.append(
            {
                "model": c.model,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "stop_reason": c.stop_reason,
                "latency_ms": c.latency_ms,
                "cost_usd": round(cost, 6),
                "text": c.text,
            }
        )
    rationale = {
        "ranking": [
            {
                "position": r.position,
                "item": r.item_id,
                "title": r.title,
                "score": r.score,
                "explanation": explain(r, config, titles),
            }
            for r in ranking.ranked
        ],
        "items": [
            {
                "item": i.item_id,
                "position": i.position,
                "verified": i.verified,
                "attempts": i.attempts,
                "text": i.text,
                "problems": i.problems,
            }
            for i in result.items
        ],
        "first_attempt_verified": sum(i.verified and i.attempts == 1 for i in result.items),
        "verified": sum(i.verified for i in result.items),
        "retried": result.retried,
        "calls": calls,
    }

    # 2. Sugestoes: uma chamada por caso.
    suggestions = []
    for case in suggest_cases():
        entry: dict = {"id": case["id"], "expect": case["expect"]}
        try:
            model, c = bs.suggest(case["ctx"], provider)
            entry.update(valid=True, suggestion=model.model_dump())
            entry["plan"] = bs.plan(model, {}).suggestions
        except bs.InvalidSuggestionError as exc:
            entry.update(valid=False, error=str(exc)[:300])
            c = None
        if c is not None:
            cost = model_cost(c.model, c.input_tokens, c.output_tokens) or 0.0
            total_cost += cost
            entry.update(
                input_tokens=c.input_tokens,
                output_tokens=c.output_tokens,
                cost_usd=round(cost, 6),
                latency_ms=c.latency_ms,
            )
        suggestions.append(entry)

    # Regra commitada.
    by_id = {s["id"]: s.get("suggestion") for s in suggestions}
    valid = all(s["valid"] for s in suggestions)
    checks = {
        "rationale_verified_at_least_7_of_8": rationale["verified"] >= MIN_VERIFIED,
        "suggest_3_of_3_valid": valid,
    }
    if valid:
        s1, s2, s3 = by_id["S1"], by_id["S2"], by_id["S3"]
        checks.update(
            {
                "confidence_strong_gt_weak": s1["confidence"] > s2["confidence"],
                "confidence_no_evidence_le_50": s3["confidence"] <= 50,
                "reach_at_least_theme_rows": s1["reach"] >= 55 and s2["reach"] >= 10,
            }
        )
    report = {
        "model": settings.demo_model,
        "prompts": [br.PROMPT_NAME, bs.PROMPT_NAME],
        "rationale": rationale,
        "suggestions": suggestions,
        "checks": checks,
        "rationale_passes": checks["rationale_verified_at_least_7_of_8"],
        "suggest_passes": all(v for k, v in checks.items() if not k.startswith("rationale")),
        "total_cost_usd": round(total_cost, 6),
    }
    (OUT_DIR / "results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps({k: report[k] for k in ("checks", "total_cost_usd")}, indent=2))
    print(
        f"rationale verified {rationale['verified']}/{len(result.items)}"
        f" (first attempt {rationale['first_attempt_verified']}), retried={result.retried}"
    )
    for s in suggestions:
        print(s["id"], s.get("suggestion"))


if __name__ == "__main__":
    main()
