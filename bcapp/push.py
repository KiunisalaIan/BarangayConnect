"""Web push to residents' phones (the installable mobile app).

Notifications are queued on the database session when notify() runs and sent only after the
transaction commits, so a rolled-back action never buzzes anyone. Only residents get phone alerts,
and only for the categories they left on in Notification settings.

Keys: set VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY in the environment, or the app makes a key pair on
first use and keeps it in app_settings. Changing keys later means every phone must subscribe again.
"""
import base64
import json
import logging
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
SEND_TIMEOUT = 8  # seconds per push service call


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
        log.exception("Web push delivery failed")


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    session.info.pop(QUEUE_KEY, None)


# ---------------------------------------------------------------------------- deliver

def _send(sub_info, payload, private_key, claims):
    """One push. Returns the HTTP status (201 ok; 404/410 means the phone unsubscribed)."""
    from pywebpush import WebPushException, webpush
    try:
        resp = webpush(sub_info, data=json.dumps(payload), vapid_private_key=private_key,
                       vapid_claims=dict(claims), ttl=24 * 3600, timeout=SEND_TIMEOUT,
                       headers={"Urgency": "high"})
        return getattr(resp, "status_code", 201)
    except WebPushException as e:
        return getattr(e.response, "status_code", 0) or 0


def deliver(items, now=None):
    """Send queued pushes. Uses its own session because the request's session has just committed."""
    user_ids = {i["user_id"] for i in items}
    with Session(db.engine) as s:
        subs = s.query(m.PushSubscription).filter(m.PushSubscription.user_id.in_(user_ids)).all()
        if not subs:
            return []
        settings = {x.user_id: x for x in
                    s.query(m.NotificationSetting).filter(m.NotificationSetting.user_id.in_(user_ids)).all()}
        quiet = in_quiet_hours(now)
        jobs = []
        for item in items:
            st = settings.get(item["user_id"])
            if st is not None and (not st.wants(item["category"]) or (st.quiet_hours and quiet)):
                continue
            payload = {"title": item["title"], "body": item["body"], "url": item["url"],
                       "tag": item["category"]}
            jobs += [(sub, payload) for sub in subs if sub.user_id == item["user_id"]]
        if not jobs:
            return []
        _, private = vapid_keys()
        claims = {"sub": vapid_subject()}
        sender = current_app.config.get("PUSH_SENDER") or _send
        with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
            statuses = list(pool.map(lambda j: sender(j[0].info(), j[1], private, claims), jobs))
        gone = set()
        for (sub, _), code in zip(jobs, statuses):
            if code in (404, 410):
                gone.add(sub.id)
            elif 200 <= code < 300:
                sub.last_sent_at = m.utcnow()
        if gone:
            s.query(m.PushSubscription).filter(m.PushSubscription.id.in_(gone)).delete(synchronize_session=False)
        s.commit()
        return statuses


def send_test(user):
    """Push straight to this user's devices, ignoring category settings. Returns (sent, failed)."""
    subs = m.PushSubscription.query.filter_by(user_id=user.id).all()
    if not subs:
        return 0, 0
    _, private = vapid_keys()
    claims = {"sub": vapid_subject()}
    sender = current_app.config.get("PUSH_SENDER") or _send
    payload = {"title": "Phone alerts are working", "body": "You'll get BarangayConnect updates here.",
               "url": "/settings/notifications", "tag": "test"}
    ok = failed = 0
    for sub in subs:
        code = sender(sub.info(), payload, private, claims)
        if code in (404, 410):
            db.session.delete(sub)
            failed += 1
        elif 200 <= code < 300:
            ok += 1
        else:
            failed += 1
    db.session.commit()
    return ok, failed
