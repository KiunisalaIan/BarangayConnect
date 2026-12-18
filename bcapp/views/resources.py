"""Resource registry (provider listings and barangay stock) and provider match responses."""
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import models as m
from ..decorators import roles_required
from ..extensions import db
from ..models import Match, Resource, puroks_text, utcnow
from ..services import audit, notify, notify_officials, notify_role, request_link
from ..storage import StorageError
from ..dss import explain, open_needs_for
from .requests import attach, close_other_offers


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
            before_item = (res.name, res.category, res.unit, res.is_food, res.expiry_date)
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
            # A donor's new pledge, a bigger quantity, a changed item or a resubmitted rejected listing
            # needs a barangay official to verify it again before it can be matched.
            recheck = current_user.role == m.PROVIDER and (
                created or qty > before or res.verification_status in ("rejected", "returned")
                or before_item != (res.name, res.category, res.unit, res.is_food, res.expiry_date))
            if recheck:
                res.verification_status = "pending"
                res.verification_note = res.verified_by_id = res.verified_at = None
                res.delivery_note = res.delivery_checked_by_id = res.delivery_checked_at = None
                notify_officials("New donation to verify",
                                 f"{current_user.full_name} pledged {qty} {res.unit} of {res.name}"
                                 + (f", delivery {delivery.strftime('%b %d, %Y')}" if delivery else "") + ".",
                                 url_for("resources.verify_list"), "heart")
                db.session.commit()
                flash("Saved. A barangay official will verify this donation before it can be matched.", "success")
            else:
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
    reveal = match.status in ("accepted", "delivered", "handed_over")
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
    """The donor reports that the items reached the barangay. Nothing is final until an official verifies it."""
    match = my_match(mid)
    req = match.request
    qty = request.form.get("quantity_supplied", type=int)
    if match.status != "accepted" or req.status != m.ST_MATCH_ACCEPTED or qty is None or not (0 <= qty <= req.quantity):
        flash(f"Enter the amount delivered (0 to {req.quantity}).", "warning")
        return redirect(url_for("resources.match_detail", mid=mid))
    note = (request.form.get("handover_notes") or "").strip()
    try:
        attach(req, request.files.get("proof"), "donation_proof")
    except StorageError as e:
        db.session.rollback()
        flash(str(e), "danger")
        return redirect(url_for("resources.match_detail", mid=mid))
    match.status = "delivered"
    match.reported_quantity, match.reported_note, match.reported_at = qty, note or None, utcnow()
    match.verification_note = None
    req.status = m.ST_DELIVERY_CHECK
    audit("Donor reported delivery", match, f"{current_user.full_name} · {qty} of {req.quantity} {req.unit}"
                                            + (f". {note}" if note else ""))
    notify_officials("Donation delivered, please verify",
                     f"{current_user.full_name} says {qty} {req.unit} of {req.item_name} for {req.ref} reached the barangay.",
                     request_link(req), "heart")
    db.session.commit()
    flash("Thank you. A barangay official will verify the delivery.", "success")
    return redirect(url_for("resources.match_detail", mid=mid))


# ------------------------------------------------------------ official verification

def donations_to_verify():
    """Pledges waiting for an official, and deliveries to check: verified pledges whose items are due at
    the barangay, plus donor-reported deliveries for a request. Returns (pledges, (pledge_deliveries, matches))."""
    donor = Resource.provider_id.isnot(None)
    listings = Resource.query.filter(donor, Resource.verification_status == "pending").order_by(Resource.updated_at).all()
    arriving = (Resource.query.filter(donor, Resource.verification_status == "verified")
                .order_by(Resource.delivery_date.asc().nullslast(), Resource.verified_at).all())
    matches = Match.query.filter_by(status="delivered").order_by(Match.reported_at).all()
    return listings, arriving + matches


@bp.route("/verify")
@roles_required(*m.VERIFIER_ROLES)
def verify_list():
    listings, deliveries = donations_to_verify()
    arriving = [x for x in deliveries if isinstance(x, Resource)]
    matches = [x for x in deliveries if isinstance(x, Match)]
    recent = (Resource.query.filter(Resource.provider_id.isnot(None), Resource.verified_at.isnot(None))
              .order_by(Resource.updated_at.desc()).limit(10).all())
    return render_template("resources/verify.html", listings=listings, arriving=arriving, matches=matches,
                           recent=recent)


