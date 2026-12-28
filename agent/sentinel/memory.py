"""Per-channel conversation memory for Sentinel (Neon).

A minimal, isolated store so Sentinel remembers across @mentions in a channel.
Deliberately separate from the Analyst's `conversations` table (Sentinel-only
scope); AGE-186 later unifies the two front doors onto one store. Connection
style matches agent/analyst/persistence.py (psycopg2 + DATABASE_URL).
"""
import os

import psycopg2
from psycopg2.extras import Json

# Cap stored per-channel history so it can't grow without bound (tool_result
# blocks are large). Trimming keeps the most recent messages (AGE-216).
CAP_MESSAGES = 40


def _conn():
    """Open a Neon connection. The schema is created by agent/sentinel/migrate.py,
    not here — no per-call DDL (AGE-216)."""
    return psycopg2.connect(os.environ["DATABASE_URL"])


def _is_user_prompt(m) -> bool:
    """A genuine user turn (role=user, plain-string content) — a safe point to
    start a trimmed window. Tool-result carriers are role=user with list content,
    so they're excluded, and the slice never splits a tool_use/tool_result pair."""
    return m.get("role") == "user" and isinstance(m.get("content"), str)


def _trim(messages: list, cap: int = CAP_MESSAGES) -> list:
    """Return at most `cap` trailing messages, starting at a clean user prompt so
    the slice is a valid Anthropic message sequence."""
    if len(messages) <= cap:
        return messages
    start = len(messages) - cap
    while start < len(messages) and not _is_user_prompt(messages[start]):
        start += 1
    if start >= len(messages):  # no boundary in the window → last user prompt
        prompts = [i for i, m in enumerate(messages) if _is_user_prompt(m)]
        start = prompts[-1] if prompts else 0
    return messages[start:]


def load(channel_id: str) -> list:
    """Return the stored message history for a channel, or [] if none yet."""
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute(
                "SELECT messages FROM sentinel_conversations WHERE channel_id = %s",
                (channel_id,),
            )
            row = cur.fetchone()
        return row[0] if row and isinstance(row[0], list) else []
    finally:
        db.close()


def save(channel_id: str, messages: list, message_id: str = "") -> None:
    """Upsert the per-channel history, trimmed to the cap. If `message_id` is
    given, record (channel_id, message_id) in `sentinel_turns` in the SAME
    transaction (AGE-229) — so a redelivery is detectable via has_turn() and a
    crash between the two writes can't leave a committed turn without its guard."""
    messages = _trim(messages)
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO sentinel_conversations (channel_id, messages, updated_at) "
                "VALUES (%s, %s, now()) "
                "ON CONFLICT (channel_id) DO UPDATE "
                "SET messages = EXCLUDED.messages, updated_at = now()",
                (channel_id, Json(messages)),
            )
            if message_id:
                cur.execute(
                    "INSERT INTO sentinel_turns (channel_id, message_id) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (channel_id, message_id),
                )
        db.commit()  # memory UPDATE + turn record commit together
    finally:
        db.close()


def has_turn(channel_id: str, message_id: str) -> bool:
    """True if this message's turn was already committed to memory (AGE-229)."""
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM sentinel_turns WHERE channel_id = %s AND message_id = %s",
                (channel_id, message_id),
            )
            return cur.fetchone() is not None
    finally:
        db.close()
