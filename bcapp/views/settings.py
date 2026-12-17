"""Resident notification settings on the website, and web push for iPhone residents.

The Android app edits the same settings through the API. iPhone residents add the website to their home screen
(iOS 16.4+) and turn on push here; that needs no Apple Developer account.
"""
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from .. import models as m
from ..decorators import roles_required
from ..extensions import csrf, db
from ..push import is_configured, send_test, vapid_keys

bp = Blueprint("settings", __name__, url_prefix="/settings")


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


@bp.route("/notifications", methods=["GET", "POST"])
@roles_required(m.RESIDENT)
def notifications():
    if request.method == "POST":
        save_settings(current_user, request.form.get("push_enabled") == "1", request.form.getlist("categories"),
                      request.form.get("quiet_hours") == "1")
        flash("Notification settings saved.", "success")
        return redirect(url_for("settings.notifications"))
    devices = (m.PushDevice.query.filter_by(user_id=current_user.id).all()
               + m.PushSubscription.query.filter_by(user_id=current_user.id).all())
    devices.sort(key=lambda d: d.created_at, reverse=True)
    return render_template("settings/notifications.html", st=settings_for(current_user), devices=devices,
                           categories=m.NOTIFY_CATEGORIES, quiet=(m.QUIET_START_HOUR, m.QUIET_END_HOUR),
                           vapid_public_key=vapid_keys()[0], android_push=is_configured())


@bp.route("/devices/<kind>/<int:device_id>/remove", methods=["POST"])
@roles_required(m.RESIDENT)
def remove_device(kind, device_id):
    model = m.PushSubscription if kind == "web" else m.PushDevice
    model.query.filter_by(id=device_id, user_id=current_user.id).delete(synchronize_session=False)
    db.session.commit()
    flash("Phone removed. It will no longer get push notifications.", "success")
    return redirect(url_for("settings.notifications"))


@bp.route("/notifications/test", methods=["POST"])
@roles_required(m.RESIDENT)
def test_push():
    ok, failed = send_test(current_user)
    if ok:
        flash(f"Test notification sent to {ok} phone{'s' if ok != 1 else ''}.", "success")
    elif failed:
        flash("The test notification could not be delivered. Open the app on your phone and try again.", "danger")
    else:
        flash("No phone gets push notifications yet. Turn them on above, or sign in to the Android app.", "warning")
    return redirect(url_for("settings.notifications"))


# ---------------------------------------------------------------------- web push

def _device_label(ua):
    ua = ua or ""
    os_name = ("iPhone" if "iPhone" in ua else "iPad" if "iPad" in ua else "Android" if "Android" in ua
               else "Windows" if "Windows" in ua else "Mac" if "Mac OS" in ua else "Device")
    browser = ("Samsung Internet" if "SamsungBrowser" in ua else "Edge" if "Edg/" in ua
               else "Firefox" if "Firefox" in ua else "Chrome" if "Chrome" in ua
               else "Safari" if "Safari" in ua else "browser")
    return f"{os_name} · {browser}"


@bp.route("/push/subscribe", methods=["POST"])
@roles_required(m.RESIDENT)
def subscribe():
    data = request.get_json(silent=True) or {}
    endpoint = data.get("endpoint") or ""
    keys = data.get("keys") or {}
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        return jsonify(ok=False, error="Incomplete subscription"), 400
    sub = m.PushSubscription.query.filter_by(endpoint=endpoint).first()
    if sub is None:
        sub = m.PushSubscription(endpoint=endpoint)
        db.session.add(sub)
    # A shared phone: the endpoint follows whoever subscribed last.
    sub.user_id = current_user.id
    sub.p256dh = keys["p256dh"][:200]
    sub.auth = keys["auth"][:100]
    sub.device = _device_label(request.headers.get("User-Agent"))[:120]
    st = settings_for(current_user)
    st.push_enabled = True
    db.session.merge(st)
    db.session.commit()
    return jsonify(ok=True)


@bp.route("/push/unsubscribe", methods=["POST"])
@roles_required(m.RESIDENT)
def unsubscribe():
    data = request.get_json(silent=True) or {}
    q = m.PushSubscription.query.filter_by(user_id=current_user.id)
    if data.get("endpoint"):
        q = q.filter_by(endpoint=data["endpoint"])
    elif request.form.get("id"):
        q = q.filter_by(id=request.form.get("id", type=int))
    q.delete(synchronize_session=False)
    db.session.commit()
    if request.is_json:
        return jsonify(ok=True)
    flash("Phone removed. It will no longer get push notifications.", "success")
    return redirect(url_for("settings.notifications"))


@bp.route("/push/resubscribe", methods=["POST"])
@csrf.exempt
def resubscribe():
    """Web push: called by the service worker when the browser rotates a subscription. No session or CSRF token
    there, so the old endpoint (a long secret URL only the push service and this phone know) is the proof."""
    data = request.get_json(silent=True) or {}
    new = data.get("sub") or {}
    keys = new.get("keys") or {}
    sub = m.PushSubscription.query.filter_by(endpoint=data.get("old") or "").first()
    if sub is None or not str(new.get("endpoint", "")).startswith("https://") or not keys.get("p256dh"):
        return jsonify(ok=False), 404
    m.PushSubscription.query.filter(m.PushSubscription.endpoint == new["endpoint"],
                                    m.PushSubscription.id != sub.id).delete(synchronize_session=False)
    sub.endpoint, sub.p256dh, sub.auth = new["endpoint"], keys["p256dh"][:200], (keys.get("auth") or "")[:100]
    db.session.commit()
    return jsonify(ok=True)
