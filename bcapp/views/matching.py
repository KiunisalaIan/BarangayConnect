"""Matching board: every approved request waiting for a donor, paired by priority."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import models as m
from ..decorators import roles_required
from ..dss import W_COVER, W_FIT, W_QTY, W_RECORD, matching_board
from ..extensions import db
from ..models import AssistanceRequest as Req
from ..models import Resource
from .requests import _Stop, propose_match

bp = Blueprint("matching", __name__, url_prefix="/matching")


@bp.route("/")
@roles_required(m.SECRETARY, m.CAPTAIN, m.ADMIN)
def board():
    rows = matching_board()
    waiting_reply = (Req.query.filter(Req.status == m.ST_MATCH_PROPOSED)
                     .order_by(Req.score_total.desc().nullslast()).all())
    return render_template("matching/board.html", rows=rows, waiting_reply=waiting_reply,
                           weights=(("Item fit", W_FIT), ("Quantity", W_QTY), ("Coverage", W_COVER),
                                    ("Track record", W_RECORD)))


@bp.route("/propose", methods=["POST"])
@roles_required(m.SECRETARY)
def propose():
    """Send the chosen suggestions to donors. Each pair is 'request_id:resource_id'."""
    sent, skipped = 0, 0
    for pair in request.form.getlist("pair"):
        try:
            req_id, res_id = (int(x) for x in pair.split(":"))
        except ValueError:
            continue
        req, res = db.session.get(Req, req_id), db.session.get(Resource, res_id)
        if (not req or not res or req.status != m.ST_MATCHING or not res.provider_id
                or res.category != req.category or res.provider.status != "verified"):
            skipped += 1
            continue
        try:
            propose_match(req, res, current_user)
            db.session.commit()
            sent += 1
        except _Stop:
            db.session.rollback()
            skipped += 1
    if sent:
        flash(f"Sent {sent} proposal{'s' if sent != 1 else ''} to donors. They will accept or decline.", "success")
    if skipped:
        flash(f"{skipped} pairing{'s' if skipped != 1 else ''} skipped because the request or stock changed. "
              "The board has been refreshed.", "warning")
    return redirect(url_for("matching.board"))
