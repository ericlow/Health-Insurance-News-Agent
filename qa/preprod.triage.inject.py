#!/usr/bin/env python3
"""preprod.triage.inject — exercise the REAL run_triage against preprod with an injected
Haiku outcome, to black-box the AGE-208 call-failure-vs-content-'no' distinction.

Seeds an article in preprod, runs agent.triage.run_triage with ONLY the Anthropic call
stubbed to the chosen outcome, then runs the real send path. run_triage /
_call_haiku_article / _insert_triage_result / send_no_alerts all execute for real against
preprod, so QE asserts from the DB + the -no channel:

  --mode call-fail    : the LLM call RAISES        -> row flag='no', reason='triage_error',
                        posts to the -no channel (visible, NOT silently dropped)   [PM #6]
  --mode uncertain    : canned response flag=uncertain -> row flag='no', reason != 'triage_error'
  --mode invalid      : canned response flag=<garbage> -> row flag='no', reason != 'triage_error'
  --mode unparseable  : canned non-JSON response       -> row flag='no', reason != 'triage_error'  [PM #7]
  --mode yes          : canned response flag=yes        -> row flag='yes' (classifier sanity)

The discriminator QE verifies: a CALL-failure 'no' carries reason='triage_error'; a
content 'no' does not. Only the Anthropic network call is faked; no real LLM cost.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from lib.preprod_env import load_preprod_env

_CANNED = {
    "uncertain": json.dumps({"flag": "uncertain", "confidence": 3, "summary": "Borderline.",
                             "scope": "CA", "reason": "5. network change"}),
    "invalid": json.dumps({"flag": "banana", "confidence": 3, "summary": "Weird.",
                           "scope": "CA", "reason": "5. network change"}),
    "unparseable": "this is not json at all",
    "yes": json.dumps({"flag": "yes", "confidence": 5, "summary": "A real deal.",
                       "scope": "CA", "reason": "4. M&A"}),
}
# mode -> (expected flag, reason must-equal-triage_error?)
_EXPECT = {
    "call-fail": ("no", True),
    "uncertain": ("no", False),
    "invalid": ("no", False),
    "unparseable": ("no", False),
    "yes": ("yes", False),
}


def main():
    ap = argparse.ArgumentParser(description="Run real run_triage in preprod with an injected Haiku outcome.")
    ap.add_argument("--mode", required=True, choices=list(_EXPECT))
    args = ap.parse_args()

    load_preprod_env()  # DB + Discord point at preprod; bot token/API key fall through from .env
    import os
    from db.connection import get_connection, release_connection
    from agent import triage
    from agent import discord as D
    from agent.triage import TRIAGE_ERROR_REASON

    now = datetime.now(timezone.utc)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO scrape_runs (source, started_at, status, articles_found, articles_new) "
                        "VALUES (%s, %s, 'completed', 1, 1) RETURNING id", (f"age208-inject:{args.mode}", now))
            run_id = cur.fetchone()[0]
            url = f"https://www.example.com/age208-inject/{args.mode}?run={run_id}"
            cur.execute("INSERT INTO articles (url, title, source, scrape_run_id, first_seen_at) "
                        "VALUES (%s, %s, 'age208-inject', %s, %s) RETURNING id",
                        (url, f"AGE-208 inject {args.mode}", run_id, now))
            aid = cur.fetchone()[0]
        conn.commit()
    finally:
        release_connection(conn)

    # Stub ONLY the Anthropic call; everything else in run_triage runs for real.
    fake = MagicMock()
    if args.mode == "call-fail":
        fake.messages.create.side_effect = Exception("injected triage call failure")
    else:
        fake.messages.create.return_value.content = [MagicMock(text=_CANNED[args.mode])]

    with patch("agent.triage.anthropic.Anthropic", return_value=fake):
        flagged = triage.run_triage([aid], run_id)

    # Run the real send path so the -no post (or yes) actually happens.
    no_sent = D.send_no_alerts(run_id=run_id)

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT article_flag, article_reason FROM triage_results WHERE article_id=%s", (aid,))
            row = cur.fetchone()
    finally:
        release_connection(conn)

    flag, reason = (row if row else (None, None))
    exp_flag, must_be_marker = _EXPECT[args.mode]
    marker = (reason == TRIAGE_ERROR_REASON)
    ok = (row is not None) and (flag == exp_flag) and (marker == must_be_marker)

    print(f"[{args.mode}] article_id={aid} run_id={run_id}")
    print(f"  triage_results: flag={flag!r} reason={reason!r}  (expected flag={exp_flag!r}, "
          f"reason{'==' if must_be_marker else '!='}'triage_error')")
    print(f"  marker present (triage_error): {marker}")
    print(f"  flagged_for_briefing={flagged}  send_no_alerts posted={no_sent} to the -no channel")
    print(f"  {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
