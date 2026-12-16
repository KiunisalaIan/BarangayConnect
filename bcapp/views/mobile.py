"""The resident mobile app: an installable web app (PWA) on top of the same pages.

- /manifest.webmanifest and /sw.js make the site installable (Vercel's CDN serves the copies in
  public/; these routes serve them when running locally).
- /app is the installed app's start page. It sets a cookie so the app knows it runs as the
  resident app: staff and donor accounts are sent to the website instead.
- /settings/notifications is the one new screen: phone alerts on/off, per category, quiet hours.
"""
import os

from flask import (Blueprint, current_app, flash, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)
from flask_login import current_user, logout_user

from .. import models as m
from ..decorators import roles_required
from ..extensions import csrf, db
from ..push import send_test, vapid_keys

bp = Blueprint("mobile", __name__)

APP_COOKIE = "bc_app"
# Endpoints a non-resident may still reach inside the installed app.
OPEN_ENDPOINTS = {"auth.login", "auth.logout", "auth.register", "mobile.start", "mobile.manifest",
                  "mobile.service_worker", "mobile.offline", "mobile.leave_app", "mobile.resubscribe", "static", "main.favicon"}


def public_dir():
    return os.path.join(current_app.root_path, "..", "public")


def in_app():
    return request.cookies.get(APP_COOKIE) == "1"


@bp.route("/manifest.webmanifest")
def manifest():
    resp = send_from_directory(public_dir(), "manifest.webmanifest", mimetype="application/manifest+json")
    resp.cache_control.max_age = 3600
    return resp


@bp.route("/sw.js")
def service_worker():
    resp = send_from_directory(public_dir(), "sw.js", mimetype="application/javascript")
    resp.cache_control.no_cache = True
    return resp


@bp.route("/offline.html")
def offline():
    return send_from_directory(public_dir(), "offline.html")


@bp.route("/app")
def start():
    """Start URL of the installed app."""
    target = url_for("main.dashboard") if current_user.is_authenticated else url_for("auth.login")
    resp = redirect(target)
    resp.set_cookie(APP_COOKIE, "1", max_age=400 * 24 * 3600, samesite="Lax",
                    secure=current_app.config.get("SESSION_COOKIE_SECURE", False), httponly=True)
    return resp


@bp.route("/app/leave", methods=["POST"])
def leave_app():
    """Staff or donor signed in to the resident app: sign out so a resident can sign in."""
    logout_user()
    flash("The mobile app is for residents. Staff and donors use the BarangayConnect website.", "info")
    return redirect(url_for("auth.login"))


@bp.before_app_request
def residents_only_in_app():
    if not in_app() or not current_user.is_authenticated or current_user.role == m.RESIDENT:
        return None
    if request.endpoint in OPEN_ENDPOINTS:
        return None
    return render_template("mobile/residents_only.html"), 403


# --------------------------------------------------------------------- settings

def settings_for(user):
    return db.session.get(m.NotificationSetting, user.id) or m.NotificationSetting(
        user_id=user.id, push_enabled=True, muted="", quiet_hours=False)


@bp.route("/settings/notifications", methods=["GET", "POST"])
@roles_required(m.RESIDENT)
def settings():
    st = settings_for(current_user)
    if request.method == "POST":
        on = set(request.form.getlist("categories"))
        st.push_enabled = request.form.get("push_enabled") == "1"
        st.muted = ",".join(k for k in m.NOTIFY_CATEGORIES if k not in on)
        st.quiet_hours = request.form.get("quiet_hours") == "1"
        db.session.merge(st)
        db.session.commit()
        flash("Notification settings saved.", "success")
        return redirect(url_for("mobile.settings"))
    devices = (m.PushSubscription.query.filter_by(user_id=current_user.id)
               .order_by(m.PushSubscription.created_at.desc()).all())
    return render_template("mobile/notification_settings.html", st=st, devices=devices,
                           categories=m.NOTIFY_CATEGORIES, vapid_public_key=vapid_keys()[0],
                           quiet=(m.QUIET_START_HOUR, m.QUIET_END_HOUR))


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
    flash("Device removed. It will no longer get phone alerts.", "success")
    return redirect(url_for("mobile.settings"))


@bp.route("/push/resubscribe", methods=["POST"])
@csrf.exempt
def resubscribe():
    """Called by the service worker when the browser rotates a subscription. No session or CSRF token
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


@bp.route("/push/test", methods=["POST"])
@roles_required(m.RESIDENT)
def test_push():
    ok, failed = send_test(current_user)
    if ok:
        flash(f"Test alert sent to {ok} device{'s' if ok != 1 else ''}. It should appear in a few seconds.", "success")
    elif failed:
        flash("The test alert could not be delivered. Turn phone alerts off and on again on this device.", "danger")
    else:
        flash("No device has phone alerts on yet. Tap “Turn on phone alerts” first.", "warning")
    return redirect(url_for("mobile.settings"))
