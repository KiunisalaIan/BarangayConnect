"""flask --app app init-db | seed-demo"""
from datetime import date, timedelta

import click
from sqlalchemy import text

from . import models as m
from .extensions import db
from .models import AssistanceRequest as Req
from .models import Resource, User, utcnow
from .services import SYSTEM, apply_score, assign_account_id, assign_request_ref, audit, notify, temp_id

DEMO_PASSWORD = "demo1234"


SETUP_LOCK_ID = 727274  # arbitrary constant for pg_advisory_xact_lock


# Schema changes take strong table locks. On a live site they must never wait behind (or block)
# ordinary page queries, so they run only when something is missing, and give up quickly.
DDL_LOCK_TIMEOUT = "3s"
DDL_STATEMENT_TIMEOUT = "60s"


class SetupBusy(Exception):
    """Another server instance is applying schema changes right now."""


def schema_is_current(conn):
    """Read-only check, no locks beyond a plain read: every table and column the models define exists,
    the audit trigger is there and row level security is on. True means there is nothing to do."""
    if conn.dialect.name != "postgresql":
        return False
    have = {}
    for t, c in conn.execute(text("SELECT table_name, column_name FROM information_schema.columns "
                                  "WHERE table_schema = current_schema()")):
        have.setdefault(t, set()).add(c)
    for table in db.metadata.sorted_tables:
        if not {c.name for c in table.columns} <= have.get(table.name, set()):
            return False
    if not conn.execute(text("SELECT 1 FROM pg_trigger WHERE tgname = 'audit_logs_append_only'")).first():
        return False
    rls = conn.execute(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname = current_schema() AND c.relrowsecurity AND c.relname = ANY(:t)"),
                       {"t": list(m.RLS_TABLES)}).scalar()
    return rls == len(m.RLS_TABLES)


def init_schema(wait=True):
    """Idempotent: creates missing tables and columns, the audit trigger, and row level security.

    Does nothing (and takes no table locks) when the schema is already current. Otherwise it runs in one
    transaction under a transaction-scoped advisory lock, which stays correct behind Supabase's
    transaction pooler. With wait=False (automatic setup on a live site) it does not queue: if another
    instance holds the setup lock it raises SetupBusy, and a table lock it can't get within
    DDL_LOCK_TIMEOUT aborts the attempt instead of stalling every page behind it.
    Returns True if it changed anything."""
    with db.engine.connect() as conn:
        current = schema_is_current(conn)
        conn.rollback()
    if current:
        return False
    with db.engine.begin() as conn:
        pg = conn.dialect.name == "postgresql"
        if pg:
            if not wait:
                conn.execute(text(f"SET LOCAL lock_timeout = '{DDL_LOCK_TIMEOUT}'"))
                conn.execute(text(f"SET LOCAL statement_timeout = '{DDL_STATEMENT_TIMEOUT}'"))
                if not conn.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": SETUP_LOCK_ID}).scalar():
                    raise SetupBusy("another instance is updating the database schema")
            else:
                conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SETUP_LOCK_ID})
        db.metadata.create_all(conn)
        if pg:
            conn.execute(text(m.SCHEMA_UPGRADES_SQL))
            conn.execute(text(m.AUDIT_TRIGGER_SQL))
            conn.execute(text(m.RLS_SQL))
    return True


def init_storage():
    from flask import current_app
    if current_app.config["STORAGE_BACKEND"] == "supabase":
        from .storage import get_storage
        created = get_storage().ensure_bucket()
        return f"Supabase bucket '{current_app.config['SUPABASE_BUCKET']}' " + ("created" if created else "already exists")
    return f"Storage backend: {current_app.config['STORAGE_BACKEND']}"


def setup(seed_demo=False, wait=True):
    """Everything a fresh deployment needs. Safe to run on every start: never deletes data."""
    changed = init_schema(wait=wait)
    msg = ["schema updated" if changed else "schema current", init_storage()]
    if seed_demo and not User.query.first():
        if db.engine.dialect.name == "postgresql":
            got = db.session.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": SETUP_LOCK_ID}).scalar()
            if not got:
                db.session.rollback()
                raise SetupBusy("another instance is loading demo data")
        if not User.query.first():
            seed()  # commits, which releases the lock
            msg.append("demo data loaded")
        else:
            db.session.commit()
    else:
        db.session.rollback()
    return "; ".join(msg)


