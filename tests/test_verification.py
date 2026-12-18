"""Barangay officials are told about donations and verify them: donor pledges and donor deliveries."""
from datetime import date, timedelta

from bcapp import dss
from bcapp import models as m
from bcapp.extensions import db

from .test_flow import act, app, login, req, user  # noqa: F401


def titles(u):
    return [n.title for n in m.Notification.query.filter_by(user_id=u.id)]


def test_new_pledge_waits_for_an_official(app):
    p1 = user(m.PROVIDER, 0)
    pc = login(app, p1)
    delivery = date.today() + timedelta(days=3)
    pc.post("/resources/new", data={"name": "Notebook bundle", "category": "education", "quantity_available": 40,
                                    "unit": "bundles", "item_kind": "nonfood", "delivery_date": delivery.isoformat()})
    res = m.Resource.query.filter_by(name="Notebook bundle").one()
    assert res.verification_status == "pending"
    # Every official is told.
    for role in m.VERIFIER_ROLES:
        assert "New donation to verify" in titles(user(role))
    # An unverified pledge is not suggested, can't be proposed and can't be offered.
    r3 = m.AssistanceRequest.query.filter_by(status=m.ST_MATCHING).one()
    assert res.id not in [e["resource"].id for e in dss.rank_donors(r3, limit=50)]
    sc = login(app, user(m.SECRETARY))
    act(sc, r3.ref, "propose", resource_id=res.id)
    assert req(r3.ref).status == m.ST_MATCHING
    pc.post(f"/resources/needs/{r3.id}/offer", data={"resource_id": res.id, "quantity": 1,
                                                    "delivery_date": delivery.isoformat()})
    assert not m.Match.query.filter_by(resource_id=res.id).count()

    # Residents and donors can't verify; a reason is needed to send it back.
    assert login(app, user(m.RESIDENT)).get("/resources/verify").status_code == 403
    assert pc.post(f"/resources/{res.id}/verify", data={"decision": "verify"}).status_code == 403
    tc = login(app, user(m.TREASURER))
    assert "Notebook bundle" in tc.get("/resources/verify").data.decode()
    tc.post(f"/resources/{res.id}/verify", data={"decision": "reject"})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "pending"
    tc.post(f"/resources/{res.id}/verify", data={"decision": "reject", "note": "Please confirm the delivery date"})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "rejected"
    assert "Donation not verified" in titles(p1)

    # Editing a rejected pledge resubmits it; an official verifies it, and it can be matched.
    pc.post(f"/resources/{res.id}/edit", data={"name": "Notebook bundle", "category": "education",
                                               "quantity_available": 40, "unit": "bundles", "item_kind": "nonfood",
                                               "delivery_date": delivery.isoformat(), "is_active": "1"})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "pending"
    login(app, user(m.CAPTAIN)).post(f"/resources/{res.id}/verify", data={"decision": "verify"})
    db.session.expire_all()
    res = db.session.get(m.Resource, res.id)
    assert res.verification_status == "verified" and res.verified_by_id == user(m.CAPTAIN).id
    assert "Pledge verified" in titles(p1)
    assert res.id in [e["resource"].id for e in dss.rank_donors(r3, limit=50)]
    actions = [a.action for a in m.AuditLog.query.filter_by(entity_ref=f"RSC-{res.id:04d}")]
    assert "Did not verify donation" in actions and "Verified donation" in actions

    # Lowering the quantity of a verified pledge needs no new check; raising it does.
    base = {"name": "Notebook bundle", "category": "education", "unit": "bundles", "item_kind": "nonfood",
            "delivery_date": delivery.isoformat(), "is_active": "1"}
    pc.post(f"/resources/{res.id}/edit", data={**base, "quantity_available": 30})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "verified"
    pc.post(f"/resources/{res.id}/edit", data={**base, "quantity_available": 60})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "pending"


