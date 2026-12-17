-- BarangayConnect: API for the resident mobile app. Sign-in tokens, push devices (Firebase), notification settings.
--
-- The app applies the same changes by itself on its first request after a deploy (AUTO_SETUP, the default),
-- so running this by hand is only needed when AUTO_SETUP=0. Paste it into the Supabase SQL editor.
-- Every statement is safe to run more than once.

BEGIN;

-- Which resident setting governs the phone alert for each notification.
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS category varchar(20);

-- One row per resident; no row means every category on and quiet hours off.
CREATE TABLE IF NOT EXISTS notification_settings (
    user_id      integer PRIMARY KEY REFERENCES users (id),
    push_enabled boolean      NOT NULL DEFAULT true,
    muted        varchar(200) NOT NULL DEFAULT '',   -- comma-separated: request,decision,delivery,drives,account
    quiet_hours  boolean      NOT NULL DEFAULT false, -- no push 9 PM to 6 AM Manila time
    updated_at   timestamptz  NOT NULL DEFAULT now()
);

-- Phones with the resident app, registered for push through Firebase Cloud Messaging.
CREATE TABLE IF NOT EXISTS push_devices (
    id           SERIAL PRIMARY KEY,
    user_id      integer      NOT NULL REFERENCES users (id),
    token        text         NOT NULL UNIQUE,   -- FCM registration token
    platform     varchar(20),                    -- android | ios
    device       varchar(120),
    created_at   timestamptz  NOT NULL DEFAULT now(),
    last_seen_at timestamptz,
    last_sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_push_devices_user_id ON push_devices (user_id);

-- Mobile app sign-ins. Only a SHA-256 of each token is stored.
CREATE TABLE IF NOT EXISTS api_tokens (
    id           SERIAL PRIMARY KEY,
    user_id      integer     NOT NULL REFERENCES users (id),
    token_hash   varchar(64) NOT NULL UNIQUE,
    device       varchar(120),
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_api_tokens_user_id ON api_tokens (user_id);

-- Keep the new tables closed to Supabase's public REST API, like every other table.
ALTER TABLE notification_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE push_devices ENABLE ROW LEVEL SECURITY;
ALTER TABLE api_tokens ENABLE ROW LEVEL SECURITY;

COMMIT;
