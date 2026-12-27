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
