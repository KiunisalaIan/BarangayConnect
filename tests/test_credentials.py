"""Real staff credentials: first-admin setup, temporary passwords, forced change, demo retirement."""
import re

from bcapp import models as m
from bcapp.extensions import db

from .test_flow import app, login, user  # noqa: F401  (fixture and helpers)


def _create_real_admin(app):
    app.config["SETUP_TOKEN"] = "setup-code-for-tests"
    c = app.test_client()
    assert c.post("/setup", data={"token": "wrong", "full_name": "Real Admin", "email": "it@gusa.gov.ph",
                                  "password": "a long phrase here", "password2": "a long phrase here"}).status_code == 200
    assert m.User.query.filter_by(email="it@gusa.gov.ph").first() is None
    r = c.post("/setup", data={"token": "setup-code-for-tests", "full_name": "Real Admin", "email": "it@gusa.gov.ph",
                               "password": "a long phrase here", "password2": "a long phrase here"})
    assert r.status_code == 302
    return c


def test_setup_page_is_closed_without_token_and_after_first_admin(app):
    app.config.pop("SETUP_TOKEN", None)
    assert app.test_client().get("/setup").status_code == 404
    c = _create_real_admin(app)
    admin = m.User.query.filter_by(email="it@gusa.gov.ph").one()
    assert admin.role == m.ADMIN and not admin.is_demo and admin.status == "verified"
    assert c.get("/admin/users").status_code == 200  # signed in straight away
    assert app.test_client().get("/setup").status_code == 404  # a real admin exists now


def test_staff_account_with_temporary_password(app):
    ac = _create_real_admin(app)
    r = ac.post("/admin/users/new", data={"full_name": "Kagawad Reyes", "email": "reyes@gusa.gov.ph",
                                          "role": "kagawad", "status": "verified"})
    page = r.data.decode()
    temp = re.search(r"([a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4})", page).group(1)
    staff = m.User.query.filter_by(email="reyes@gusa.gov.ph").one()
    assert staff.account_id.startswith("BRG-") and staff.must_change_password
    assert r.headers["Cache-Control"] == "no-store"

    c = app.test_client()
    r = c.post("/login", data={"account": staff.account_id, "password": temp})
    assert r.headers["Location"].endswith("/account/password")
    assert c.get("/dashboard").headers["Location"].endswith("/account/password")  # locked until changed
    c.post("/account/password", data={"current": temp, "password": "short", "password2": "short"})
    db.session.expire_all()
    assert db.session.get(m.User, staff.id).must_change_password
    c.post("/account/password", data={"current": temp, "password": "bayanihan sa gusa", "password2": "bayanihan sa gusa"})
    db.session.expire_all()
    assert not db.session.get(m.User, staff.id).must_change_password
    assert c.get("/dashboard").status_code == 200

    # A reset issues a new temporary password; the old one stops working.
    r = ac.post(f"/admin/users/{staff.id}", data={"full_name": "Kagawad Reyes", "email": "reyes@gusa.gov.ph",
                                                 "role": "kagawad", "status": "verified", "reset_password": "1"})
    new_temp = re.search(r"([a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4})", r.data.decode()).group(1)
    db.session.expire_all()
    s = db.session.get(m.User, staff.id)
    assert s.check_password(new_temp) and not s.check_password("bayanihan sa gusa") and s.must_change_password


def test_retire_demo_accounts(app):
    demo_admin = user(m.ADMIN)
    assert demo_admin.is_demo
    dc = login(app, demo_admin)
    dc.post("/admin/demo/retire")
    assert m.User.query.filter_by(is_demo=True, status="disabled").count() == 0  # demo admin can't do it
    ac = _create_real_admin(app)
    ac.post("/admin/demo/retire")
    db.session.expire_all()
    assert m.User.query.filter_by(is_demo=True).filter(m.User.status != "disabled").count() == 0
    assert m.Resource.query.filter_by(is_simulated=True, is_active=True).count() == 0
    r = app.test_client().post("/login", data={"account": demo_admin.account_id, "password": "demo1234"})
    assert r.status_code == 200 and b"disabled" in r.data
    assert b"Demo accounts" not in app.test_client().get("/login").data
    # Requests and history are kept.
    assert m.AssistanceRequest.query.count() == 4
