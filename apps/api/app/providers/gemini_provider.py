"""Gemini, with the visitor's own key (F8-S5, US-088, ADR-015).

`generateContent` with `responseMimeType: application/json` and the schema in
`responseJsonSchema`. The plan named `responseSchema`; that field takes an
OpenAPI subset without `$ref` or `additionalProperties`, which every schema of
this API uses, and the API reference now points to `responseJsonSchema` (the
JSON Schema form of the same feature). Thinking is set to MINIMAL: it counts in
`maxOutputTokens`, the trap ADR-010 closed on Anthropic.

The key goes in the `x-goog-api-key` header, never in the `?key=` query string,
so no URL in a log or an error carries it.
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

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
THINKING_LEVEL = "MINIMAL"

# Gemini's finish reasons, in Anthropic's words (base.Completion). Anything
# that blocked the answer counts as a refusal.
_STOP_REASONS = {
    "STOP": "end_turn",
    "MAX_TOKENS": "max_tokens",
    "SAFETY": "refusal",
    "RECITATION": "refusal",
    "BLOCKLIST": "refusal",
    "PROHIBITED_CONTENT": "refusal",
    "SPII": "refusal",
}


class GeminiProvider(HttpJsonProvider):
    name = "Gemini"

    def _url(self, *, stream: bool) -> str:
        if stream:
            return f"{GEMINI_BASE_URL}/{self.model}:streamGenerateContent?alt=sse"
        return f"{GEMINI_BASE_URL}/{self.model}:generateContent"

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._api_key}

    def _body(
        self,
        system: str,
        messages: list[Any],
        output_schema: dict[str, Any] | None,
        max_tokens: int,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        config: dict[str, Any] = {
            "maxOutputTokens": max_tokens,
            "thinkingConfig": {"thinkingLevel": THINKING_LEVEL},
        }
        if output_schema is not None:
            config["responseMimeType"] = "application/json"
            config["responseJsonSchema"] = output_schema
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {
                    "role": "model" if m["role"] == "assistant" else "user",
                    "parts": [{"text": message_text(m["content"])}],
                }
                for m in messages
            ],
            "generationConfig": config,
        }

    def _answer(self, data: dict[str, Any]) -> Answer:
        state = StreamState(model=self.model)
        text = self._absorb(data, state)
        return Answer(
            text=text,
            model=state.model,
            input_tokens=state.input_tokens,
            output_tokens=state.output_tokens,
            stop_reason=state.stop_reason,
        )

    def _absorb(self, event: dict[str, Any], state: StreamState) -> str:
        """One response (whole, or a chunk of the stream: same shape)."""
        if event.get("modelVersion"):
            state.model = event["modelVersion"]
        usage = event.get("usageMetadata")
        if usage:
            # Thinking tokens are billed as output (pricing page: "Output
            # price (including thinking tokens)").
            state.input_tokens = int(usage.get("promptTokenCount") or 0)
            state.output_tokens = int(usage.get("candidatesTokenCount") or 0) + int(
                usage.get("thoughtsTokenCount") or 0
            )
        if (event.get("promptFeedback") or {}).get("blockReason"):
            state.stop_reason = "refusal"
        candidates = event.get("candidates") or []
        if not candidates:
            return ""
        candidate = candidates[0]
        if candidate.get("finishReason"):
            reason = candidate["finishReason"]
            state.stop_reason = _STOP_REASONS.get(reason, reason.lower())
        parts = (candidate.get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    def _error_kind(self, status: int, error: dict[str, Any]) -> ErrorKind:
        # A wrong key is a 400 INVALID_ARGUMENT whose details say API_KEY_INVALID.
        details = error.get("details") or []
        if (
            any(isinstance(d, dict) and d.get("reason") == "API_KEY_INVALID" for d in details)
            or "api key not valid" in str(error.get("message", "")).lower()
        ):
            return "auth"
        return kind_for_status(status)
