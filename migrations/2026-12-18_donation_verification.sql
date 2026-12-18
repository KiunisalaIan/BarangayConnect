-- BarangayConnect: barangay officials verify donors' pledges and deliveries.
--
-- The app applies the same changes by itself on its first request after a deploy (AUTO_SETUP, the default),
-- so running this by hand is only needed when AUTO_SETUP=0. Paste it into the Supabase SQL editor.
-- Every statement is safe to run more than once.

BEGIN;

-- Donor listings (pledges): pending | verified | rejected. Existing listings count as verified.
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verification_status varchar(20) NOT NULL DEFAULT 'verified';
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verification_note text;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verified_by_id integer REFERENCES users (id);
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verified_at timestamptz;

-- Donor deliveries: what the donor reported, and the official who checked it.
-- New match status 'delivered' and request status 'delivery_check' need no schema change.
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reported_quantity integer;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reported_note text;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reported_at timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS verified_by_id integer REFERENCES users (id);
ALTER TABLE matches ADD COLUMN IF NOT EXISTS verified_at timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS verification_note text;

COMMIT;