def accepted_match(app):
    r3 = m.AssistanceRequest.query.filter_by(status=m.ST_MATCHING).one()
    p2 = user(m.PROVIDER, 1)
    listing = m.Resource.query.filter_by(provider_id=p2.id, name="School supply set (grade school)").one()
    sc = login(app, user(m.SECRETARY))
    act(sc, r3.ref, "propose", resource_id=listing.id)
    match = req(r3.ref).active_match
    pc = login(app, p2)
    pc.post(f"/resources/matches/{match.id}/respond",
            data={"answer": "accept", "delivery_date": (date.today() + timedelta(days=1)).isoformat()})
    assert req(r3.ref).status == m.ST_MATCH_ACCEPTED
    return r3, match, listing, pc, sc


def test_donor_delivery_is_verified_by_an_official(app):
    r3, match, listing, pc, sc = accepted_match(app)
    before = listing.quantity_available
    resident = r3.resident
    pc.post(f"/resources/matches/{match.id}/handover", data={"quantity_supplied": r3.quantity, "handover_notes": "At the hall"})
    assert req(r3.ref).status == m.ST_DELIVERY_CHECK
    assert "Assistance handed over" not in titles(resident)
    for role in m.VERIFIER_ROLES:
        assert "Donation delivered, please verify" in titles(user(role))
    assert r3.ref in sc.get("/resources/verify").data.decode()
    assert "Verify donation" in sc.get(f"/requests/{r3.ref}").data.decode()
    assert "Waiting for verification" in pc.get(f"/resources/matches/{match.id}").data.decode()

    # A resident can't verify; an official sends it back with a reason.
    act(login(app, resident), r3.ref, "verify_delivery", quantity_supplied=1)
    assert req(r3.ref).status == m.ST_DELIVERY_CHECK
    kc = login(app, user(m.KAGAWAD))
    act(kc, r3.ref, "dispute_delivery")
    assert req(r3.ref).status == m.ST_DELIVERY_CHECK
    act(kc, r3.ref, "dispute_delivery", reason="Nothing arrived at the hall yet")
    assert req(r3.ref).status == m.ST_MATCH_ACCEPTED
    assert "Delivery not verified" in titles(match.provider)
    assert "Nothing arrived at the hall yet" in pc.get(f"/resources/matches/{match.id}").data.decode()

    # The donor reports again; the official records what actually arrived.
    pc.post(f"/resources/matches/{match.id}/handover", data={"quantity_supplied": r3.quantity})
    act(kc, r3.ref, "verify_delivery", quantity_supplied=r3.quantity - 1, handover_notes="One set damaged")
    done = req(r3.ref)
    assert done.status == m.ST_COMPLETED and done.quantity_supplied == r3.quantity - 1
    am = done.matches[0]
    assert am.status == "handed_over" and am.verified_by_id == user(m.KAGAWAD).id and am.reported_quantity == r3.quantity
    db.session.expire_all()
    assert db.session.get(m.Resource, listing.id).quantity_available == before - (r3.quantity - 1)
    assert "Assistance handed over" in titles(resident)
    assert "Your donation was verified" in titles(match.provider)
    actions = [a.action for a in m.AuditLog.query.filter_by(entity_ref=r3.ref).order_by(m.AuditLog.id)]
    assert actions.count("Donor reported delivery") == 2 and "Could not verify donation" in actions
    assert actions[-2:] == ["Verified donation", "Recorded handover"]


