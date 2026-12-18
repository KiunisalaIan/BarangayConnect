# BarangayConnect

Web app for **Barangay Gusa** to take, review, approve and fulfill requests for **donated physical items**
(health supplies, school items, relief goods, and other eligible items). No cash. Built with **Flask + Postgres (SQLAlchemy) + Bootstrap 5/Jinja**,
deployable on **Vercel**. The look follows the Figma Make prototype (teal palette, DM Sans / Manrope).

## The flow the app enforces

1. Resident files a request with purok clearance (or **kagawad/secretary files it for them**, including walk-ins with no account).
2. **Kagawad** takes it, checks the purok clearance, interviews, records vulnerability factors.
3. **Secretary** evaluates: forward (sets severity) or return to kagawad.
4. On forward the app computes the **advisory priority score** (urgency 30, vulnerability 25, severity 30, waiting 15).
5. **Captain** approves, rejects, or returns, with a **required reason**. Approval picks the path:
   - **Path A, barangay stock**: **treasurer** reserves stock and sets a release date, or schedules for when stock arrives.
   - **Path B, outside donor**: secretary picks from **ranked donor suggestions**; the **provider accepts or declines**.
6. Handover is recorded (amount supplied and any shortfall), the resident is notified and acknowledges receipt.
   On Path B the donor only *reports* the delivery; every barangay official is notified and one of them verifies
   what actually arrived (or sends it back with a reason) before the handover is recorded.

**Donation verification.** A donor's new pledge (or a bigger quantity, a changed item, or a resubmitted pledge) waits
as "Waiting for verification" and every official is notified. Any official (kagawad, secretary, captain, treasurer)
verifies it or sends it back with a reason on **Verify donations** (`/resources/verify`). A verified pledge moves to
**Deliveries to check**: when the items reach the barangay an official accepts what arrived (the quantity is corrected
to what was received) or sends the delivery back with a reason. Accepted items are added to **barangay stock**
(joining an item with the same name, category, unit and food expiry, or as a new item) and the treasurer is notified;
units already promised to a request through an open donor match stay with that match. Pledges that are pending or sent back are not
suggested, proposed, or offered.

Donor listings record what is pledged and the **delivery date** when it reaches the barangay; food items also carry an
**expiry date** (expired food is never suggested). Donors target one or more of the **18 puroks** with checkboxes.
Officials (kagawad, secretary, captain, treasurer) can **announce donation drives** for selected puroks: residents of
those puroks and all verified donors are notified. Staff can file only for residents the secretary has **verified**.

