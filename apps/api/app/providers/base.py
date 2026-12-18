"""The Provider interface (ADR-000, ADR-015): what every model provider offers.

Three implementations since F8-S5 (US-088): Anthropic (the demo and "bring your
own key"), OpenAI and Gemini (bring your own key only). The rest of the API
talks to a `Provider` and reads a `Completion`; it never imports an SDK.

Errors: the Anthropic SDK raises its own exceptions, and the API already maps
them (main.py, usage.py). The other providers raise `ProviderError` with the
same vocabulary of kinds, so a caller catches `PROVIDER_ERRORS` and never
needs to know which provider answered.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

import anthropic

if TYPE_CHECKING:
    # Only for the annotation: usage.py imports this module (error kinds).
    from app.usage import Mode


@dataclass(frozen=True)
class Completion:
    """The text of the answer and the metadata of the call, the same for every
    provider (the /metrics panel adds them up).

    `stop_reason` uses Anthropic's words: "end_turn", "max_tokens", "refusal".
    The other providers translate theirs, so a truncated answer is caught the
    same way everywhere.
    """

    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    stop_reason: str | None
    # From the start of the call to the first piece of text: only with
    # streaming; without it the answer arrives whole and `latency_ms` is all.
    first_token_ms: int | None = None


class Provider(Protocol):
    """One model, one key, one mode. `stream` yields text pieces and, last, the
    same `Completion` that `complete` returns."""

    model: str
    mode: "Mode"

    def complete(
        self,
        system: str,
        messages: list[Any],
        *,
        output_schema: dict[str, Any] | None = None,
        max_tokens: int = ...,
    ) -> Completion: ...

    def stream(
        self,
        system: str,
        messages: list[Any],
        *,
        output_schema: dict[str, Any] | None = None,
        max_tokens: int = ...,
    ) -> Iterator[str | Completion]: ...


ErrorKind = Literal[
    "auth",
    "credit",
    "rate_limit",
    "timeout",
    "connection",
    "provider_unavailable",
    "bad_request",
    "other",
]


class ProviderError(Exception):
    """A failed call to OpenAI or Gemini.

    The message is the provider's own (for the log, which masks keys); it is
    never shown to the visitor: main.py answers with a fixed sentence.
    """

    def __init__(
        self, provider: str, kind: ErrorKind, message: str, status_code: int | None = None
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.kind: ErrorKind = kind
        self.status_code = status_code


# What a caller catches around a model call, whatever the provider.
PROVIDER_ERRORS: tuple[type[Exception], ...] = (anthropic.APIError, ProviderError)
