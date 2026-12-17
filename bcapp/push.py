"""Push notifications to residents' phones, on two free channels:

- Android: the Flutter app (mobile_app/), through Firebase Cloud Messaging (PushDevice).
- iPhone: the website added to the home screen (iOS 16.4+), through standard web push (PushSubscription).
  No Apple Developer account is needed for this. Android browsers can use it too.

Notifications are queued on the database session when notify() runs and sent only after the
transaction commits, so a rolled-back action never buzzes anyone. Only residents get push, and only
for the categories they left on in Notification settings.

Setup: put the Firebase service account JSON in FIREBASE_SERVICE_ACCOUNT for the Android app. Web push needs
no setup: its key pair is created once and kept in app_settings (or set VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY).
"""
import base64
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from flask import current_app, has_request_context, request
from sqlalchemy import event
from sqlalchemy.orm import Session

from . import models as m
from .extensions import db

log = logging.getLogger(__name__)
MANILA = ZoneInfo("Asia/Manila")
QUEUE_KEY = "bc_push_queue"
SEND_TIMEOUT = 8  # seconds per FCM call
FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"

OK, GONE, FAILED = "ok", "gone", "failed"


# ------------------------------------------------------------------ credentials

_cred_lock = threading.Lock()
_creds = {}


def service_account_info():
    raw = (current_app.config.get("FIREBASE_SERVICE_ACCOUNT") or "").strip()
    if not raw:
        return None
    if not raw.startswith("{"):
        raw = base64.b64decode(raw).decode()
    return json.loads(raw)


def is_configured():
    """True when the Android (FCM) channel can send. Web push needs no configuration."""
    return bool(current_app.config.get("PUSH_SENDER") or current_app.config.get("FIREBASE_SERVICE_ACCOUNT"))


# --------------------------------------------------------------------- web push

def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _new_keypair():
    key = ec.generate_private_key(ec.SECP256R1())
    private = _b64(key.private_numbers().private_value.to_bytes(32, "big"))
    public = _b64(key.public_key().public_bytes(serialization.Encoding.X962,
                                                serialization.PublicFormat.UncompressedPoint))
    return public, private


def vapid_keys():
    """(public, private) base64url strings. Created once and stored if the environment has none."""
    cfg = current_app.config
    if cfg.get("VAPID_PUBLIC_KEY") and cfg.get("VAPID_PRIVATE_KEY"):
        return cfg["VAPID_PUBLIC_KEY"], cfg["VAPID_PRIVATE_KEY"]
    if cfg.get("_VAPID_CACHE"):
        return cfg["_VAPID_CACHE"]
    table = m.AppSetting.__table__
    names = ["vapid_public_key", "vapid_private_key"]

    def stored():
        with db.engine.connect() as conn:
            return dict(conn.execute(table.select().where(table.c.key.in_(names))).all())

    rows = stored()
    if len(rows) < 2:
        public, private = _new_keypair()
        try:  # two cold starts racing: the primary key makes the loser fail, and both read the winner's pair
            with db.engine.begin() as conn:
                conn.execute(table.insert(), [{"key": names[0], "value": public}, {"key": names[1], "value": private}])
        except Exception:  # noqa: BLE001
            log.info("Web push keys were created by another instance")
        rows = stored()
    cfg["_VAPID_CACHE"] = (rows[names[0]], rows[names[1]])
    return cfg["_VAPID_CACHE"]


def vapid_subject():
    subject = current_app.config.get("VAPID_SUBJECT")
    if subject:
        return subject
    if has_request_context() and request.host and not request.host.startswith(("localhost", "127.")):
        return "https://" + request.host
    return "mailto:noreply@barangayconnect.app"


def webpush_send(sub_info, payload, private_key, claims):
    """One web push. Returns OK, GONE (the phone unsubscribed) or FAILED."""
    from pywebpush import WebPushException, webpush
    data = {"title": payload["title"], "body": payload["body"], "url": payload["url"], "tag": payload["category"]}
    try:
        resp = webpush(sub_info, data=json.dumps(data), vapid_private_key=private_key, vapid_claims=dict(claims),
                       ttl=24 * 3600, timeout=SEND_TIMEOUT, headers={"Urgency": "high"})
        code = getattr(resp, "status_code", 201)
    except WebPushException as e:
        code = getattr(e.response, "status_code", 0) or 0
    except Exception:  # noqa: BLE001
        log.exception("Web push request failed")
        return FAILED
    if 200 <= code < 300:
        return OK
    return GONE if code in (404, 410) else FAILED



