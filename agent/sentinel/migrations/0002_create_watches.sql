-- A watch is a standing request to monitor an event over ~60 days (AGE-220).
-- The scanner (AGE-221) reads active watches; alerting (AGE-222) and recall
-- (AGE-223) build on the same rows. Sentinel-only for now (agent_type).
CREATE TABLE IF NOT EXISTS watches (
    id           BIGSERIAL PRIMARY KEY,
    agent_type   TEXT NOT NULL DEFAULT 'sentinel',
    channel_id   TEXT NOT NULL,
    created_by   TEXT,
    subject      TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'active',  -- active | expired | snoozed
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS watches_active_idx
    ON watches (status, expires_at)
    WHERE status = 'active';
