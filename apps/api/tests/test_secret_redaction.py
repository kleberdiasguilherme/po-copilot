"""Secret masking sweep (F8-S2, US-085).

Every line of a sample log (fake keys of Anthropic, Linear, OpenAI and Gemini)
goes through the real logging pipeline with the redaction installed; no key may
come out, and ordinary text must come out unchanged.
"""

import logging
import re
from pathlib import Path

import pytest

from app.log_redaction import install_key_redaction, redact

SAMPLE = Path(__file__).parent / "fixtures" / "sample_secrets.log"
# Any unmasked key of the four providers.
LEAK = re.compile(r"sk-ant-(?!\*\*\*)|lin_api_(?!\*\*\*)|sk-(?!ant-|\*\*\*)\w{8}|AIza(?!\*\*\*)")


def test_every_key_in_the_sample_log_is_masked(caplog: pytest.LogCaptureFixture) -> None:
    install_key_redaction()
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()
    assert any(LEAK.search(line) for line in lines)  # the sample really has keys

    with caplog.at_level(logging.INFO, logger="app.sweep"):
        for line in lines:
            logging.getLogger("app.sweep").info("%s", line)
        try:
            raise RuntimeError("provider said: bad key sk-proj-FAKEinsideTRACEBACK0123456789")
        except RuntimeError:
            logging.getLogger("app.sweep").exception("call failed")

    out = caplog.text
    assert "call failed" in out
    assert not LEAK.search(out), out
    assert "FAKE" not in out
    for mask in ("sk-ant-***", "lin_api_***", "sk-***", "AIza***"):
        assert mask in out


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("sk-proj-abcdefghijklmnop1234", "sk-***"),
        ("sk-abcdefghijklmnop1234", "sk-***"),
        ("AIzaSyA1234567890abcdefghijklmn", "AIza***"),
        ("sk-ant-api03-abc", "sk-ant-***"),
        ("lin_api_abc123", "lin_api_***"),
    ],
)
def test_each_provider_key_is_masked(raw: str, masked: str) -> None:
    assert redact(f"key={raw} end") == f"key={masked} end"


@pytest.mark.parametrize(
    "text",
    [
        "task-list updated",
        "risk-assessment-for-the-quarter",
        "sk-short",
        "disk-usage-is-high-on-the-server-today",
        "AIza is a prefix, nothing else",
    ],
)
def test_ordinary_text_is_not_masked(text: str) -> None:
    assert redact(text) == text
