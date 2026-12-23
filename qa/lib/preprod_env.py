"""Shared preprod config loader + safety guard for the qa/ tools.

Single source of truth for "this is really preprod, not production". Every qa/ tool
that touches the DB or Discord loads config through here, so the guard lives in one place.
"""
import os
import sys

# This file lives at <repo>/qa/lib/preprod_env.py, so the repo root is three levels up.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENV_PREPROD = os.path.join(REPO_ROOT, ".env.preprod")

# The resolved config MUST contain these markers or the tools refuse to run.
_REQUIRED_DB_SUBSTR = "health_insurance_news_preprod"
_REQUIRED_HEALTHCHECK_WEBHOOK_ID = "1583027119309455372"  # PreProduction / p-system webhook

# Pipeline tables the db tools report on / clear. Excludes `conversations` (analyst).
PIPELINE_TABLES = ["articles", "triage_results", "briefings", "scrape_runs"]

# Make the repo's packages (agent, db, config, scheduler) importable when run as a script.
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def load_preprod_env(require_discord=True):
    """Load preprod config; exit hard unless it really points at preprod.

    require_discord: also require the preprod p-system webhook (DB-only tools pass False).
    Returns the resolved DATABASE_URL.
    """
    from dotenv import load_dotenv

    if not os.path.exists(ENV_PREPROD):
        sys.exit(f"ERROR: {ENV_PREPROD} not found. Copy .env.preprod.example to .env.preprod "
                 "and fill in the preprod values before running.")

    # Preprod values win; real API keys (ANTHROPIC/JINA) fall through from .env without override.
    load_dotenv(ENV_PREPROD, override=True)
    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=False)

    db = os.environ.get("DATABASE_URL", "")
    if _REQUIRED_DB_SUBSTR not in db:
        sys.exit("REFUSING TO RUN: DATABASE_URL is not the preprod database "
                 f"(must contain '{_REQUIRED_DB_SUBSTR}'). Got: {db!r}")
    if require_discord:
        hc = os.environ.get("DISCORD_HEALTH_CHECK_WEBHOOK_URL", "")
        if _REQUIRED_HEALTHCHECK_WEBHOOK_ID not in hc:
            sys.exit("REFUSING TO RUN: DISCORD_HEALTH_CHECK_WEBHOOK_URL is not the preprod "
                     "p-system webhook. Check .env.preprod.")

    print(f"[preprod] DB      -> {db.rsplit('@', 1)[-1]}")
    if require_discord:
        print("[preprod] Discord -> PreProduction channels (p-system / p-alerts / p-alerts-maybe / p-alerts-no)")
    return db
