-- BarangayConnect: resident mobile app (phone alerts and notification settings).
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
    quiet_hours  boolean      NOT NULL DEFAULT false, -- no phone alerts 9 PM to 6 AM Manila time
    updated_at   timestamptz  NOT NULL DEFAULT now()
);

-- Phones and browsers that accepted web push.
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id           SERIAL PRIMARY KEY,
    user_id      integer      NOT NULL REFERENCES users (id),
    endpoint     text         NOT NULL UNIQUE,
    p256dh       varchar(200) NOT NULL,
    auth         varchar(100) NOT NULL,
    device       varchar(120),
    created_at   timestamptz  NOT NULL DEFAULT now(),
    last_sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_push_subscriptions_user_id ON push_subscriptions (user_id);

-- Values the app makes for itself (the web push key pair when VAPID_* env vars are not set).
CREATE TABLE IF NOT EXISTS app_settings (
    key   varchar(60) PRIMARY KEY,
    value text        NOT NULL
);

-- Keep the new tables closed to Supabase's public REST API, like every other table.
ALTER TABLE notification_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE push_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_settings ENABLE ROW LEVEL SECURITY;

COMMIT;
