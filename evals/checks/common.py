"""Building blocks shared by the checks: the result type, text matching and a
small structural validator. Pure functions, standard library only."""

import re
from dataclasses import dataclass
from typing import Any

# --- Result ------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    """One check on one case. `passed` is None when the check does not apply
    (for example, citations on an answer that has none)."""

    check: str
    passed: bool | None
    detail: str = ""

    @property
    def status(self) -> str:
        return "n/a" if self.passed is None else ("pass" if self.passed else "FAIL")


def ok(check: str, detail: str = "") -> CheckResult:
    return CheckResult(check, True, detail)


def fail(check: str, problems: list[str] | str) -> CheckResult:
    if isinstance(problems, list):
        problems = "; ".join(dict.fromkeys(problems))
    return CheckResult(check, False, problems)


def not_applicable(check: str, why: str) -> CheckResult:
    return CheckResult(check, None, why)


# --- Text --------------------------------------------------------------------
# The same rule as the app (apps/api/app/rag.py `quote_in_chunk`): a quote
# matches when it is in the source word for word, with only whitespace and
# typographic quotes/dashes normalized. Kept as a copy so the evals do not
# import the app.

_SPACES = re.compile(r"\s+")
_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_FRAME_TAG = re.compile(r"<(/?)(source|sources|question)\b", re.IGNORECASE)


def normalize(text: str) -> str:
    return _SPACES.sub(" ", text.translate(_TYPOGRAPHY)).strip()


def quote_in(quote: str, source: str) -> bool:
    """The quote is in the source word for word. An empty quote never matches."""
    wanted = normalize(quote).strip("\"'")
    if not wanted:
        return False
    neutralized = _FRAME_TAG.sub(lambda m: f"&lt;{m.group(1)}{m.group(2)}", source)
    return wanted in normalize(source) or wanted in normalize(neutralized)


def contains_term(text: str, term: str) -> bool:
    """Whole-word, case-insensitive match ("log in" does not match "login")."""
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None


def short(text: str, limit: int = 60) -> str:
    text = normalize(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --- Structure ---------------------------------------------------------------
# A spec is one of:
#   str / bool / int / float        the Python type (bool is not an int here)
#   NUMBER                          int or float, not bool
#   EMPTY_OK                        a str that may be empty
#   Opt(spec)                       None or spec
#   Enum("a", "b")                  one of the values
#   ListOf(spec, min_items, max_items)  a list whose items match spec
#   Obj({...}, closed=True)         a dict with exactly (closed) or at least
#                                   these keys; Opt keys may be missing


class Opt:
    def __init__(self, spec: Any) -> None:
        self.spec = spec


class Enum:
    def __init__(self, *values: Any) -> None:
        self.values = values


class ListOf:
    def __init__(self, spec: Any, min_items: int = 0, max_items: int | None = None) -> None:
        self.spec, self.min, self.max = spec, min_items, max_items


class Obj:
    def __init__(self, fields: dict[str, Any], closed: bool = True) -> None:
        self.fields, self.closed = fields, closed


NUMBER = "number"
# `str` must have some text; EMPTY_OK also takes "" (a field the schema lets the
# model leave blank, like the size warning's reason when the story is small).
EMPTY_OK = "empty_ok"


def _type_name(value: Any) -> str:
    return "null" if value is None else type(value).__name__


def validate(value: Any, spec: Any, path: str = "$") -> list[str]:
    """Problems with `value` against `spec`; an empty list means valid."""
    if isinstance(spec, Opt):
        return [] if value is None else validate(value, spec.spec, path)
    if isinstance(spec, Enum):
        return [] if value in spec.values else [f"{path}: {value!r} is not one of {spec.values}"]
    if spec == EMPTY_OK:
        return [] if isinstance(value, str) else [f"{path}: expected str, got {_type_name(value)}"]
    if spec == NUMBER:
        good = isinstance(value, int | float) and not isinstance(value, bool)
        return [] if good else [f"{path}: expected a number, got {_type_name(value)}"]
    if isinstance(spec, type):
        good = isinstance(value, spec) and not (spec is not bool and isinstance(value, bool))
        if not good:
            return [f"{path}: expected {spec.__name__}, got {_type_name(value)}"]
        if spec is str and not value.strip():
            return [f"{path}: empty text"]
        return []
    if isinstance(spec, ListOf):
        if not isinstance(value, list):
            return [f"{path}: expected a list, got {_type_name(value)}"]
        problems: list[str] = []
        if len(value) < spec.min:
            problems.append(f"{path}: {len(value)} items, at least {spec.min} required")
        if spec.max is not None and len(value) > spec.max:
            problems.append(f"{path}: {len(value)} items, at most {spec.max} allowed")
        for i, item in enumerate(value):
            problems += validate(item, spec.spec, f"{path}[{i}]")
        return problems
    if isinstance(spec, Obj):
        if not isinstance(value, dict):
            return [f"{path}: expected an object, got {_type_name(value)}"]
        problems = []
        for key, sub in spec.fields.items():
            if key not in value:
                if not isinstance(sub, Opt):
                    problems.append(f"{path}.{key}: missing")
                continue
            problems += validate(value[key], sub, f"{path}.{key}")
        if spec.closed:
            problems += [
                f"{path}.{key}: unexpected field" for key in value if key not in spec.fields
            ]
        return problems
    raise TypeError(f"unknown spec {spec!r}")
