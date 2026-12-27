"""Per-channel conversation memory for Sentinel (Neon).

A minimal, isolated store so Sentinel remembers across @mentions in a channel.
Deliberately separate from the Analyst's `conversations` table (Sentinel-only
scope); AGE-186 later unifies the two front doors onto one store. Connection
style matches agent/analyst/persistence.py (psycopg2 + DATABASE_URL).
"""
import os

import psycopg2
from psycopg2.extras import Json

_DDL = """
CREATE TABLE IF NOT EXISTS sentinel_conversations (
    channel_id TEXT PRIMARY KEY,
    messages   JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


def _conn():
    """Open a Neon connection and ensure the table exists (self-migrating POC)."""
    db = psycopg2.connect(os.environ["DATABASE_URL"])
    with db.cursor() as cur:
        cur.execute(_DDL)
    db.commit()
    return db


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


def save(channel_id: str, messages: list) -> None:
    """Upsert the full message history for a channel."""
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
        db.commit()
    finally:
        db.close()
