#!/usr/bin/env python3
"""Start a scrape against the PREPROD environment — a local functional simulation of the
production Lambda (whose handler is just `run_pipeline()`).

Loads `.env.preprod` (which redirects DATABASE_URL + the 4 Discord webhooks to preprod),
then runs the REAL pipeline code. It HARD-REFUSES to run unless the resolved config points
at the preprod DB and the preprod Discord, so a misconfiguration can never touch production.

Usage (run from the repo root, with the project venv):

    python qa/preprod_scrape.py --list                # show source names
    python qa/preprod_scrape.py --source kff          # one source: scrape + health check (NO triage)
    python qa/preprod_scrape.py --full                # full pipeline: all sources + triage + alerts

Inspect results with the other QE tools:
    logs    -> this script's stdout
    DB      -> psql "$DATABASE_URL"  (the preprod DB)
    Discord -> the PreProduction channels (p-system / p-alerts / p-alerts-maybe / p-alerts-no)

Notes:
- `--source` is the cheap, scrape-focused mode: it runs one monitor and posts the per-source
  health check to p-system (no Anthropic triage, no yes/no/maybe alerts). Use it to confirm a
  scraper is seeing current content.
- `--full` exercises everything (all 14 sources + triage + alerts). On a fresh preprod DB the
  first run treats every article as new, so triage will make many Anthropic calls — expect cost
  and a few minutes. `--full` also needs the real API keys, which fall through from `.env`.
"""
import argparse
import importlib
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PREPROD = os.path.join(REPO_ROOT, ".env.preprod")

# Make the repo's packages (agent, db, config, scheduler) importable when run as a script.
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# Guardrails: the resolved config MUST contain these preprod markers or we refuse to run.
_REQUIRED_DB_SUBSTR = "health_insurance_news_preprod"
_REQUIRED_HEALTHCHECK_WEBHOOK_ID = "1583027119309455372"  # PreProduction / p-system webhook

# name -> (display label, module, run-function). Lazy import so one RSS source
# doesn't drag in another source's heavy deps (e.g. Becker's Chrome/Playwright path).
_SOURCES = {
    "beckers":    ("Becker's Payer",   "agent.scraper",             "run_scrape"),
    "kff":        ("KFF Health News",  "agent.kff_monitor",         "run_monitor"),
    "cigna":      ("Cigna Newsroom",   "agent.cigna_monitor",       "run_monitor"),
    "sutter":     ("Sutter Health",    "agent.sutter_monitor",      "run_monitor"),
    "uc_davis":   ("UC Davis Health",  "agent.uc_davis_monitor",    "run_monitor"),
    "ucsd":       ("UCSD Health",      "agent.ucsd_monitor",        "run_monitor"),
    "uci":        ("UCI Health",       "agent.uci_health_monitor",  "run_monitor"),
    "ucla":       ("UCLA Health",      "agent.ucla_health_monitor", "run_monitor"),
    "ucsf":       ("UCSF",             "agent.ucsf_monitor",        "run_monitor"),
    "sharp":      ("Sharp Health",     "agent.sharp_monitor",       "run_monitor"),
    "scripps":    ("Scripps Health",   "agent.scripps_monitor",     "run_monitor"),
    "providence": ("Providence CA",    "agent.providence_monitor",  "run_monitor"),
    "hoag":       ("Hoag Health",      "agent.hoag_monitor",        "run_monitor"),
    "john_muir":  ("John Muir Health", "agent.john_muir_monitor",   "run_monitor"),
}


def _load_preprod_env():
    """Load preprod config and refuse to proceed unless it really points at preprod."""
    from dotenv import load_dotenv

    if not os.path.exists(ENV_PREPROD):
        sys.exit(f"ERROR: {ENV_PREPROD} not found. Copy .env.preprod.example to .env.preprod "
                 "and fill in the preprod webhooks before running.")

    # Preprod values win; real API keys (ANTHROPIC/JINA) fall through from .env without override.
    load_dotenv(ENV_PREPROD, override=True)
    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=False)

    db = os.environ.get("DATABASE_URL", "")
    hc = os.environ.get("DISCORD_HEALTH_CHECK_WEBHOOK_URL", "")
    if _REQUIRED_DB_SUBSTR not in db:
        sys.exit("REFUSING TO RUN: DATABASE_URL is not the preprod database "
                 f"(must contain '{_REQUIRED_DB_SUBSTR}'). Got: {db!r}")
    if _REQUIRED_HEALTHCHECK_WEBHOOK_ID not in hc:
        sys.exit("REFUSING TO RUN: DISCORD_HEALTH_CHECK_WEBHOOK_URL is not the preprod "
                 "p-system webhook. Check .env.preprod.")
    print(f"[preprod] DB      -> {db.rsplit('@', 1)[-1]}")
    print("[preprod] Discord -> PreProduction channels (p-system / p-alerts / p-alerts-maybe / p-alerts-no)")


def _print_scraped(run_id, limit=10):
    """Show what the scraper actually saved this run (Monitor Verification Standard)."""
    from db.connection import get_connection, release_connection

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT title, url FROM articles WHERE scrape_run_id = %s ORDER BY id DESC LIMIT %s",
            (run_id, limit),
        )
        rows = cur.fetchall()
        cur.close()
    finally:
        release_connection(conn)
    print(f"[preprod] newest {len(rows)} article(s) saved this run:")
    for title, url in rows:
        print(f"    - {title}")
        print(f"      {url}")


def run_one(source):
    label, module, fn_name = _SOURCES[source]
    run_fn = getattr(importlib.import_module(module), fn_name)
    print(f"[preprod] running monitor: {source} ({label}) ...")
    run_id, new_ids = run_fn()
    print(f"[preprod] run_id={run_id}  new articles={len(new_ids)}")
    _print_scraped(run_id)

    from agent.discord import fetch_verdicts_for_articles, post_health_check
    post_health_check(label, fetch_verdicts_for_articles(new_ids))
    print(f"[preprod] health check posted to p-system for {label}.")


def main():
    ap = argparse.ArgumentParser(description="Start a scrape against the preprod environment.")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", metavar="NAME",
                       help="run a single monitor (scrape + health check, no triage)")
    group.add_argument("--full", action="store_true",
                       help="run the full pipeline (all sources + triage + alerts)")
    group.add_argument("--list", action="store_true", help="list available source names")
    args = ap.parse_args()

    if args.list:
        print("Available sources:")
        for name, (label, _m, _f) in sorted(_SOURCES.items()):
            print(f"  {name:12s} {label}")
        return

    _load_preprod_env()

    if args.source:
        if args.source not in _SOURCES:
            sys.exit(f"Unknown source '{args.source}'. Run with --list to see options.")
        run_one(args.source)
    else:  # --full
        from scheduler import run_pipeline
        print("[preprod] running FULL pipeline (all sources + triage + alerts) ...")
        run_pipeline()

    print("[preprod] done. Inspect: stdout (logs) | psql $DATABASE_URL (db) | PreProduction channels (discord).")


if __name__ == "__main__":
    main()