def _user(role, name, **kw):
    u = User(account_id=temp_id(), role=role, full_name=name, status="verified", verified_at=utcnow(), is_demo=True, **kw)
    u.set_password(DEMO_PASSWORD)
    db.session.add(u)
    db.session.flush()
    assign_account_id(u)
    return u


def seed():
    """Demo data. Providers and their stock are marked simulated, as the proposal requires."""
    maria = _user(m.RESIDENT, "Maria Santos", email="maria@example.com", mobile="09170000001", purok=4,
                  address="Purok 4, Gusa, Cagayan de Oro")
    _user(m.ADMIN, "Tech Admin", email="admin@example.com")
    kag = _user(m.KAGAWAD, "Paolo Diaz", email="kagawad@example.com")
    sec = _user(m.SECRETARY, "Fe Aton", email="secretary@example.com")
    cap = _user(m.CAPTAIN, "Ramon Abella", email="captain@example.com")
    tre = _user(m.TREASURER, "Marie Abanes", email="treasurer@example.com")
    p1 = _user(m.PROVIDER, "Lingap Health Aid (simulated)", email="provider@example.com", org_type="Nonprofit",
               contact_person="Ana Cruz", coverage="All puroks", is_simulated=True)
    p2 = _user(m.PROVIDER, "Bayanihan School Drive (simulated)", email="provider2@example.com", org_type="Civic group",
               contact_person="Leo Tan", coverage="Puroks 1-10", is_simulated=True)
    jose = _user(m.RESIDENT, "Jose Ramirez", email="jose@example.com", mobile="09170000002", purok=12)
    liza = _user(m.RESIDENT, "Liza Mendoza", email="liza@example.com", mobile="09170000003", purok=7)

    stock = [
        Resource(name="Family food pack", category="relief", quantity_available=40, unit="packs", is_food=True,
                 expiry_date=date.today() + timedelta(days=180)),
        Resource(name="Blanket", category="relief", quantity_available=25, unit="pcs"),
        Resource(name="Hygiene kit", category="health", quantity_available=12, unit="kits"),
        Resource(name="School supply set", category="education", quantity_available=0, unit="sets"),
    ]
    listings = [
        Resource(provider_id=p1.id, name="Wheelchair, standard", category="health", quantity_available=3,
                 unit="pcs", coverage="All puroks", is_simulated=True,
                 delivery_date=date.today() + timedelta(days=3)),
        Resource(provider_id=p1.id, name="First-aid kit", category="health", quantity_available=30,
                 unit="kits", coverage="All puroks", is_simulated=True,
                 delivery_date=date.today() + timedelta(days=3)),
        Resource(provider_id=p2.id, name="School supply set (grade school)", category="education",
                 quantity_available=50, unit="sets", coverage="Puroks 1-10", is_simulated=True,
                 delivery_date=date.today() + timedelta(days=3)),
        Resource(provider_id=p2.id, name="Story books bundle", category="education", quantity_available=20,
                 unit="bundles", coverage="Puroks 1-10", is_simulated=True,
                 delivery_date=date.today() + timedelta(days=3)),
    ]
    db.session.add_all(stock + listings)
    db.session.flush()

    def mk(resident, days_ago, **kw):
        r = Req(ref=temp_id(), resident_id=resident.id, purok=resident.purok, **kw)
        r.created_at = utcnow() - timedelta(days=days_ago)
        db.session.add(r)
        db.session.flush()
        assign_request_ref(r)
        audit("Submitted request", r, f"{r.category_label}: {r.item_name} x{r.quantity}", actor=resident)
        return r

    # 1. New, waiting for kagawad
    mk(maria, 0, category="health", item_name="Wheelchair", quantity=1, unit="pcs", urgency="soon",
       explanation="My mother had a stroke and can no longer walk to the health station.", purok_clearance_no="P4-2026-118")

    # 2. Evaluated, waiting for captain
    r2 = mk(jose, 3, category="relief", item_name="Family food pack", quantity=2, unit="packs", urgency="urgent",
            explanation="House was flooded last week; we lost our food supply.", purok_clearance_no="P12-2026-044")
    r2.status, r2.kagawad_id, r2.clearance_verified, r2.intake_at = m.ST_EVALUATION, kag.id, True, utcnow() - timedelta(days=2)
    r2.interview_notes, r2.household_size, r2.vulnerability = "Visited home. Flood damage confirmed.", 6, "senior,child,no_income"
    audit("Completed intake", r2, "Purok clearance checked", actor=kag)
    r2.secretary_id, r2.severity, r2.evaluation_notes, r2.evaluated_at = sec.id, "high", "Documents complete.", utcnow() - timedelta(days=1)
    apply_score(r2)
    r2.status = m.ST_DECISION
    audit("Evaluated request", r2, "Complete. Severity high.", actor=sec)
    audit("Calculated advisory score", r2, f"Priority score {r2.score_total}/100", actor=SYSTEM)

    # 3. Approved for an outside provider, needs a match
    r3 = mk(liza, 6, category="education", item_name="School supply set", quantity=2, unit="sets", urgency="soon",
            explanation="Two children starting the new quarter without notebooks and pencils.", purok_clearance_no="P7-2026-310")
    r3.kagawad_id, r3.clearance_verified, r3.intake_at, r3.vulnerability = kag.id, True, utcnow() - timedelta(days=5), "solo_parent"
    r3.interview_notes = "Solo parent, two kids in grade 3 and 5."
    r3.secretary_id, r3.severity, r3.evaluation_notes, r3.evaluated_at = sec.id, "moderate", "OK.", utcnow() - timedelta(days=4)
    apply_score(r3)
    r3.decision, r3.decision_reason, r3.decided_by_id, r3.decided_at = "approved", "Eligible; barangay stock is empty.", cap.id, utcnow() - timedelta(days=3)
    r3.fulfillment_path, r3.status = m.PATH_PROVIDER, m.ST_MATCHING
    audit("Captain approved", r3, "Eligible; barangay stock is empty. · Path: provider", actor=cap)

    # 4. Completed from barangay stock
    r4 = mk(maria, 20, category="relief", item_name="Blanket", quantity=2, unit="pcs", urgency="urgent",
            explanation="Evacuated during heavy rain.", purok_clearance_no="P4-2026-090")
    r4.kagawad_id, r4.clearance_verified, r4.intake_at = kag.id, True, utcnow() - timedelta(days=19)
    r4.secretary_id, r4.severity, r4.evaluated_at = sec.id, "high", utcnow() - timedelta(days=18)
    apply_score(r4)
    r4.decision, r4.decision_reason, r4.decided_by_id, r4.decided_at = "approved", "Eligible relief need.", cap.id, utcnow() - timedelta(days=17)
    r4.fulfillment_path, r4.stock_resource_id, r4.stock_available = m.PATH_BARANGAY, stock[1].id, True
    r4.release_date = date.today() - timedelta(days=16)
    r4.quantity_supplied, r4.handed_over_by_id, r4.handed_over_at = 2, tre.id, utcnow() - timedelta(days=16)
    r4.status = m.ST_COMPLETED
    audit("Recorded handover", r4, "2 of 2 pcs supplied", actor=tre)
    notify(maria, "Assistance handed over", f"{r4.ref}: 2 of 2 pcs recorded as handed over.", f"/requests/{r4.ref}", "check")
    db.session.commit()


