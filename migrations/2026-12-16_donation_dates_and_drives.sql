-- BarangayConnect: delivery/expiry dates on donations and purok-targeted donation drives.
--
-- The app applies the same changes by itself on its first request after a deploy (AUTO_SETUP, the default),
-- so running this by hand is only needed when AUTO_SETUP=0. Paste it into the Supabase SQL editor.
-- Every statement is safe to run more than once.

BEGIN;

-- Donor listings: when the pledged items actually reach the barangay, and an expiry date for food.
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_date date;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS is_food boolean NOT NULL DEFAULT false;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS expiry_date date;

-- Donor offers and accepted matches: the date the donor will deliver these units.
ALTER TABLE matches ADD COLUMN IF NOT EXISTS delivery_date date;

-- Donation drives announced by barangay officials for selected puroks.
CREATE TABLE IF NOT EXISTS donation_drives (
    id            SERIAL PRIMARY KEY,
    title         varchar(150) NOT NULL,
    category      varchar(20)  NOT NULL,          -- health | education | relief | other
    details       text         NOT NULL,
    puroks        varchar(150) NOT NULL DEFAULT 'All puroks',  -- "All puroks" or "Puroks 1, 4, 7"
    starts_on     date         NOT NULL,
    ends_on       date,
    status        varchar(20)  NOT NULL DEFAULT 'open',        -- open | closed
    created_by_id integer      NOT NULL REFERENCES users (id),
    created_at    timestamptz  NOT NULL DEFAULT now(),
    closed_at     timestamptz
);
CREATE INDEX IF NOT EXISTS ix_donation_drives_created_at ON donation_drives (created_at);

-- Keep the table closed to Supabase's public REST API, like every other table.
ALTER TABLE donation_drives ENABLE ROW LEVEL SECURITY;

COMMIT;
