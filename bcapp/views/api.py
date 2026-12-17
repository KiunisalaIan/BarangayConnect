"""JSON API for the resident mobile app (Flutter, in mobile_app/).

Residents only. The app signs in with POST /api/v1/auth/login and sends the returned token as
`Authorization: Bearer <token>` on every other call. Business rules are shared with the website:
registration (auth.register_account), filing (requests.request_field_errors / create_request),
the request timeline and drives. The website itself does not use these routes.
"""
import hashlib
import secrets
from datetime import date, datetime

from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user
from sqlalchemy import func

from .. import models as m
from ..extensions import csrf, db
from ..models import AssistanceRequest as Req
from ..models import ApiToken, Notification, PushDevice, User, utcnow
from ..push import is_configured, send_test
from ..services import audit
from ..storage import StorageError

bp = Blueprint("api", __name__, url_prefix="/api/v1")
csrf.exempt(bp)  # bearer tokens, no cookies: nothing for a cross-site form to ride on

RESIDENTS_ONLY = ("The BarangayConnect app is for residents. Barangay staff and donor organizations "
                  "use the BarangayConnect website.")


# ------------------------------------------------------------------------ helpers

def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def user_from_token(header):
    """Flask-Login request loader for /api/ routes."""
    if not header.startswith("Bearer "):
        return None
    tok = ApiToken.query.filter_by(token_hash=_hash(header[7:].strip())).first()
    if tok is None or not tok.user.is_active:
        return None
    now = utcnow()
    if tok.last_used_at is None or (now - tok.last_used_at).total_seconds() > 3600:
        tok.last_used_at = now
        db.session.commit()
    return tok.user


def error(message, status=400, **extra):
    return jsonify(ok=False, error=message, **extra), status


def iso(value):
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def data():
    """JSON body, or form fields for multipart uploads."""
    return request.get_json(silent=True) or request.form


@bp.before_request
def require_resident():
    if request.method == "OPTIONS":
        return ("", 204)
    if request.endpoint in ("api.login", "api.register", "api.meta"):
        return None
    if not current_user.is_authenticated:
        return error("Please sign in again.", 401)
    if current_user.role != m.RESIDENT:
        return error(RESIDENTS_ONLY, 403)
    if current_user.must_change_password:
        return error("Set a new password on the BarangayConnect website first, then sign in again.", 403)
    return None


@bp.after_request
def cors(resp):
    # Token-based, so any origin may call it (needed for the Flutter web build used in development).
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def user_json(u):
    return {"id": u.id, "account_id": u.account_id, "full_name": u.full_name, "first_name": u.first_name,
            "initials": u.initials, "email": u.email, "mobile": u.mobile, "address": u.address,
            "purok": u.purok, "status": u.status, "role": u.role}


def request_json(r, full=False):
    out = {"ref": r.ref, "category": r.category, "category_label": r.category_label, "item_name": r.item_name,
           "quantity": r.quantity, "unit": r.unit, "urgency": r.urgency, "urgency_label": r.urgency_label,
           "status": r.status, "status_label": r.status_label, "status_tone": r.status_tone,
           "is_open": r.is_open, "created_at": iso(r.created_at), "release_date": iso(r.release_date)}
    if full:
        from .requests import timeline
        steps = []
        for step in timeline(r):
            title, at, note, done = step
            steps.append({"title": title, "at": iso(at), "note": note,
                          "state": "rejected" if done == "rejected" else ("done" if done else "pending")})
        out.update({
            "explanation": r.explanation, "purok": r.purok, "purok_clearance_no": r.purok_clearance_no,
            "decision": r.decision, "decision_reason": r.decision_reason,
            "quantity_supplied": r.quantity_supplied, "handed_over_at": iso(r.handed_over_at),
            "received_ack_at": iso(r.received_ack_at), "steps": steps,
            "can_acknowledge": r.status == m.ST_COMPLETED and not r.received_ack_at,
            "can_cancel": r.status in (m.ST_SUBMITTED, m.ST_INTAKE, m.ST_EVALUATION),
            "attachments": [{"filename": a.filename, "kind": a.kind} for a in r.attachments],
        })
    return out


def drive_json(d):
    return {"id": d.id, "title": d.title, "category": d.category, "category_label": d.category_label,
            "details": d.details, "puroks": d.puroks, "starts_on": iso(d.starts_on), "ends_on": iso(d.ends_on)}


def notification_json(n):
    return {"id": n.id, "title": n.title, "message": n.message, "link": n.link, "icon": n.icon,
            "category": n.category, "read": n.read_at is not None, "created_at": iso(n.created_at)}


def unread():
    return Notification.query.filter_by(user_id=current_user.id, read_at=None).count()


