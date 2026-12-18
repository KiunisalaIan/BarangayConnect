"""End-to-end workflow tests against a real Postgres database.

TEST_DATABASE_URL defaults to postgresql://bc:bc@localhost:5432/barangayconnect_test.
"""
import io
import os
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from bcapp import create_app
from bcapp import models as m
from bcapp.cli import init_schema, seed
from bcapp.config import normalize_db_url
from bcapp.extensions import db

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://bc:bc@localhost:5432/barangayconnect_test")


@pytest.fixture()
def app(tmp_path):
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False,
                      "SQLALCHEMY_DATABASE_URI": normalize_db_url(TEST_DB)})
    app.instance_path = str(tmp_path)

    # The test keeps one app context open for DB checks, so Flask reuses it (and its `g`)
    # for each request. Forget the cached user so each client is seen as itself.
    @app.before_request
    def _forget_cached_user():
        from flask import g
        g.pop("_login_user", None)

    with app.app_context():
        db.drop_all()
        init_schema()
        seed()
        yield app
        db.session.remove()
        db.drop_all()


def user(role, n=0):
    return m.User.query.filter_by(role=role).order_by(m.User.id).all()[n]


def login(app, u):
    c = app.test_client()
    r = c.post("/login", data={"account": u.account_id, "password": "demo1234"})
    assert r.status_code == 302, r.data
    return c


def act(c, ref, action, **data):
    return c.post(f"/requests/{ref}/act/{action}", data=data, follow_redirects=True)


def req(ref):
    db.session.expire_all()
    return m.AssistanceRequest.query.filter_by(ref=ref).one()


def test_every_page_renders_for_every_role(app):
    pages = {
        m.RESIDENT: ["/dashboard", "/requests/", "/requests/new", "/notifications", "/settings/notifications"],
        m.PROVIDER: ["/dashboard", "/resources/", "/resources/new", "/resources/matches", "/notifications"],
        m.KAGAWAD: ["/dashboard", "/requests/", "/requests/new", "/notifications", "/resources/verify"],
        m.SECRETARY: ["/dashboard", "/requests/", "/requests/new", "/admin/verification", "/reports/", "/reports/requests.csv"],
        m.CAPTAIN: ["/dashboard", "/requests/?status=open", "/reports/"],
        m.TREASURER: ["/dashboard", "/resources/", "/resources/new", "/reports/"],
        m.ADMIN: ["/admin/users", "/admin/users/new", "/admin/users/1", "/admin/verification", "/reports/?q=captain"],
    }
    refs = [r.ref for r in m.AssistanceRequest.query.all()]
    for role, urls in pages.items():
        c = login(app, user(role))
        if role != m.RESIDENT and role != m.PROVIDER:
            urls = urls + [f"/requests/{ref}" for ref in refs]
        for url in urls:
            r = c.get(url, follow_redirects=True)
            assert r.status_code == 200, (role, url, r.status_code)
    assert app.test_client().get("/login").status_code == 200
    assert app.test_client().get("/register?type=provider").status_code == 200


