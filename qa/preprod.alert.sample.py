#!/usr/bin/env python3
"""preprod.alert.sample — drive AGE-207 alert floor cases end-to-end in PREPROD.

Black-box QE harness. For a chosen case it SEEDS the DB with a controlled
scrape_run + article + triage_results (+ briefing for yes/uncertain), then calls
the REAL production path — agent.discord.send_alerts / send_no_alerts — which
derives the channel from the preprod webhook and bot-posts the formatted message.

So QE drives each tag case deterministically (no live source, no LLM) and then:
  - reads the posted message OBJECT via Discord GET /channels/{id}/messages
    (masked link, flags:4 / no embeds, tag chips, no dividers/URL line), and
  - reads the seeded briefings row to confirm who/impact are STORED though absent
    from the message.

Routing is env-correct automatically: preprod .env.preprod webhooks → preprod
channels. As defense-in-depth the derived channel is checked against the known
PROD channel ids and the tool refuses if it ever resolves to one.

Each run uses a fresh unique article URL, so repeated runs don't collide on the
articles.url unique constraint. Run qa/preprod.db.truncate.py to tidy up after.

Usage:
    python qa/preprod.alert.sample.py --all            # seed+send every floor case
    python qa/preprod.alert.sample.py --case ca-tpa
    python qa/preprod.alert.sample.py --case unparseable
"""
import argparse
import sys
from datetime import datetime, timezone

from lib.preprod_env import load_preprod_env

# Known PRODUCTION alert channels — this tool must NEVER post here (AGE-207 QE safety stop).
_PROD_CHANNELS = {
    "1524596549374443571",  # HealthNewsAlert (yes)
    "1525372468502593658",  # HealthNewsAlert-Maybe (uncertain)
    "1526751991223681157",  # HealthNewsAlert-no (no)
}

# name: (verdict, scope, reason, title, summary, why, who, impact)
_CASES = {
    "ca-tpa": (
        "yes", "CA", "8. TPA switch at a large CA purchaser",
        "CalPERS signals intent to switch its TPA away from Anthem",
        "CalPERS issued soft RFP language signaling it may move its self-funded claims "
        "administration away from Anthem. The contract covers roughly 1.5M members.",
        "A CalPERS TPA change would be one of the largest book-of-business shifts in CA. "
        "It would reshape provider-network leverage across the state.",
        "CalPERS (purchaser) · Anthem (TPA)", "~1.5M members; multi-year contract",
    ),
    "national-aca": (
        "uncertain", "national", "1. ACA related federal marketplace change",
        "Federal rule narrows ACA marketplace subsidy eligibility",
        "A new federal rule tightens who qualifies for ACA marketplace subsidies starting "
        "next plan year. CMS estimates several million enrollees affected nationwide.",
        "Subsidy changes ripple into every state marketplace and carrier mix. Plans will "
        "reprice and some members may drop coverage.",
        "CMS (regulator)", "Several million marketplace enrollees",
    ),
    "unparseable": (
        "uncertain", "CA", "no leading number — should yield the tier tag only",
        "CA regulator issues guidance with an unmapped triage reason",
        "A California regulator issued guidance whose triage reason has no leading rule "
        "number. This case exercises the tier-only tag path.",
        "The alert should show exactly one chip, Tier 1, because no signal tag can be "
        "derived. This verifies the unparseable-reason floor case.",
        "DMHC (regulator)", "Statewide guidance",
    ),
    "no": (
        "no", "national", "A. earnings report with no relationship change",
        "Anthem reports Q3 earnings beat",
        "Anthem reported a Q3 earnings beat driven by cost controls.",
        None,  # why — unused for the rejected path (no briefing), but keep the 8-tuple arity
        "Anthem (insurer)", "Q3 results",
    ),
    # Isolates the tier-tag word-boundary fix (AGE-207 Reviewer): the scope contains the
    # words 'coverage' (CO) and 'statewide' (WI) — pre-fix those substrings emitted a bogus
    # tier chip. reason is parseable (5 -> Network change). Expected post-fix: EXACTLY ONE
    # chip 'Network change', NO tier chip.
    "messy-scope": (
        "uncertain", "statewide coverage expansion", "5. network change",
        "State expands a statewide coverage requirement affecting network adequacy",
        "A state regulator expanded a coverage requirement that reshapes network-adequacy "
        "rules for all plans. The change takes effect next plan year.",
        "This drives the tier-tag fix end-to-end: the messy scope must not produce a tier "
        "chip, so the alert should carry only the signal tag.",
        "State regulator", "Statewide",
    ),
}

