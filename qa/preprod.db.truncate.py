#!/usr/bin/env python3
"""preprod.db.truncate — empty the preprod pipeline tables (data only; schema unchanged).

Use after a run so the next scrape sees every article as new (the scraper dedups).
Preprod-guarded. For a read-only look, use preprod.db.status.py.

    python qa/preprod.db.truncate.py
"""
import os

from lib.preprod_env import load_preprod_env, PIPELINE_TABLES


def _counts(cur):
    out = {}
    for table in PIPELINE_TABLES:
        cur.execute(f"SELECT count(*) FROM {table}")
        out[table] = cur.fetchone()[0]
    return out


def main():
    load_preprod_env(require_discord=False)
    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        before = _counts(cur)
        cur.execute(f"TRUNCATE {', '.join(PIPELINE_TABLES)} RESTART IDENTITY CASCADE")
        conn.commit()
        print("[preprod] emptied pipeline tables (before -> after):")
        for table in PIPELINE_TABLES:
            print(f"    {table:16s} {before[table]} -> 0")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
