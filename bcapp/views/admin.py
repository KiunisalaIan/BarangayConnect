"""Technical administrator: user access. Secretary and admin: account verification.
Admins have no action on assistance requests (they cannot approve)."""
import secrets

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..models import Attachment, Resource, User, utcnow
from ..services import assign_account_id, audit, notify, temp_id

bp = Blueprint("admin", __name__, url_prefix="/admin")

_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes such as l/1, o/0


def temporary_password():
    """Readable one-time password, e.g. 'kq7m-3xpa-9ftw'. The user must replace it at first sign-in."""
    return "-".join("".join(secrets.choice(_ALPHABET) for _ in range(4)) for _ in range(3))


@bp.route("/users")
@roles_required(m.ADMIN)
def users():
    role = request.args.get("role", "")
    q = User.query
    if role:
        q = q.filter_by(role=role)
    demo_active = User.query.filter_by(is_demo=True).filter(User.status != "disabled").count()
    return render_template("admin/users.html", rows=q.order_by(User.role, User.full_name).all(), role=role,
                           demo_active=demo_active)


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
        if not errors:
            created = user is None
            if created:
                user = User(account_id=temp_id(), created_by_id=current_user.id)
                db.session.add(user)
            changes = []
            for field, val in (("full_name", name), ("email", email), ("role", role), ("status", status),
                               ("mobile", f.get("mobile") or None), ("purok", f.get("purok", type=int))):
                if getattr(user, field) != val:
                    changes.append(f"{field}: {getattr(user, field)} → {val}")
                    setattr(user, field, val)
            if status == "verified" and not user.verified_at:
                user.verified_at, user.verified_by_id = utcnow(), current_user.id
            temp = None
            if created or f.get("reset_password"):
                # Admins never choose or see a lasting password: they hand over a one-time one.
                temp = temporary_password()
                user.set_password(temp)
                user.must_change_password = True
                changes.append("temporary password issued")
            db.session.flush()
            if created:
                assign_account_id(user)
            audit("Created account" if created else "Changed account", user, "; ".join(changes))
            db.session.commit()
            if temp:
                return (render_template("admin/temp_password.html", user=user, temp=temp, created=created), 200,
                        {"Cache-Control": "no-store"})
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
           url_for("main.dashboard"), "shield", category="account")
    db.session.commit()
    flash(f"{user.full_name} marked {decision}.", "success")
    return redirect(url_for("admin.verification"))


@bp.route("/demo/retire", methods=["POST"])
@roles_required(m.ADMIN)
def retire_demo():
    """Disable every demo account and hide simulated listings. Records stay (audit history is permanent)."""
    if current_user.is_demo:
        flash("Sign in with a real administrator account to retire the demo data.", "warning")
        return redirect(url_for("admin.users"))
    demo = User.query.filter_by(is_demo=True).filter(User.status != "disabled").all()
    for u in demo:
        u.status = "disabled"
    hidden = Resource.query.filter_by(is_simulated=True, is_active=True).update({"is_active": False})
    audit("Retired demo data", None, f"{len(demo)} demo accounts disabled; {hidden} simulated listings hidden")
    db.session.commit()
    flash(f"Disabled {len(demo)} demo accounts and hid {hidden} simulated listings.", "success")
    return redirect(url_for("admin.users"))