# ----------------------------------------------------------------------- public

@bp.route("/meta")
def meta():
    """Choices for the sign-up and request forms, so the app never hard-codes them."""
    return jsonify(
        barangay_name=current_app.config["BARANGAY_NAME"], purok_count=m.PUROK_COUNT,
        categories=[{"key": k, "label": v[0], "hint": v[1]} for k, v in m.CATEGORIES.items()],
        urgency=[{"key": k, "label": v[0]} for k, v in m.URGENCY.items()],
        notify_categories=[{"key": k, "label": v[0], "hint": v[1]} for k, v in m.NOTIFY_CATEGORIES.items()],
        quiet_hours={"start": m.QUIET_START_HOUR, "end": m.QUIET_END_HOUR},
    )


@bp.route("/auth/login", methods=["POST"])
def login():
    body = data()
    ident = (body.get("account") or "").strip()
    user = User.query.filter(
        (func.upper(User.account_id) == ident.upper()) | (func.lower(User.email) == ident.lower())).first()
    if not user or not user.check_password(body.get("password") or ""):
        return error("That ID or password is not right.", 401)
    if user.status == "disabled":
        return error("This account has been disabled. Please contact the barangay office.", 403)
    if user.role != m.RESIDENT:
        return error(RESIDENTS_ONLY, 403)
    if user.must_change_password:
        return error("Set a new password on the BarangayConnect website first, then sign in here.", 403)
    token = secrets.token_urlsafe(32)
    db.session.add(ApiToken(user_id=user.id, token_hash=_hash(token), device=(body.get("device") or "")[:120],
                            last_used_at=utcnow()))
    user.last_login_at = utcnow()
    audit("Signed in", user, "Mobile app", actor=user)
    db.session.commit()
    return jsonify(ok=True, token=token, user=user_json(user))


@bp.route("/auth/register", methods=["POST"])
def register():
    from .auth import register_account
    user, errors = register_account(m.RESIDENT, request.form, request.files)
    if not user:
        return error(errors[0], 422, errors=errors)
    return jsonify(ok=True, account_id=user.account_id, status=user.status), 201


# ------------------------------------------------------------------ signed in

@bp.route("/auth/logout", methods=["POST"])
def logout():
    body = data()
    if body.get("push_token"):
        PushDevice.query.filter_by(token=body["push_token"], user_id=current_user.id).delete(
            synchronize_session=False)
    header = request.headers.get("Authorization", "")
    ApiToken.query.filter_by(token_hash=_hash(header[7:].strip())).delete(synchronize_session=False)
    db.session.commit()
    return jsonify(ok=True)


@bp.route("/me")
def me():
    return jsonify(user=user_json(current_user), unread=unread())


@bp.route("/dashboard")
def dashboard():
    from .drives import visible_drives
    mine = Req.query.filter_by(resident_id=current_user.id).order_by(Req.created_at.desc()).all()
    stats = {"active": sum(1 for r in mine if r.is_open),
             "approved": sum(1 for r in mine if r.decision == "approved"),
             "completed": sum(1 for r in mine if r.status == m.ST_COMPLETED)}
    return jsonify(user=user_json(current_user), stats=stats, unread=unread(),
                   requests=[request_json(r) for r in mine[:5]],
                   drives=[drive_json(d) for d in visible_drives(current_user)[:3]])


@bp.route("/requests")
def requests_index():
    rows = Req.query.filter_by(resident_id=current_user.id).order_by(Req.created_at.desc()).limit(200).all()
    return jsonify(requests=[request_json(r) for r in rows])


def _own(ref):
    return Req.query.filter_by(ref=ref, resident_id=current_user.id).first()


@bp.route("/requests/<ref>")
def request_detail(ref):
    r = _own(ref)
    if r is None:
        return error("Request not found.", 404)
    return jsonify(request=request_json(r, full=True))


@bp.route("/requests", methods=["POST"])
def file_request():
    from .requests import create_request, request_field_errors
    if current_user.status != "verified":
        return error("Your account must be verified by the barangay before you can file a request.", 403)
    errors = request_field_errors(request.form, request.files)
    if errors:
        return error(errors[0], 422, errors=errors)
    try:
        req, dup = create_request(current_user, current_user, request.form, request.files)
    except StorageError as e:
        db.session.rollback()
        return error(str(e), 422, errors=[str(e)])
    db.session.commit()
    return jsonify(ok=True, request=request_json(req, full=True), duplicate_of=dup.ref if dup else None), 201


