"""F1 Session 1: check the Neon and Voyage accounts before any RAG code exists.

    apps/api/.venv/Scripts/python.exe apps/api/scripts/verify_f1_accounts.py

What it does, and nothing else:

- Neon: runs a handful of read-only queries plus `CREATE EXTENSION IF NOT
  EXISTS vector` over Neon's SQL-over-HTTP endpoint, so no Postgres driver is
  needed yet (the driver is chosen in Session 2). It checks that pgvector is
  available, that a cosine distance works, and that full-text search (the
  fallback) works too.
- Voyage: ONE embedding call with a single short sentence on `voyage-4-lite`.
  It prints the vector size, the tokens billed and any rate-limit headers.

Both values come from apps/api/.env (a stale shell variable would shadow it).
Neither the connection string nor the key is ever printed.
"""

import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
from dotenv import dotenv_values

API_DIR = Path(__file__).resolve().parent.parent
ENV = dotenv_values(API_DIR / ".env")

NEON_QUERIES = [
    ("server", "SELECT current_setting('server_version')"),
    ("create extension", "CREATE EXTENSION IF NOT EXISTS vector"),
    ("pgvector version", "SELECT extversion FROM pg_extension WHERE extname = 'vector'"),
    ("cosine distance", "SELECT '[1,2,3]'::vector <=> '[1,2,4]'::vector"),
    (
        "full-text rank",
        "SELECT ts_rank(to_tsvector('english', 'The refund window is 30 days'),"
        " plainto_tsquery('english', 'refund window'))",
    ),
    ("database size", "SELECT pg_size_pretty(pg_database_size(current_database()))"),
]


def neon_endpoints(host: str) -> list[str]:
    """The SQL-over-HTTP endpoint: the compute host, or its `api.` form."""
    rest = host.split(".", 1)[1] if "." in host else host
    return [f"https://{host}/sql", f"https://api.{rest}/sql"]


def check_neon() -> bool:
    url = ENV.get("DATABASE_URL")
    if not url:
        print("neon: DATABASE_URL missing in apps/api/.env")
        return False
    host = urlparse(url).hostname or ""
    print(f"neon: host is on neon.tech: {host.endswith('neon.tech')}")
    headers = {"Neon-Connection-String": url, "Neon-Raw-Text-Output": "true"}
    for endpoint in neon_endpoints(host):
        ok = True
        for label, sql in NEON_QUERIES:
            try:
                resp = httpx.post(
                    endpoint,
                    headers=headers,
                    json={"query": sql, "params": []},
                    timeout=60,
                )
            except httpx.HTTPError as exc:
                print(f"neon [{label}]: network error {type(exc).__name__}")
                ok = False
                break
            if resp.status_code != 200:
                body = resp.text.replace(url, "<DATABASE_URL>")[:300]
                print(f"neon [{label}]: HTTP {resp.status_code} {body}")
                ok = False
                break
            rows = resp.json().get("rows", [])
            value = next(iter(rows[0].values())) if rows else "(no rows)"
            print(f"neon [{label}]: {value}")
        if ok:
            return True
        print("neon: trying the next endpoint form")
    return False


def check_voyage() -> bool:
    key = ENV.get("VOYAGE_API_KEY")
    if not key:
        print("voyage: VOYAGE_API_KEY missing in apps/api/.env")
        return False
    resp = httpx.post(
        "https://api.voyageai.com/v1/embeddings",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": "voyage-4-lite",
            "input": ["The refund window is 30 days."],
            "input_type": "document",
        },
        timeout=60,
    )
    for name, value in resp.headers.items():
        if "ratelimit" in name.lower() or "retry" in name.lower():
            print(f"voyage header {name}: {value}")
    if resp.status_code != 200:
        print(f"voyage: HTTP {resp.status_code} {resp.text.replace(key, '<KEY>')[:300]}")
        return False
    data = resp.json()
    print(f"voyage: model {data.get('model')}")
    print(f"voyage: vector size {len(data['data'][0]['embedding'])}")
    print(f"voyage: usage {data.get('usage')}")
    return True


if __name__ == "__main__":
    neon_ok = check_neon()
    voyage_ok = check_voyage()
    print(f"RESULT neon={'ok' if neon_ok else 'FAIL'} voyage={'ok' if voyage_ok else 'FAIL'}")
    sys.exit(0 if neon_ok and voyage_ok else 1)
