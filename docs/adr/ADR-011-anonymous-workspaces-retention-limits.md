# ADR-011: Anonymous workspaces, retention and limits

## Status

Accepted — 2026-12-17

Supersedes: none. Superseded by: none. Builds on ADR-001 (retrieval on Neon + pgvector) and ADR-007 (free hosting, cost guards).

## Context

From F1 on, a visitor uploads documents and asks questions about them. That is the first data the product keeps between requests, and ADR-000 declared authentication a non-goal. The evolution plan (decision "Login: not until F8") asks for a way to keep a visitor's documents apart from everyone else's without accounts, and for a privacy promise the code actually enforces.

Constraints:

- **Free plans only.** Neon Free gives one project with limited storage and compute hours, and its compute suspends after 5 idle minutes. Render Free has no free cron job.
- **Public demo.** Anyone, or any script, can call the API.
- **Synthetic data only** (plan, hard rule 6), but a visitor can still paste something real by mistake, so retention has to be short and automatic.

## Decision

1. **Workspace = id + token, no login.** `POST /api/workspaces` returns a random UUID and a 256-bit token (`secrets.token_urlsafe(32)`), once, with `Cache-Control: no-store`. The browser keeps the pair (F1 Session 4 stores it in `localStorage`). The database stores only `sha256(token)`; a plain hash is enough because the token is random, not a password someone chose. Losing the token means losing the workspace, on purpose: there is nothing to recover it with.
2. **The token travels in a header,** `X-Workspace-Token`, never in the URL (URLs end up in logs and browser history).
3. **No token, wrong token and unknown id give the same 404** with the same body, so the API does not reveal which ids exist.
4. **Retention: 7 days without use, deleted lazily.** Every request that touches the database first runs `DELETE FROM workspaces WHERE last_used_at < now() - 7 days`; documents, chunks and questions go with it through `ON DELETE CASCADE`. Opening a workspace with its token counts as use and restarts the clock. The visitor can also delete a workspace at once (`DELETE /api/workspaces/{id}`).
   - "Every request that touches the database", not literally every request: `/health`, `/api/quota` and story generation never query the database. `/health` is hit by the home page and by Render's health check; querying Neon there would keep its compute awake all day and spend the plan's compute hours. The practical effect is the same: no workspace endpoint can see an expired workspace, because the delete runs before it.
5. **Limits** (returned by the API so the screen never hard-codes them): 10 documents per workspace, 100 KB of text per document, formats `paste`, `.txt`, `.md`, `.csv` (PDF later). The document count is checked with the workspace row locked (`SELECT … FOR UPDATE`), so two parallel uploads cannot make an 11th document. The size limit is checked in Python before any work, and again by a `CHECK` constraint as the last line.
6. **Abuse guards:** at most 10 new workspaces per IP per hour (in memory, like the other limits of ADR-007), and at most 200 active workspaces in total (`MAX_WORKSPACES`), answered with 503. The worst case per workspace is about 1 MB of text plus ~1.6 MB of vectors (≈400 chunks × 1024 floats × 4 bytes), ~2.6 MB; 200 full workspaces would be ~520 MB, about half of the 1 GB the plan quotes for Neon Free (not re-checked, ADR-001). Lower `MAX_WORKSPACES` in the panel if the database grows.
7. **Schema in plain SQL, applied on startup.** `apps/api/migrations/NNN_name.sql`, run in number order, each in its own transaction under a transaction-level advisory lock, recorded in `schema_migrations`. A transaction-level lock (not a session lock) because Neon's pooler may hand each transaction to a different server connection. No Alembic: there is no ORM and no autogenerate to gain, and a 40-line runner is easier to read. No down-migrations: a fix is the next file.
8. **One connection per request, no pool.** A pool would hold idle connections and keep Neon's compute from suspending. The cost is a TLS handshake per database request, acceptable at this traffic.
9. **The database is optional for the rest of the API.** Without `DATABASE_URL`, or with Neon down, the story generator keeps working; database routes answer 503 with a fixed message (never the driver error, which names the host). If migrations fail at startup, the next database request tries again. `/health` reports `database: not_configured | pending | ready` from memory, without querying.
10. **The F0 feedback vote moves to a table** (`feedback`), still metadata only: generation id, prompt version, vote, reasons — no story text, no description, no IP. The log line stays as the record when the database is missing, and a database failure never fails the vote.

**Rule for the future: login only when data must outlive 7 days.** If the pilot (F9) or a feature needs documents, stories or decisions kept for longer, that is the trigger to add accounts (F8, Session 5), and it gets its own ADR superseding points 1–4.

## Alternatives considered

- **Login now (magic link or OAuth).** Real persistence and per-user data, but it reopens a non-goal of ADR-000, needs an email provider or OAuth app (another account), and makes the demo slower to try. Postponed to F8 under the rule above.
- **Workspace in the browser only (IndexedDB) with retrieval in the browser.** No server data at all, but embeddings and vector search would have to run client-side, and the RAG mechanism this project wants to show would leave the server.
- **Cron job for retention.** Exact timing, but Render's cron jobs are paid. Lazy deletion costs nothing and nobody can read an expired workspace anyway.
- **Token in the URL** (`/w/<id>?t=<token>`). Shareable, but it leaks into logs, history and the `Referer` header.
- **bcrypt/argon2 for the token hash.** Needed for human passwords; useless cost for a 256-bit random token.

## Consequences

- A visitor who clears the browser storage loses the workspace; the screen (Session 4) must say so next to the 7-day notice.
- Retention is "at least 7 days": a workspace can sit expired until the next database request. No one can open it in between.
- Deleting is cheap and complete: one `DELETE` on `workspaces` removes documents, chunks and questions.
- CI runs the integration tests on `pgvector/pgvector:pg18` (ADR-001), each test run inside its own schema, which also makes it safe to run them locally against a real database.
- Limits live in `app/workspaces.py` and in the `CHECK` constraints; changing one is a code change plus, for the size limit, a migration.

## Related

- ADR-000 — authentication as a non-goal.
- ADR-001 — retrieval on Neon + pgvector, Voyage embeddings.
- ADR-007 — free hosting and in-memory cost guards.
- ADR-002 (reserved, F8) — LLMOps, where the personal-data detector of F1 Session 3 becomes a guardrail.