@bp.route("/requests/<ref>/acknowledge", methods=["POST"])
def acknowledge(ref):
    r = _own(ref)
    if r is None:
        return error("Request not found.", 404)
    if r.status != m.ST_COMPLETED or r.received_ack_at:
        return error("That action isn't available at this step.", 409)
    r.received_ack_at = utcnow()
    audit("Resident acknowledged receipt", r)
    db.session.commit()
    return jsonify(ok=True, request=request_json(r, full=True))


@bp.route("/requests/<ref>/cancel", methods=["POST"])
def cancel(ref):
    r = _own(ref)
    if r is None:
        return error("Request not found.", 404)
    if r.status not in (m.ST_SUBMITTED, m.ST_INTAKE, m.ST_EVALUATION):
        return error("A request can be withdrawn only before the captain's decision.", 409)
    reason = (data().get("reason") or "").strip()
    if not reason:
        return error("Say why the request is being withdrawn.", 422)
    r.status = m.ST_CANCELLED
    audit("Withdrew request", r, reason)
    db.session.commit()
    return jsonify(ok=True, request=request_json(r, full=True))


@bp.route("/drives")
def drives():
    from .drives import visible_drives
    return jsonify(drives=[drive_json(d) for d in visible_drives(current_user)])


# --------------------------------------------------------------- notifications

@bp.route("/notifications")
def notifications():
    q = Notification.query.filter_by(user_id=current_user.id)
    if request.args.get("unread") == "1":
        q = q.filter(Notification.read_at.is_(None))
    rows = q.order_by(Notification.created_at.desc()).limit(100).all()
    return jsonify(notifications=[notification_json(n) for n in rows], unread=unread())


@bp.route("/notifications/<int:nid>/read", methods=["POST"])
def read_notification(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first()
    if n is None:
        return error("Notification not found.", 404)
    if not n.read_at:
        n.read_at = utcnow()
        db.session.commit()
    return jsonify(ok=True, unread=unread())


@bp.route("/notifications/read-all", methods=["POST"])
def read_all():
    Notification.query.filter_by(user_id=current_user.id, read_at=None).update({"read_at": utcnow()})
    db.session.commit()
    return jsonify(ok=True, unread=0)


def settings_for(user):
    return db.session.get(m.NotificationSetting, user.id) or m.NotificationSetting(
        user_id=user.id, push_enabled=True, muted="", quiet_hours=False)


def save_settings(user, push_enabled, categories_on, quiet_hours):
    st = settings_for(user)
    st.push_enabled = bool(push_enabled)
    st.muted = ",".join(k for k in m.NOTIFY_CATEGORIES if k not in set(categories_on))
    st.quiet_hours = bool(quiet_hours)
    st = db.session.merge(st)
    db.session.commit()
    return st


def settings_json(st):
    return {"push_enabled": st.push_enabled, "quiet_hours": st.quiet_hours,
            "categories": {k: k not in st.muted_set for k in m.NOTIFY_CATEGORIES},
            "push_available": is_configured()}


@bp.route("/settings/notifications", methods=["GET", "PUT"])
def notification_settings():
    if request.method == "GET":
        return jsonify(settings=settings_json(settings_for(current_user)))
    body = request.get_json(silent=True) or {}
    cats = body.get("categories") or {}
    st = save_settings(current_user, body.get("push_enabled", True), [k for k, on in cats.items() if on],
                       body.get("quiet_hours", False))
    return jsonify(ok=True, settings=settings_json(st))


# ---------------------------------------------------------------------- devices

@bp.route("/devices", methods=["POST"])
def register_device():
    body = request.get_json(silent=True) or {}
    token = (body.get("token") or "").strip()
    if not token or len(token) > 4096:
        return error("Missing push token.", 422)
    dev = PushDevice.query.filter_by(token=token).first()
    if dev is None:
        dev = PushDevice(token=token)
        db.session.add(dev)
    dev.user_id = current_user.id  # a shared phone follows whoever signed in last
    dev.platform = (body.get("platform") or "")[:20] or None
    dev.device = (body.get("device") or "")[:120] or None
    dev.last_seen_at = utcnow()
    db.session.commit()
    return jsonify(ok=True)


@bp.route("/devices", methods=["DELETE"])
def remove_device():
    body = request.get_json(silent=True) or {}
    PushDevice.query.filter_by(token=body.get("token") or "", user_id=current_user.id).delete(
        synchronize_session=False)
    db.session.commit()
    return jsonify(ok=True)


@bp.route("/devices/test", methods=["POST"])
def test_device():
    if not is_configured():
        return error("Push notifications aren't set up on the server yet.", 503)
    ok, failed = send_test(current_user)
    if not ok and not failed:
        return error("This phone isn't registered for push notifications yet.", 409)
    return jsonify(ok=ok > 0, sent=ok, failed=failed)
