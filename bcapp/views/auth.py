from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func

from ..extensions import db
from ..models import PROVIDER, RESIDENT, Attachment, User
from ..services import assign_account_id, audit, notify_role, temp_id
from ..storage import StorageError, store_upload

bp = Blueprint("auth", __name__)

DEMO_ROLES = ["resident", "kagawad", "secretary", "captain", "treasurer", "provider", "admin"]


def demo_accounts():
    """One sign-in shortcut per role, from seeded demo accounts. Turn off with SHOW_DEMO_ACCOUNTS=0."""
    out = []
    for role in DEMO_ROLES:
        u = User.query.filter_by(role=role, status="verified").filter(User.email.like("%@example.com")).order_by(User.id).first()
        if u:
            out.append((role.capitalize(), u.account_id))
    return out


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        ident = (request.form.get("account") or "").strip()
        password = request.form.get("password") or ""
        user = User.query.filter(
            (func.upper(User.account_id) == ident.upper()) | (func.lower(User.email) == ident.lower())
        ).first()
        if user and user.check_password(password):
            if user.status == "disabled":
                flash("This account has been disabled. Please contact the barangay office.", "danger")
            else:
                login_user(user, remember=bool(request.form.get("remember")))
                audit("Signed in", user, actor=user)
                db.session.commit()
                return redirect(request.args.get("next") or url_for("main.dashboard"))
        else:
            flash("That ID or password is not right.", "danger")
    show_demo = current_app.config.get("SHOW_DEMO_ACCOUNTS", True)
    return render_template("auth/login.html", demo_accounts=demo_accounts() if show_demo else [])


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/register", methods=["GET", "POST"])
def register():
    kind = request.values.get("type", RESIDENT)
    if kind not in (RESIDENT, PROVIDER):
        kind = RESIDENT
    form = request.form
    if request.method == "POST":
        errors = []
        name = (form.get("full_name") or "").strip()
        email = (form.get("email") or "").strip().lower()
        pw = form.get("password") or ""
        if not name or not email or not form.get("mobile"):
            errors.append("Fill in every required field.")
        if len(pw) < 8:
            errors.append("Use a password of at least 8 characters.")
        if pw != form.get("password2"):
            errors.append("The two passwords do not match.")
        if User.query.filter(func.lower(User.email) == email).first():
            errors.append("An account with this email already exists.")
        if not form.get("consent"):
            errors.append("Please confirm the information is true and accept the privacy policy.")
        purok = form.get("purok", type=int)
        if kind == RESIDENT and not (purok and 1 <= purok <= current_app.config["PUROK_COUNT"]):
            errors.append("Choose your purok.")
        doc = request.files.get("document")
        if not doc or not doc.filename:
            errors.append("Attach a verification document.")
        if not errors:
            user = User(account_id=temp_id(), role=kind, full_name=name, email=email,
                        mobile=form.get("mobile"), address=form.get("address"),
                        purok=purok if kind == RESIDENT else None,
                        org_type=form.get("org_type") if kind == PROVIDER else None,
                        contact_person=form.get("contact_person") if kind == PROVIDER else None,
                        coverage=form.get("coverage") if kind == PROVIDER else None,
                        status="pending")
            user.set_password(pw)
            db.session.add(user)
            db.session.flush()
            assign_account_id(user)
            try:
                key, fname, ctype, size = store_upload(doc, f"accounts/{user.account_id}")
            except StorageError as e:
                db.session.rollback()
                errors.append(str(e))
            else:
                db.session.add(Attachment(user_id=user.id, kind="verification", filename=fname,
                                          storage_key=key, content_type=ctype, size=size,
                                          uploaded_by_id=user.id))
                audit("Registered account", user, f"{user.role_label} self-registration", actor=user)
                notify_role("secretary", "New account to verify",
                            f"{user.full_name} registered as {user.role_label.lower()}.",
                            url_for("admin.verification"), "shield")
                db.session.commit()
                return render_template("auth/registered.html", user=user)
        for e in errors:
            flash(e, "danger")
    return render_template("auth/register.html", kind=kind, form=form)
