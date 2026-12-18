"""PO Copilot evals (F6).

- `evals/cases/`: one `.jsonl` per module, the eval dataset (synthetic only).
- `evals/checks/`: deterministic checks, pure functions, no API.
- `python -m evals.check --module story --outputs <file>`: runs the checks on
  outputs that were already generated.

Standard library only, so it runs in CI without the app's dependencies.
"""