def test_full_path_a_flow(app):
    resident, kag, sec, cap, tre = (user(m.RESIDENT), user(m.KAGAWAD), user(m.SECRETARY),
                                    user(m.CAPTAIN), user(m.TREASURER))
    rc = login(app, resident)
    r = rc.post("/requests/new", data={
        "category": "relief", "item_name": "Family food pack", "quantity": 3, "unit": "packs",
        "urgency": "urgent", "explanation": "Fire destroyed our kitchen.", "purok_clearance_no": "P4-1",
        "confirm": "1", "clearance": (io.BytesIO(b"%PDF-1.4 test"), "clearance.pdf"),
    }, content_type="multipart/form-data")
    assert r.status_code == 200 and b"REQ-" in r.data
    new = m.AssistanceRequest.query.order_by(m.AssistanceRequest.id.desc()).first()
    ref = new.ref
    assert new.status == m.ST_SUBMITTED and len(new.attachments) == 1

    # The captain cannot jump the queue.
    cc = login(app, cap)
    act(cc, ref, "decide", decision="approved", reason="x", path="barangay")
    assert req(ref).status == m.ST_SUBMITTED

    kc = login(app, kag)
    act(kc, ref, "claim")
    assert req(ref).status == m.ST_INTAKE
    # Intake needs the clearance check.
    act(kc, ref, "intake", interview_notes="ok")
    assert req(ref).status == m.ST_INTAKE
    act(kc, ref, "intake", interview_notes="Visited.", clearance_ok="1", household_size=5, v_senior="1", v_child="1")
    assert req(ref).status == m.ST_EVALUATION and req(ref).vulnerability == "senior,child"

    sc = login(app, sec)
    act(sc, ref, "evaluate", result="forward", severity="high", evaluation_notes="Complete.")
    r_ = req(ref)
    assert r_.status == m.ST_DECISION
    assert (r_.score_urgency, r_.score_vulnerability, r_.score_severity) == (30, 10, 30)
    assert r_.score_total == 70  # waiting time 0 on day one

    # A reason is required.
    act(cc, ref, "decide", decision="approved", reason="", path="barangay")
    assert req(ref).status == m.ST_DECISION
    act(cc, ref, "decide", decision="approved", reason="Eligible.", path="barangay")
    assert req(ref).status == m.ST_STOCK_CHECK

    food = m.Resource.query.filter_by(name="Family food pack", provider_id=None).one()
    before = food.quantity_available
    tc = login(app, tre)
    act(tc, ref, "stock", available="yes", resource_id=food.id, release_date=str(date.today() + timedelta(days=2)))
    db.session.expire_all()
    assert req(ref).status == m.ST_SCHEDULED
    assert db.session.get(m.Resource, food.id).quantity_available == before - 3

    act(tc, ref, "handover", quantity_supplied=2, handover_notes="One pack short.")
    r_ = req(ref)
    assert r_.status == m.ST_COMPLETED and r_.shortfall == 1

    act(rc, ref, "acknowledge")
    assert req(ref).received_ack_at is not None
    titles = [n.title for n in m.Notification.query.filter_by(user_id=resident.id)]
    assert "Request approved" in titles and "Assistance handed over" in titles
    actions = [a.action for a in m.AuditLog.query.filter_by(entity_ref=ref).order_by(m.AuditLog.id)]
    assert actions[:2] == ["Submitted request", "Took request for intake"]
    assert "Captain approved" in actions and actions[-1] == "Resident acknowledged receipt"


def test_path_b_match_decline_then_accept(app):
    r3 = m.AssistanceRequest.query.filter_by(status=m.ST_MATCHING).one()
    sec, p2, p1 = user(m.SECRETARY), user(m.PROVIDER, 1), user(m.PROVIDER, 0)
    sc = login(app, sec)
    page = sc.get(f"/requests/{r3.ref}").data.decode()
    assert "Bayanihan School Drive" in page  # education listing is suggested
    listing = m.Resource.query.filter_by(provider_id=p2.id, name="School supply set (grade school)").one()
    act(sc, r3.ref, "propose", resource_id=listing.id)
    assert req(r3.ref).status == m.ST_MATCH_PROPOSED
    match = req(r3.ref).active_match

    # Another provider can't see it; the matched provider can't see the resident's name before accepting.
    assert login(app, p1).get(f"/resources/matches/{match.id}").status_code == 404
    pc = login(app, p2)
    assert "Liza Mendoza" not in pc.get(f"/resources/matches/{match.id}").data.decode()

    pc.post(f"/resources/matches/{match.id}/respond", data={"answer": "decline", "note": "Out this week"})
    assert req(r3.ref).status == m.ST_MATCHING
    # A provider who declined is not suggested again.
    assert "Bayanihan School Drive" not in sc.get(f"/requests/{r3.ref}").data.decode().split("Donor match history")[0]

    # Re-propose by hand is still allowed by staff choice? Not via suggestions; check accept on a new provider listing.
    other = m.Resource(provider_id=p1.id, name="School supply set", category="education", quantity_available=10,
                       unit="sets", coverage="All puroks", is_simulated=True)
    db.session.add(other)
    db.session.commit()
    act(sc, r3.ref, "propose", resource_id=other.id)
    match2 = req(r3.ref).active_match
    pc1 = login(app, p1)
    # Accepting needs the date the items will actually reach the barangay.
    pc1.post(f"/resources/matches/{match2.id}/respond", data={"answer": "accept"})
    assert req(r3.ref).status == m.ST_MATCH_PROPOSED
    delivery = date.today() + timedelta(days=2)
    pc1.post(f"/resources/matches/{match2.id}/respond", data={"answer": "accept", "delivery_date": delivery.isoformat()})
    assert req(r3.ref).active_match.delivery_date == delivery
    assert req(r3.ref).status == m.ST_MATCH_ACCEPTED
    assert "Liza Mendoza" in pc1.get(f"/resources/matches/{match2.id}").data.decode()
    pc1.post(f"/resources/matches/{match2.id}/handover", data={"quantity_supplied": 2})
    # The donor's report waits for a barangay official to verify it.
    assert req(r3.ref).status == m.ST_DELIVERY_CHECK
    assert db.session.get(m.Resource, other.id).quantity_available == 10
    act(sc, r3.ref, "verify_delivery", quantity_supplied=2)
    db.session.expire_all()
    assert req(r3.ref).status == m.ST_COMPLETED
    assert db.session.get(m.Resource, other.id).quantity_available == 8