Every step writes to an **append-only audit log** (blocked from UPDATE/DELETE by the ORM and a Postgres trigger) and
sends **in-app notifications**. Roles: resident, provider, kagawad, secretary, captain, treasurer, admin.
The admin manages accounts but has no action on requests.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set DATABASE_URL to any Postgres
flask --app app seed-demo       # creates tables, trigger, and demo data
flask --app app run --debug     # http://127.0.0.1:5000
```

Demo accounts (password `demo1234`) are shown as shortcuts on the sign-in page. Turn them off in production
with `SHOW_DEMO_ACCOUNTS=0`. Demo donors and their listings are labeled **simulated**, as the proposal requires.

Tests run the whole workflow against a real Postgres database:

```bash
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/barangayconnect_test pytest
```

## Deploy: Supabase + GitHub + Vercel

1. **Supabase**: create a project (Singapore region is closest to Cagayan de Oro). In *Connect*, copy the
   **Transaction pooler** connection string (port 6543); serverless functions need the pooler. In *Project Settings >
   API Keys*, copy the project URL and a **secret key**.
2. **Vercel**: import this GitHub repository. Vercel detects Flask from `app.py`. Set the environment variables:
   - `DATABASE_URL`: the transaction pooler string, with your database password filled in
   - `SUPABASE_URL` and `SUPABASE_SECRET_KEY`: for the private `evidence` bucket that stores uploads
   - `SECRET_KEY`: a long random string
   - `SEED_DEMO=1` for a demo site with sample data, or `SHOW_DEMO_ACCOUNTS=0` for the real pilot
   Instead of typing the database and Supabase values, you can add Supabase from the Vercel Marketplace; the app also reads
   the `POSTGRES_URL` and `SUPABASE_URL`/`SUPABASE_SECRET_KEY` variables it sets.
3. **Deploy.** On its first request after each start, the app creates any missing tables, the audit-log trigger,
   row level security and the storage bucket (and demo data if `SEED_DEMO=1` and the database is empty). It never
   deletes data. Set `AUTO_SETUP=0` to turn this off; then run the SQL files in `migrations/` (oldest first) in the
   Supabase SQL editor after each update instead.
4. Set up real accounts for barangay personnel (next section).

## Accounts for barangay personnel

1. **First administrator.** In Vercel, add `SETUP_TOKEN` (any long random text, kept private) and redeploy. Open
   `/setup` on the site, enter the code, and create the administrator with their own password. The page closes itself
   once a real administrator exists; then delete `SETUP_TOKEN` from Vercel. (From a terminal with the database URL,
   `flask --app app create-admin` does the same.)
2. **Staff accounts.** As the administrator, go to *Users & access > New account* and choose the role: kagawad,
   secretary, captain, treasurer or another administrator. The app shows a **one-time temporary password** once; give it
   to the person with their `BRG-` account ID. At first sign-in they must choose their own password (at least 10
   characters for staff) before they can do anything else.
3. **Forgotten passwords.** Edit the account and tick *Issue a new temporary password*.
4. **Retire the demo.** Once real staff can sign in, press *Retire demo accounts* on the users page (only a real
   administrator can). Every demo account is disabled and simulated donor listings are hidden; requests and audit
   history stay on record. Then set `SHOW_DEMO_ACCOUNTS=0` and remove `SEED_DEMO` in Vercel.

Every sign-in, account change and password reset is written to the audit log. Administrators never see the passwords
people choose.

What the app does for Supabase:
- Strips query parameters psycopg can't read (such as `supa=base-pooler.x`), forces `sslmode=require`, and turns off
  prepared statements on the transaction pooler (Supavisor can't keep them between transactions).
- Opens no connection pool inside Vercel functions; the Supabase pooler does the pooling.
- Turns on **row level security with no policies** on every table, so Supabase's public REST API can't read them with
  the publishable key. The app's own database login owns the tables and is not affected.
- Stores evidence in a **private** Supabase Storage bucket through the server-side secret key; files are streamed back
  through the app after a permission check. Private Vercel Blob is still available with `STORAGE_BACKEND=blob`.

Static files live in `public/static` so Vercel's CDN serves them; Bootstrap and the fonts are bundled, so no outside CDN is needed.
Uploads are capped at 4 MB per request because Vercel limits request bodies to 4.5 MB.

Dependencies are listed only in `requirements.txt`. Don't add a `pyproject.toml`: Vercel installs dependencies from it
instead of `requirements.txt` when both exist.

## Resident mobile app (free options only)

Residents get push notifications on their phones in two free ways; no Apple Developer account or app store fee:

| Phone | How residents get it | Push through |
| --- | --- | --- |
| Android | The Flutter app in `mobile_app/` (APK built free on GitHub Actions, shared by link) | Firebase Cloud Messaging (free) |
| iPhone (iOS 16.4+) | The website: Safari → Share → **Add to Home Screen**, then turn on notifications | Standard web push (free) |

Both use the same account, theme, sign up, sign in and dashboard, and the same **Notification settings**: which
updates reach the phone (request progress, captain's decision, release and handover, donation drives, account) and
quiet hours (9 PM to 6 AM). The inbox always keeps every update. Pushes are sent after the database commit and only
to residents (`bcapp/push.py`). The Android app talks to the JSON API at `/api/v1` (`bcapp/views/api.py`).

Tradeoff on iPhone: no App Store app. Residents must add the site to the home screen once (the website shows them
how), and Apple only allows web push from there, on iOS 16.4 or later.

Setup:
- **Android push:** Firebase project (free) → add Android app `app.barangayconnect.resident` → put
  `google-services.json` in the GitHub secret `GOOGLE_SERVICES_JSON`; Firebase → Service accounts → *Generate new
  private key* → paste the JSON into the Vercel variable `FIREBASE_SERVICE_ACCOUNT`.
- **Android app download:** run the *Android app* workflow (Actions tab), download the APK, share it (e.g. Google
  Drive) and put the link in the Vercel variable `ANDROID_APP_URL`. Details in [mobile_app/README.md](mobile_app/README.md).
- **iPhone web push:** nothing to set up. The key pair is created on first use and stored in `app_settings`
  (or set `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY`). Changing keys means residents turn notifications on again.

## Code map

| Path | What it holds |
| --- | --- |
| `app.py` | Vercel/Flask entrypoint |
| `bcapp/models.py` | Tables, roles, statuses, audit trigger SQL |
| `bcapp/services.py` | Audit, notifications, IDs, scoring, donor ranking, duplicate alerts |
| `bcapp/views/requests.py` | Filing and every workflow action, with role and order checks |
| `bcapp/views/resources.py` | Provider listings, barangay stock, provider accept/decline/delivery report, donation verification |
| `bcapp/views/drives.py` | Donation drive announcements for selected puroks |
| `bcapp/views/api.py` | JSON API for the resident mobile app (token sign-in, residents only) |
| `bcapp/push.py`, `bcapp/views/settings.py` | Push notifications (Firebase for Android, web push for iPhone) and settings |
| `mobile_app/` | Flutter resident app for Android |
| `public/manifest.webmanifest`, `public/sw.js` | Lets iPhone residents add the website to the home screen and get web push |
| `migrations/` | SQL for each schema change, for running by hand in Supabase when `AUTO_SETUP=0` |
| `bcapp/views/admin.py`, `reports.py` | Accounts, verification, reports, CSV export, audit log |
| `bcapp/storage.py` | Local (dev), private Supabase Storage, or private Vercel Blob |
| `bcapp/templates/` | Jinja pages translated from the prototype |
| `tests/` | Workflow, permission, audit, upload and Supabase connection/storage tests |

## Assumptions to confirm with the barangay

These were guesses; each is one setting or a few lines to change.

- **Who verifies new accounts**: the secretary (and admin).
- **Who proposes donor matches**: the secretary. **Who records handover**: kagawad, secretary, treasurer; a donor's own report must be verified by any official (captain included).
- **Score details**: 5 points per vulnerability factor (max 25), severity High/Moderate/Low = 30/18/8,
  urgency 30/18/8, waiting time 1 point per day (max 15). Score is frozen when the secretary forwards.
- **Donor ranking**: item-name fit 40, quantity 40, purok coverage 20; same category required; donors who declined are skipped.
- **Return paths**: the captain chooses to return to kagawad intake or secretary evaluation; the secretary returns to the kagawad.
- **Duplicate alert**: same resident with an open request in the same category, or a similar item within 30 days. It flags, never blocks.
- **Withdrawal**: residents (and kagawad/secretary) can withdraw before the captain's decision.
- **Account IDs**: `RES-YYYY-0001` for residents, `ORG-0001` donors, `BRG-0001` staff, `ADM-0001` admin.
- **Food vs. non-food**: the donor marks the item type; only food asks for an expiry date.
- **Who announces drives**: any barangay official (kagawad, secretary, captain, treasurer).
- Schema is created with `create_all` plus idempotent `ALTER ... IF NOT EXISTS` upgrades on start; the same changes are
  kept as SQL in `migrations/`.
