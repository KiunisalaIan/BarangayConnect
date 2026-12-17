"""Donation drives: officials announce that a drive is open for selected puroks.

Residents see the open drives that cover their purok; donors see every open drive so they can
pledge items for it. Announcing notifies verified residents of the chosen puroks and verified donors.
"""
from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..models import DonationDrive, User, puroks_text, utcnow
from ..services import audit, notify
from .resources import parse_date

bp = Blueprint("drives", __name__, url_prefix="/drives")

ANNOUNCERS = m.STAFF_ROLES


def visible_drives(user):
    """Drives this user may see, newest first. Staff and admin see all; others only open ones."""
    rows = DonationDrive.query.order_by(DonationDrive.starts_on.desc(), DonationDrive.created_at.desc()).all()
    if user.is_staff or user.role == m.ADMIN:
        return rows
    rows = [d for d in rows if d.is_open]
    if user.role == m.RESIDENT:
        rows = [d for d in rows if d.covers(user.purok)]
    return rows


@bp.route("/")
@login_required
def index():
    return render_template("drives/index.html", rows=visible_drives(current_user), today=date.today(),
                           can_announce=current_user.role in ANNOUNCERS)


@bp.route("/new", methods=["GET", "POST"])
@roles_required(*ANNOUNCERS)
def new():
    f = request.form
    if request.method == "POST":
        title = (f.get("title") or "").strip()
        details = (f.get("details") or "").strip()
        starts, ends = parse_date(f.get("starts_on")), parse_date(f.get("ends_on"))
        picked = {p for p in f.getlist("puroks", type=int) if 1 <= p <= m.PUROK_COUNT}
        errors = []
        if not title or not details:
            errors.append("Give the drive a title and say what is needed.")
        if f.get("category") not in m.CATEGORIES:
            errors.append("Choose a category.")
        if not starts:
            errors.append("Enter the start date.")
        if ends and starts and ends < starts:
            errors.append("The end date is before the start date.")
        if errors:
            for e in errors:
                flash(e, "danger")
        else:
            drive = DonationDrive(title=title, category=f["category"], details=details, puroks=puroks_text(picked),
                                  starts_on=starts, ends_on=ends, created_by_id=current_user.id)
            db.session.add(drive)
            db.session.flush()
            audit("Announced donation drive", drive, f"{title} · {drive.category_label} · {drive.puroks}")
            link = url_for("drives.index")
            when = starts.strftime("%b %d, %Y") + (f" to {ends.strftime('%b %d, %Y')}" if ends else "")
            residents = User.query.filter_by(role=m.RESIDENT, status="verified")
            if picked and len(picked) < m.PUROK_COUNT:
                residents = residents.filter(User.purok.in_(sorted(picked)))
            for r in residents.all():
                notify(r, "Donation drive in your purok", f"{title} ({when}).", link, "megaphone", category="drives")
            for p in User.query.filter_by(role=m.PROVIDER, status="verified").all():
                notify(p, "New donation drive", f"{title} for {drive.puroks} ({when}).", link, "megaphone")
            db.session.commit()
            flash("Donation drive announced.", "success")
            return redirect(url_for("drives.index"))
    picked = f.getlist("puroks", type=int) if request.method == "POST" else []
    return render_template("drives/form.html", form=f, picked=picked, today=date.today())


@bp.route("/<int:did>/close", methods=["POST"])
@roles_required(*ANNOUNCERS)
def close(did):
    drive = db.get_or_404(DonationDrive, did)
    if drive.status == "open":
        drive.status, drive.closed_at = "closed", utcnow()
        audit("Closed donation drive", drive, drive.title)
        db.session.commit()
        flash("Drive closed.", "success")
    return redirect(url_for("drives.index"))
