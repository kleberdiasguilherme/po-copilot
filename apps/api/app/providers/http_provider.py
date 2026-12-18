"""What OpenAI and Gemini have in common (F8-S5, US-088): one JSON request over
HTTPS, an SSE stream, HTTP errors mapped to the kinds of the /metrics panel.

Plain httpx, already installed with FastAPI: no new SDK in production for two
providers that only visitors' own keys use. The key travels only in a header
(never in the URL, which error messages and logs may repeat) and lives only as
long as the provider object, one per request, like the Anthropic one (ADR-009).
"""

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from app import usage
from app.providers.base import Completion, ErrorKind, ProviderError
from app.usage import Mode

# The same output ceiling as Anthropic's (ADR-007): it is what bounds the cost
# of a call on the visitor's account too.
DEFAULT_MAX_TOKENS = 3000

# A story takes 10–40 s; httpx's default of 5 s would cut every one.
TIMEOUT = httpx.Timeout(120.0, connect=10.0)


@dataclass
class StreamState:
    """What the stream has said so far. Subclasses fill it event by event."""

    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str | None = None
    parts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Answer:
    """A whole (non-streamed) answer, read from the provider's JSON."""

    text: str
    model: str
    input_tokens: int
    output_tokens: int
    stop_reason: str | None


class HttpJsonProvider:
    """Base of the OpenAI and Gemini providers. Subclasses say how to build the
    request and how to read the answer; this class does the call, the timing,
    the errors and the usage record."""

    name = "provider"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        mode: Mode = "byok",
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.mode: Mode = mode
        self._client = client or httpx.Client(timeout=TIMEOUT)

    # --- What a subclass provides -------------------------------------------------

    def _url(self, *, stream: bool) -> str:
        raise NotImplementedError

    def _headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _body(
        self,
        system: str,
        messages: list[Any],
        output_schema: dict[str, Any] | None,
        max_tokens: int,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _answer(self, data: dict[str, Any]) -> Answer:
        raise NotImplementedError

    def _absorb(self, event: dict[str, Any], state: StreamState) -> str:
        """Reads one stream event into `state`; returns its new text ("" if none)."""
        raise NotImplementedError

    def _error_kind(self, status: int, error: dict[str, Any]) -> ErrorKind:
        return kind_for_status(status)

    # --- The calls ----------------------------------------------------------------

    def complete(
        self,
        system: str,
        messages: list[Any],
        *,
        output_schema: dict[str, Any] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> Completion:
        started = time.perf_counter()
        try:
            response = self._send(
                lambda: self._client.post(
                    self._url(stream=False),
                    headers=self._headers(),
                    json=self._body(system, messages, output_schema, max_tokens, stream=False),
                )
            )
            self._raise_for_status(response)
            answer = self._answer(response.json())
        except ProviderError as exc:
            self._record_error(exc, started)
            raise
        except ValueError as exc:  # not JSON, or not the expected shape
            error = ProviderError(self.name, "other", f"{self.name} answered: {exc}")
            self._record_error(error, started)
            raise error from exc
        completion = Completion(
            text=answer.text,
            model=answer.model,
            input_tokens=answer.input_tokens,
            output_tokens=answer.output_tokens,
            latency_ms=_ms_since(started),
            stop_reason=answer.stop_reason,
        )
        usage.record_completion(completion, self.mode)
        return completion

    def stream(
        self,
        system: str,
        messages: list[Any],
        *,
        output_schema: dict[str, Any] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> Iterator[str | Completion]:
        started = time.perf_counter()
        first_token_at: float | None = None
        state = StreamState(model=self.model)
        request = self._client.build_request(
            "POST",
            self._url(stream=True),
            headers=self._headers(),
            json=self._body(system, messages, output_schema, max_tokens, stream=True),
        )
        try:
            response = self._send(lambda: self._client.send(request, stream=True))
            try:
                if response.status_code >= 400:
                    response.read()
                    self._raise_for_status(response)
                for event in _sse_events(self._send_lines(response)):
                    text = self._absorb(event, state)
                    if text:
                        if first_token_at is None:
                            first_token_at = time.perf_counter()
                        state.parts.append(text)
                        yield text
            finally:
                # Also when the visitor disconnects (GeneratorExit): the
                # provider stops generating tokens nobody will read.
                response.close()
        except ProviderError as exc:
            self._record_error(exc, started)
            raise
        except ValueError as exc:
            error = ProviderError(self.name, "other", f"{self.name} stream: {exc}")
            self._record_error(error, started)
            raise error from exc
        completion = Completion(
            text="".join(state.parts),
            model=state.model,
            input_tokens=state.input_tokens,
            output_tokens=state.output_tokens,
            latency_ms=_ms_since(started),
            stop_reason=state.stop_reason,
            first_token_ms=None if first_token_at is None else _ms_between(started, first_token_at),
        )
        usage.record_completion(completion, self.mode)
        yield completion

    # --- Helpers ------------------------------------------------------------------

    def _send(self, call: Any) -> httpx.Response:
        try:
            return call()
        except httpx.TimeoutException as exc:
            raise ProviderError(self.name, "timeout", f"{self.name} timed out") from exc
        except httpx.TransportError as exc:
            raise ProviderError(
                self.name, "connection", f"{self.name} unreachable: {type(exc).__name__}"
            ) from exc

    def _send_lines(self, response: httpx.Response) -> Iterator[str]:
        try:
            yield from response.iter_lines()
        except httpx.TimeoutException as exc:
            raise ProviderError(self.name, "timeout", f"{self.name} stream timed out") from exc
        except httpx.TransportError as exc:
            raise ProviderError(
                self.name, "connection", f"{self.name} stream broke: {type(exc).__name__}"
            ) from exc

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        error = _error_body(response)
        message = str(error.get("message") or response.reason_phrase or "error")
        raise ProviderError(
            self.name,
            self._error_kind(response.status_code, error),
            f"{self.name} HTTP {response.status_code}: {message}",
            status_code=response.status_code,
        )

    def _record_error(self, exc: Exception, started: float) -> None:
        usage.record_error(exc, self.mode, self.model, _ms_since(started))


def kind_for_status(status: int) -> ErrorKind:
    """The usual meaning of an HTTP status, before provider-specific details."""
    if status in (401, 403):
        return "auth"
    if status == 402:
        return "credit"
    if status == 429:
        return "rate_limit"
    if status in (408, 504):
        return "timeout"
    if status >= 500:
        return "provider_unavailable"
    if 400 <= status < 500:
        return "bad_request"
    return "other"


def message_text(content: Any) -> str:
    """The text of a message's content: a string, or Anthropic-style blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(block.get("text", "")) if isinstance(block, dict) else str(block)
            for block in content
        )
    return str(content)


def _error_body(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    if isinstance(data, list) and data:  # Gemini sometimes wraps it in a list
        data = data[0]
    error = data.get("error") if isinstance(data, dict) else None
    return error if isinstance(error, dict) else {}


def _sse_events(lines: Iterator[str]) -> Iterator[dict[str, Any]]:
    """The JSON payload of each `data:` line; stops at OpenAI's `[DONE]`."""
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[len("data:") :].strip()
        if not payload:
            continue
        if payload == "[DONE]":
            return
        event = json.loads(payload)
        if isinstance(event, dict):
            yield event


def _ms_since(started: float) -> int:
    return _ms_between(started, time.perf_counter())


def _ms_between(start: float, end: float) -> int:
    return round((end - start) * 1000)
