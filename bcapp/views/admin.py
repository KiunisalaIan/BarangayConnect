"""Technical administrator: user access. Secretary and admin: account verification.
Admins have no action on assistance requests (they cannot approve)."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..models import Attachment, User, utcnow
from ..services import assign_account_id, audit, notify, temp_id

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users")
@roles_required(m.ADMIN)
def users():
    role = request.args.get("role", "")
    q = User.query
    if role:
        q = q.filter_by(role=role)
    return render_template("admin/users.html", rows=q.order_by(User.role, User.full_name).all(), role=role)


@bp.route("/users/new", methods=["GET", "POST"])
@bp.route("/users/<int:uid>", methods=["GET", "POST"])
@roles_required(m.ADMIN)
def user_form(uid=None):
    user = db.session.get(User, uid) if uid else None
    if uid and not user:
        abort(404)
    f = request.form
    if request.method == "POST":
        name = (f.get("full_name") or "").strip()
        email = (f.get("email") or "").strip().lower() or None
        role = f.get("role")
        status = f.get("status")
        errors = []
        if not name or role not in m.ROLE_LABELS or status not in ("pending", "verified", "rejected", "disabled"):
            errors.append("Fill in name, role and status.")
        if email and User.query.filter(func.lower(User.email) == email, User.id != (uid or 0)).first():
            errors.append("Another account uses this email.")
        if user and user.id == current_user.id and (role != m.ADMIN or status != "verified"):
            errors.append("You can't remove your own admin access.")
        if not user and not f.get("password"):
            errors.append("Set a starting password.")
        if not errors:
            created = user is None
            if created:
                user = User(account_id=temp_id(), created_by_id=current_user.id)
                db.session.add(user)
            changes = []
            for field, val in (("full_name", name), ("email", email), ("role", role), ("status", status),
                               ("mobile", f.get("mobile")), ("purok", f.get("purok", type=int))):
                if getattr(user, field) != val:
                    changes.append(f"{field}: {getattr(user, field)} → {val}")
                    setattr(user, field, val)
            if status == "verified" and not user.verified_at:
                user.verified_at, user.verified_by_id = utcnow(), current_user.id
            if f.get("password"):
                user.set_password(f["password"])
                changes.append("password reset")
            db.session.flush()
            if created:
                assign_account_id(user)
            audit("Created account" if created else "Changed account", user, "; ".join(changes))
            db.session.commit()
            flash(f"Saved {user.account_id}.", "success")
            return redirect(url_for("admin.users"))
        for e in errors:
            flash(e, "danger")
    return render_template("admin/user_form.html", user=user, form=f)


@bp.route("/verification")
@roles_required(m.SECRETARY, m.ADMIN)
def verification():
    pending = User.query.filter_by(status="pending").order_by(User.created_at).all()
    docs = {a.user_id: a for a in Attachment.query.filter(Attachment.user_id.in_([u.id for u in pending] or [0])).all()}
    return render_template("admin/verification.html", pending=pending, docs=docs)


@bp.route("/verification/<int:uid>", methods=["POST"])
@roles_required(m.SECRETARY, m.ADMIN)
def verify(uid):
    user = db.session.get(User, uid) or abort(404)
    decision = request.form.get("decision")
    note = (request.form.get("note") or "").strip()
    if user.status != "pending" or decision not in ("verified", "rejected"):
        flash("This account is not waiting for verification.", "warning")
        return redirect(url_for("admin.verification"))
    if decision == "rejected" and not note:
        flash("Give a reason when rejecting an account.", "warning")
        return redirect(url_for("admin.verification"))
    user.status = decision
    user.verified_at, user.verified_by_id = utcnow(), current_user.id
    audit("Verified account" if decision == "verified" else "Rejected account", user, note)
    notify(user, "Account verified" if decision == "verified" else "Account not verified",
           "You can now use all BarangayConnect services." if decision == "verified" else f"Reason: {note}",
           url_for("main.dashboard"), "shield")
    db.session.commit()
    flash(f"{user.full_name} marked {decision}.", "success")
    return redirect(url_for("admin.verification"))
