from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from flask import current_app
from flask_login import current_user

from . import models as m
from .services import unread_count

MANILA = ZoneInfo("Asia/Manila")

# (label, icon, endpoint, kwargs)
NAV = {
    m.RESIDENT: [
        ("Dashboard", "home", "main.dashboard", {}),
        ("New request", "plus", "requests.new", {}),
        ("My requests", "file", "requests.index", {}),
        ("Donation drives", "megaphone", "drives.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
        ("Notification settings", "settings", "settings.notifications", {}),
    ],
    m.PROVIDER: [
        ("Dashboard", "home", "main.dashboard", {}),
        ("My resources", "resource", "resources.index", {}),
        ("Open needs", "heart", "resources.needs", {}),
        ("My matches", "match", "resources.matches", {}),
        ("Donation drives", "megaphone", "drives.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
    ],
    m.KAGAWAD: [
        ("My work queue", "home", "main.dashboard", {}),
        ("File for a resident", "plus", "requests.new", {}),
        ("Verify donations", "heart", "resources.verify_list", {}),
        ("All requests", "file", "requests.index", {}),
        ("Donation drives", "megaphone", "drives.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
    ],
    m.SECRETARY: [
        ("My work queue", "home", "main.dashboard", {}),
        ("File for a resident", "plus", "requests.new", {}),
        ("Donor matching", "match", "matching.board", {}),
        ("Verify donations", "heart", "resources.verify_list", {}),
        ("All requests", "file", "requests.index", {}),
        ("Account verification", "shield", "admin.verification", {}),
        ("Reports & audit", "report", "reports.index", {}),
        ("Donation drives", "megaphone", "drives.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
    ],
    m.CAPTAIN: [
        ("Decisions", "home", "main.dashboard", {}),
        ("Donor matching", "match", "matching.board", {}),
        ("Verify donations", "heart", "resources.verify_list", {}),
        ("All requests", "file", "requests.index", {}),
        ("Reports & audit", "report", "reports.index", {}),
        ("Donation drives", "megaphone", "drives.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
    ],
    m.TREASURER: [
        ("Stock & releases", "home", "main.dashboard", {}),
        ("Barangay stock", "resource", "resources.index", {}),
        ("Verify donations", "heart", "resources.verify_list", {}),
        ("All requests", "file", "requests.index", {}),
        ("Reports & audit", "report", "reports.index", {}),
        ("Donation drives", "megaphone", "drives.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
    ],
    m.ADMIN: [
        ("Users & access", "user", "admin.users", {}),
        ("Account verification", "shield", "admin.verification", {}),
        ("Reports & audit", "report", "reports.index", {}),
        ("Notifications", "bell", "main.notifications", {}),
    ],
}

PORTAL_LABEL = {
    m.RESIDENT: "Resident portal",
    m.PROVIDER: "Provider portal",
    m.ADMIN: "System administration",
}


def to_local(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(MANILA)
    return value


def fmt_dt(value, with_time=True):
    value = to_local(value)
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%b %d, %Y · %I:%M %p") if with_time else value.strftime("%b %d, %Y")
    if isinstance(value, date):
        return value.strftime("%b %d, %Y")
    return str(value)


def register(app):
    app.jinja_env.globals["M"] = m  # also visible inside imported macros
    app.jinja_env.filters["dt"] = fmt_dt
    app.jinja_env.filters["d"] = lambda v: fmt_dt(v, with_time=False)

    @app.context_processor
    def inject():
        ctx = {
            "M": m,
            "barangay_name": current_app.config["BARANGAY_NAME"],
            "now_local": datetime.now(MANILA),
            "android_app_url": current_app.config.get("ANDROID_APP_URL", ""),
        }
        if current_user.is_authenticated:
            ctx["nav_items"] = NAV.get(current_user.role, [])
            ctx["portal_label"] = PORTAL_LABEL.get(current_user.role, "Barangay operations")
            ctx["unread_notifications"] = unread_count(current_user)
        return ctx
