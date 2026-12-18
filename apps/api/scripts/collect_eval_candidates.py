"""Lista os votos "not useful" e propoe casos de eval (F6-S4, US-079).

Uso (da raiz do repo, com DATABASE_URL no apps/api/.env):

    apps/api/.venv/Scripts/python.exe apps/api/scripts/collect_eval_candidates.py
    apps/api/.venv/Scripts/python.exe apps/api/scripts/collect_eval_candidates.py --write

Sem `--write`, so lista: uma linha por voto negativo (data, fonte, prompt ou
modelo, consentimento, motivos), sem texto nenhum. Com `--write`, grava os
casos candidatos — so dos votos com consentimento, anonimizados — em
`evals/candidates/<data>_<modulo>.jsonl`, no formato do dataset.

Nao chama API paga. Nao mexe em `evals/cases/`: quem move um candidato para o
dataset e um humano, num PR, depois de conferir o texto e o `expected`.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = API_DIR.parents[1]
CANDIDATES_DIR = REPO_DIR / "evals" / "candidates"
sys.path.insert(0, str(API_DIR))

from app.config import settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.eval_candidates import describe, list_negative_votes, propose_cases  # noqa: E402
from app.feedback_store import purge_expired_examples  # noqa: E402
from app.migrations import apply_migrations  # noqa: E402


def write_candidates(cases: list[dict], directory: Path, today: date) -> list[Path]:
    """Um arquivo por modulo. Nao sobrescreve casos ja propostos: acrescenta os
    ids novos ao arquivo do dia."""
    written = []
    for module in sorted({c["module"] for c in cases}):
        path = directory / f"{today.isoformat()}_{module}.jsonl"
        existing = set()
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    existing.add(json.loads(line)["id"])
        new = [c for c in cases if c["module"] == module and c["id"] not in existing]
        if not new:
            continue
        directory.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            for case in new:
                f.write(json.dumps(case, ensure_ascii=False) + "\n")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write the candidate cases")
    args = parser.parse_args(argv)

    if not settings.database_url:
        print("DATABASE_URL is not set (apps/api/.env).", file=sys.stderr)
        return 2
    db = Database(settings.database_url)
    apply_migrations(db)
    with db.connect() as conn:
        purge_expired_examples(conn)
        votes = list_negative_votes(conn)

    print(f"{len(votes)} 'not useful' vote(s):")
    for vote in votes:
        print("  " + describe(vote))
    cases = propose_cases(votes)
    print(f"{len(cases)} candidate case(s) from consented votes.")
    if args.write and cases:
        for path in write_candidates(cases, CANDIDATES_DIR, date.today()):
            print(f"wrote {path.relative_to(REPO_DIR).as_posix()}")
        print("Review each one, set `expected`, and move it into evals/cases/ in a PR.")
    elif cases:
        print("Run again with --write to save them to evals/candidates/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