def test_verified_pledge_goes_to_delivery_check(app):
    p1 = user(m.PROVIDER, 0)
    pc = login(app, p1)
    delivery = date.today() + timedelta(days=2)
    data = {"name": "Rice sack 25kg", "category": "relief", "quantity_available": 10, "unit": "sacks",
            "item_kind": "food", "delivery_date": delivery.isoformat(),
            "expiry_date": (date.today() + timedelta(days=200)).isoformat()}
    pc.post("/resources/new", data=data)
    res = m.Resource.query.filter_by(name="Rice sack 25kg").one()
    sc = login(app, user(m.SECRETARY))

    def section(name):
        page = sc.get("/resources/verify").data.decode()
        first, second = page.split("2. Deliveries to check")
        return first if name == "pledges" else second.split("Recently checked")[0]

    assert "Rice sack 25kg" in section("pledges") and "Rice sack 25kg" not in section("deliveries")
    sc.post(f"/resources/{res.id}/verify", data={"decision": "verify"})
    assert "Rice sack 25kg" not in section("pledges") and "Rice sack 25kg" in section("deliveries")
    # A pledge must be verified before its delivery can be checked; sending back needs a reason.
    sc.post(f"/resources/{res.id}/delivery", data={"decision": "return"})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "verified"
    assert login(app, user(m.RESIDENT)).post(f"/resources/{res.id}/delivery",
                                               data={"decision": "accept"}).status_code == 403
    sc.post(f"/resources/{res.id}/delivery", data={"decision": "return", "note": "Sacks were wet"})
    db.session.expire_all()
    res = db.session.get(m.Resource, res.id)
    assert res.verification_status == "returned" and res.delivery_note == "Sacks were wet"
    assert "Donation sent back" in titles(p1)
    assert not res.is_verified

    # The donor pledges again; both checks run again, and the official accepts what actually arrived.
    pc.post(f"/resources/{res.id}/edit", data={**data, "is_active": "1"})
    db.session.expire_all()
    assert db.session.get(m.Resource, res.id).verification_status == "pending"
    sc.post(f"/resources/{res.id}/verify", data={"decision": "verify"})
    sc.post(f"/resources/{res.id}/delivery", data={"decision": "accept", "quantity_received": 8})
    db.session.expire_all()
    res = db.session.get(m.Resource, res.id)
    # The received sacks become barangay stock; the donor's listing keeps none.
    assert res.verification_status == "received" and res.quantity_available == 0
    stock = m.Resource.query.filter_by(provider_id=None, name="Rice sack 25kg").one()
    assert stock.quantity_available == 8 and stock.is_food and stock.expiry_date == res.expiry_date
    assert "Donation added to barangay stock" in titles(user(m.TREASURER))
    assert "Rice sack 25kg" in login(app, user(m.TREASURER)).get("/resources/").data.decode()
    assert res.delivery_checked_by_id == user(m.SECRETARY).id and res.is_verified
    assert "Donation received" in titles(p1)
    assert "Rice sack 25kg" not in section("deliveries")
    actions = [a.action for a in m.AuditLog.query.filter_by(entity_ref=f"RSC-{res.id:04d}")]
    assert "Sent back donation delivery" in actions and "Accepted donation delivery" in actions


def test_reported_delivery_can_be_accepted_from_the_verify_page(app):
    r3, match, listing, pc, sc = accepted_match(app)
    pc.post(f"/resources/matches/{match.id}/handover", data={"quantity_supplied": r3.quantity})
    assert r3.ref in sc.get("/resources/verify").data.decode().split("2. Deliveries to check")[1]
    r = sc.post(f"/requests/{r3.ref}/act/verify_delivery", data={"quantity_supplied": r3.quantity, "next": "verify"})
    assert r.headers["Location"].endswith("/resources/verify")
    assert req(r3.ref).status == m.ST_COMPLETED


def test_received_donation_joins_matching_stock_item(app):
    blanket = m.Resource.query.filter_by(provider_id=None, name="Blanket").one()
    start = blanket.quantity_available
    p1 = user(m.PROVIDER, 0)
    pc = login(app, p1)
    pc.post("/resources/new", data={"name": "blanket", "category": "relief", "quantity_available": 5, "unit": "PCS",
                                    "item_kind": "nonfood",
                                    "delivery_date": (date.today() + timedelta(days=1)).isoformat()})
    res = m.Resource.query.filter_by(provider_id=p1.id, name="blanket").one()
    tc = login(app, user(m.TREASURER))
    tc.post(f"/resources/{res.id}/verify", data={"decision": "verify"})
    tc.post(f"/resources/{res.id}/delivery", data={"decision": "accept", "quantity_received": 5})
    db.session.expire_all()
    assert db.session.get(m.Resource, blanket.id).quantity_available == start + 5
    assert m.Resource.query.filter(m.Resource.provider_id.is_(None), db.func.lower(m.Resource.name) == "blanket").count() == 1
    assert "Added donation to barangay stock" in [a.action for a in m.AuditLog.query.filter_by(entity_ref=f"RSC-{blanket.id:04d}")]
