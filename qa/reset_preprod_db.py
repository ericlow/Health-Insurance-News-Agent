#!/usr/bin/env python3
"""Reset or rebuild the PREPROD database.

Two jobs, both preprod-only:

- **Reset (data):** empty the pipeline tables so the next scrape sees every article as new
  (the scraper dedups, so a second run otherwise finds "0 new"). The schema is left as-is.
- **Rebuild (schema):** drop everything and reload `db/schema.sql`. Use this when the schema
  changes — a reset won't pick up new/changed columns, only a rebuild makes preprod match
  `db/schema.sql` again. Preprod has no data worth keeping, so this is safe.

Shares the preprod guard with the scrape tool (qa/preprod_env.py): HARD-REFUSES to run
unless DATABASE_URL points at the preprod database. Reset is dry-run by default.

Usage (run from the repo root, with the project venv):

    python qa/reset_preprod_db.py            # dry run: show counts, change nothing
    python qa/reset_preprod_db.py --yes      # empty the pipeline tables (data)
    python qa/reset_preprod_db.py --rebuild  # drop everything and reload db/schema.sql
"""
import argparse
import os

from preprod_env import load_preprod_env, REPO_ROOT

# Pipeline tables cleared by --yes. `conversations` (analyst) is intentionally excluded.
_TABLES = ["articles", "triage_results", "briefings", "scrape_runs"]
_SCHEMA_PATH = os.path.join(REPO_ROOT, "db", "schema.sql")


def _counts(cur):
    out = {}
    for t in _TABLES:
        cur.execute(f"SELECT count(*) FROM {t}")
        out[t] = cur.fetchone()[0]
    return out


def _list_tables(cur):
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    return [r[0] for r in cur.fetchall()]


def main():
    ap = argparse.ArgumentParser(description="Reset (data) or rebuild (schema) the preprod DB.")
    ap.add_argument("--yes", action="store_true",
                    help="empty the pipeline tables (without this, reset is a dry run)")
    ap.add_argument("--rebuild", action="store_true",
                    help="drop everything and reload db/schema.sql (for schema changes)")
    args = ap.parse_args()

    load_preprod_env(require_discord=False)

    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()

        if args.rebuild:
            with open(_SCHEMA_PATH) as f:
                schema_sql = f.read()
            print(f"[preprod] rebuilding schema from {_SCHEMA_PATH} (drops ALL tables) ...")
            cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
            cur.execute(schema_sql)
            conn.commit()
            print("[preprod] rebuilt. tables now:", ", ".join(_list_tables(cur)))
            return

        before = _counts(cur)
        print("[preprod] current row counts:")
        for t in _TABLES:
            print(f"    {t:16s} {before[t]}")

        if not args.yes:
            print("\nDry run — nothing changed. Re-run with --yes to empty the tables.")
            return

        cur.execute(f"TRUNCATE {', '.join(_TABLES)} RESTART IDENTITY CASCADE")
        conn.commit()
        after = _counts(cur)
        print("\n[preprod] emptied. row counts now:")
        for t in _TABLES:
            print(f"    {t:16s} {after[t]}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
