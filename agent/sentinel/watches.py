"""Watch store for Sentinel (AGE-220).

A watch is a standing request to monitor an event for ~60 days. This module is
the store + the create flow the agent calls via the create_watch tool. The
scanner (AGE-221) and recall (AGE-223) read these rows. Schema lives in
migrations/0002_create_watches.sql (run via migrate.py, not here).
"""
import os

import psycopg2

WATCH_DAYS = 60


def _conn():
    return psycopg2.connect(os.environ["DATABASE_URL"])


def create(channel_id: str, subject: str, instructions: str = "", created_by: str = "", message_id: str = "") -> dict:
    """Create an active watch expiring in WATCH_DAYS. Idempotent per
    (channel_id, message_id) — a redelivery of the same mention does NOT create a
    second watch (AGE-229); it returns the existing one. Returns {id, subject,
    expires_at} for the agent to confirm back to the user."""
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO watches (channel_id, created_by, subject, instructions, message_id, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s)) "
                "ON CONFLICT (channel_id, message_id) WHERE message_id IS NOT NULL DO NOTHING "
                "RETURNING id, subject, expires_at",
                (channel_id, created_by or None, subject, instructions, message_id or None, WATCH_DAYS),
            )
            row = cur.fetchone()
            if row is None:
                # Redelivery: a watch for this message id already exists — return it.
                cur.execute(
                    "SELECT id, subject, expires_at FROM watches WHERE channel_id = %s AND message_id = %s",
                    (channel_id, message_id),
                )
                row = cur.fetchone()
        db.commit()
        wid, subj, expires = row
        return {"id": wid, "subject": subj, "expires_at": expires.date().isoformat()}
    finally:
        db.close()


def list_active(channel_id: str) -> list[dict]:
    """Active, unexpired watches for a channel (used by the scanner + recall)."""
    db = _conn()
    try:
        with db.cursor() as cur:
            cur.execute(
                "SELECT id, subject, instructions, expires_at FROM watches "
                "WHERE channel_id = %s AND status = 'active' AND expires_at > now() "
                "ORDER BY created_at DESC",
                (channel_id,),
            )
            rows = cur.fetchall()
        return [
            {"id": r[0], "subject": r[1], "instructions": r[2], "expires_at": r[3].date().isoformat()}
            for r in rows
        ]
    finally:
        db.close()
