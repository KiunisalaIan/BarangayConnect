"""Resident notification settings on the website. The mobile app edits the same settings through the API."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..push import is_configured, send_test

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
    devices = (m.PushDevice.query.filter_by(user_id=current_user.id)
               .order_by(m.PushDevice.created_at.desc()).all())
    return render_template("settings/notifications.html", st=settings_for(current_user), devices=devices,
                           categories=m.NOTIFY_CATEGORIES, quiet=(m.QUIET_START_HOUR, m.QUIET_END_HOUR),
                           push_ready=is_configured())


@bp.route("/devices/<int:device_id>/remove", methods=["POST"])
@roles_required(m.RESIDENT)
def remove_device(device_id):
    m.PushDevice.query.filter_by(id=device_id, user_id=current_user.id).delete(synchronize_session=False)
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
        flash("No phone is registered yet. Install the BarangayConnect app and sign in.", "warning")
    return redirect(url_for("settings.notifications"))
