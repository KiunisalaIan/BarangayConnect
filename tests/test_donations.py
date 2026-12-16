"""Sign-up layout, the Others category, delivery and expiry dates, verified-only filing, donation drives."""
import re
from datetime import date, timedelta

from bcapp import dss
from bcapp import models as m
from bcapp.extensions import db

from .test_flow import app, login, user  # noqa: F401


def resident(name):
    return m.User.query.filter_by(full_name=name).one()


def test_register_stacks_password_fields_in_one_column(app):
    for kind in ("resident", "provider"):
        page = app.test_client().get(f"/register?type={kind}").data.decode()
        stack = re.search(r'<div class="field-stack">(.*?)</div>', page, re.S).group(1)
        assert 'name="password"' in stack and 'name="password2"' in stack
        assert "Purok 18" in page or kind == "provider"
        assert "Purok 19" not in page


def test_others_category_can_be_filed(app):
    assert m.CATEGORIES["other"][0] == "Others"
    c = login(app, resident("Maria Santos"))
    assert "Others" in c.get("/requests/new").data.decode()
    r = c.post("/requests/new", data={"category": "other", "item_name": "Electric fan", "quantity": 1, "unit": "pcs",
                                      "urgency": "soon", "explanation": "Heat", "purok_clearance_no": "P4-1",
                                      "confirm": "1"})
    assert r.status_code == 200
    assert m.AssistanceRequest.query.filter_by(item_name="Electric fan", category="other").count() == 1


def test_provider_listing_needs_delivery_date_and_food_expiry(app):
    pc = login(app, user(m.PROVIDER, 0))
    base = {"name": "Canned sardines", "category": "relief", "quantity_available": 100, "unit": "cans",
            "item_kind": "food", "puroks": ["2", "5"]}
    # No delivery date, no expiry date: refused.
    pc.post("/resources/new", data=base)
    assert m.Resource.query.filter_by(name="Canned sardines").count() == 0
    delivery = date.today() + timedelta(days=5)
    pc.post("/resources/new", data={**base, "delivery_date": delivery.isoformat()})
    assert m.Resource.query.filter_by(name="Canned sardines").count() == 0  # food still needs an expiry
    pc.post("/resources/new", data={**base, "delivery_date": delivery.isoformat(),
                                    "expiry_date": (delivery - timedelta(days=1)).isoformat()})
    assert m.Resource.query.filter_by(name="Canned sardines").count() == 0  # expires before it arrives
    expiry = date.today() + timedelta(days=365)
    pc.post("/resources/new", data={**base, "delivery_date": delivery.isoformat(), "expiry_date": expiry.isoformat()})
    res = m.Resource.query.filter_by(name="Canned sardines").one()
    assert (res.delivery_date, res.is_food, res.expiry_date) == (delivery, True, expiry)
    assert res.coverage == "Puroks 2, 5" and res.target_puroks == {2, 5}
    assert dss.covers_purok(res.coverage, 5) and not dss.covers_purok(res.coverage, 4)

    # Non-food items keep no expiry, and no purok ticked means all puroks.
    pc.post("/resources/new", data={"name": "Blanket", "category": "relief", "quantity_available": 10,
                                    "item_kind": "nonfood", "delivery_date": delivery.isoformat(),
                                    "expiry_date": expiry.isoformat()})
    blanket = m.Resource.query.filter_by(name="Blanket", provider_id=user(m.PROVIDER, 0).id).one()
    assert blanket.expiry_date is None and not blanket.is_food and blanket.coverage == m.ALL_PUROKS

    # The form shows the purok checkboxes, with the saved ones ticked.
    page = pc.get(f"/resources/{res.id}/edit").data.decode()
    assert page.count('name="puroks"') == m.PUROK_COUNT
    assert re.search(r'name="puroks" value="5" checked', page)
    assert not re.search(r'name="puroks" value="4" checked', page)


def test_expired_food_is_not_suggested(app):
    r = m.AssistanceRequest.query.filter_by(status=m.ST_MATCHING).one()
    listing = m.Resource.query.filter_by(name="School supply set (grade school)").one()
    assert listing.id in {e["resource"].id for e in dss.rank_donors(r)}
    listing.is_food, listing.expiry_date = True, date.today() - timedelta(days=1)
    db.session.commit()
    assert listing.is_expired
    assert listing.id not in {e["resource"].id for e in dss.rank_donors(r)}


def test_file_for_resident_lists_only_verified_residents(app):
    sec = user(m.SECRETARY)
    pending = m.User(account_id="RES-P", role=m.RESIDENT, full_name="Bogus Pending", purok=3, status="pending")
    rejected = m.User(account_id="RES-R", role=m.RESIDENT, full_name="Bogus Rejected", purok=3, status="rejected")
    db.session.add_all([pending, rejected])
    db.session.commit()
    sc = login(app, sec)
    page = sc.get("/requests/new").data.decode()
    assert "Maria Santos" in page
    assert "Bogus Pending" not in page and "Bogus Rejected" not in page
    form = {"resident_mode": "existing", "category": "health", "item_name": "Cane", "quantity": 1, "unit": "pcs",
            "urgency": "soon", "explanation": "x", "purok_clearance_no": "P3-1", "confirm": "1"}
    for bogus in (pending, rejected):
        r = sc.post("/requests/new", data={**form, "resident_id": bogus.id}, follow_redirects=True)
        assert "isn&#39;t verified" in r.data.decode() or "isn't verified" in r.data.decode()
        assert m.AssistanceRequest.query.filter_by(resident_id=bogus.id).count() == 0
    sc.post("/requests/new", data={**form, "resident_id": resident("Maria Santos").id})
    assert m.AssistanceRequest.query.filter_by(item_name="Cane").count() == 1


def test_officials_announce_drives_for_selected_puroks(app):
    maria, jose = resident("Maria Santos"), resident("Jose Ramirez")  # puroks 4 and 12
    provider = user(m.PROVIDER, 0)
    # Residents and donors can't announce.
    assert login(app, maria).get("/drives/new").status_code == 403
    assert login(app, provider).post("/drives/new", data={}).status_code == 403

    kc = login(app, user(m.KAGAWAD))
    page = kc.get("/drives/new").data.decode()
    assert page.count('name="puroks"') == m.PUROK_COUNT == 18
    kc.post("/drives/new", data={"title": "Rice drive", "category": "relief", "details": "Bring rice to the hall.",
                                 "starts_on": date.today().isoformat(), "puroks": ["4", "7"]})
    drive = m.DonationDrive.query.one()
    assert drive.puroks == "Puroks 4, 7" and drive.is_open

    def notified(u):
        return m.Notification.query.filter_by(user_id=u.id, title="Donation drive in your purok").count()

    assert notified(maria) == 1 and notified(jose) == 0
    assert m.Notification.query.filter_by(user_id=provider.id, title="New donation drive").count() == 1
    assert "Rice drive" in login(app, maria).get("/drives/").data.decode()
    assert "Rice drive" in login(app, maria).get("/dashboard").data.decode()
    assert "Rice drive" not in login(app, jose).get("/drives/").data.decode()
    assert "Rice drive" in login(app, provider).get("/drives/").data.decode()
    assert m.AuditLog.query.filter_by(action="Announced donation drive", entity_ref=f"DRV-{drive.id:04d}").count() == 1

    kc.post(f"/drives/{drive.id}/close")
    db.session.expire_all()
    assert drive.status == "closed"
    assert "Rice drive" not in login(app, maria).get("/drives/").data.decode()
