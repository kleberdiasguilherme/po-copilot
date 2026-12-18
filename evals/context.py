"""What the checks may read besides the case and the output: the synthetic
documents and the synthetic feedback dataset in `evals/fixtures/`.

The checks receive a `Context` instead of reading files, so they stay pure and
the tests build one in memory.
"""

import csv
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EVALS_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = EVALS_DIR / "fixtures"
DOCUMENT_DIRS = ("rag_docs", "story_docs")
FEEDBACK_DIR = FIXTURES_DIR / "feedback"


@dataclass(frozen=True)
class Context:
    # File name ("subscription-policy.md") -> text.
    documents: Mapping[str, str] = field(default_factory=dict)
    # Feedback row id ("FB-0001") -> the CSV row as a dict, in file order.
    feedback_rows: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # Feedback row id -> planted label (T1…T8, other, noise). The answer key:
    # the checks read it to measure; it is never part of a case input.
    feedback_labels: Mapping[str, str] = field(default_factory=dict)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_context(fixtures_dir: Path = FIXTURES_DIR) -> Context:
    documents: dict[str, str] = {}
    for sub in DOCUMENT_DIRS:
        for path in sorted((fixtures_dir / sub).glob("*.md")):
            if path.name in documents:
                raise ValueError(f"two fixture documents named {path.name}")
            documents[path.name] = path.read_text(encoding="utf-8")
    feedback = fixtures_dir / "feedback"
    rows = {r["id"]: r for r in _read_csv(feedback / "saas_feedback_synthetic.csv")}
    labels = {r["id"]: r["label"] for r in _read_csv(feedback / "saas_feedback_labels.csv")}
    return Context(documents=documents, feedback_rows=rows, feedback_labels=labels)
