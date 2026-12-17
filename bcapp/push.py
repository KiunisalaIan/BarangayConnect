"""Push notifications to residents' phones through Firebase Cloud Messaging (free), for the mobile app.

Notifications are queued on the database session when notify() runs and sent only after the
transaction commits, so a rolled-back action never buzzes anyone. Only residents get push, and only
for the categories they left on in the app's notification settings.

Setup: put the Firebase service account JSON in FIREBASE_SERVICE_ACCOUNT. Without it nothing is sent and
everything else keeps working.
"""
import base64
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app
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
    """True when push can be sent (a Firebase service account is set)."""
    return bool(current_app.config.get("PUSH_SENDER") or current_app.config.get("FIREBASE_SERVICE_ACCOUNT"))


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
    """jobs: [(PushDevice, payload)] -> [status]."""
    send = _sender()
    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        return list(pool.map(lambda job: send(job[0].token, job[1]), jobs))


def _record(s, jobs, statuses):
    gone = set()
    for (dev, _), status in zip(jobs, statuses):
        if status == GONE:
            gone.add(dev.id)
        elif status == OK:
            dev.last_sent_at = m.utcnow()
    if gone:
        s.query(m.PushDevice).filter(m.PushDevice.id.in_(gone)).delete(synchronize_session=False)


def devices_of(s, user_ids):
    """The registered phones of these users (none while push is not set up)."""
    if not is_configured():
        return []
    return s.query(m.PushDevice).filter(m.PushDevice.user_id.in_(user_ids)).all()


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
