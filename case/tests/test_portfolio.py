"""Portfolio texts keep the case's rule (F9-S3, US-093). No network, no paid API.

The README section "What the numbers say", the LinkedIn post draft, the CV lines
and the retrospective are read by recruiters, so every number in them has its
source next to it (the same check as docs/case-study.md), none claims a result
the pilot has not produced yet, and the README badges match status.ts.
"""

from __future__ import annotations

import re

import pytest

from case import build

ROOT = build.ROOT
PORTFOLIO_DOCS = ["docs/linkedin-post.md", "docs/cv-lines.md", "docs/retrospective.md"]

# A claim of time or effort saved, with a number: only the pilot can back it.
_SAVED_CLAIM = re.compile(
    r"\d[\d.,]*\s?(?:%|×|x|hours?|minutes?|min)\s+(?:faster|less time|saved)"
    r"|(?:saves?|saved|cuts?)\s+(?:\w+\s+){0,3}\d[\d.,]*\s?(?:%|hours?|minutes?)\s+(?:of|per)\s+"
    r"(?:a\s+)?(?:po|pm|writing|refinement|time)",
    re.IGNORECASE,
)

BADGE = {"live": "✅", "building": "🚧", "planned": "🔨"}


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _numbers_section(readme: str) -> str:
    match = re.search(r"^## What the numbers say\s*$(.*?)(?=^## )", readme, re.M | re.S)
    assert match, "README has no 'What the numbers say' section"
    return match.group(1)


@pytest.mark.parametrize("path", PORTFOLIO_DOCS)
def test_every_number_in_a_portfolio_doc_has_its_source(path):
    assert build.check_sources(_read(path)) == []


@pytest.mark.parametrize("path", PORTFOLIO_DOCS)
def test_no_portfolio_doc_claims_time_saved_before_the_pilot(path):
    text = _read(path)
    assert not _SAVED_CLAIM.search(text)
    assert re.search(r"pilot", text, re.I), "the doc must say where the pilot stands"


def test_readme_numbers_have_sources_and_the_pilot_is_pending():
    section = _numbers_section(_read("README.md"))
    assert build.check_sources(section) == []
    assert "**pending**" in section
    assert not _SAVED_CLAIM.search(section)


def test_readme_links_the_evidence_pages():
    readme = _read("README.md")
    for page in ("/case", "/metrics", "/evals"):
        assert f"po-copilot-kleberdias.vercel.app{page}" in readme


def test_readme_badges_match_status_ts():
    status = _read("apps/web/src/app/status.ts")
    by_phase: dict[str, set[str]] = {}
    for state, phase in re.findall(r'status: "(\w+)",\s*phase: "(\w+)"', status):
        by_phase.setdefault(phase, set()).add(state)
    assert by_phase, "no module found in status.ts"

    readme = _read("README.md")
    rows = dict(re.findall(r"^\| (M\d|F\w+) \| [^|]+ \| (✅|🚧|🔨)", readme, re.M))
    for phase, states in by_phase.items():
        assert phase in rows, f"README has no row for {phase}"
        # A phase whose modules are all live shows ✅; otherwise the lowest state.
        expected = (
            "live" if states == {"live"} else ("building" if "building" in states else "planned")
        )
        assert rows[phase] == BADGE[expected], f"{phase}: README {rows[phase]}, status.ts {states}"


def test_the_saved_claim_pattern_catches_what_it_should():
    assert _SAVED_CLAIM.search("Pilots wrote stories 40% faster")
    assert _SAVED_CLAIM.search("saves 2 hours per PO")
    assert not _SAVED_CLAIM.search("about 20× cheaper per token")
    assert not _SAVED_CLAIM.search("Whether it saves a PO time")
