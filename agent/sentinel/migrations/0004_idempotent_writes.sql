-- AGE-229: per-message_id idempotency for the partial-failure path (side-effects
-- commit, then the reply POST fails -> redelivery must not double them). Keyed on
-- message_id so it's order- AND crash-independent (not a single latest slot).

-- Watch: idempotent per message id at the row level.
ALTER TABLE watches ADD COLUMN IF NOT EXISTS message_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS watches_channel_message_uniq
    ON watches (channel_id, message_id) WHERE message_id IS NOT NULL;

-- Memory: the turn lives in a JSONB array, so it can't take a row-unique guard.
-- This records that a (channel, message) turn was committed; checked before
-- append, and written in the SAME transaction as the memory UPDATE (so a crash
-- between them can't leave a committed turn without its guard).
CREATE TABLE IF NOT EXISTS sentinel_turns (
    channel_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (channel_id, message_id)
);