_WEBHOOK_ENV = {
    "yes": "DISCORD_WEBHOOK_URL",
    "uncertain": "DISCORD_UNCERTAIN_WEBHOOK_URL",
    "no": "DISCORD_NO_WEBHOOK_URL",
}


def _seed_and_send(case_name, verdict, scope, reason, title, summary, why, who, impact):
    import os
    from agent import discord as D
    from db.connection import get_connection, release_connection

    # Safety: confirm this verdict's webhook resolves to a PREPROD channel, never prod.
    channel_id = D._channel_id_for_webhook(os.environ[_WEBHOOK_ENV[verdict]])
    if channel_id in _PROD_CHANNELS:
        sys.exit(f"SAFETY STOP: {_WEBHOOK_ENV[verdict]} resolved to PROD channel {channel_id}. "
                 "Run with .env.preprod so the webhooks point at preprod.")

    now = datetime.now(timezone.utc)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO scrape_runs (source, started_at, status, articles_found, articles_new) "
                "VALUES (%s, %s, 'completed', 1, 1) RETURNING id",
                (f"age207-sample:{case_name}", now),
            )
            run_id = cur.fetchone()[0]
            # Unique URL per run so repeated samples don't collide on articles.url.
            url = f"https://www.example.com/age207/{case_name}?run={run_id}"
            cur.execute(
                "INSERT INTO articles (url, title, source, scrape_run_id, first_seen_at) "
                "VALUES (%s, %s, 'age207-sample', %s, %s) RETURNING id",
                (url, title, run_id, now),
            )
            article_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO triage_results "
                "(article_id, scrape_run_id, article_flag, article_scope, article_reason, "
                " article_confidence, article_summary, model, triaged_at) "
                "VALUES (%s, %s, %s, %s, %s, 4, %s, 'age207-sample', %s) RETURNING id",
                (article_id, run_id, verdict, scope, reason, summary or title, now),
            )
            triage_result_id = cur.fetchone()[0]
            if verdict != "no":
                cur.execute(
                    "INSERT INTO briefings "
                    "(article_id, triage_result_id, scrape_run_id, what_happened, who, impact, "
                    " why_it_matters, model) VALUES (%s, %s, %s, %s, %s, %s, %s, 'age207-sample')",
                    (article_id, triage_result_id, run_id, summary, who, impact, why),
                )
        conn.commit()
    finally:
        release_connection(conn)

    # Trigger the REAL production send path (derive channel from webhook → bot-post → mark sent).
    if verdict == "no":
        sent = D.send_no_alerts(run_id=run_id)
    else:
        sent = D.send_alerts(run_id=run_id)

    print(f"[{case_name}] verdict={verdict} scope={scope!r} reason={reason!r}")
    print(f"           run_id={run_id} article_id={article_id} channel={channel_id} sent={sent}")
    if verdict == "no":
        print(f"           -> rejected path: triage_results row drives the message; "
              f"no briefing is written (article_id={article_id}).")
    else:
        print(f"           -> read the posted message object in that preprod channel; "
              f"briefings row carries who/impact (article_id={article_id}).")


def main():
    ap = argparse.ArgumentParser(description="Seed + send AGE-207 alert floor cases in preprod.")
    ap.add_argument("--case", choices=list(_CASES), help="one floor case")
    ap.add_argument("--all", action="store_true", help="every floor case")
    args = ap.parse_args()
    if not (args.case or args.all):
        ap.error("provide --case <name> or --all")

    load_preprod_env()  # guard: must be preprod; bot token falls through from .env
    import os
    if not os.environ.get("DISCORD_BOT_TOKEN"):
        sys.exit("DISCORD_BOT_TOKEN is not set (needed to bot-post; it falls through from .env).")

    names = list(_CASES) if args.all else [args.case]
    for name in names:
        _seed_and_send(name, *_CASES[name])


if __name__ == "__main__":
    main()
