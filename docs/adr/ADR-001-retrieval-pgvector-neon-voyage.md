# ADR-001: Retrieval — pgvector on Neon + Voyage embeddings

## Status

Accepted — 2026-12-17

Supersedes: none (ADR-000 promised this record: "This decision gets its own record in ADR-001 once the implementation confirms the trade-off holds"). Superseded by: none.

## Context

Phase F1 adds a minimal RAG: a visitor uploads a few documents to an anonymous workspace and asks questions; every factual answer cites a passage, or says there is not enough evidence. Two hard rules of the evolution plan shape the choice:

1. **No extra cost.** If any service asks for a card, subscription or upgrade, the work stops. The fallback for embeddings is Postgres full-text search, which costs nothing.
2. **No false claims.** If the fallback is used, the UI and this ADR say "keyword search", not "semantic".

The API runs on Render's free plan (512 MB RAM, 0.1 CPU), so a local embedding model is out.

## What was verified (17/12, before any RAG code)

The project owner created both accounts without a payment method and put `DATABASE_URL` and `VOYAGE_API_KEY` in `apps/api/.env` and in the Render panel. [`apps/api/scripts/verify_f1_accounts.py`](../../apps/api/scripts/verify_f1_accounts.py) then checked them, printing neither secret:

| Check | Result |
|---|---|
| Neon server | PostgreSQL 18.7 |
| `CREATE EXTENSION IF NOT EXISTS vector` | ok — pgvector **0.8.7** |
| Cosine distance `'[1,2,3]'::vector <=> '[1,2,4]'::vector` | 0.0085 |
| Full-text `ts_rank(to_tsvector(...), plainto_tsquery(...))` | 0.099 (the fallback works too) |
| Database size after the check | 7.8 MB |
| Voyage `voyage-4-lite`, one sentence, `input_type: document` | ok — **1024-dimension** vector, 8 tokens billed against the free allowance |
| Voyage rate-limit headers | none returned |

The Neon check runs over Neon's SQL-over-HTTP endpoint with `httpx`, so no Postgres driver was added in this session; the driver is chosen in Session 2 together with the migrations.

## Decision

1. **Vectors live in Postgres on Neon, with pgvector.** Table `chunks` gets `embedding vector(1024)`, compared by cosine distance (`<=>`). Vectors and application data (workspaces, documents, queries, feedback) share one database.
2. **Embeddings come from Voyage `voyage-4-lite`**, called over HTTPS in batches, with `input_type: document` for chunks and `input_type: query` for questions. The UI may say "semantic search".
3. **No index at first.** With at most 10 documents × 100 KB per workspace, a filtered sequential scan is exact and fast. An HNSW index is added only when a measurement shows the scan is slow, and that change gets its own note.
4. **Full-text stays a named fallback, not a hidden one.** If Voyage later asks for a card, refuses the key or is down for good, retrieval switches to `tsvector` + `ts_rank` and every label says "keyword search". The verification above shows that path works on the same database.
5. **CI uses the same major version as production:** the integration tests in Session 2 run on `pgvector/pgvector:pg18` (the plan said `pg17`; Neon turned out to run 18). Embeddings are mocked in CI; the CI never calls Voyage.

## Alternatives considered

- **Pinecone (or another managed vector store).** It would handle indexing and scaling for us. Rejected for the reasons ADR-000 gave, now confirmed: (a) it is a second system to keep consistent with the documents and workspaces, including the 7-day retention delete, which in Postgres is one `ON DELETE CASCADE`; (b) its free tier is a separate account, quota and failure mode for a demo that holds a few hundred chunks; (c) it hides the mechanism — chunking, distance, threshold — this project exists to show. Accepted price: we tune chunking and the similarity threshold ourselves.
- **Postgres full-text only.** Free and already working, but it misses paraphrases ("refund window" vs. "money back within 30 days"), which is the main reason to have RAG. Kept as the fallback.
- **A local embedding model on the API server.** Does not fit 512 MB / 0.1 CPU.
- **LangChain for retrieval** (named in ADR-000). Not adopted for F1: the retrieval is one SQL query and one HTTPS call, and a fast-moving dependency (ADR-000, risk R-03) adds more than it saves at this size. Revisit if F2+ needs loaders or rerankers it provides.

## Consequences

- One database for everything: retention, workspace deletion and "remove document → its chunks are gone" are plain SQL with cascades.
- The vector size (1024) is fixed in the schema. Changing the embedding model or its dimension means a migration and re-embedding every chunk; the reindex button of Session 5 is that path.
- Neon's free compute sleeps when idle, so the first query after a pause pays a cold start on top of Render's. The UI's cold-start message (F0) should cover both.
- **Not measured: Voyage's rate limit without a payment method.** No rate-limit header came back. Session 3 sends chunks in batches and retries with backoff on HTTP 429, and logs the token count of each batch even though it is free.
- Neon's free-plan limits (storage and compute hours) are the plan's figures and were not re-checked here; 7.8 MB used against them today.

## Related

- ADR-000 — base architecture (pgvector over a managed store, promised this record).
- Next free number (≈ADR-011) — anonymous workspaces, retention and limits (F1 Session 2).
- ADR-002 — LLMOps (reserved, F8).
