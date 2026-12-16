"""Resident mobile app: installable shell, notification settings, phone alerts (web push)."""
from datetime import datetime

import pytest

from bcapp import models as m
from bcapp import push
from bcapp.extensions import db

from .test_flow import app, login, user  # noqa: F401


@pytest.fixture()
def sent(app):
    """Replace the push service with a recorder. Endpoints containing 'gone' answer 410."""
    calls = []

    def fake(sub_info, payload, private_key, claims):
        calls.append((sub_info["endpoint"], payload))
        return 410 if "gone" in sub_info["endpoint"] else 201

    app.config["PUSH_SENDER"] = fake
    return calls


def subscribe(client, endpoint="https://push.example/abc"):
    r = client.post("/push/subscribe", json={"endpoint": endpoint, "keys": {"p256dh": "BPkey", "auth": "authkey"}},
                    headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/131.0 Mobile Safari/537.36"})
    assert r.status_code == 200, r.data
    return r


def test_app_shell_is_served(app):
    c = app.test_client()
    r = c.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.mimetype == "application/manifest+json"
    assert r.get_json()["start_url"] == "/app" and r.get_json()["display"] == "standalone"
    r = c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.mimetype and b"showNotification" in r.data
    assert c.get("/offline.html").status_code == 200
    page = c.get("/login").data.decode()
    assert 'rel="manifest"' in page and "apple-touch-icon" in page
    r = c.get("/app")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login") and "bc_app=1" in r.headers["Set-Cookie"]


def test_settings_page_is_for_residents_only(app):
    resident = user(m.RESIDENT)
    rc = login(app, resident)
    page = rc.get("/settings/notifications").data.decode()
    assert "Turn on phone alerts" in page and "Donation drives" in page
    assert "Notification settings" in rc.get("/dashboard").data.decode()
    for role in (m.PROVIDER, m.KAGAWAD, m.SECRETARY):
        c = login(app, user(role))
        assert c.get("/settings/notifications").status_code == 403
        assert c.post("/push/subscribe", json={}).status_code == 403

    rc.post("/settings/notifications", data={"push_enabled": "1", "categories": ["request", "decision"],
                                             "quiet_hours": "1"})
    st = db.session.get(m.NotificationSetting, resident.id)
    assert st.push_enabled and st.quiet_hours and st.muted_set == {"delivery", "drives", "account"}


def test_resident_gets_phone_alert_after_commit(app, sent):
    resident, kag = user(m.RESIDENT), user(m.KAGAWAD)
    subscribe(login(app, resident))
    sub = m.PushSubscription.query.one()
    assert sub.user_id == resident.id and sub.device == "Android · Chrome"

    target = m.AssistanceRequest.query.filter_by(resident_id=resident.id, status=m.ST_SUBMITTED).first()
    assert target is not None
    login(app, kag).post(f"/requests/{target.ref}/act/claim")
    assert [p["title"] for _, p in sent] == ["Kagawad assigned"]
    assert sent[0][1]["url"].endswith(target.ref) and sent[0][1]["tag"] == "request"
    note = m.Notification.query.filter_by(user_id=resident.id, title="Kagawad assigned").one()
    assert note.category == "request"


def test_muted_category_and_master_switch(app, sent):
    resident = user(m.RESIDENT)
    rc = login(app, resident)
    subscribe(rc)
    rc.post("/settings/notifications", data={"push_enabled": "1", "categories": ["decision"]})
    from bcapp.services import notify
    notify(resident, "Interview done", "x", "/r", "file", category="request")
    notify(resident, "Request approved", "y", "/r", "check", category="decision")
    db.session.commit()
    assert [p["title"] for _, p in sent] == ["Request approved"]

    rc.post("/settings/notifications", data={"categories": ["decision"]})  # master switch off
    notify(resident, "Request approved", "z", "/r", "check", category="decision")
    db.session.commit()
    assert len(sent) == 1
    # The inbox still has everything.
    assert m.Notification.query.filter_by(user_id=resident.id, title="Request approved").count() == 2


def test_no_push_on_rollback_or_for_staff(app, sent):
    resident, sec = user(m.RESIDENT), user(m.SECRETARY)
    subscribe(login(app, resident))
    from bcapp.services import notify
    notify(resident, "Request approved", "y", "/r", "check", category="decision")
    db.session.rollback()
    notify(sec, "New account to verify", "z", "/r", "shield", category="account")
    db.session.commit()
    assert sent == []


def test_quiet_hours_and_dead_subscriptions(app, sent):
    resident = user(m.RESIDENT)
    rc = login(app, resident)
    subscribe(rc, "https://push.example/live")
    subscribe(rc, "https://push.example/gone")
    item = {"user_id": resident.id, "title": "t", "body": "b", "url": "/", "category": "request"}
    night = datetime(2026, 12, 16, 22, 30, tzinfo=push.MANILA)
    noon = datetime(2026, 12, 16, 12, 0, tzinfo=push.MANILA)

    rc.post("/settings/notifications", data={"push_enabled": "1", "categories": list(m.NOTIFY_CATEGORIES),
                                             "quiet_hours": "1"})
    assert push.deliver([item], now=night) == []
    assert sorted(push.deliver([item], now=noon)) == [201, 410]
    db.session.expire_all()
    assert [s.endpoint for s in m.PushSubscription.query.all()] == ["https://push.example/live"]


def test_test_alert_and_remove_device(app, sent):
    resident = user(m.RESIDENT)
    rc = login(app, resident)
    r = rc.post("/push/test", follow_redirects=True)
    assert b"No device has phone alerts on yet" in r.data
    subscribe(rc)
    r = rc.post("/push/test", follow_redirects=True)
    assert b"Test alert sent to 1 device" in r.data and sent[-1][1]["tag"] == "test"
    sub = m.PushSubscription.query.one()
    rc.post("/push/unsubscribe", data={"id": sub.id})
    assert m.PushSubscription.query.count() == 0


def test_installed_app_is_resident_only(app):
    c = login(app, user(m.KAGAWAD))
    c.get("/app")
    r = c.get("/dashboard")
    assert r.status_code == 403 and b"This app is for residents" in r.data
    r = c.post("/app/leave", follow_redirects=True)
    assert r.status_code == 200 and b"Staff and donors use the BarangayConnect website" in r.data

    rc = login(app, user(m.RESIDENT))
    rc.get("/app")
    assert rc.get("/dashboard").status_code == 200

    guest = app.test_client()
    guest.get("/app")
    page = guest.get("/register?type=provider").data.decode()
    assert "<b>Donor organization</b>" not in page and 'name="type" value="resident"' in page


def test_vapid_keys_are_created_once(app):
    app.config.pop("_VAPID_CACHE", None)
    pub, priv = push.vapid_keys()
    assert len(pub) == 87 and len(priv) == 43
    app.config.pop("_VAPID_CACHE", None)
    assert push.vapid_keys() == (pub, priv)
    assert db.session.get(m.AppSetting, "vapid_public_key").value == pub


def test_resubscribe_moves_rotated_subscription(app):
    subscribe(login(app, user(m.RESIDENT)), "https://push.example/old")
    c = app.test_client()
    r = c.post("/push/resubscribe", json={"old": "https://push.example/old",
                                          "sub": {"endpoint": "https://push.example/new",
                                                  "keys": {"p256dh": "k2", "auth": "a2"}}})
    assert r.status_code == 200
    db.session.expire_all()
    assert m.PushSubscription.query.one().endpoint == "https://push.example/new"
    assert c.post("/push/resubscribe", json={"old": "https://push.example/nope", "sub": {}}).status_code == 404
