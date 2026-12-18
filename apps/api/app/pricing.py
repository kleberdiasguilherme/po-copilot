"""Model prices, in one place (F8-S1, US-084).

Every cost the API shows or stores — the generation log, the workflow usage,
the /metrics panel — is computed from this table. A model the API can call
(the demo model, or one of the "bring your own key" list) without a price here
breaks a test (tests/test_pricing.py), so a new model cannot ship with its cost
silently counted as zero.

Prices are US$ per million tokens (input, output), as published on the
Anthropic pricing page on the date below; the same values the F0B mini-evals
used (scripts/mini_eval_demo_model.py). They are estimates: the invoice is the
source of truth.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    input_per_million_usd: float
    output_per_million_usd: float
    as_of: str
    source: str


ANTHROPIC_PRICING_PAGE = "https://www.anthropic.com/pricing#api"
# F8-S5 (US-088): the "bring your own key" models of the other providers, read
# on their pricing pages on 2026-12-18. OpenAI: the Standard tier. Gemini: the
# paid tier (the free tier costs nothing, but Google may use the content).
OPENAI_PRICING_PAGE = "https://developers.openai.com/api/docs/pricing"
GEMINI_PRICING_PAGE = "https://ai.google.dev/gemini-api/docs/pricing"

PRICES: dict[str, ModelPrice] = {
    "claude-haiku-5-5": ModelPrice(0.10, 0.50, "2026-12-16", ANTHROPIC_PRICING_PAGE),
    "claude-sonnet-5": ModelPrice(2.0, 10.0, "2026-12-16", ANTHROPIC_PRICING_PAGE),
    "gpt-5.4-mini": ModelPrice(0.75, 4.50, "2026-12-18", OPENAI_PRICING_PAGE),
    # Output includes thinking tokens (the provider counts them as output).
    "gemini-3.5-flash-lite": ModelPrice(0.30, 2.50, "2026-12-18", GEMINI_PRICING_PAGE),
}


def price_for(model: str) -> ModelPrice | None:
    """The price of a model, or None if it is not in the table.

    The API answers with a dated id sometimes (claude-haiku-5-5-2026...): the
    prefix counts.
    """
    for name, price in PRICES.items():
        if model == name or model.startswith(f"{name}-"):
            return price
    return None


def estimated_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """The estimated cost of one call, or None if the model has no price."""
    price = price_for(model)
    if price is None:
        return None
    return (
        input_tokens * price.input_per_million_usd + output_tokens * price.output_per_million_usd
    ) / 1_000_000
