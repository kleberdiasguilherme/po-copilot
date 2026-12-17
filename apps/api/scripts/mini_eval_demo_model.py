"""Mini-eval do modelo do demo (US-044): Haiku 5.5 x Sonnet 5, prompt atual.

Dois modos:

    # Gratuito: lista os modelos da conta (confirma o ID exato, nao gasta token).
    apps/api/.venv/Scripts/python.exe apps/api/scripts/mini_eval_demo_model.py --list-models

    # Pago: os 10 casos de evals/cases/user_story_seed.jsonl com cada modelo —
    # 20 chamadas, uma vez so. Grava cada saida em docs/evals/<pasta>/.
    apps/api/.venv/Scripts/python.exe apps/api/scripts/mini_eval_demo_model.py --run \
        --haiku <id> --sonnet <id>

Quem julga e uma pessoa (ou o Claude Code) lendo os arquivos, com a rubrica do
relatorio — nunca a API.

A chave vem do apps/api/.env antes do ambiente: uma variavel invalida no shell
sombrearia a do .env. A chave nunca e impressa.
"""

import argparse
import json
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = API_DIR.parent.parent
sys.path.insert(0, str(API_DIR))

import anthropic  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

from app.config import ENV_FILE, settings  # noqa: E402
from app.providers.anthropic_provider import AnthropicProvider, Completion  # noqa: E402
from app.user_story import (  # noqa: E402
    InvalidUserStoryError,
    load_prompt,
    parse_user_story,
    schema_for,
)

SEED_FILE = REPO_DIR / "evals" / "cases" / "user_story_seed.jsonl"
OUT_DIR = REPO_DIR / "docs" / "evals" / "2026-12-haiku55-vs-sonnet5"

# US$ por milhao de tokens (entrada, saida), do plano de evolucao (secao 2).
PRICES = {
    "haiku": (0.10, 0.50),
    "sonnet": (2.0, 10.0),
}


def load_cases() -> list[dict]:
    lines = SEED_FILE.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def client() -> anthropic.Anthropic:
    key = dotenv_values(ENV_FILE).get("ANTHROPIC_API_KEY") or settings.anthropic_api_key
    if not key:
        sys.exit("ANTHROPIC_API_KEY missing")
    return anthropic.Anthropic(api_key=key)


def list_models() -> None:
    for model in client().models.list(limit=100):
        print(model.id)


def run(models: dict[str, str], prompt_name: str) -> None:
    api = client()
    prompt = load_prompt(prompt_name)
    cases = load_cases()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    totals = {family: 0.0 for family in models}
    for case in cases:
        for family, model_id in models.items():
            provider = AnthropicProvider(client=api, model=model_id)
            record: dict = {
                "case": case["id"],
                "description": case["description"],
                "prompt": prompt.version,
                "requested_model": model_id,
            }
            try:
                completion = None
                for chunk in provider.stream(
                    system=prompt.text,
                    messages=[{"role": "user", "content": case["description"]}],
                    output_schema=schema_for(prompt.version),
                ):
                    if isinstance(chunk, Completion):
                        completion = chunk
            except anthropic.APIError as exc:
                record["error"] = type(exc).__name__
                print(f"{case['id']} {family} ERROR {type(exc).__name__}")
            else:
                assert completion is not None
                price_in, price_out = PRICES[family]
                cost = (
                    completion.input_tokens * price_in + completion.output_tokens * price_out
                ) / 1_000_000
                totals[family] += cost
                record.update(
                    model=completion.model,
                    input_tokens=completion.input_tokens,
                    output_tokens=completion.output_tokens,
                    latency_ms=completion.latency_ms,
                    first_token_ms=completion.first_token_ms,
                    stop_reason=completion.stop_reason,
                    cost_usd=round(cost, 5),
                )
                # "Schema valido de primeira": o parse do app, sem retry.
                try:
                    story = parse_user_story(completion.text, prompt.version)
                    record["schema_valid"] = True
                    record["output"] = story.model_dump()
                except InvalidUserStoryError as exc:
                    record["schema_valid"] = False
                    record["schema_error"] = str(exc)[:2000]
                    record["output_raw"] = completion.text
                print(
                    f"{case['id']} {family} in={completion.input_tokens} "
                    f"out={completion.output_tokens} ms={completion.latency_ms} "
                    f"ttft={completion.first_token_ms} stop={completion.stop_reason} "
                    f"valid={record['schema_valid']} US${cost:.5f}"
                )
            (OUT_DIR / f"{case['id']}.{family}.json").write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
    for family, total in totals.items():
        print(f"total {family} US${total:.4f}")
    print(f"total US${sum(totals.values()):.4f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list-models", action="store_true")
    mode.add_argument("--run", action="store_true")
    parser.add_argument("--haiku")
    parser.add_argument("--sonnet")
    # A rodada de 16/12 usou user_story_v2_1 (com o schema dele).
    parser.add_argument("--prompt", default="user_story_v2_1")
    args = parser.parse_args()

    if args.list_models:
        list_models()
        return
    if not (args.haiku and args.sonnet):
        sys.exit("--run needs --haiku and --sonnet (confirm the IDs with --list-models)")
    run({"haiku": args.haiku, "sonnet": args.sonnet}, args.prompt)


if __name__ == "__main__":
    main()
