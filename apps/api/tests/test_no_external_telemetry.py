"""No third-party telemetry SDK in any app (F8-S4, US-087, ADR-002).

ADR-002 decided against Sentry and PostHog: observability is the project's own
/metrics panel, so no visitor text or key can leak through a request body, a
breadcrumb or an autocaptured input. This test makes that decision hold. Adding
one of these packages fails here until a new ADR supersedes ADR-002 (with the
filters it would need, tested).

It reads the dependency manifests only: no network, no database.
"""

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

PYTHON_MANIFESTS = [
    REPO / "apps" / "api" / "requirements.txt",
    REPO / "apps" / "api" / "requirements-dev.txt",
    REPO / "apps" / "mcp" / "pyproject.toml",
]
WEB_MANIFEST = REPO / "apps" / "web" / "package.json"

# sentry-sdk, @sentry/nextjs, posthog, posthog-js, posthog-node, ...
FORBIDDEN = re.compile(r"sentry|posthog", re.IGNORECASE)


def _python_requirements(path: Path) -> list[str]:
    """Package lines of a requirements file, or the strings of a pyproject."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".toml":
        # Every quoted string: dependencies and optional-dependencies live there.
        return re.findall(r'"([^"]+)"', text)
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith(("#", "-r"))
    ]


@pytest.mark.parametrize("manifest", PYTHON_MANIFESTS, ids=lambda p: p.name)
def test_python_apps_have_no_telemetry_sdk(manifest: Path):
    assert manifest.exists(), f"{manifest} moved: update this test"
    found = [req for req in _python_requirements(manifest) if FORBIDDEN.search(req)]
    assert not found, (
        f"{manifest.name} adds {found}. ADR-002 keeps Sentry and PostHog out; "
        "supersede it with a new ADR (and tested filters) before adding one."
    )


def test_web_app_has_no_telemetry_sdk():
    package = json.loads(WEB_MANIFEST.read_text(encoding="utf-8"))
    names = [
        name
        for section in ("dependencies", "devDependencies", "optionalDependencies")
        for name in package.get(section, {})
    ]
    assert names, "package.json has no dependencies: the test is reading the wrong file"
    found = [name for name in names if FORBIDDEN.search(name)]
    assert not found, (
        f"package.json adds {found}. ADR-002 keeps Sentry and PostHog out; "
        "supersede it with a new ADR (and tested filters) before adding one."
    )


def test_the_check_catches_the_packages_it_is_for():
    """Guard against a regex that silently matches nothing."""
    for name in ("sentry-sdk", "sentry-sdk[fastapi]==2.0", "@sentry/nextjs", "posthog-js"):
        assert FORBIDDEN.search(name)
    for name in ("anthropic", "fastapi[standard]", "next", "psycopg[binary]"):
        assert not FORBIDDEN.search(name)
