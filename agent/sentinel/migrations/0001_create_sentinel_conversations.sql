-- Sentinel per-channel conversation memory.
-- Previously created by a self-migrating CREATE TABLE IF NOT EXISTS on every
-- call (agent/sentinel/memory.py); AGE-216 moves it to a deliberate migration.
CREATE TABLE IF NOT EXISTS sentinel_conversations (
    channel_id TEXT PRIMARY KEY,
    messages   JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
