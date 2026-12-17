#!/usr/bin/env python3
"""Black-box verification tool for the KFF Discord health-check message (PR #75).

Exercises the real production code path — agent.discord.post_health_check driven by
agent.kff_monitor.STATE_LINK_GROUPS — and prints the exact message string that would
be sent to Discord. No database, scrape, or deploy required.

By default it does NOT hit Discord: it captures the outbound payload and prints it,
so you can read the rendered header and cross-check every link. Pass --post to also
send it to a real channel (set DISCORD_HEALTH_CHECK_WEBHOOK_URL to a TEST channel first).

Run from the branch worktree with the project venv:

    DATABASE_URL=postgresql://localhost/x \\
      /Users/eric/projects/Health-Insurance-News-Agent/.venv/bin/python3 \\
      qa/verify_kff_health_check.py

    # optional: actually post to a test Discord channel
    DISCORD_HEALTH_CHECK_WEBHOOK_URL=<test-webhook> ... qa/verify_kff_health_check.py --post

What to verify against the contract (expected behaviour):
  1. Header lists all 7 states: CA, NV, CO, MO, WI, NY, NJ.
  2. Each state shows BOTH a web and a feed link: "CA web/feed, NV web/feed, ...".
  3. CA 'web'  -> https://kffhealthnews.org/state/california/        (the California tag page,
     NOT the KFF home page — this was the original bug).
  4. CA 'feed' -> https://kffhealthnews.org/state/california/feed/   (the RSS feed).
  5. Every web link opens a KFF state tag page (HTTP 200); every feed link opens that
     state's RSS feed (HTTP 200).
"""
import argparse
import os
import sys
from unittest.mock import patch

# Ensure the branch source is importable when run from qa/.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# config.py reads these at import time; set harmless defaults for a dry run.
os.environ.setdefault("DATABASE_URL", "postgresql://localhost/unused")

from agent.discord import post_health_check  # noqa: E402
from agent.kff_monitor import STATE_LINK_GROUPS  # noqa: E402

# A couple of representative "new article" rows (title, url, verdict).
SAMPLE_ARTICLES = [
    ("Anthem and a California hospital system reach new network deal",
     "https://kffhealthnews.org/news/article/example-ca", "yes"),
    ("Nevada Medicaid managed-care contract shakeup",
     "https://kffhealthnews.org/news/article/example-nv", "uncertain"),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--post", action="store_true",
                    help="actually POST to DISCORD_HEALTH_CHECK_WEBHOOK_URL (use a test channel)")
    ap.add_argument("--zero", action="store_true",
                    help="render the zero-new-articles case instead of the sample articles")
    args = ap.parse_args()

    articles = [] if args.zero else SAMPLE_ARTICLES

    # Capture the exact content string that post_health_check would send.
    captured = {}

    def _fake_post(url, json=None, timeout=None, **kwargs):
        captured["url"] = url
        captured["content"] = (json or {}).get("content", "")

        class _Resp:
            status_code = 204

            def raise_for_status(self):
                return None

        return _Resp()

    with patch.dict(os.environ, {"DISCORD_HEALTH_CHECK_WEBHOOK_URL": "https://example.test/webhook"}), \
            patch("agent.discord.requests.post", side_effect=_fake_post):
        post_health_check("KFF Health News", articles, link_groups=STATE_LINK_GROUPS)

    content = captured.get("content", "")
    print("=" * 72)
    print("RENDERED KFF HEALTH-CHECK MESSAGE (exact Discord `content`):")
    print("=" * 72)
    print(content)
    print("=" * 72)

    header = content.splitlines()[0] if content else ""
    states = ["CA", "NV", "CO", "MO", "WI", "NY", "NJ"]
    print("\nQuick checks:")
    print(f"  all 7 states present : {all(s in header for s in states)}")
    print(f"  has web links        : {header.count('[web](')} (expect 7)")
    print(f"  has feed links       : {header.count('[feed](')} (expect 7)")
    ca_web_ok = "[web](https://kffhealthnews.org/state/california/)" in header
    ca_feed_ok = "[feed](https://kffhealthnews.org/state/california/feed/)" in header
    print(f"  CA web -> tag page   : {ca_web_ok}")
    print(f"  CA feed -> RSS       : {ca_feed_ok}")
    print("\nEvery (state, web, feed) target to spot-check in a browser / curl:")
    for code, sublinks in STATE_LINK_GROUPS:
        urls = {text: url for text, url in sublinks}
        print(f"  {code}: web={urls.get('web')}  feed={urls.get('feed')}")

    if args.post:
        webhook = os.environ.get("DISCORD_HEALTH_CHECK_WEBHOOK_URL")
        if not webhook:
            print("\n--post given but DISCORD_HEALTH_CHECK_WEBHOOK_URL is not set; nothing sent.")
            return 1
        print(f"\nPosting to {webhook[:40]}... (real Discord send)")
        post_health_check("KFF Health News", articles, link_groups=STATE_LINK_GROUPS)
        print("Posted. Check the Discord health-check channel.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
