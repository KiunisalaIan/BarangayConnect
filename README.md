# BarangayConnect

Web app for **Barangay Gusa** to take, review, approve and fulfill requests for **donated physical items**
(health supplies, school items, relief goods). No cash. Built with **Flask + Postgres (SQLAlchemy) + Bootstrap 5/Jinja**,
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

## Deploy on Vercel

1. Push this folder to a Git repository and import it in Vercel (it detects Flask from `app.py`).
2. Add Postgres: any managed Postgres works (Neon via the Vercel Marketplace, Supabase, etc.). Set `DATABASE_URL`;
   prefer the provider's **pooled** connection string. The app uses no connection pool on Vercel.
3. Add a **private** Vercel Blob store and connect it to the project. Set `STORAGE_BACKEND=blob`.
   Vercel functions have no persistent disk, so evidence files must go to Blob. Files are always streamed back
   through the app, which checks who may see them.
4. Set `SECRET_KEY` (long random string) and `SHOW_DEMO_ACCOUNTS=0` for a real pilot.
5. Create the tables once from your machine: `DATABASE_URL=... flask --app app init-db`
   (or `seed-demo` for a demo instance). Then create the first admin and staff accounts.

Static files live in `public/static` so Vercel's CDN serves them; Bootstrap and the fonts are bundled, so no outside CDN is needed.
Uploads are capped at 4 MB per request because Vercel limits request bodies to 4.5 MB.

## Code map

| Path | What it holds |
| --- | --- |
| `app.py` | Vercel/Flask entrypoint |
| `bcapp/models.py` | Tables, roles, statuses, audit trigger SQL |
| `bcapp/services.py` | Audit, notifications, IDs, scoring, donor ranking, duplicate alerts |
| `bcapp/views/requests.py` | Filing and every workflow action, with role and order checks |
| `bcapp/views/resources.py` | Provider listings, barangay stock, provider accept/decline/handover |
| `bcapp/views/admin.py`, `reports.py` | Accounts, verification, reports, CSV export, audit log |
| `bcapp/storage.py` | Local (dev) or private Vercel Blob storage |
| `bcapp/templates/` | Jinja pages translated from the prototype |
| `tests/test_flow.py` | Workflow, permission, audit and upload tests |

## Assumptions to confirm with the barangay

These were guesses; each is one setting or a few lines to change.

- **Who verifies new accounts**: the secretary (and admin).
- **Who proposes donor matches**: the secretary. **Who records handover**: kagawad, secretary, treasurer, or the accepting donor.
- **Score details**: 5 points per vulnerability factor (max 25), severity High/Moderate/Low = 30/18/8,
  urgency 30/18/8, waiting time 1 point per day (max 15). Score is frozen when the secretary forwards.
- **Donor ranking**: item-name fit 40, quantity 40, purok coverage 20; same category required; donors who declined are skipped.
- **Return paths**: the captain chooses to return to kagawad intake or secretary evaluation; the secretary returns to the kagawad.
- **Duplicate alert**: same resident with an open request in the same category, or a similar item within 30 days. It flags, never blocks.
- **Withdrawal**: residents (and kagawad/secretary) can withdraw before the captain's decision.
- **Account IDs**: `RES-YYYY-0001` for residents, `ORG-0001` donors, `BRG-0001` staff, `ADM-0001` admin.
- Schema is created with `create_all`; add Flask-Migrate (Alembic) before changing tables on a live database.
