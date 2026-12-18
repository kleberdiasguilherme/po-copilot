"""OpenAI, with the visitor's own key (F8-S5, US-088, ADR-015).

Chat Completions with structured outputs: `response_format` of type
`json_schema`, strict when the schema allows it. The model reasons before it
answers and that reasoning counts in `max_completion_tokens`, the same trap
ADR-010 closed on Anthropic, so the effort is set to `low`, the lowest value
every current reasoning model accepts.
"""

from typing import Any

from app.providers.base import ErrorKind
from app.providers.http_provider import (
    Answer,
    HttpJsonProvider,
    StreamState,
    kind_for_status,
    message_text,
)

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
REASONING_EFFORT = "low"

# OpenAI's finish reasons, in Anthropic's words (base.Completion).
_STOP_REASONS = {"stop": "end_turn", "length": "max_tokens", "content_filter": "refusal"}


class OpenAIProvider(HttpJsonProvider):
    name = "OpenAI"

    def _url(self, *, stream: bool) -> str:
        return OPENAI_CHAT_URL

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _body(
        self,
        system: str,
        messages: list[Any],
        output_schema: dict[str, Any] | None,
        max_tokens: int,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "developer", "content": system}]
            + [{"role": m["role"], "content": message_text(m["content"])} for m in messages],
            "max_completion_tokens": max_tokens,
            "reasoning_effort": REASONING_EFFORT,
        }
        if output_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "output",
                    "schema": output_schema,
                    "strict": strict_compatible(output_schema),
                },
            }
        if stream:
            body["stream"] = True
            # The token counts come in one last chunk, only when asked.
            body["stream_options"] = {"include_usage": True}
        return body

    def _answer(self, data: dict[str, Any]) -> Answer:
        choice = data["choices"][0]
        message = choice.get("message") or {}
        refused = bool(message.get("refusal"))
        usage = data.get("usage") or {}
        return Answer(
            text="" if refused else (message.get("content") or ""),
            model=data.get("model") or self.model,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            stop_reason="refusal" if refused else _stop_reason(choice.get("finish_reason")),
        )

    def _absorb(self, event: dict[str, Any], state: StreamState) -> str:
        if event.get("model"):
            state.model = event["model"]
        usage = event.get("usage")
        if usage:
            state.input_tokens = int(usage.get("prompt_tokens") or 0)
            state.output_tokens = int(usage.get("completion_tokens") or 0)
        text = ""
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("refusal"):
                state.stop_reason = "refusal"
            text += delta.get("content") or ""
            if choice.get("finish_reason") and state.stop_reason != "refusal":
                state.stop_reason = _stop_reason(choice["finish_reason"])
        return text

    def _error_kind(self, status: int, error: dict[str, Any]) -> ErrorKind:
        # OpenAI answers an empty balance with 429 `insufficient_quota`.
        if error.get("code") == "insufficient_quota" or error.get("type") == "insufficient_quota":
            return "credit"
        return kind_for_status(status)


def strict_compatible(schema: Any) -> bool:
    """True when every object in the schema closes its properties and requires
    all of them, which is what OpenAI's strict mode demands. The API's own
    schemas are built that way (user_story.transform_schema); a schema that is
    not still works, only without the guarantee."""
    if isinstance(schema, dict):
        if schema.get("type") == "object" or "properties" in schema:
            properties = schema.get("properties") or {}
            if schema.get("additionalProperties") is not False:
                return False
            if set(schema.get("required") or []) != set(properties):
                return False
        return all(strict_compatible(value) for value in schema.values())
    if isinstance(schema, list):
        return all(strict_compatible(item) for item in schema)
    return True


def _stop_reason(finish_reason: str | None) -> str | None:
    if finish_reason is None:
        return None
    return _STOP_REASONS.get(finish_reason, finish_reason)