def test_roles_are_fenced(app):
    r2 = m.AssistanceRequest.query.filter_by(status=m.ST_DECISION).one()
    maria, jose = user(m.RESIDENT, 0), user(m.RESIDENT, 1)
    # A resident cannot open someone else's request, or staff pages.
    mc = login(app, maria)
    assert mc.get(f"/requests/{r2.ref}").status_code == 403
    assert mc.get("/reports/").status_code == 403
    assert mc.get("/admin/users").status_code == 403
    # The admin cannot decide.
    ac = login(app, user(m.ADMIN))
    act(ac, r2.ref, "decide", decision="approved", reason="no", path="barangay")
    assert req(r2.ref).status == m.ST_DECISION
    # The secretary cannot decide either.
    act(login(app, user(m.SECRETARY)), r2.ref, "decide", decision="rejected", reason="no")
    assert req(r2.ref).status == m.ST_DECISION
    # Return sends it back with the reason kept in the audit log.
    act(login(app, user(m.CAPTAIN)), r2.ref, "decide", decision="returned", reason="Need photo of damage.", return_to="intake")
    assert req(r2.ref).status == m.ST_INTAKE
    assert m.AuditLog.query.filter_by(entity_ref=r2.ref, action="Captain returned").count() == 1
    # Evidence files are private to the request's people.
    att = m.Attachment(request_id=r2.id, kind="supporting", filename="a.pdf", storage_key="x/a.pdf", content_type="application/pdf")
    db.session.add(att)
    db.session.commit()
    assert mc.get(f"/files/{att.id}").status_code == 403
    assert login(app, jose).get(f"/files/{att.id}").status_code == 404  # allowed, file just isn't on disk


def test_audit_log_is_append_only(app):
    log = m.AuditLog.query.first()
    with pytest.raises(DBAPIError):
        with db.engine.begin() as conn:
            conn.execute(text("UPDATE audit_logs SET action='x' WHERE id=:i"), {"i": log.id})
    with pytest.raises(DBAPIError):
        with db.engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_logs WHERE id=:i"), {"i": log.id})
    log.action = "tamper"
    with pytest.raises(m.AuditLogImmutable):
        db.session.commit()
    db.session.rollback()


def test_staff_files_for_walk_in_and_duplicate_alert(app):
    kc = login(app, user(m.KAGAWAD))
    base = {"category": "health", "item_name": "Hygiene kit", "quantity": 1, "urgency": "soon",
            "explanation": "Needs it.", "purok_clearance_no": "P9-1", "confirm": "1"}
    r = kc.post("/requests/new", data={**base, "resident_mode": "walkin", "walkin_name": "Lola Pilar", "walkin_purok": 9})
    assert r.status_code == 200 and b"REQ-" in r.data
    lola = m.User.query.filter_by(full_name="Lola Pilar").one()
    assert lola.account_id.startswith("RES-") and lola.password_hash is None
    first = m.AssistanceRequest.query.filter_by(resident_id=lola.id).one()
    assert first.filed_by_id == user(m.KAGAWAD).id
    r = kc.post("/requests/new", data={**base, "resident_mode": "existing", "resident_id": lola.id})
    assert b"Possible duplicate" in r.data
    second = m.AssistanceRequest.query.filter_by(resident_id=lola.id).order_by(m.AssistanceRequest.id.desc()).first()
    assert second.duplicate_of_id == first.id


def test_registration_and_verification(app):
    c = app.test_client()
    r = c.post("/register", data={
        "type": "resident", "full_name": "Ana Lim", "purok": 3, "mobile": "0917", "address": "Purok 3",
        "email": "ana@example.org", "password": "longenough", "password2": "longenough", "consent": "1",
        "document": (io.BytesIO(b"\x89PNG fake"), "id.png"),
    }, content_type="multipart/form-data")
    assert r.status_code == 200 and b"pending verification" in r.data
    ana = m.User.query.filter_by(email="ana@example.org").one()
    assert ana.status == "pending"
    # Pending residents cannot file.
    ac = app.test_client()
    ac.post("/login", data={"account": ana.account_id, "password": "longenough"})
    assert ac.get("/requests/new").status_code == 302
    sc = login(app, user(m.SECRETARY))
    assert b"Ana Lim" in sc.get("/admin/verification").data
    sc.post(f"/admin/verification/{ana.id}", data={"decision": "verified"})
    db.session.expire_all()
    assert db.session.get(m.User, ana.id).status == "verified"
    assert ac.get("/requests/new").status_code == 200
    # The uploaded ID can be read back by staff through the app.
    att = m.Attachment.query.filter_by(user_id=ana.id).one()
    assert sc.get(f"/files/{att.id}").data == b"\x89PNG fake"