def create_admin(name, email, password, actor_note="command line"):
    if len(password) < 10:
        raise click.UsageError("Use at least 10 characters for an admin password.")
    u = User(account_id=temp_id(), role=m.ADMIN, full_name=name.strip(), email=email.strip().lower(),
             status="verified", verified_at=utcnow())
    u.set_password(password)
    db.session.add(u)
    db.session.flush()
    assign_account_id(u)
    audit("Created first admin", u, f"Bootstrap via {actor_note}", actor=u)
    db.session.commit()
    return u


def register(app):
    @app.cli.command("init-db")
    def init_db_cmd():
        """Create tables, the audit trigger, row level security, and the storage bucket."""
        click.echo("Database ready. " + setup())

    @app.cli.command("create-admin")
    @click.option("--name", prompt=True)
    @click.option("--email", prompt=True)
    @click.password_option()
    def create_admin_cmd(name, email, password):
        """Create a real administrator account from the command line."""
        init_schema()
        u = create_admin(name, email, password)
        click.echo(f"Created {u.account_id} for {u.full_name}.")

    @app.cli.command("seed-demo")
    @click.option("--reset", is_flag=True, help="Drop all tables first (destroys data).")
    def seed_cmd(reset):
        """Load demo accounts (password demo1234) and sample requests."""
        if reset:
            db.drop_all()
        init_schema()
        if User.query.first():
            click.echo("Database already has users; use --reset to start over.")
            return
        seed()
        for u in User.query.order_by(User.id):
            click.echo(f"{u.account_id:16} {u.role:10} {u.full_name}")
        click.echo(f"Password for every demo account: {DEMO_PASSWORD}")
