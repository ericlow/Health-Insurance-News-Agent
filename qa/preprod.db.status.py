#!/usr/bin/env python3
"""preprod.db.status — show row counts in the preprod pipeline tables (read-only).

    python qa/preprod.db.status.py
"""
import os

from lib.preprod_env import load_preprod_env, PIPELINE_TABLES


def main():
    load_preprod_env(require_discord=False)
    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        print("[preprod] row counts:")
        for table in PIPELINE_TABLES:
            cur.execute(f"SELECT count(*) FROM {table}")
            print(f"    {table:16s} {cur.fetchone()[0]}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