@bp.route("/<int:rid>/verify", methods=["POST"])
@roles_required(*m.VERIFIER_ROLES)
def verify(rid):
    res = Resource.query.filter(Resource.id == rid, Resource.provider_id.isnot(None)).first_or_404()
    decision = request.form.get("decision")
    note = (request.form.get("note") or "").strip()
    if res.verification_status != "pending" or decision not in ("verify", "reject"):
        flash("This donation is not waiting for verification.", "warning")
        return redirect(url_for("resources.verify_list"))
    if decision == "reject" and not note:
        flash("Say why the donation can't be verified, so the donor can fix it.", "warning")
        return redirect(url_for("resources.verify_list"))
    res.verification_status = "verified" if decision == "verify" else "rejected"
    res.verification_note = note or None
    res.verified_by_id, res.verified_at = current_user.id, utcnow()
    audit("Verified donation" if decision == "verify" else "Did not verify donation", res,
          f"{res.provider.full_name} · {res.quantity_available} {res.unit} of {res.name}" + (f". {note}" if note else ""))
    if decision == "verify":
        when = f" on {res.delivery_date.strftime('%b %d, %Y')}" if res.delivery_date else ""
        notify(res.provider, "Pledge verified",
               f"The barangay verified your pledge of {res.quantity_available} {res.unit} of {res.name}. Please deliver it"
               f"{when}; an official will check the items when they arrive.", url_for("resources.index"), "check")
    else:
        notify(res.provider, "Donation not verified", f"Your {res.name} was not verified: {note}. Edit the listing to resubmit.",
               url_for("resources.edit", rid=res.id), "file")
    db.session.commit()
    flash("Pledge verified. It is now under Deliveries to check." if decision == "verify"
          else "Donor told why the pledge was sent back.", "success")
    return redirect(url_for("resources.verify_list"))


@bp.route("/<int:rid>/delivery", methods=["POST"])
@roles_required(*m.VERIFIER_ROLES)
def check_delivery(rid):
    """An official checks the items of a verified pledge when they reach the barangay: accept or send back."""
    res = Resource.query.filter(Resource.id == rid, Resource.provider_id.isnot(None)).first_or_404()
    decision = request.form.get("decision")
    note = (request.form.get("note") or "").strip()
    if res.verification_status != "verified" or decision not in ("accept", "return"):
        flash("This delivery is not waiting to be checked.", "warning")
        return redirect(url_for("resources.verify_list"))
    if decision == "return" and not note:
        flash("Say why the delivery is sent back, so the donor knows what to fix.", "warning")
        return redirect(url_for("resources.verify_list"))
    received = request.form.get("quantity_received", type=int)
    if decision == "accept":
        if received is None or received < 0:
            received = res.quantity_available
        before = res.quantity_available
        res.quantity_available = received
    res.verification_status = "received" if decision == "accept" else "returned"
    res.delivery_note = note or None
    res.delivery_checked_by_id, res.delivery_checked_at = current_user.id, utcnow()
    if decision == "accept":
        audit("Accepted donation delivery", res, f"{res.provider.full_name} · {received} {res.unit} of {res.name} received"
              + (f" (pledged {before})" if received != before else "") + (f". {note}" if note else ""))
        stock, moved = add_to_barangay_stock(res)
        notify(res.provider, "Donation received",
               f"The barangay received and accepted {received} {res.unit} of {res.name}. Thank you.",
               url_for("resources.index"), "check")
        if moved:
            notify_role(m.TREASURER, "Donation added to barangay stock",
                        f"{moved} {stock.unit} of {stock.name} from {res.provider.full_name} (now {stock.quantity_available}).",
                        url_for("resources.index"), "resource")
    else:
        audit("Sent back donation delivery", res, f"{res.provider.full_name} · {res.name}. {note}")
        notify(res.provider, "Donation sent back", f"The barangay sent back your {res.name}: {note}. "
               "Edit the listing to pledge it again.", url_for("resources.edit", rid=res.id), "file")
    db.session.commit()
    flash("Delivery accepted and added to barangay stock." if decision == "accept"
          else "Delivery sent back. The donor was told why.", "success")
    return redirect(url_for("resources.verify_list"))


def add_to_barangay_stock(res):
    """Move a received donation into barangay stock (Path A). Joins an existing stock item with the same name,
    category and unit (and, for food, the same expiry date), or creates one. Units the donor already promised
    to a request through an open match stay on the donor's listing for that match."""
    from ..dss import committed_quantity
    moved = max(res.quantity_available - committed_quantity(res.id), 0)
    if not moved:
        return None, 0
    q = Resource.query.filter(Resource.provider_id.is_(None), db.func.lower(Resource.name) == res.name.lower(),
                              Resource.category == res.category, db.func.lower(Resource.unit) == (res.unit or "").lower(),
                              Resource.is_food.is_(res.is_food))
    q = q.filter(Resource.expiry_date == res.expiry_date) if res.is_food else q
    stock = q.order_by(Resource.id).first()
    created = stock is None
    if created:
        stock = Resource(provider_id=None, name=res.name, category=res.category, unit=res.unit, quantity_available=0,
                         coverage=res.coverage, is_food=res.is_food, expiry_date=res.expiry_date,
                         notes=f"Donated by {res.provider.full_name}", is_simulated=res.is_simulated)
        db.session.add(stock)
    stock.is_active = True
    stock.quantity_available += moved
    res.quantity_available -= moved
    res.delivery_note = ((res.delivery_note + " · ") if res.delivery_note else "") + f"{moved} {res.unit} added to barangay stock"
    db.session.flush()
    audit("Added donation to barangay stock", stock,
          f"{moved} {stock.unit} of {stock.name} from {res.provider.full_name} (RSC-{res.id:04d}); now {stock.quantity_available}"
          + (" · new stock item" if created else ""))
    return stock, moved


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
    res = Resource.query.filter(Resource.id == (request.form.get("resource_id", type=int) or 0),
                                Resource.provider_id == current_user.id,
                                Resource.verification_status.in_(Resource.USABLE)).first()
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
