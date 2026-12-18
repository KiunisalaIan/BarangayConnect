import csv
import io

from flask import Blueprint, Response, render_template, request
from sqlalchemy import func

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..models import AssistanceRequest as Req
from ..models import AuditLog, Match, User
from ..template_helpers import fmt_dt

bp = Blueprint("reports", __name__, url_prefix="/reports")
VIEWERS = (m.SECRETARY, m.CAPTAIN, m.TREASURER, m.ADMIN)


@bp.route("/")
@roles_required(*VIEWERS)
def index():
    total = Req.query.count()
    by_status = dict(db.session.query(Req.status, func.count()).group_by(Req.status).all())
    by_category = dict(db.session.query(Req.category, func.count()).group_by(Req.category).all())
    approved = Req.query.filter_by(decision="approved").count()
    completed = by_status.get(m.ST_COMPLETED, 0)
    accepted_matches = Match.query.filter(Match.status.in_(["accepted", "delivered", "handed_over"])).count()
    providers = (db.session.query(User, func.count(Match.id))
                 .join(Match, Match.provider_id == User.id)
                 .filter(Match.status.in_(["accepted", "delivered", "handed_over"]))
                 .group_by(User.id).order_by(func.count(Match.id).desc()).limit(5).all())
    term = (request.args.get("q") or "").strip()
    logs = AuditLog.query
    if term:
        like = f"%{term}%"
        logs = logs.filter((AuditLog.actor_name.ilike(like)) | (AuditLog.action.ilike(like)) |
                           (AuditLog.entity_ref.ilike(like)) | (AuditLog.details.ilike(like)))
    logs = logs.order_by(AuditLog.created_at.desc()).limit(200).all()
    return render_template("reports.html", total=total, by_status=by_status, by_category=by_category,
                           approved=approved, completed=completed, accepted_matches=accepted_matches,
                           providers=providers, logs=logs, term=term)


@bp.route("/requests.csv")
@roles_required(*VIEWERS)
def export():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Reference", "Resident", "Purok", "Category", "Item", "Quantity", "Unit", "Urgency", "Status",
                "Score", "Decision", "Decision reason", "Path", "Release date", "Supplied", "Shortfall",
                "Filed", "Handed over"])
    for r in Req.query.order_by(Req.created_at).all():
        w.writerow([r.ref, r.resident.full_name, r.purok, r.category_label, r.item_name, r.quantity, r.unit,
                    r.urgency_label, r.status_label, r.score_total or "", r.decision or "", r.decision_reason or "",
                    r.fulfillment_path or "", r.release_date or "", r.quantity_supplied if r.quantity_supplied is not None else "",
                    r.shortfall if r.shortfall is not None else "", fmt_dt(r.created_at), fmt_dt(r.handed_over_at)])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=barangayconnect-requests.csv"})
