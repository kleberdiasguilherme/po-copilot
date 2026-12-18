"""Which provider serves a model, and which key belongs to which provider
(F8-S5, US-088, ADR-015).

The visitor picks a model; the model decides the provider; the key must be that
provider's. Which models are *offered* is still `settings.byok_allowed_models`,
guarded by the eval gate (ADR-013): a model enters that list only with an eval
report. `NOT_EVALUATED_MODELS` are supported by the code but not offered yet:
the screen shows them as "not evaluated".
"""

import re
from typing import Literal

from app.log_redaction import GEMINI_KEY_PATTERN, KEY_PATTERN, OPENAI_KEY_PATTERN
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import Provider
from app.providers.gemini_provider import GeminiProvider
from app.providers.openai_provider import OpenAIProvider

ProviderName = Literal["anthropic", "openai", "gemini"]

PROVIDER_LABELS: dict[ProviderName, str] = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "gemini": "Gemini",
}

# Built and tested with simulated APIs; no mini-eval yet (the Kleber has no
# OpenAI or Gemini key, decision of 18/12). Each needs a 10-case story eval
# before it moves to byok_allowed_models.
NOT_EVALUATED_MODELS: tuple[str, ...] = ("gpt-5.4-mini", "gemini-3.5-flash-lite")

_MODEL_PREFIXES: tuple[tuple[re.Pattern[str], ProviderName], ...] = (
    (re.compile(r"^claude-"), "anthropic"),
    (re.compile(r"^(gpt-|o\d)"), "openai"),
    (re.compile(r"^gemini-"), "gemini"),
)


def provider_for_model(model: str) -> ProviderName | None:
    for pattern, name in _MODEL_PREFIXES:
        if pattern.match(model):
            return name
    return None


def provider_for_key(key: str) -> ProviderName | None:
    """The provider whose key format this is, or None. Anthropic first: its
    keys also start with `sk-` (the OpenAI pattern already excludes them)."""
    if KEY_PATTERN.fullmatch(key):
        return "anthropic"
    if OPENAI_KEY_PATTERN.fullmatch(key):
        return "openai"
    if GEMINI_KEY_PATTERN.fullmatch(key):
        return "gemini"
    return None


def for_user_key(api_key: str, model: str) -> Provider:
    """A new provider with the visitor's key, one per request (ADR-009)."""
    name = provider_for_model(model)
    if name == "openai":
        return OpenAIProvider(api_key, model)
    if name == "gemini":
        return GeminiProvider(api_key, model)
    return AnthropicProvider.for_user_key(api_key, model)
