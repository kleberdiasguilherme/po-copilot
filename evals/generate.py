"""Generate the outputs of a module's eval cases with the product's own path.

    python -m evals.generate --module story --model claude-haiku-5-5 --prompt user_story_v3
    python -m evals.generate --module story --dry-run        # only the cost estimate

This is the one command in `evals/` that calls a paid API. Before any call it
prints the estimated cost and asks for confirmation ("y" in a terminal, or
`--yes` on the command line); without either, nothing is called.

Output: `evals/runs/<date>_<module>_<prompt>_<model>.jsonl`, one line per case
(`{"case_id", "output", "prompt", "model", tokens, cost, latency...}`, the
format `python -m evals.check` reads), plus `<run>.meta.json` with the totals.

This file is standard library only (the CI imports it); the code that calls the
app and the API lives in `evals/app_runners.py` and is imported only to run.
"""

import argparse
import datetime as dt
import json
import re
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evals.cases import MODULES, load_cases

EVALS_DIR = Path(__file__).resolve().parent
REPO_DIR = EVALS_DIR.parent
RUNS_DIR = EVALS_DIR / "runs"
PROMPTS_DIR = REPO_DIR / "apps" / "api" / "prompts"
FIXTURES_DIR = EVALS_DIR / "fixtures"

# US$ per million tokens (input, output). Same table as the app's
# `app.providers.anthropic_provider.PRICES_PER_MILLION_USD`;
# apps/api/tests/test_eval_runner.py keeps the two equal.
PRICES_PER_MILLION_USD: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5": (2.0, 10.0),
    # F8-S5 (ADR-015): ready for the first eval of each provider.
    "gpt-5.4-mini": (0.75, 4.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
}

DEFAULT_MODEL = "claude-haiku-5-5"


@dataclass(frozen=True)
class ModuleSpec:
    """How to estimate one module's calls. `typical_output` is what the
    earlier evals measured; `max_output` is the app's max_tokens (worst case)."""

    default_prompt: str
    prompt_prefix: str
    typical_output: int
    max_output: int
    generator: bool  # wired to the app in evals/app_runners.py


MODULE_SPECS: dict[str, ModuleSpec] = {
    # Story v3: ~1,100–1,700 output tokens (docs/evals/2026-12-story-v3-evidence).
    "story": ModuleSpec("user_story_v3", "user_story_v", 1600, 3000, True),
    # RAG: ~300 output tokens (docs/evals/2026-12-rag-seed); app max 1500.
    "rag": ModuleSpec("rag_answer_v1", "rag_answer_v", 400, 1500, True),
    # The three below have their own eval scripts in apps/api/scripts/ until
    # they are wired here; the estimate still works, so the plan is visible.
    "feedback": ModuleSpec("feedback_theme_v1", "feedback_theme_v", 600, 1500, False),
    "backlog": ModuleSpec("backlog_rationale_v1", "backlog_rationale_v", 500, 1500, False),
    "roadmap": ModuleSpec("roadmap_summary_v1", "roadmap_summary_v", 500, 1500, False),
}

EXISTING_SCRIPTS = {
    "feedback": "apps/api/scripts/feedback_theme_eval.py",
    "backlog": "apps/api/scripts/backlog_eval.py",
    "roadmap": "apps/api/scripts/roadmap_summary_eval.py",
}

