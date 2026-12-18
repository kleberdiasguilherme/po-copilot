"""The price table (F8-S1, US-084): no model the API can call without a price."""

import re

import pytest

from app import pricing
from app.config import settings
from app.providers import anthropic_provider


def test_every_model_the_api_can_call_has_a_price() -> None:
    callable_models = {settings.demo_model, settings.byok_default_model}
    callable_models.update(settings.byok_allowed_model_list)

    missing = sorted(m for m in callable_models if pricing.price_for(m) is None)

    assert missing == [], f"add these models to app/pricing.py: {missing}"


@pytest.mark.parametrize("name", sorted(pricing.PRICES))
def test_every_price_has_a_date_and_a_source(name: str) -> None:
    price = pricing.PRICES[name]

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", price.as_of)
    assert price.source.startswith("https://")
    assert 0 < price.input_per_million_usd <= price.output_per_million_usd


def test_cost_uses_the_table_and_the_dated_model_id() -> None:
    assert pricing.estimated_cost_usd("claude-haiku-5-5", 1_000_000, 0) == pytest.approx(0.10)
    assert pricing.estimated_cost_usd("claude-haiku-5-5", 0, 1_000_000) == pytest.approx(0.50)
    assert pricing.estimated_cost_usd("claude-sonnet-5-20261201", 0, 1_000_000) == pytest.approx(
        10.0
    )
    assert pricing.estimated_cost_usd("other-model", 10, 10) is None


def test_the_provider_keeps_the_old_names_for_the_eval_scripts() -> None:
    assert anthropic_provider.PRICES_PER_MILLION_USD == {
        name: (p.input_per_million_usd, p.output_per_million_usd)
        for name, p in pricing.PRICES.items()
    }
    assert anthropic_provider.estimated_cost_usd is pricing.estimated_cost_usd
