"""Mobile app API (resident Flutter app): sign-in, sign-up, dashboard, filing, settings, push."""
import io
from datetime import datetime

import pytest

from bcapp import models as m
from bcapp import push
from bcapp.extensions import db

from .test_flow import app, login, user  # noqa: F401


@pytest.fixture()
def sent(app):
    """Replace FCM with a recorder. Tokens containing 'gone' answer as uninstalled."""
    calls = []

    def fake(token, payload):
        calls.append((token, payload))
        return push.GONE if "gone" in token else push.OK

    app.config["PUSH_SENDER"] = fake
    return calls


class Api:
    def __init__(self, app, token=None):
        self.c = app.test_client()
        self.token = token

    def _h(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def get(self, url):
        return self.c.get("/api/v1" + url, headers=self._h())

    def post(self, url, json=None, data=None):
        if data is not None:
            return self.c.post("/api/v1" + url, data=data, headers=self._h(), content_type="multipart/form-data")
        return self.c.post("/api/v1" + url, json=json or {}, headers=self._h())

    def put(self, url, json):
        return self.c.put("/api/v1" + url, json=json, headers=self._h())

    def delete(self, url, json):
        return self.c.delete("/api/v1" + url, json=json, headers=self._h())


def api_login(app, u, password="demo1234"):
    a = Api(app)
    r = a.post("/auth/login", {"account": u.account_id, "password": password, "device": "Pixel 7"})
    assert r.status_code == 200, r.data
    a.token = r.get_json()["token"]
    return a


def test_login_is_for_residents_only(app):
    a = Api(app)
    assert a.post("/auth/login", {"account": "maria@example.com", "password": "nope"}).status_code == 401
    for role in (m.KAGAWAD, m.PROVIDER, m.ADMIN):
        r = a.post("/auth/login", {"account": user(role).account_id, "password": "demo1234"})
        assert r.status_code == 403 and "for residents" in r.get_json()["error"]
    resident = user(m.RESIDENT)
    api = api_login(app, resident)
    assert m.ApiToken.query.filter_by(user_id=resident.id).one().token_hash != api.token  # only the hash
    me = api.get("/me").get_json()
    assert me["user"]["account_id"] == resident.account_id
    assert Api(app).get("/me").status_code == 401
    assert Api(app, "bogus").get("/me").status_code == 401
    # The token only works on the API, not on the website.
    assert api.c.get("/dashboard", headers={"Authorization": f"Bearer {api.token}"}).status_code == 302
    api.post("/auth/logout")
    assert api.get("/me").status_code == 401


def test_password_change_and_disable_sign_the_app_out(app):
    resident = user(m.RESIDENT)
    api = api_login(app, resident)
    web = login(app, resident)
    web.post("/account/password", data={"current": "demo1234", "password": "Purok4-Gusa!", "password2": "Purok4-Gusa!"})
    assert api.get("/me").status_code == 401
    api = api_login(app, resident, "Purok4-Gusa!")
    resident.status = "disabled"
    db.session.commit()
    assert api.get("/me").status_code == 401


def test_register_from_the_app(app):
    a = Api(app)
    meta = a.get("/meta").get_json()
    assert meta["purok_count"] == 18 and {c["key"] for c in meta["categories"]} >= {"health", "other"}
    r = a.post("/auth/register", data={"full_name": "Ana Reyes", "email": "ana@example.org", "mobile": "0917",
                                       "address": "Gusa", "purok": "3", "password": "longpass1",
                                       "password2": "longpass1", "consent": "1"})
    assert r.status_code == 422 and "verification document" in r.get_json()["error"]
    r = a.post("/auth/register", data={"full_name": "Ana Reyes", "email": "ana@example.org", "mobile": "0917",
                                       "address": "Gusa", "purok": "3", "password": "longpass1",
                                       "password2": "longpass1", "consent": "1",
                                       "document": (io.BytesIO(b"%PDF-1.4 id"), "id.pdf")})
    assert r.status_code == 201, r.data
    ana = m.User.query.filter_by(email="ana@example.org").one()
    assert ana.role == m.RESIDENT and ana.status == "pending" and ana.purok == 3
    # A pending resident can sign in and see the dashboard, but can't file yet.
    api = api_login(app, ana, "longpass1")
    assert api.get("/dashboard").get_json()["user"]["status"] == "pending"
    assert api.post("/requests", data={"category": "health"}).status_code == 403


def test_dashboard_file_track_and_notifications(app):
    resident = user(m.RESIDENT)
    api = api_login(app, resident)
    dash = api.get("/dashboard").get_json()
    assert set(dash["stats"]) == {"active", "approved", "completed"} and dash["requests"]

    r = api.post("/requests", data={"category": "relief"})
    assert r.status_code == 422 and len(r.get_json()["errors"]) >= 3
    r = api.post("/requests", data={
        "category": "relief", "item_name": "Family food pack", "quantity": "2", "unit": "packs",
        "urgency": "urgent", "explanation": "Flooded house.", "purok_clearance_no": "P4-9", "confirm": "1",
        "clearance": (io.BytesIO(b"%PDF-1.4 c"), "clearance.pdf")})
    assert r.status_code == 201, r.data
    ref = r.get_json()["request"]["ref"]
    detail = api.get(f"/requests/{ref}").get_json()["request"]
    assert detail["status"] == m.ST_SUBMITTED and detail["can_cancel"] and detail["steps"][0]["state"] == "done"
    assert detail["attachments"][0]["kind"] == "purok_clearance"
    assert ref in [x["ref"] for x in api.get("/requests").get_json()["requests"]]

    notes = api.get("/notifications").get_json()
    received = [n for n in notes["notifications"] if n["title"] == "Request received"][0]
    assert received["link"].endswith(ref) and not received["read"]
    assert api.post(f"/notifications/{received['id']}/read").get_json()["unread"] == notes["unread"] - 1
    assert api.post("/notifications/read-all").get_json()["unread"] == 0

    assert api.post(f"/requests/{ref}/cancel", {}).status_code == 422
    assert api.post(f"/requests/{ref}/cancel", {"reason": "Got help"}).get_json()["request"]["status"] == m.ST_CANCELLED
    other = m.AssistanceRequest.query.filter(m.AssistanceRequest.resident_id != resident.id).first()
    if other:
        assert api.get(f"/requests/{other.ref}").status_code == 404


def test_acknowledge_receipt(app):
    resident = user(m.RESIDENT)
    done = m.AssistanceRequest.query.filter_by(resident_id=resident.id, status=m.ST_COMPLETED,
                                               received_ack_at=None).first()
    assert done is not None
    api = api_login(app, resident)
    assert api.post(f"/requests/{done.ref}/acknowledge").get_json()["request"]["received_ack_at"]
    assert api.post(f"/requests/{done.ref}/acknowledge").status_code == 409


def test_settings_and_push_after_commit(app, sent):
    resident, kag = user(m.RESIDENT), user(m.KAGAWAD)
    api = api_login(app, resident)
    assert api.post("/devices", {"token": "fcm-token-1", "platform": "android", "device": "Pixel 7"}).status_code == 200
    s = api.get("/settings/notifications").get_json()["settings"]
    assert s["push_enabled"] and all(s["categories"].values()) and s["push_available"]

    target = m.AssistanceRequest.query.filter_by(resident_id=resident.id, status=m.ST_SUBMITTED).first()
    login(app, kag).post(f"/requests/{target.ref}/act/claim")
    assert [(t, p["title"]) for t, p in sent] == [("fcm-token-1", "Kagawad assigned")]
    assert sent[0][1]["url"].endswith(target.ref) and sent[0][1]["category"] == "request"

    # Mute request progress: the next one stays in the inbox only.
    cats = dict(s["categories"], request=False)
    r = api.put("/settings/notifications", {"push_enabled": True, "categories": cats, "quiet_hours": False})
    assert r.get_json()["settings"]["categories"]["request"] is False
    from bcapp.services import notify
    notify(resident, "Interview done", "x", "/r", "file", category="request")
    notify(resident, "Request approved", "y", "/r", "check", category="decision")
    db.session.commit()
    assert [p["title"] for _, p in sent] == ["Kagawad assigned", "Request approved"]

    api.put("/settings/notifications", {"push_enabled": False, "categories": cats})
    notify(resident, "Request approved", "z", "/r", "check", category="decision")
    db.session.commit()
    assert len(sent) == 2
    assert m.Notification.query.filter_by(user_id=resident.id, title="Request approved").count() == 2


def test_no_push_on_rollback_for_staff_or_without_firebase(app, sent):
    resident, sec = user(m.RESIDENT), user(m.SECRETARY)
    api_login(app, resident).post("/devices", {"token": "t1"})
    from bcapp.services import notify
    notify(resident, "Request approved", "y", "/r", "check", category="decision")
    db.session.rollback()
    notify(sec, "New account to verify", "z", "/r", "shield", category="account")
    db.session.commit()
    assert sent == []
    app.config.pop("PUSH_SENDER")
    notify(resident, "Request approved", "y", "/r", "check", category="decision")
    db.session.commit()  # no FIREBASE_SERVICE_ACCOUNT: nothing is sent, nothing breaks


def test_quiet_hours_and_uninstalled_phones(app, sent):
    resident = user(m.RESIDENT)
    api = api_login(app, resident)
    api.post("/devices", {"token": "live"})
    api.post("/devices", {"token": "gone-token"})
    api.put("/settings/notifications", {"push_enabled": True, "quiet_hours": True,
                                        "categories": {k: True for k in m.NOTIFY_CATEGORIES}})
    item = {"user_id": resident.id, "title": "t", "body": "b", "url": "/", "category": "request"}
    night = datetime(2026, 12, 16, 22, 30, tzinfo=push.MANILA)
    noon = datetime(2026, 12, 16, 12, 0, tzinfo=push.MANILA)
    assert push.deliver([item], now=night) == []
    assert sorted(push.deliver([item], now=noon)) == [push.GONE, push.OK]
    db.session.expire_all()
    assert [d.token for d in m.PushDevice.query.all()] == ["live"]


def test_devices_and_test_push(app, sent):
    resident = user(m.RESIDENT)
    api = api_login(app, resident)
    assert api.post("/devices/test").status_code == 409
    api.post("/devices", {"token": "phone-a", "platform": "ios", "device": "iPhone 15"})
    r = api.post("/devices/test").get_json()
    assert r["sent"] == 1 and sent[-1][1]["category"] == "test"
    # Same phone, someone else signs in: the token moves to them.
    other = m.User(account_id="RES-2026-9999", role=m.RESIDENT, full_name="Jose Cruz", purok=2, status="verified",
                   email="jose@example.org")
    other.set_password("longpass1")
    db.session.add(other)
    db.session.commit()
    api_login(app, other, "longpass1").post("/devices", {"token": "phone-a", "platform": "ios"})
    db.session.expire_all()
    assert m.PushDevice.query.one().user_id == other.id
    # Website settings page lists the phone and can remove it.
    web = login(app, user(m.RESIDENT))
    assert b"No phones yet" in web.get("/settings/notifications").data
    api.delete("/devices", {"token": "phone-a"})  # not hers any more: no effect
    assert m.PushDevice.query.count() == 1


def test_web_settings_page(app, sent):
    resident = user(m.RESIDENT)
    web = login(app, resident)
    page = web.get("/settings/notifications").data.decode()
    assert "Donation drives" in page and "Turn on push notifications" in page and "No phones yet" in page
    for role in (m.PROVIDER, m.SECRETARY):
        assert login(app, user(role)).get("/settings/notifications").status_code == 403
    web.post("/settings/notifications", data={"push_enabled": "1", "categories": ["request", "decision"],
                                              "quiet_hours": "1"})
    st = db.session.get(m.NotificationSetting, resident.id)
    assert st.push_enabled and st.quiet_hours and st.muted_set == {"delivery", "drives", "account"}
    api_login(app, resident).post("/devices", {"token": "web-listed", "platform": "android", "device": "Pixel 7"})
    page = web.get("/settings/notifications").data.decode()
    assert "Pixel 7" in page and "Send a test notification" in page
    dev = m.PushDevice.query.one()
    web.post(f"/settings/devices/app/{dev.id}/remove")
    assert m.PushDevice.query.count() == 0


def test_fcm_message_shape():
    msg = push.fcm_message("tok", {"title": "T", "body": "B", "url": "/requests/REQ-1", "category": "decision"})["message"]
    assert msg["token"] == "tok" and msg["notification"] == {"title": "T", "body": "B"}
    assert msg["data"] == {"url": "/requests/REQ-1", "category": "decision"}
    assert msg["android"]["notification"]["channel_id"] == "updates"


# ------------------------------------------------------------ iPhone: web push from the home-screen website

@pytest.fixture()
def web_sent(app):
    calls = []

    def fake(sub_info, payload, private_key, claims):
        calls.append((sub_info["endpoint"], payload))
        return push.GONE if "gone" in sub_info["endpoint"] else push.OK

    app.config["WEBPUSH_SENDER"] = fake
    return calls


def web_subscribe(client, endpoint="https://web.push.apple.com/abc"):
    r = client.post("/settings/push/subscribe", json={"endpoint": endpoint, "keys": {"p256dh": "BPkey", "auth": "authkey"}},
                    headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) Safari/604.1"})
    assert r.status_code == 200, r.data
    return r


def test_home_screen_files_are_served(app):
    c = app.test_client()
    r = c.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.get_json()["display"] == "standalone"
    assert b"showNotification" in c.get("/sw.js").data
    assert c.get("/offline.html").status_code == 200
    assert 'rel="manifest"' in c.get("/login").data.decode()


def test_iphone_web_push_without_firebase(app, web_sent):
    """No FIREBASE_SERVICE_ACCOUNT: iPhone web push still works (it needs no paid account or setup)."""
    resident, kag = user(m.RESIDENT), user(m.KAGAWAD)
    web = login(app, resident)
    web_subscribe(web)
    sub = m.PushSubscription.query.one()
    assert sub.user_id == resident.id and sub.device == "iPhone · Safari"
    for role in (m.PROVIDER, m.SECRETARY):
        assert login(app, user(role)).post("/settings/push/subscribe", json={}).status_code == 403

    target = m.AssistanceRequest.query.filter_by(resident_id=resident.id, status=m.ST_SUBMITTED).first()
    login(app, kag).post(f"/requests/{target.ref}/act/claim")
    assert [(e, p["title"]) for e, p in web_sent] == [("https://web.push.apple.com/abc", "Kagawad assigned")]

    page = web.get("/settings/notifications").data.decode()
    assert "iPhone · Safari" in page and "Website on home screen" in page
    r = web.post("/settings/notifications/test", follow_redirects=True)
    assert b"Test notification sent to 1 phone" in r.data
    web.post(f"/settings/devices/web/{sub.id}/remove")
    assert m.PushSubscription.query.count() == 0


def test_both_channels_follow_settings(app, sent, web_sent):
    resident = user(m.RESIDENT)
    api_login(app, resident).post("/devices", {"token": "android-1", "platform": "android"})
    web = login(app, resident)
    web_subscribe(web, "https://web.push.apple.com/live")
    web_subscribe(web, "https://web.push.apple.com/gone")
    from bcapp.services import notify
    notify(resident, "Request approved", "y", "/r", "check", category="decision")
    db.session.commit()
    assert [t for t, _ in sent] == ["android-1"]
    assert sorted(e for e, _ in web_sent) == ["https://web.push.apple.com/gone", "https://web.push.apple.com/live"]
    db.session.expire_all()
    assert [x.endpoint for x in m.PushSubscription.query.all()] == ["https://web.push.apple.com/live"]

    web.post("/settings/notifications", data={"push_enabled": "1", "categories": ["request"]})
    notify(resident, "Request approved", "z", "/r", "check", category="decision")
    db.session.commit()
    assert len(sent) == 1 and len(web_sent) == 2


def test_resubscribe_moves_rotated_web_subscription(app):
    web_subscribe(login(app, user(m.RESIDENT)), "https://web.push.apple.com/old")
    c = app.test_client()
    r = c.post("/settings/push/resubscribe", json={"old": "https://web.push.apple.com/old",
                                                   "sub": {"endpoint": "https://web.push.apple.com/new",
                                                           "keys": {"p256dh": "k2", "auth": "a2"}}})
    assert r.status_code == 200
    db.session.expire_all()
    assert m.PushSubscription.query.one().endpoint == "https://web.push.apple.com/new"


def test_vapid_keys_created_once_and_work(app):
    import base64
    import os
    from unittest import mock
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    app.config.pop("_VAPID_CACHE", None)
    pub, priv = push.vapid_keys()
    assert len(pub) == 87 and len(priv) == 43
    app.config.pop("_VAPID_CACHE", None)
    assert push.vapid_keys() == (pub, priv)
    # A real encrypted, VAPID-signed request is built with these keys (the HTTP call itself is faked).
    k = ec.generate_private_key(ec.SECP256R1())
    p256 = base64.urlsafe_b64encode(k.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)).rstrip(b"=").decode()
    auth = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
    seen = {}

    class Resp:
        status_code, text, headers = 201, "", {}

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        seen.update(headers=headers)
        return Resp()

    with mock.patch("requests.post", fake_post):
        status = push.webpush_send({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": p256, "auth": auth}},
                                   {"title": "t", "body": "b", "url": "/", "category": "request"}, priv,
                                   {"sub": "mailto:test@example.org"})
    assert status == push.OK and pub in seen["headers"]["Authorization"]
