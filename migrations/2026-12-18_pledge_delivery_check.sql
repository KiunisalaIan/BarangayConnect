-- BarangayConnect: second check on donor pledges, when the items reach the barangay.
-- resources.verification_status now also takes 'received' (delivery accepted) and 'returned' (delivery sent back).
--
-- The app applies the same changes by itself after a deploy (AUTO_SETUP, the default), so running this by
-- hand is only needed when AUTO_SETUP=0. Every statement is safe to run more than once.

BEGIN;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_note text;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_checked_by_id integer REFERENCES users (id);
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_checked_at timestamptz;
COMMIT;
