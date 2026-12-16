"""Resource registry (provider listings and barangay stock) and provider match responses."""
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..models import Match, Resource, puroks_text, utcnow
from ..services import audit, notify, notify_role, request_link
from ..storage import StorageError
from ..dss import explain, open_needs_for
from .requests import close_other_offers, record_handover


def parse_date(value):
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


bp = Blueprint("resources", __name__, url_prefix="/resources")

OWNERS = (m.PROVIDER, m.TREASURER)


def owned_query():
    if current_user.role == m.PROVIDER:
        return Resource.query.filter_by(provider_id=current_user.id)
    return Resource.query.filter(Resource.provider_id.is_(None))  # treasurer: barangay stock


@bp.route("/")
@roles_required(*OWNERS)
def index():
    rows = owned_query().order_by(Resource.is_active.desc(), Resource.category, Resource.name).all()
    return render_template("resources/index.html", rows=rows)


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:rid>/edit", methods=["GET", "POST"])
@roles_required(*OWNERS)
def edit(rid=None):
    res = owned_query().filter_by(id=rid).first_or_404() if rid else None
    if current_user.role == m.PROVIDER and current_user.status != "verified":
        flash("Your organization must be verified before listing resources.", "warning")
        return redirect(url_for("main.dashboard"))
    f = request.form
    if request.method == "POST":
        qty = f.get("quantity_available", type=int)
        is_food = f.get("item_kind") == "food"
        delivery, expiry = parse_date(f.get("delivery_date")), parse_date(f.get("expiry_date"))
        puroks = puroks_text(f.getlist("puroks", type=int))
        errors = []
        if f.get("category") not in m.CATEGORIES or not (f.get("name") or "").strip() or qty is None or qty < 0:
            errors.append("Fill in the item name, category and a quantity of 0 or more.")
        if current_user.role == m.PROVIDER and not delivery:
            errors.append("Enter the delivery date: when the items will reach the barangay for distribution.")
        if is_food and not expiry:
            errors.append("Food items need an expiry date.")
        if is_food and expiry and delivery and expiry < delivery:
            errors.append("The expiry date is before the delivery date.")
        if errors:
            for e in errors:
                flash(e, "danger")
        else:
            created = res is None
            if created:
                res = Resource(provider_id=current_user.id if current_user.role == m.PROVIDER else None,
                               is_simulated=current_user.is_simulated)
                db.session.add(res)
            before = res.quantity_available
            res.name = f["name"].strip()
            res.category = f["category"]
            res.quantity_available = qty
            res.unit = (f.get("unit") or "pcs").strip()
            res.coverage = puroks
            res.notes = (f.get("notes") or "").strip()
            res.delivery_date = delivery
            res.is_food = is_food
            res.expiry_date = expiry if is_food else None
            res.is_active = bool(f.get("is_active")) or created
            db.session.flush()
            detail = f"{res.name}: {qty} {res.unit}" + ("" if created else f" (was {before})") + f" · {res.coverage}"
            if delivery:
                detail += f" · delivery {delivery.isoformat()}"
            if res.expiry_date:
                detail += f" · expires {res.expiry_date.isoformat()}"
            audit("Added resource" if created else "Updated resource", res, detail)
            db.session.commit()
            flash("Resource saved.", "success")
            return redirect(url_for("resources.index"))
    return render_template("resources/form.html", res=res, form=f)


# ------------------------------------------------------------ provider matches

@bp.route("/matches")
@roles_required(m.PROVIDER)
def matches():
    rows = Match.query.filter_by(provider_id=current_user.id).order_by(Match.created_at.desc()).all()
    return render_template("provider/matches.html", rows=rows)


def my_match(mid):
    match = db.session.get(Match, mid)
    if not match or match.provider_id != current_user.id:
        abort(404)
    return match


@bp.route("/matches/<int:mid>")
@roles_required(m.PROVIDER)
def match_detail(mid):
    match = my_match(mid)
    # Resident identity stays private until the provider accepts.
    reveal = match.status in ("accepted", "handed_over")
    return render_template("provider/match_detail.html", match=match, req=match.request, reveal=reveal)


