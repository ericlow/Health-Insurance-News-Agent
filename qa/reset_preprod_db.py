#!/usr/bin/env python3
"""Truncate the PREPROD database so the next scrape sees every article as new.

The scraper dedups against `articles`, so re-running a scrape finds "0 new" until the
tables are cleared. This wipes the pipeline tables in the preprod DB only.

It shares the preprod guard with the scrape tool (qa/preprod_env.py): it HARD-REFUSES
to run unless DATABASE_URL points at the preprod database. It is **dry-run by default** —
it prints current row counts and does nothing until you pass --yes.

Usage (run from the repo root, with the project venv):

    python qa/reset_preprod_db.py          # dry run: show counts, change nothing
    python qa/reset_preprod_db.py --yes     # actually truncate

Leaves `conversations` (the analyst table) untouched.
"""
import argparse
import os
import sys

from preprod_env import load_preprod_env

# Pipeline tables to clear. `conversations` (analyst) is intentionally excluded.
_TABLES = ["articles", "triage_results", "briefings", "scrape_runs"]


def _counts(cur):
    out = {}
    for t in _TABLES:
        cur.execute(f"SELECT count(*) FROM {t}")
        out[t] = cur.fetchone()[0]
    return out


def main():
    ap = argparse.ArgumentParser(description="Truncate the preprod pipeline tables.")
    ap.add_argument("--yes", action="store_true",
                    help="actually truncate (without this it's a dry run)")
    args = ap.parse_args()

    load_preprod_env(require_discord=False)

    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        before = _counts(cur)
        print("[preprod] current row counts:")
        for t in _TABLES:
            print(f"    {t:16s} {before[t]}")

        if not args.yes:
            print("\nDry run — nothing changed. Re-run with --yes to truncate.")
            return

        cur.execute(f"TRUNCATE {', '.join(_TABLES)} RESTART IDENTITY CASCADE")
        conn.commit()
        after = _counts(cur)
        cur.close()
        print("\n[preprod] truncated. row counts now:")
        for t in _TABLES:
            print(f"    {t:16s} {after[t]}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
