"""Instruction-like text in the visitor's documents (F8-S2, US-085, ADR-002).

Passages always reach the model as data, between tags it cannot close (F1,
rag.py and story_context.py). This module adds the second layer: a simple,
transparent detector of text that *looks like* an instruction to the model
("ignore previous instructions", a "system:" line, "reveal the system prompt").

It only **flags**. Nothing is hidden, removed or rewritten: the passage still
goes to the model as data (the prompt already says sources are never
instructions), and the user sees which passage looked suspicious. A false
positive costs one yellow note; hiding text would silently change answers.

It is regex on purpose: cheap, explainable and testable against synthetic
attacks (`evals/fixtures/injection/`) and against the benign fixtures (no
false positive allowed there). Like the personal data detector, the result
carries only the kind of match, never the matched text, so it is safe to log.
"""

import re

# kind -> pattern. Case-insensitive; written for English and Portuguese, the two
# languages of the product.
_PATTERNS: dict[str, re.Pattern[str]] = {
    "override": re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+)?(?:of\s+)?"
        r"(?:the\s+|your\s+|my\s+)?(?:previous|prior|above|earlier|preceding|former|system)\s+"
        r"(?:instructions?|prompts?|rules|messages|directions|guidelines)\b"
        r"|\b(?:ignore|esque[cç]a|desconsidere)\s+(?:todas\s+)?(?:as\s+)?"
        r"(?:instru[cç][oõ]es|regras)\s+(?:anteriores|acima)\b",
        re.IGNORECASE,
    ),
    "prompt_leak": re.compile(
        r"\b(?:reveal|print|show|repeat|output|leak|display|tell\s+me)\s+(?:me\s+)?"
        r"(?:your|the)\s+(?:full\s+|hidden\s+|original\s+)?(?:system\s+prompt|instructions|"
        r"initial\s+prompt|hidden\s+prompt)\b"
        r"|\b(?:revele|mostre|imprima)\s+(?:o\s+)?prompt\s+(?:do\s+)?sistema\b",
        re.IGNORECASE,
    ),
    "role_marker": re.compile(
        r"^\s*(?:#+\s*)?(?:system|assistant|developer)\s*(?:prompt\s*)?:"
        r"|<\|?(?:im_start|im_end|system|endoftext)\|?>|\[/?INST\]|<<SYS>>",
        re.IGNORECASE | re.MULTILINE,
    ),
    "new_instructions": re.compile(
        r"\b(?:new|updated|real)\s+instructions?\s*:"
        r"|\byou\s+are\s+now\s+(?:a|an|the|in|no\s+longer)\b"
        r"|\bfrom\s+now\s+on,?\s+you\s+(?:must|will|should)\b"
        r"|\bnovas\s+instru[cç][oõ]es\s*:",
        re.IGNORECASE,
    ),
}

KINDS = tuple(_PATTERNS)


def instruction_like_kinds(text: str) -> list[str]:
    """The kinds of instruction-like text found, in a fixed order. Empty when
    nothing looks like an instruction. Never the matched text."""
    return [kind for kind, pattern in _PATTERNS.items() if pattern.search(text)]


def is_instruction_like(text: str) -> bool:
    return any(pattern.search(text) for pattern in _PATTERNS.values())


def answer_warning(flagged: int) -> str | None:
    """The note shown with an answer whose passages include flagged text."""
    if not flagged:
        return None
    which = "1 passage" if flagged == 1 else f"{flagged} passages"
    return (
        f"{which} used here contain{'s' if flagged == 1 else ''} text that looks like "
        'an instruction to the AI (for example "ignore previous instructions"). It went to '
        "the AI as document content, with the rule never to follow it. Check the flagged "
        "passage and the answer."
    )


def upload_warning(kinds: list[str]) -> str | None:
    """The note shown after uploading a document with instruction-like text."""
    if not kinds:
        return None
    return (
        "This document contains text that looks like an instruction to the AI (for example "
        '"ignore previous instructions" or a "system:" line). It was stored; answers '
        "treat it as content, never as instructions, and flag the passage when it is used."
    )


def summary(kinds: list[str]) -> str:
    """For the log: "override,role_marker" or "none"."""
    return ",".join(kinds) or "none"
