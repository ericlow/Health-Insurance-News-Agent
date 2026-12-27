"""Discord output for Sentinel — posts as the Sentinel bot identity.

The relay (Durable Object) already speaks as Sentinel. This lets the Lambda's
final answer speak as Sentinel too, instead of the Analyst's bot, so the whole
exchange is one consistent identity. Uses DISCORD_SENTINEL_TOKEN (not the
Analyst's DISCORD_BOT_TOKEN).
"""
import logging
import os

import requests

log = logging.getLogger()

DISCORD_API = "https://discord.com/api/v10"
SENTINEL_BOT_ID = "1586569688182300886"  # exclude Sentinel's own posts from ambient


def fetch_recent(channel_id: str, limit: int = 10) -> str:
    """Fetch recent channel messages as *ambient* context (AGE-219).

    Returns a short oldest-first transcript of other people's messages (excludes
    Sentinel's own posts and empty/ack messages). Read as Sentinel (needs the
    Message Content Intent, which is enabled). Best-effort: returns "" on any
    failure — ambient context is never worth failing the turn over. The caller
    uses this for the current turn only and does NOT persist it.
    """
    try:
        resp = requests.get(
            f"{DISCORD_API}/channels/{channel_id}/messages",
            headers={"Authorization": f"Bot {os.environ['DISCORD_SENTINEL_TOKEN']}"},
            params={"limit": limit},
            timeout=8,
        )
        msgs = resp.json()
        if not isinstance(msgs, list):
            return ""
        lines = []
        for m in reversed(msgs):  # oldest first
            if m.get("author", {}).get("id") == SENTINEL_BOT_ID:
                continue
            content = (m.get("content") or "").strip()
            if not content:
                continue
            author = m.get("author", {}).get("username", "someone")
            lines.append(f"- {author}: {content}")
        return "\n".join(lines)
    except Exception:
        log.exception("[sentinel] fetch_recent failed")
        return ""


def post(channel_id: str, text: str) -> None:
    """Post text to a channel as Sentinel, chunked to Discord's 2000-char limit."""
    for chunk in _split(text):
        if not chunk:
            continue
        try:
            requests.post(
                f"{DISCORD_API}/channels/{channel_id}/messages",
                headers={"Authorization": f"Bot {os.environ['DISCORD_SENTINEL_TOKEN']}"},
                json={"content": chunk, "flags": 4},
                timeout=10,
            )
        except Exception:
            log.exception("[sentinel] failed to post channel message")


def _split(text: str, limit: int = 2000) -> list[str]:
    if len(text) <= limit:
        return [text]
    return [text[i : i + limit] for i in range(0, len(text), limit)]