def _access_token(info):
    """OAuth token for FCM, cached per service account until it nears expiry."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    with _cred_lock:
        creds = _creds.get(info["client_email"])
        if creds is None:
            creds = service_account.Credentials.from_service_account_info(info, scopes=[FCM_SCOPE])
            _creds[info["client_email"]] = creds
        if not creds.valid:
            creds.refresh(Request())
        return creds.token


def fcm_message(token, payload):
    return {"message": {
        "token": token,
        "notification": {"title": payload["title"], "body": payload["body"]},
        "data": {"url": payload["url"], "category": payload["category"]},
        "android": {"priority": "HIGH", "notification": {"channel_id": "updates", "color": "#087a70"}},
        "apns": {"payload": {"aps": {"sound": "default"}}},
    }}


def fcm_send(token, payload):
    """One push through FCM HTTP v1. Returns OK, GONE (token no longer valid) or FAILED."""
    import requests
    info = service_account_info()
    if not info:
        return FAILED
    try:
        resp = requests.post(
            f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send",
            json=fcm_message(token, payload), timeout=SEND_TIMEOUT,
            headers={"Authorization": f"Bearer {_access_token(info)}"})
    except Exception:  # noqa: BLE001
        log.exception("FCM request failed")
        return FAILED
    if resp.ok:
        return OK
    body = resp.text or ""
    # UNREGISTERED: app uninstalled or token rotated. INVALID_ARGUMENT on the token: never valid.
    if resp.status_code == 404 or "UNREGISTERED" in body or (resp.status_code == 400 and "registration token" in body):
        return GONE
    log.warning("FCM %s: %s", resp.status_code, body[:300])
    return FAILED


def _sender():
    return current_app.config.get("PUSH_SENDER") or fcm_send


def in_quiet_hours(now=None):
    hour = (now or datetime.now(MANILA)).astimezone(MANILA).hour
    return hour >= m.QUIET_START_HOUR or hour < m.QUIET_END_HOUR


# ----------------------------------------------------------------------------- queue

def queue(user, title, message, link, category):
    """Called by services.notify(). Cheap: no SQL here, the filtering happens after commit."""
    if user is None or user.role != m.RESIDENT or not category:
        return
    db.session.info.setdefault(QUEUE_KEY, []).append(
        {"user_id": user.id, "title": title, "body": message, "url": link or "/notifications", "category": category})


@event.listens_for(Session, "after_commit")
def _after_commit(session):
    items = session.info.pop(QUEUE_KEY, None)
    if not items:
        return
    try:
        deliver(items)
    except Exception:  # noqa: BLE001  a push failure must never break the action that caused it
        log.exception("Push delivery failed")


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    session.info.pop(QUEUE_KEY, None)


# ---------------------------------------------------------------------------- deliver

def _send_all(jobs):
    """jobs: [(PushDevice or PushSubscription, payload)] -> [status]."""
    fcm = _sender()
    web = current_app.config.get("WEBPUSH_SENDER") or webpush_send
    if any(isinstance(d, m.PushSubscription) for d, _ in jobs):
        _, private = vapid_keys()
        claims = {"sub": vapid_subject()}

    def one(job):
        dev, payload = job
        if isinstance(dev, m.PushSubscription):
            return web(dev.info(), payload, private, claims)
        return fcm(dev.token, payload)

    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        return list(pool.map(one, jobs))


def _record(s, jobs, statuses):
    gone = {m.PushDevice: set(), m.PushSubscription: set()}
    for (dev, _), status in zip(jobs, statuses):
        if status == GONE:
            gone[type(dev)].add(dev.id)
        elif status == OK:
            dev.last_sent_at = m.utcnow()
    for model, ids in gone.items():
        if ids:
            s.query(model).filter(model.id.in_(ids)).delete(synchronize_session=False)


def devices_of(s, user_ids):
    """Every push target of these users: Android app phones (if FCM is set up) and web push subscriptions."""
    out = list(s.query(m.PushSubscription).filter(m.PushSubscription.user_id.in_(user_ids)).all())
    if is_configured():
        out += s.query(m.PushDevice).filter(m.PushDevice.user_id.in_(user_ids)).all()
    return out


def deliver(items, now=None):
    """Send queued pushes. Uses its own session because the request's session has just committed."""
    user_ids = {i["user_id"] for i in items}
    with Session(db.engine) as s:
        devices = devices_of(s, user_ids)
        if not devices:
            return []
        settings = {x.user_id: x for x in
                    s.query(m.NotificationSetting).filter(m.NotificationSetting.user_id.in_(user_ids)).all()}
        quiet = in_quiet_hours(now)
        jobs = []
        for item in items:
            st = settings.get(item["user_id"])
            if st is not None and (not st.wants(item["category"]) or (st.quiet_hours and quiet)):
                continue
            jobs += [(d, item) for d in devices if d.user_id == item["user_id"]]
        if not jobs:
            return []
        statuses = _send_all(jobs)
        _record(s, jobs, statuses)
        s.commit()
        return statuses


def send_test(user):
    """Push straight to this user's phones, ignoring category settings. Returns (sent, failed)."""
    devices = devices_of(db.session, [user.id])
    if not devices:
        return 0, 0
    payload = {"title": "Push notifications are working", "body": "You'll get BarangayConnect updates here.",
               "url": "/notifications", "category": "test"}
    jobs = [(d, payload) for d in devices]
    statuses = _send_all(jobs)
    _record(db.session, jobs, statuses)
    db.session.commit()
    return statuses.count(OK), len(statuses) - statuses.count(OK)
