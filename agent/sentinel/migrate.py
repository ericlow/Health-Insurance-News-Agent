"""Deliberate schema migrations for Sentinel (AGE-216).

Replaces the POC pattern of running CREATE TABLE IF NOT EXISTS on every memory
call. Applies the numbered .sql files in migrations/ once each, recording them
in sentinel_schema_migrations. Idempotent and forward-only.

Run out-of-band per environment (NOT by the Lambda at request time):
    DATABASE_URL=... python -m agent.sentinel.migrate

New Sentinel tables (watches/watch_articles/scans/alerts for the scanner) get
their own numbered migration files here rather than ad-hoc creation.
"""
import os
import pathlib

import psycopg2

MIGRATIONS_DIR = pathlib.Path(__file__).parent / "migrations"


def run() -> list[str]:
    """Apply any unapplied migrations in order. Returns the versions applied."""
    applied_now: list[str] = []
    db = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        with db.cursor() as cur:
            # Migration ledger (bootstrap — this is the only unconditional DDL).
            cur.execute(
                "CREATE TABLE IF NOT EXISTS sentinel_schema_migrations ("
                "  version TEXT PRIMARY KEY,"
                "  applied_at TIMESTAMPTZ NOT NULL DEFAULT now()"
                ")"
            )
            cur.execute("SELECT version FROM sentinel_schema_migrations")
            done = {r[0] for r in cur.fetchall()}

            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if path.name in done:
                    continue
                cur.execute(path.read_text())
                cur.execute(
                    "INSERT INTO sentinel_schema_migrations (version) VALUES (%s)",
                    (path.name,),
                )
                applied_now.append(path.name)
        db.commit()
    finally:
        db.close()
    return applied_now


if __name__ == "__main__":
    applied = run()
    print("applied:", applied if applied else "(nothing — already up to date)")
