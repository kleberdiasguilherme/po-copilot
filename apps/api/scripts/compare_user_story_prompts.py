"""Comparacao manual v1 x v2 do prompt de user story (US-039).

Gera as 5 descricoes fixas com os dois prompts — 10 chamadas pagas, sem
repeticao — e grava cada saida em docs/evals/2026-12-user-story-v2-vs-v1/. Quem
julga e uma pessoa (ou o Claude Code) lendo os arquivos, sem API.

    apps/api/.venv/Scripts/python.exe apps/api/scripts/compare_user_story_prompts.py

A chave vem do apps/api/.env antes do ambiente: uma variavel invalida no shell
sombrearia a do .env. A chave nunca e impressa.
"""

import json
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

import anthropic  # noqa: E402
from anthropic import transform_schema  # noqa: E402
from dotenv import dotenv_values  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

from app.config import ENV_FILE, settings  # noqa: E402
from app.providers.anthropic_provider import AnthropicProvider  # noqa: E402
from app.user_story import (  # noqa: E402
    USER_STORY_SCHEMA,
    AcceptanceCriterion,
    load_prompt,
)

OUT_DIR = API_DIR.parent.parent / "docs" / "evals" / "2026-12-user-story-v2-vs-v1"

# Precos do Sonnet 5 por milhao de tokens (ADR-007).
PRICE_INPUT = 2.0
PRICE_OUTPUT = 10.0

# Sinteticas. Nenhuma fala de SLA, plataforma, canal ou ferramenta de analytics:
# o que aparecer disso na saida veio do modelo.
DESCRIPTIONS = {
    "d1-sales-report": (
        "Our sales managers rebuild the monthly report in a spreadsheet by hand every "
        "time finance asks for the numbers."
    ),
    "d2-abandoned-cart": "Customers forget to come back to the items they left in their cart.",
    "d3-support-history": (
        "Support agents can't see a customer's previous tickets when a new one arrives, "
        "so they ask the same questions again and customers get annoyed."
    ),
    "d4-shift-handover": (
        "Night-shift nurses hand over patient notes to the morning team in a paper "
        "notebook, and sometimes the notebook goes missing."
    ),
    "d5-overdue-pt": (
        "Os vendedores não sabem quais clientes estão com pagamento atrasado antes de "
        "fechar um novo pedido."
    ),
}


# O schema do v1, congelado aqui: o app so conhece o v2.
class UserStoryV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    as_a: str = Field(description='The role, without the leading "As a"')
    i_want: str = Field(description='The capability, without the leading "I want"')
    so_that: str = Field(description='The benefit, without the leading "so that"')
    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=3, max_length=5)
    definition_of_done: list[str] = Field(min_length=1)
    edge_cases: list[str]


VERSIONS = {
    "v1": ("user_story_v1", transform_schema(UserStoryV1)),
    "v2": ("user_story_v2", USER_STORY_SCHEMA),
}


def main() -> None:
    key = dotenv_values(ENV_FILE).get("ANTHROPIC_API_KEY") or settings.anthropic_api_key
    if not key:
        sys.exit("ANTHROPIC_API_KEY missing")
    provider = AnthropicProvider(client=anthropic.Anthropic(api_key=key))
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    total = 0.0
    for name, description in DESCRIPTIONS.items():
        for version, (prompt_name, schema) in VERSIONS.items():
            prompt = load_prompt(prompt_name)
            record: dict = {"description": description, "prompt": prompt_name}
            try:
                completion = provider.complete(
                    system=prompt.text,
                    messages=[{"role": "user", "content": description}],
                    output_schema=schema,
                )
            except anthropic.APIError as exc:
                record["error"] = type(exc).__name__
                print(f"{name} {version} ERROR {type(exc).__name__}")
            else:
                cost = (
                    completion.input_tokens * PRICE_INPUT + completion.output_tokens * PRICE_OUTPUT
                ) / 1_000_000
                total += cost
                record.update(
                    model=completion.model,
                    input_tokens=completion.input_tokens,
                    output_tokens=completion.output_tokens,
                    latency_ms=completion.latency_ms,
                    stop_reason=completion.stop_reason,
                    cost_usd=round(cost, 4),
                )
                try:
                    record["output"] = json.loads(completion.text)
                except ValueError:
                    record["output_raw"] = completion.text
                print(
                    f"{name} {version} in={completion.input_tokens} "
                    f"out={completion.output_tokens} stop={completion.stop_reason} "
                    f"US${cost:.4f}"
                )
            (OUT_DIR / f"{name}.{version}.json").write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
    print(f"total US${total:.4f}")


if __name__ == "__main__":
    main()
