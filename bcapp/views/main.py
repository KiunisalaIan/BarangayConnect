from flask import Blueprint, abort, redirect, render_template, request, url_for, Response
from flask_login import current_user, login_required
from sqlalchemy import func

from .. import models as m
from ..extensions import db
from ..models import AssistanceRequest as Req
from ..models import Attachment, Match, Notification, Resource, utcnow
from ..storage import StorageError, get_storage

bp = Blueprint("main", __name__)


@bp.route("/favicon.svg")
def favicon():
    # On Vercel the CDN serves public/favicon.svg before this route is reached.
    from flask import send_from_directory, current_app
    import os
    return send_from_directory(os.path.join(current_app.root_path, "..", "public"), "favicon.svg")


@bp.route("/manifest.webmanifest")
def manifest():
    # Vercel's CDN serves these from public/ in production; these routes serve them locally.
    from flask import send_from_directory, current_app
    import os
    return send_from_directory(os.path.join(current_app.root_path, "..", "public"), "manifest.webmanifest",
                               mimetype="application/manifest+json")


@bp.route("/sw.js")
def service_worker():
    from flask import send_from_directory, current_app
    import os
    resp = send_from_directory(os.path.join(current_app.root_path, "..", "public"), "sw.js",
                               mimetype="application/javascript")
    resp.cache_control.no_cache = True
    return resp


@bp.route("/offline.html")
def offline():
    from flask import send_from_directory, current_app
    import os
    return send_from_directory(os.path.join(current_app.root_path, "..", "public"), "offline.html")


@bp.route("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("auth.login"))


def staff_queue(role, user):
    """Requests waiting on this role, highest advisory score first."""
    q = Req.query
    if role == m.KAGAWAD:
        q = q.filter((Req.status == m.ST_SUBMITTED) | ((Req.status == m.ST_INTAKE) & (Req.kagawad_id == user.id)))
        return q.order_by(Req.created_at).all()
    if role == m.SECRETARY:
        q = q.filter(Req.status.in_([m.ST_EVALUATION, m.ST_MATCHING, m.ST_MATCH_ACCEPTED, m.ST_DELIVERY_CHECK,
                                     m.ST_SCHEDULED]))
    elif role == m.CAPTAIN:
        q = q.filter(Req.status == m.ST_DECISION)
    elif role == m.TREASURER:
        q = q.filter(Req.status.in_([m.ST_STOCK_CHECK, m.ST_SCHEDULED, m.ST_DELIVERY_CHECK]))
    else:
        return []
    return q.order_by(Req.score_total.desc().nullslast(), Req.created_at).all()


@bp.route("/dashboard")
@login_required
def dashboard():
    u = current_user
    if u.role == m.RESIDENT:
        mine = Req.query.filter_by(resident_id=u.id).order_by(Req.created_at.desc()).all()
        stats = {
            "active": sum(1 for r in mine if r.is_open),
            "approved": sum(1 for r in mine if r.decision == "approved"),
            "completed": sum(1 for r in mine if r.status == m.ST_COMPLETED),
        }
        from .drives import visible_drives
        return render_template("dashboard_resident.html", requests=mine[:5], stats=stats,
                               drives=visible_drives(u)[:3])

    if u.role == m.PROVIDER:
        resources = Resource.query.filter_by(provider_id=u.id).order_by(Resource.updated_at.desc()).all()
        matches = Match.query.filter_by(provider_id=u.id).order_by(Match.created_at.desc()).all()
        stats = {
            "resources": sum(1 for r in resources if r.is_active),
            "pending": sum(1 for x in matches if x.status == "proposed"),
            "completed": sum(1 for x in matches if x.status == "handed_over"),
        }
        return render_template("dashboard_provider.html", resources=resources[:5], matches=matches[:5], stats=stats)

    if u.role == m.ADMIN:
        return redirect(url_for("admin.users"))

    counts = dict(db.session.query(Req.status, func.count()).group_by(Req.status).all())
    queue = staff_queue(u.role, u)
    from .resources import donations_to_verify
    listings, deliveries = donations_to_verify()
    return render_template("dashboard_staff.html", queue=queue, counts=counts,
                           pending_accounts=m.User.query.filter_by(status="pending").count(),
                           donations_waiting=len(listings) + len(deliveries))


@bp.route("/notifications")
@login_required
def notifications():
    tab = request.args.get("tab", "all")
    q = Notification.query.filter_by(user_id=current_user.id)
    total = q.count()
    if tab == "unread":
        q = q.filter(Notification.read_at.is_(None))
    items = q.order_by(Notification.created_at.desc()).limit(100).all()
    return render_template("notifications.html", items=items, tab=tab, total=total)


@bp.route("/notifications/<int:nid>/open", methods=["POST"])
@login_required
def open_notification(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first_or_404()
    if not n.read_at:
        n.read_at = utcnow()
        db.session.commit()
    return redirect(n.link or url_for("main.notifications"))


@bp.route("/notifications/read-all", methods=["POST"])
@login_required
def read_all():
    Notification.query.filter_by(user_id=current_user.id, read_at=None).update({"read_at": utcnow()})
    db.session.commit()
    return redirect(url_for("main.notifications"))


def can_view_attachment(att, user):
    if user.role == m.ADMIN or user.is_staff:
        return True
    if att.user_id and att.user_id == user.id:
        return True
    if att.request is not None:
        if att.request.resident_id == user.id:
            return True
        if user.role == m.PROVIDER:
            # Providers see evidence only for a request they accepted, and never the purok clearance.
            accepted = any(x.provider_id == user.id and x.status in ("accepted", "delivered", "handed_over")
                           for x in att.request.matches)
            return accepted and att.kind != "purok_clearance"
    return False


@bp.route("/files/<int:att_id>")
@login_required
def file(att_id):
    att = db.session.get(Attachment, att_id) or abort(404)
    if not can_view_attachment(att, current_user):
        abort(403)
    try:
        data = get_storage().read(att.storage_key)
    except (StorageError, FileNotFoundError):
        abort(404)
    disposition = "inline" if (att.content_type or "").startswith(("image/", "application/pdf")) else "attachment"
    return Response(data, mimetype=att.content_type or "application/octet-stream", headers={
        "Content-Disposition": f'{disposition}; filename="{att.filename}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })


@bp.app_errorhandler(403)
def forbidden(e):
    return render_template("error.html", code=403, title="You don't have access to this page",
                           message="This page belongs to another role or another person's request."), 403


@bp.app_errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, title="Page not found",
                           message="The record may have moved or the link is incomplete."), 404
