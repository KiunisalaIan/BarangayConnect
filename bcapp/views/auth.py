import hmac
import os

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func

from ..extensions import db
from ..models import ADMIN, PROVIDER, PUROK_COUNT, RESIDENT, Attachment, User, utcnow
from ..services import assign_account_id, audit, notify_role, temp_id
from ..storage import StorageError, store_upload

bp = Blueprint("auth", __name__)

DEMO_ROLES = ["resident", "kagawad", "secretary", "captain", "treasurer", "provider", "admin"]


def demo_accounts():
    """One sign-in shortcut per role, from seeded demo accounts. Turn off with SHOW_DEMO_ACCOUNTS=0."""
    out = []
    for role in DEMO_ROLES:
        u = User.query.filter_by(role=role, status="verified", is_demo=True).order_by(User.id).first()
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
                user.last_login_at = utcnow()
                audit("Signed in", user, actor=user)
                db.session.commit()
                if user.must_change_password:
                    return redirect(url_for("auth.change_password"))
                nxt = request.args.get("next") or ""
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("main.dashboard"))
        else:
            flash("That ID or password is not right.", "danger")
    show_demo = current_app.config.get("SHOW_DEMO_ACCOUNTS", True)
    return render_template("auth/login.html", demo_accounts=demo_accounts() if show_demo else [])


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


def register_account(kind, form, files):
    """Self-registration shared by the website and the mobile app. Returns (user, errors);
    on success the user, document and audit entry are added and committed."""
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
    if email and User.query.filter(func.lower(User.email) == email).first():
        errors.append("An account with this email already exists.")
    if not form.get("consent"):
        errors.append("Please confirm the information is true and accept the privacy policy.")
    try:
        purok = int(form.get("purok") or 0)
    except ValueError:
        purok = 0
    if kind == RESIDENT and not 1 <= purok <= PUROK_COUNT:
        errors.append("Choose your purok.")
    doc = files.get("document")
    if not doc or not doc.filename:
        errors.append("Attach a verification document.")
    if errors:
        return None, errors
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
        return None, [str(e)]
    db.session.add(Attachment(user_id=user.id, kind="verification", filename=fname,
                              storage_key=key, content_type=ctype, size=size, uploaded_by_id=user.id))
    audit("Registered account", user, f"{user.role_label} self-registration", actor=user)
    notify_role("secretary", "New account to verify",
                f"{user.full_name} registered as {user.role_label.lower()}.",
                url_for("admin.verification"), "shield")
    db.session.commit()
    return user, []


@bp.route("/register", methods=["GET", "POST"])
def register():
    kind = request.values.get("type", RESIDENT)
    if kind not in (RESIDENT, PROVIDER):
        kind = RESIDENT
    form = request.form
    if request.method == "POST":
        user, errors = register_account(kind, form, request.files)
        if user:
            return render_template("auth/registered.html", user=user)
        for e in errors:
            flash(e, "danger")
    return render_template("auth/register.html", kind=kind, form=form)


# ------------------------------------------------------------------ passwords

COMMON = {"password", "password123", "12345678", "123456789", "1234567890", "qwerty123", "barangay",
          "barangay123", "gusa1234", "demo1234", "iloveyou", "admin123", "letmein123"}


def password_problem(user, pw, pw2):
    minimum = 8 if user is not None and user.role in (RESIDENT, PROVIDER) else 10
    if len(pw) < minimum:
        return f"Use at least {minimum} characters."
    if pw != pw2:
        return "The two passwords do not match."
    if pw.lower() in COMMON or (user is not None and pw.upper() == (user.account_id or "").upper()):
        return "That password is too easy to guess. Pick another."
    return None


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    forced = current_user.must_change_password
    if request.method == "POST":
        f = request.form
        pw, pw2 = f.get("password") or "", f.get("password2") or ""
        if not current_user.check_password(f.get("current") or ""):
            flash("Your current password is not right.", "danger")
        elif current_user.check_password(pw):
            flash("Choose a password different from the current one.", "danger")
        elif (problem := password_problem(current_user, pw, pw2)):
            flash(problem, "danger")
        else:
            current_user.set_password(pw)
            current_user.must_change_password = False
            # Sign the mobile app out everywhere: it signed in with the old password.
            from ..models import ApiToken
            ApiToken.query.filter_by(user_id=current_user.id).delete(synchronize_session=False)
            audit("Changed own password", current_user)
            db.session.commit()
            flash("Password changed.", "success")
            return redirect(url_for("main.dashboard"))
    return render_template("auth/change_password.html", forced=forced)


@bp.before_app_request
def require_password_change():
    """Accounts with a temporary password can do nothing else until they choose their own."""
    if (current_user.is_authenticated and current_user.must_change_password
            and request.blueprint != "api"  # the mobile API answers in JSON (see views/api.py)
            and request.endpoint not in ("auth.change_password", "auth.logout", "static", "main.favicon")):
        return redirect(url_for("auth.change_password"))
    return None


# ------------------------------------------------------------------ first admin

def real_admin_exists():
    return User.query.filter_by(role=ADMIN, status="verified", is_demo=False).first() is not None


def setup_token():
    return os.environ.get("SETUP_TOKEN") or current_app.config.get("SETUP_TOKEN") or ""


@bp.route("/setup", methods=["GET", "POST"])
def setup_admin():
    """One-time creation of the first real administrator.

    Works only while SETUP_TOKEN is set in the hosting settings AND no real admin exists yet.
    The token never appears in the code or the page; the person typing it proves they control the deployment."""
    token = setup_token()
    if not token or real_admin_exists():
        abort(404)
    f = request.form
    if request.method == "POST":
        name = (f.get("full_name") or "").strip()
        email = (f.get("email") or "").strip().lower()
        pw, pw2 = f.get("password") or "", f.get("password2") or ""
        if not hmac.compare_digest((f.get("token") or "").encode(), token.encode()):
            flash("The setup code is not right.", "danger")
        elif not name or not email:
            flash("Enter the administrator's name and email.", "danger")
        elif User.query.filter(func.lower(User.email) == email).first():
            flash("An account with this email already exists.", "danger")
        elif (problem := password_problem(None, pw, pw2)):
            flash(problem, "danger")
        else:
            from ..cli import create_admin
            u = create_admin(name, email, pw, actor_note="/setup page")
            login_user(u)
            flash(f"Administrator {u.account_id} created. Remove SETUP_TOKEN from the hosting settings now.", "success")
            return redirect(url_for("admin.users"))
    return render_template("auth/setup.html", form=f)