@bp.route("/matches/<int:mid>/respond", methods=["POST"])
@roles_required(m.PROVIDER)
def respond(mid):
    match = my_match(mid)
    req = match.request
    answer = request.form.get("answer")
    note = (request.form.get("note") or "").strip()
    if match.status != "proposed" or req.status != m.ST_MATCH_PROPOSED or answer not in ("accept", "decline"):
        flash("This match can no longer be answered.", "warning")
        return redirect(url_for("resources.match_detail", mid=mid))
    delivery = parse_date(request.form.get("delivery_date"))
    if answer == "accept" and (not delivery or delivery < date.today()):
        flash("Enter the date you will deliver the items to the barangay (today or later).", "warning")
        return redirect(url_for("resources.match_detail", mid=mid))
    if answer == "accept" and match.resource.is_food and match.resource.expiry_date and delivery > match.resource.expiry_date:
        flash(f"That date is after the food expires ({match.resource.expiry_date.isoformat()}).", "warning")
        return redirect(url_for("resources.match_detail", mid=mid))
    match.response_note, match.responded_at = note, utcnow()
    if answer == "accept":
        match.status = "accepted"
        match.delivery_date = delivery
        req.status = m.ST_MATCH_ACCEPTED
        close_other_offers(req, keep=match)
        audit("Provider accepted match", match,
              f"{match.quantity} {req.unit} reserved, delivery {delivery.isoformat()}. {note}".strip())
        notify(req.resident, "A donor accepted your request",
               f"{current_user.full_name} will provide {req.item_name} for {req.ref} (delivery to the barangay "
               f"{delivery.strftime('%b %d, %Y')}). The barangay will coordinate the handover.",
               request_link(req), "match", category="delivery")
    else:
        match.status = "declined"
        req.status = m.ST_MATCHING
        audit("Provider declined match", match, note)
    notify_role(m.SECRETARY, f"Provider {match.status} a match", f"{current_user.full_name} {match.status} {req.ref}.",
                request_link(req), "match")
    db.session.commit()
    flash("Thank you. Your response was sent to the barangay.", "success")
    return redirect(url_for("resources.match_detail", mid=mid))


@bp.route("/matches/<int:mid>/handover", methods=["POST"])
@roles_required(m.PROVIDER)
def provider_handover(mid):
    match = my_match(mid)
    req = match.request
    qty = request.form.get("quantity_supplied", type=int)
    if match.status != "accepted" or req.status != m.ST_MATCH_ACCEPTED or qty is None or not (0 <= qty <= req.quantity):
        flash(f"Enter the amount handed over (0 to {req.quantity}).", "warning")
        return redirect(url_for("resources.match_detail", mid=mid))
    try:
        record_handover(req, qty, (request.form.get("handover_notes") or "").strip(), request.files.get("proof"))
    except StorageError as e:
        db.session.rollback()
        flash(str(e), "danger")
        return redirect(url_for("resources.match_detail", mid=mid))
    notify_role(m.SECRETARY, "Provider recorded a handover", f"{req.ref} was handed over by {current_user.full_name}.",
                request_link(req), "check")
    db.session.commit()
    flash("Handover recorded.", "success")
    return redirect(url_for("resources.match_detail", mid=mid))


# ------------------------------------------------------------ donor offers

@bp.route("/needs")
@roles_required(m.PROVIDER)
def needs():
    """Approved needs a donor could help with. Residents stay anonymous until the barangay confirms."""
    if current_user.status != "verified":
        flash("Your organization must be verified before offering help.", "warning")
        return redirect(url_for("main.dashboard"))
    return render_template("provider/needs.html", rows=open_needs_for(current_user))


@bp.route("/needs/<int:req_id>/offer", methods=["POST"])
@roles_required(m.PROVIDER)
def offer(req_id):
    req = db.session.get(m.AssistanceRequest, req_id)
    res = Resource.query.filter_by(id=request.form.get("resource_id", type=int) or 0, provider_id=current_user.id).first()
    if (not req or req.status != m.ST_MATCHING or not res or res.category != req.category
            or current_user.status != "verified"
            or any(x.provider_id == current_user.id and x.status in ("offered", "declined", "not_used") for x in req.matches)):
        flash("This need can't take an offer right now.", "warning")
        return redirect(url_for("resources.needs"))
    e = explain(req, res)
    qty = request.form.get("quantity", type=int) or e["give"]
    if qty < 1 or qty > e["free"] or qty > req.quantity:
        flash(f"Offer between 1 and {min(e['free'], req.quantity)} {req.unit}.", "warning")
        return redirect(url_for("resources.needs"))
    delivery = parse_date(request.form.get("delivery_date")) or res.delivery_date
    if not delivery or delivery < date.today() or res.is_expired or (
            res.is_food and res.expiry_date and delivery > res.expiry_date):
        flash("Enter a delivery date from today on, before any food expiry date.", "warning")
        return redirect(url_for("resources.needs"))
    match = Match(request_id=req.id, provider_id=current_user.id, resource_id=res.id, match_score=e["score"],
                  quantity=qty, status="offered", origin="donor", delivery_date=delivery,
                  response_note=(request.form.get("note") or "").strip() or None)
    db.session.add(match)
    db.session.flush()
    audit("Donor offered help", match, f"{current_user.full_name} · {qty} {req.unit} of {res.name} · match {e['score']}%"
                                       f" · delivery {delivery.isoformat()}")
    notify_role(m.SECRETARY, "A donor offered help", f"{current_user.full_name} offered {qty} {req.unit} for {req.ref}.",
                request_link(req), "match")
    db.session.commit()
    flash("Thank you. The barangay will confirm your offer.", "success")
    return redirect(url_for("resources.needs"))