# A rough count: ~4 characters per token for English prose.
CHARS_PER_TOKEN = 4
# The output schema and the message frame (tags, preamble) the app adds.
FRAME_TOKENS = 600


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    if model not in PRICES_PER_MILLION_USD:
        known = ", ".join(PRICES_PER_MILLION_USD)
        raise ValueError(f"no price for model {model!r} (known: {known}); cost unknown")
    price_in, price_out = PRICES_PER_MILLION_USD[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def tokens_of(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def case_input_text(module: str, case: dict[str, Any], documents: dict[str, str]) -> str:
    """The largest text one case can send: its own input and every document
    it may retrieve from (the estimate errs on the high side)."""
    inp = case["input"]
    parts = [json.dumps(inp, ensure_ascii=False)]
    if module in ("story", "rag"):
        parts += [documents.get(d, "") for d in inp.get("documents") or []]
    return "\n".join(parts)


@dataclass(frozen=True)
class Estimate:
    calls: int
    input_tokens: int
    typical_output_tokens: int
    max_output_tokens: int
    typical_usd: float
    worst_usd: float

    def text(self, module: str, prompt: str, model: str) -> str:
        return (
            f"Module {module} | prompt {prompt} | model {model}\n"
            f"{self.calls} API calls, about {self.input_tokens:,} input tokens and "
            f"{self.typical_output_tokens:,} output tokens.\n"
            f"Estimated cost: US${self.typical_usd:.4f} "
            f"(worst case US${self.worst_usd:.4f}, if every output hits max_tokens)."
        )


def estimate(
    module: str,
    cases: list[dict[str, Any]],
    prompt_text: str,
    model: str,
    documents: dict[str, str] | None = None,
) -> Estimate:
    """Pure: the number of calls and their cost, before anything is called."""
    spec = MODULE_SPECS[module]
    documents = documents or {}
    system = tokens_of(prompt_text) + FRAME_TOKENS
    input_tokens = sum(system + tokens_of(case_input_text(module, c, documents)) for c in cases)
    typical = spec.typical_output * len(cases)
    worst = spec.max_output * len(cases)
    return Estimate(
        calls=len(cases),
        input_tokens=input_tokens,
        typical_output_tokens=typical,
        max_output_tokens=worst,
        typical_usd=cost_usd(model, input_tokens, typical),
        worst_usd=cost_usd(model, input_tokens, worst),
    )


def confirm(
    estimate_text: str,
    *,
    yes: bool,
    interactive: bool,
    ask: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
) -> bool:
    """Shows the estimate and returns True only on an explicit yes."""
    out(estimate_text)
    if yes:
        out("Confirmed with --yes.")
        return True
    if not interactive:
        out("Not run: confirmation needed. Run it in a terminal, or pass --yes.")
        return False
    answer = ask("Run these API calls? [y/N] ").strip().lower()
    if answer in ("y", "yes"):
        return True
    out("Not run.")
    return False


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def run_name(date: dt.date, module: str, prompt: str, model: str) -> str:
    return "_".join(_SAFE.sub("-", p) for p in (date.isoformat(), module, prompt, model))


def unique_path(directory: Path, name: str) -> Path:
    """`<name>.jsonl`, or `<name>-2.jsonl`... when a run of the same day exists:
    a run is never overwritten."""
    path = directory / f"{name}.jsonl"
    n = 2
    while path.exists():
        path = directory / f"{name}-{n}.jsonl"
        n += 1
    return path


def load_documents(fixtures_dir: Path = FIXTURES_DIR) -> dict[str, str]:
    docs: dict[str, str] = {}
    for sub in ("rag_docs", "story_docs"):
        for path in sorted((fixtures_dir / sub).glob("*.md")):
            docs[path.name] = path.read_text(encoding="utf-8")
    return docs


def load_prompt_text(prompt: str, prompts_dir: Path = PROMPTS_DIR) -> str:
    path = prompts_dir / f"{prompt}.md"
    if not path.is_file():
        raise ValueError(f"prompt {prompt!r} not found in {prompts_dir}")
    return path.read_text(encoding="utf-8")


# A generator turns one case into one outputs line (without "case_id").
CaseRunner = Callable[[dict[str, Any]], dict[str, Any]]


def generate(
    cases: Iterable[dict[str, Any]],
    runner: CaseRunner,
    path: Path,
    meta: dict[str, Any],
    out: Callable[[str], None] = print,
    extra: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Runs every case and writes each line as soon as it exists, so a run
    that stops halfway keeps what was paid for. Returns the meta with totals."""
    path.parent.mkdir(parents=True, exist_ok=True)
    totals = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "errors": 0, "cases": 0}
    started = time.perf_counter()
    with path.open("w", encoding="utf-8") as f:
        for case in cases:
            try:
                record = runner(case)
            except Exception as exc:  # one failed case must not lose the run
                record = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
            line = {"case_id": case["id"], **record}
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
            f.flush()
            totals["cases"] += 1
            totals["errors"] += 1 if line.get("error") else 0
            for key in ("input_tokens", "output_tokens"):
                totals[key] += int(line.get(key) or 0)
            totals["cost_usd"] += float(line.get("cost_usd") or 0.0)
            status = "error: " + line["error"] if line.get("error") else "ok"
            out(f"{case['id']:<32} {status}  US${float(line.get('cost_usd') or 0):.5f}")
    totals["cost_usd"] = round(totals["cost_usd"], 6)
    result = {**meta, **totals, "seconds": round(time.perf_counter() - started, 1)}
    if extra is not None:
        result.update(extra())
    meta_path = path.with_name(path.stem + ".meta.json")
    meta_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def retryable(line: dict[str, Any]) -> bool:
    """A case that failed before the model was called (Voyage refused, the
    network dropped): no tokens, no cost. Only these may run again; a paid
    output, even an invalid one, is a result and is never generated twice."""
    return bool(line.get("error")) and not line.get("input_tokens") and not line.get("cost_usd")


def _totals(lines: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "cases": len(lines),
        "errors": sum(1 for x in lines if x.get("error")),
        "input_tokens": sum(int(x.get("input_tokens") or 0) for x in lines),
        "output_tokens": sum(int(x.get("output_tokens") or 0) for x in lines),
        "cost_usd": round(sum(float(x.get("cost_usd") or 0) for x in lines), 6),
    }


def retry_errors(
    path: Path,
    cases: dict[str, dict[str, Any]],
    runner: CaseRunner,
    out: Callable[[str], None] = print,
    extra: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Runs again only the `retryable` lines of a run, in place, and updates
    its meta file (`retried` lists the cases)."""
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
    retried = []
    for i, line in enumerate(lines):
        if not retryable(line):
            continue
        case = cases[line["case_id"]]
        try:
            record = runner(case)
        except Exception as exc:  # same rule as generate(): keep going
            record = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        lines[i] = {"case_id": case["id"], **record}
        retried.append(case["id"])
        status = "error: " + record["error"] if record.get("error") else "ok"
        out(f"{case['id']:<32} {status}  US${float(record.get('cost_usd') or 0):.5f}")
    path.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8"
    )
    meta_path = path.with_name(path.stem + ".meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    meta.update(_totals(lines))
    meta["retried"] = [*meta.get("retried", []), *retried]
    if extra is not None:
        for key, value in extra().items():
            meta[key] = meta.get(key, 0) + value
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return meta


def select_cases(cases: list[dict[str, Any]], ids: str | None) -> list[dict[str, Any]]:
    if not ids:
        return cases
    wanted = [i.strip() for i in ids.split(",") if i.strip()]
    known = {c["id"] for c in cases}
    unknown = [i for i in wanted if i not in known]
    if unknown:
        raise ValueError(f"unknown case ids: {unknown}")
    return [c for c in cases if c["id"] in wanted]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.generate", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--module", choices=MODULES, required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--prompt", help="prompt name in apps/api/prompts (default per module)")
    parser.add_argument("--cases", help="comma-separated case ids (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="only print the estimate")
    parser.add_argument("--yes", action="store_true", help="confirm the run without asking")
    parser.add_argument("--out-dir", type=Path, default=RUNS_DIR)
    parser.add_argument(
        "--retry-errors",
        type=Path,
        metavar="RUN",
        help="run again, in place, only the cases of RUN (.jsonl) that failed before the "
        "model was called; the prompt and model come from the run",
    )
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    spec = MODULE_SPECS[args.module]
    prompt = args.prompt or spec.default_prompt
    retry_ids: set[str] = set()
    try:
        if args.retry_errors:
            meta = json.loads(
                args.retry_errors.with_name(args.retry_errors.stem + ".meta.json").read_text(
                    encoding="utf-8"
                )
            )
            if meta.get("module") != args.module:
                raise ValueError(f"the run is of module {meta.get('module')!r}")
            prompt, args.model = meta["prompt"], meta["model"]
            lines = [json.loads(x) for x in args.retry_errors.read_text("utf-8").splitlines() if x]
            retry_ids = {x["case_id"] for x in lines if retryable(x)}
            if not retry_ids:
                print("Nothing to retry: every failed case had already called the model.")
                return 0
        if not prompt.startswith(spec.prompt_prefix):
            raise ValueError(f"prompt {prompt!r} is not a {args.module} prompt")
        prompt_text = load_prompt_text(prompt)
        cases = select_cases(load_cases(args.module), args.cases)
        if retry_ids:
            cases = [c for c in cases if c["id"] in retry_ids]
        est = estimate(args.module, cases, prompt_text, args.model, load_documents())
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = est.text(args.module, prompt, args.model)
    if args.dry_run:
        print(text + "\nDry run: nothing was called.")
        return 0
    if not spec.generator:
        print(text)
        print(
            f"error: the {args.module} generator is not wired here yet; "
            f"use {EXISTING_SCRIPTS[args.module]} meanwhile.",
            file=sys.stderr,
        )
        return 2
    if not confirm(text, yes=args.yes, interactive=sys.stdin.isatty()):
        return 1

    from evals import app_runners  # the app, the SDK and the keys: only from here on

    runner, info, corpus = app_runners.make_runner(args.module, args.model, prompt, cases)
    if args.retry_errors:
        result = retry_errors(
            args.retry_errors,
            {c["id"]: c for c in cases},
            runner,
            extra=lambda: {"voyage_tokens": corpus.voyage_tokens},
        )
        print(
            f"\nRetried {len(cases)} cases in {args.retry_errors.name}: now "
            f"{result['errors']} errors, US${result['cost_usd']:.5f} in total"
        )
        return 0
    today = dt.date.today()
    path = unique_path(args.out_dir, run_name(today, args.module, prompt, args.model))
    meta = {
        "run": path.stem,
        "date": today.isoformat(),
        "module": args.module,
        "prompt": prompt,
        "model": args.model,
        "estimate_usd": round(est.typical_usd, 6),
        **info,
    }
    result = generate(
        cases, runner, path, meta, extra=lambda: {"voyage_tokens": corpus.voyage_tokens}
    )
    print(
        f"\nWrote {path.relative_to(REPO_DIR) if path.is_relative_to(REPO_DIR) else path}: "
        f"{result['cases']} cases, {result['errors']} errors, US${result['cost_usd']:.5f}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
