-- Idempotency / redelivery dedup (QE-flagged). The Gateway is at-least-once and
-- auto-reconnect (AGE-182) replays the backlog, so the same mention can arrive
-- more than once.
--
-- A row here means a message id was SUCCESSFULLY processed (reply + memory +
-- watch committed). It is written ONLY after those side-effects succeed — never
-- before. So:
--   * redelivery of a done message  -> row present -> no-op (idempotent)
--   * redelivery after a FAILED first attempt -> no row -> re-processes (no
--     silent drop; the retry recovers it)
-- This avoids the claim-then-fail silent-drop (the AGE-208 lesson). See
-- docs/sentinel.md §8.
CREATE TABLE IF NOT EXISTS sentinel_processed_events (
    message_id   TEXT PRIMARY KEY,
    channel_id   TEXT,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
