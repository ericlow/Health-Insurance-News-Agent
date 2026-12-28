"""Redelivery idempotency for Sentinel (AGE-226).

The relay is at-least-once (auto-reconnect replays the backlog), so the same
mention can arrive more than once. A message id is recorded as *done* ONLY after
its side-effects (reply + memory + watch) have committed. So a redelivery of a
done message is a no-op, but a redelivery after a FAILED first attempt still
processes — avoiding the claim-then-fail silent-drop (the AGE-208 lesson).

    if message_id and dedup.is_done(message_id):
        return   # redelivery of a completed message — no-op
    ...process...                 # may raise on LLM/DB failure -> not marked done
    dedup.mark_done(message_id)   # ONLY after success

Schema: migrations/0003_create_processed_events.sql. Contract: docs/sentinel.md §8.
"""
import os

import psycopg2


def _conn():
    return psycopg2.connect(os.environ["DATABASE_URL"])


def is_done(message_id: str) -> bool:
    """True if this message id was already SUCCESSFULLY processed (→ redelivery
    is a no-op). False if never seen OR a prior attempt failed (→ re-process)."""
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute("SELECT 1 FROM sentinel_processed_events WHERE message_id = %s", (message_id,))
            return cur.fetchone() is not None
    finally:
        db.close()


def mark_done(message_id: str, channel_id: str = "") -> None:
    """Record a message id as successfully processed. Call ONLY after the reply +
    memory side-effects have committed, so any failure before this leaves the
    event re-processable (no silent drop)."""
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO sentinel_processed_events (message_id, channel_id) "
                "VALUES (%s, %s) ON CONFLICT (message_id) DO NOTHING",
                (message_id, channel_id or None),
            )
        db.commit()
    finally:
        db.close()
