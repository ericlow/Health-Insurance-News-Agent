#!/usr/bin/env python3
"""preprod.db.rebuild — drop everything and reload db/schema.sql.

Use when db/schema.sql has changed: a truncate keeps the old schema, only a rebuild
makes preprod match the current schema (new/changed columns). Preprod-guarded; preprod
has no data worth keeping.

    python qa/preprod.db.rebuild.py
"""
import os

from lib.preprod_env import load_preprod_env, REPO_ROOT

_SCHEMA_PATH = os.path.join(REPO_ROOT, "db", "schema.sql")


def main():
    load_preprod_env(require_discord=False)
    import psycopg2
    with open(_SCHEMA_PATH) as f:
        schema_sql = f.read()
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        print(f"[preprod] rebuilding schema from {_SCHEMA_PATH} (drops ALL tables) ...")
        cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        cur.execute(schema_sql)
        conn.commit()
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
        print("[preprod] rebuilt. tables now:", ", ".join(r[0] for r in cur.fetchall()))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
