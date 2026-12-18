"""Assistance requests: filing, the fixed review order, and fulfillment.

Order (from the proposal, enforced here):
  purok clearance + kagawad intake -> secretary evaluation -> advisory score ->
  captain approve / reject / return (reason required) ->
  Path A treasurer stock check + scheduled release, or Path B provider match accept/decline ->
  (Path B: donor reports delivery -> a barangay official verifies it) ->
  handover recorded -> resident notified -> resident acknowledges receipt.
"""
from datetime import date

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from .. import models as m
from ..extensions import db
from ..models import AssistanceRequest as Req
from ..models import Attachment, AuditLog, Match, Resource, User, utcnow
from ..services import (
    apply_score, assign_account_id, assign_request_ref, audit, barangay_stock_for, compute_score,
    SYSTEM, find_duplicate, notify, notify_role, rank_providers, request_link, temp_id,
)
from ..dss import explain, recommend_path
from ..storage import StorageError, store_upload

bp = Blueprint("requests", __name__, url_prefix="/requests")

FILERS = (m.RESIDENT, m.KAGAWAD, m.SECRETARY)
HANDOVER_ROLES = (m.KAGAWAD, m.SECRETARY, m.TREASURER)


def get_req_or_404(ref):
    return Req.query.filter_by(ref=ref).first_or_404()


def can_view(req, user):
    if user.is_staff or user.role == m.ADMIN:
        return True
    return user.role == m.RESIDENT and req.resident_id == user.id


def attach(req, file_storage, kind):
    if not file_storage or not file_storage.filename:
        return None
    key, fname, ctype, size = store_upload(file_storage, f"requests/{req.ref}")
    att = Attachment(request_id=req.id, kind=kind, filename=fname, storage_key=key,
                     content_type=ctype, size=size, uploaded_by_id=current_user.id)
    db.session.add(att)
    return att


# ------------------------------------------------------------------- listing

@bp.route("/")
@login_required
def index():
    if current_user.role == m.PROVIDER:
        return redirect(url_for("resources.matches"))
    q = Req.query
    if current_user.role == m.RESIDENT:
        q = q.filter_by(resident_id=current_user.id)
    status = request.args.get("status", "")
    category = request.args.get("category", "")
    term = (request.args.get("q") or "").strip()
    if status == "open":
        q = q.filter(Req.status.in_(m.OPEN_STATUSES))
    elif status:
        q = q.filter_by(status=status)
    if category:
        q = q.filter_by(category=category)
    if term:
        like = f"%{term}%"
        q = q.join(User, Req.resident_id == User.id).filter(
            or_(Req.ref.ilike(like), Req.item_name.ilike(like), User.full_name.ilike(like)))
    rows = q.order_by(Req.created_at.desc()).limit(300).all()
    return render_template("requests/index.html", rows=rows, status=status, category=category, term=term)


# -------------------------------------------------------------------- filing

def request_field_errors(form, files):
    """Checks shared by the website form and the mobile app."""
    errors = []
    try:
        qty = int(form.get("quantity") or 0)
    except ValueError:
        qty = 0
    if form.get("category") not in m.CATEGORIES:
        errors.append("Choose a resource category.")
    if not (form.get("item_name") or "").strip():
        errors.append("Name the item needed.")
    if qty < 1:
        errors.append("Enter a quantity of 1 or more.")
    if form.get("urgency") not in m.URGENCY:
        errors.append("Choose an urgency level.")
    if not (form.get("explanation") or "").strip():
        errors.append("Explain why the item is needed.")
    clearance = files.get("clearance")
    if not (form.get("purok_clearance_no") or "").strip() and not (clearance and clearance.filename):
        errors.append("Add the purok clearance number or upload the clearance.")
    if not form.get("confirm"):
        errors.append("Confirm the request is for donated physical items, not cash.")
    return errors


def create_request(u, resident, form, files):
    """Add a validated request, its files, audit entries and notifications. Caller commits.
    Raises StorageError if an upload is refused. Returns (request, duplicate_or_None)."""
    on_behalf = u.id != resident.id
    req = Req(ref=temp_id(), resident_id=resident.id, filed_by_id=u.id if on_behalf else None,
              category=form["category"], item_name=form["item_name"].strip(), quantity=int(form["quantity"]),
              unit=(form.get("unit") or "pcs").strip() or "pcs", urgency=form["urgency"],
              explanation=form["explanation"].strip(), purok=resident.purok or int(form.get("purok") or 0),
              purok_clearance_no=(form.get("purok_clearance_no") or "").strip() or None)
    db.session.add(req)
    db.session.flush()
    assign_request_ref(req)
    dup = find_duplicate(resident.id, req.category, req.item_name, exclude_id=req.id)
    if dup:
        req.duplicate_of_id = dup.id
    attach(req, files.get("clearance"), "purok_clearance")
    for f in files.getlist("documents"):
        attach(req, f, "supporting")
    detail = f"{req.category_label}: {req.item_name} x{req.quantity}"
    if on_behalf:
        detail += f" (filed by {u.full_name} for {resident.full_name})"
    audit("Submitted request", req, detail)
    if dup:
        audit("Duplicate alert", req, f"Possible duplicate of {dup.ref}", actor=SYSTEM)
    notify(resident, "Request received", f"{req.ref} was received. A kagawad will review it next.",
           request_link(req), "file", category="request")
    notify_role(m.KAGAWAD, "New request for intake",
                f"{resident.full_name} (Purok {req.purok}) requested {req.item_name}.", request_link(req), "file")
    return req, dup


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    u = current_user
    if u.role not in FILERS:
        abort(403)
    on_behalf = u.role != m.RESIDENT
    if not on_behalf and u.status != "verified":
        flash("Your account must be verified by the barangay before you can file a request.", "warning")
        return redirect(url_for("main.dashboard"))
    form = request.form
    # Only accounts the secretary has verified. Pending, rejected or disabled accounts can't receive aid.
    residents = (User.query.filter_by(role=m.RESIDENT, status="verified")
                 .order_by(User.full_name).all() if on_behalf else [])

    if request.method == "POST":
        errors = []
        resident = u
        if on_behalf:
            if form.get("resident_mode") == "walkin":
                wname = (form.get("walkin_name") or "").strip()
                wpurok = form.get("walkin_purok", type=int)
                if not wname or not wpurok or not 1 <= wpurok <= m.PUROK_COUNT:
                    errors.append("Enter the walk-in resident's name and purok.")
                else:
                    # Walk-in residents have no password; staff vouch for them in person.
                    resident = User(account_id=temp_id(), role=m.RESIDENT, full_name=wname, purok=wpurok,
                                    mobile=form.get("walkin_mobile"), address=form.get("walkin_address"),
                                    status="verified", verified_by_id=u.id, verified_at=utcnow(),
                                    created_by_id=u.id)
            else:
                resident = db.session.get(User, form.get("resident_id", type=int) or 0)
                if not resident or resident.role != m.RESIDENT:
                    errors.append("Choose the resident you are filing for.")
                elif resident.status != "verified":
                    errors.append("This resident's account isn't verified by the secretary, so no request can be "
                                  "filed for it. Verify the account first under Account verification.")
        errors += request_field_errors(form, request.files)
        if not errors:
            if resident.id is None:
                db.session.add(resident)
                db.session.flush()
                assign_account_id(resident)
                audit("Created walk-in resident", resident, f"Purok {resident.purok}")
            try:
                req, dup = create_request(u, resident, form, request.files)
            except StorageError as e:
                db.session.rollback()
                flash(str(e), "danger")
                return render_template("requests/new.html", form=form, residents=residents, on_behalf=on_behalf)
            db.session.commit()
            return render_template("requests/submitted.html", req=req, dup=dup)
        for e in errors:
            flash(e, "danger")
    return render_template("requests/new.html", form=form, residents=residents, on_behalf=on_behalf)


# -------------------------------------------------------------------- detail

def timeline(req):
    rejected = req.status == m.ST_REJECTED
    path_b = req.fulfillment_path == m.PATH_PROVIDER
    am = req.active_match
    steps = [
        ("Submitted", req.created_at, "Request received" + (f", filed by {req.filed_by.full_name}" if req.filed_by else "") + ".", True),
        ("Purok clearance & kagawad interview", req.intake_at,
         "Kagawad confirms your purok clearance and talks with you about the need.", bool(req.intake_at)),
        ("Secretary evaluation", req.evaluated_at, "The secretary checks the request and documents.", bool(req.evaluated_at)),
        ("Captain decision", req.decided_at,
         (f"{(req.decision or '').capitalize()}: {req.decision_reason}" if req.decided_at else
          "The barangay captain approves, rejects or returns the request."), bool(req.decided_at) and not rejected,
         ),
    ]
    if rejected:
        steps[-1] = steps[-1][:3] + ("rejected",)
        return steps
    if path_b:
        confirmed = bool(am and am.status in ("accepted", "delivered", "handed_over"))
        steps.append(("Provider confirmed", am.responded_at if confirmed else None,
                      "A verified donor accepts the proposed match.", confirmed))
        steps.append(("Donation verified by the barangay", am.verified_at if am else None,
                      (f"Checked by {am.verified_by.full_name}." if am and am.verified_by else
                       "The donor delivers to the barangay and an official verifies what arrived."),
                      bool(am and am.verified_at)))
    else:
        steps.append(("Release scheduled", None,
                      f"Release date: {req.release_date.strftime('%b %d, %Y')}." if req.release_date else
                      "The treasurer checks barangay stock and sets a release date.", bool(req.release_date)))
    steps.append(("Handover", req.handed_over_at,
                  (f"{req.quantity_supplied} of {req.quantity} {req.unit} handed over." if req.handed_over_at else
                   "Items are handed over and recorded."), bool(req.handed_over_at)))
    steps.append(("Receipt acknowledged", req.received_ack_at, "You confirm you received the items.", bool(req.received_ack_at)))
    return steps


@bp.route("/<ref>")
@login_required
def detail(ref):
    req = get_req_or_404(ref)
    if not can_view(req, current_user):
        abort(403)
    staff = current_user.is_staff or current_user.role == m.ADMIN
    ctx = {"req": req, "steps": timeline(req), "staff": staff}
    if staff:
        ctx["history"] = AuditLog.query.filter_by(entity_ref=req.ref).order_by(AuditLog.created_at).all()
        ctx["score"] = compute_score(req) if req.score_total is None else {
            "urgency": (req.score_urgency, 30, req.urgency_label),
            "vulnerability": (req.score_vulnerability, 25, f"{len(req.vulnerability_list)} factor(s) recorded"),
            "severity": (req.score_severity, 30, m.SEVERITY.get(req.severity or "", ("Not assessed",))[0]),
            "waiting": (req.score_waiting, 15, "at time of scoring"),
        }
        if req.status == m.ST_MATCHING:
            ctx["candidates"] = rank_providers(req)
            ctx["offers"] = [x for x in req.matches if x.status == "offered"]
        if req.status in (m.ST_DECISION, m.ST_STOCK_CHECK, m.ST_MATCHING):
            ctx["advice"] = recommend_path(req)
        if req.status in (m.ST_STOCK_CHECK, m.ST_SCHEDULED):
            ctx["stock"] = barangay_stock_for(req)
        ctx["kagawads"] = User.query.filter_by(role=m.KAGAWAD, status="verified").all()
    return render_template("requests/detail.html", **ctx)


# ------------------------------------------------------------------- actions

def need(cond, msg="That action isn't available at this step."):
    if not cond:
        flash(msg, "warning")
        raise _Stop()


class _Stop(Exception):
    pass


@bp.route("/<ref>/act/<action>", methods=["POST"])
@login_required
def act(ref, action):
    req = get_req_or_404(ref)
    if not can_view(req, current_user):
        abort(403)
    u, f = current_user, request.form
    role = u.role
    link = request_link(req)
    try:
        # ---------------- kagawad intake
        if action == "claim":
            need(role == m.KAGAWAD and req.status == m.ST_SUBMITTED)
            req.status, req.kagawad_id = m.ST_INTAKE, u.id
            audit("Took request for intake", req)
            notify(req.resident, "Kagawad assigned", f"{u.full_name} will interview you about {req.ref}.", link, "user",
                   category="request")

        elif action == "intake":
            need(role == m.KAGAWAD and req.status == m.ST_INTAKE and req.kagawad_id == u.id,
                 "Only the assigned kagawad can complete the intake.")
            need(f.get("clearance_ok"), "Confirm you checked the purok clearance before forwarding.")
            need((f.get("interview_notes") or "").strip(), "Record the interview notes.")
            if f.get("purok_clearance_no"):
                req.purok_clearance_no = f["purok_clearance_no"].strip()
            attach(req, request.files.get("clearance"), "purok_clearance")
            req.clearance_verified, req.clearance_verified_at = True, utcnow()
            req.interview_notes = f["interview_notes"].strip()
            req.household_size = f.get("household_size", type=int)
            req.vulnerability = ",".join(k for k in m.VULNERABILITY_FACTORS if f.get(f"v_{k}"))
            req.intake_at = utcnow()
            req.status = m.ST_EVALUATION
            audit("Completed intake", req, f"Purok clearance checked ({req.purok_clearance_no or 'uploaded'}); "
                  f"vulnerability: {req.vulnerability or 'none'}")
            notify(req.resident, "Interview done", f"{req.ref} is now with the barangay secretary for evaluation.", link, "file",
                   category="request")
            notify_role(m.SECRETARY, "Request ready for evaluation", f"{req.ref}: {req.item_name}.", link, "file")

        elif action == "reassign":
            need(role in (m.KAGAWAD, m.SECRETARY) and req.status == m.ST_INTAKE)
            k = db.session.get(User, f.get("kagawad_id", type=int) or 0)
            need(k and k.role == m.KAGAWAD, "Choose a kagawad.")
            req.kagawad_id = k.id
            audit("Reassigned intake", req, f"To {k.full_name}")
            notify(k, "Request assigned to you", f"{req.ref} needs intake.", link, "file")

        # ---------------- secretary evaluation
        elif action == "evaluate":
            need(role == m.SECRETARY and req.status == m.ST_EVALUATION)
            result = f.get("result")
            notes = (f.get("evaluation_notes") or "").strip()
            need(notes, "Record your evaluation notes.")
            req.secretary_id, req.evaluation_notes = u.id, notes
            if result == "forward":
                need(f.get("severity") in m.SEVERITY, "Rate the severity of need.")
                req.severity = f["severity"]
                req.evaluated_at = utcnow()
                total = apply_score(req)
                req.status = m.ST_DECISION
                audit("Evaluated request", req, f"Complete. Severity {req.severity}. {notes}")
                audit("Calculated advisory score", req, f"Priority score {total}/100", actor=SYSTEM)
                notify_role(m.CAPTAIN, "Request awaiting your decision", f"{req.ref} (score {total}).", link, "queue")
                notify(req.resident, "Evaluation complete", f"{req.ref} is waiting for the captain's decision.", link, "file",
                       category="request")
            elif result == "return":
                req.status = m.ST_INTAKE
                audit("Returned to kagawad", req, notes)
                notify(req.kagawad, "Request returned to you", f"{req.ref}: {notes}", link, "history")
            else:
                need(False, "Choose an evaluation result.")

        # ---------------- captain decision
        elif action == "decide":
            need(role == m.CAPTAIN and req.status == m.ST_DECISION, "Only the captain decides, after evaluation.")
            decision = f.get("decision")
            reason = (f.get("reason") or "").strip()
            need(decision in ("approved", "rejected", "returned"), "Choose approve, reject or return.")
            need(reason, "A reason is required for every decision.")
            req.decision, req.decision_reason = decision, reason
            req.decided_by_id, req.decided_at = u.id, utcnow()
            if decision == "approved":
                path = f.get("path")
                need(path in (m.PATH_BARANGAY, m.PATH_PROVIDER), "Choose barangay stock or an outside provider.")
                req.fulfillment_path = path
                if path == m.PATH_BARANGAY:
                    req.status = m.ST_STOCK_CHECK
                    notify_role(m.TREASURER, "Approved request needs stock check", f"{req.ref}: {req.item_name}.", link, "resource")
                else:
                    req.status = m.ST_MATCHING
                    notify_role(m.SECRETARY, "Approved request needs a provider", f"{req.ref}: {req.item_name}.", link, "match")
                notify(req.resident, "Request approved", f"{req.ref} was approved. {reason}", link, "check", category="decision")
            elif decision == "rejected":
                req.status = m.ST_REJECTED
                notify(req.resident, "Request not approved", f"{req.ref} was not approved. Reason: {reason}", link, "file",
                       category="decision")
            else:
                back = f.get("return_to")
                req.status = m.ST_INTAKE if back == "intake" else m.ST_EVALUATION
                req.decided_at = None  # decision is pending again; the audit log keeps this return
                notify(req.kagawad if back == "intake" else req.secretary, "Request returned by the captain",
                       f"{req.ref}: {reason}", link, "history")
                notify(req.resident, "Request needs more review", f"{req.ref} was returned for more information.", link, "file",
                       category="request")
            audit(f"Captain {decision}", req, reason + (f" · Path: {req.fulfillment_path}" if decision == "approved" else ""))

        elif action == "reroute":
            need(role == m.CAPTAIN and req.status in (m.ST_STOCK_CHECK, m.ST_SCHEDULED, m.ST_MATCHING))
            reason = (f.get("reason") or "").strip()
            need(reason, "Give a reason for changing the fulfillment path.")
            if req.fulfillment_path == m.PATH_BARANGAY:
                req.fulfillment_path, req.status = m.PATH_PROVIDER, m.ST_MATCHING
                req.release_date = None
            else:
                req.fulfillment_path, req.status = m.PATH_BARANGAY, m.ST_STOCK_CHECK
            audit("Changed fulfillment path", req, f"To {req.fulfillment_path}: {reason}")

        # ---------------- Path A: treasurer
        elif action == "stock":
            need(role == m.TREASURER and req.status in (m.ST_STOCK_CHECK, m.ST_SCHEDULED))
            available = f.get("available") == "yes"
            rel = f.get("release_date")
            need(rel, "Set a release date (or the expected date if stock is not yet available).")
            req.release_date = date.fromisoformat(rel)
            req.treasurer_notes = (f.get("treasurer_notes") or "").strip()
            res = db.session.get(Resource, f.get("resource_id", type=int) or 0)
            if available:
                need(res and res.provider_id is None, "Choose the barangay stock item to release.")
                need(res.quantity_available > 0, "That stock item is empty. Mark stock as unavailable instead.")
                if req.stock_resource_id != res.id:
                    reserve = min(req.quantity, res.quantity_available)
                    res.quantity_available -= reserve
                    req.stock_resource_id = res.id
                    detail = f"Reserved {reserve} {res.unit} of {res.name}; release {req.release_date}"
                else:
                    detail = f"Release moved to {req.release_date}"
            else:
                detail = f"Stock unavailable; expected release {req.release_date}"
            req.stock_available = available
            req.status = m.ST_SCHEDULED
            audit("Stock check", req, detail + (f". {req.treasurer_notes}" if req.treasurer_notes else ""))
            notify(req.resident, "Release scheduled" if available else "Waiting for stock",
                   f"{req.ref}: {'items can be claimed' if available else 'expected'} on {req.release_date.strftime('%b %d, %Y')}.",
                   link, "resource", category="delivery")

        # ---------------- Path B: provider match
        elif action == "propose":
            need(role == m.SECRETARY and req.status == m.ST_MATCHING)
            res = db.session.get(Resource, f.get("resource_id", type=int) or 0)
            need(res and res.provider_id and res.provider.status == "verified" and res.category == req.category,
                 "Choose a verified donor's listing in the same category.")
            need(res.is_verified, "That donation has not been verified by a barangay official yet.")
            propose_match(req, res, u)

        elif action in ("confirm_offer", "skip_offer"):
            need(role == m.SECRETARY and req.status == m.ST_MATCHING)
            offer = db.session.get(Match, f.get("match_id", type=int) or 0)
            need(offer and offer.request_id == req.id and offer.status == "offered", "That offer is no longer open.")
            offer.responded_at = utcnow()
            if action == "confirm_offer":
                offer.status, offer.proposed_by_id = "accepted", u.id
                req.status = m.ST_MATCH_ACCEPTED
                close_other_offers(req, keep=offer)
                audit("Confirmed donor offer", req, f"{offer.provider.full_name} · {offer.quantity} {req.unit} of {offer.resource.name}")
                notify(offer.provider, "Your offer was confirmed",
                       f"The barangay confirmed your offer for {req.ref}. You can now see who receives it.",
                       url_for("resources.match_detail", mid=offer.id), "check")
                notify(req.resident, "A donor will provide your items",
                       f"{offer.provider.full_name} will provide {req.item_name} for {req.ref}. The barangay will coordinate the handover.",
                       link, "match", category="delivery")
            else:
                offer.status = "not_used"
                offer.response_note = (f.get("note") or "").strip() or offer.response_note
                audit("Did not use donor offer", req, offer.provider.full_name)
                notify(offer.provider, "Offer not needed", f"Thank you. The barangay did not need your offer for {req.ref}.",
                       url_for("resources.match_detail", mid=offer.id), "match")

        elif action == "withdraw":
            need(role == m.SECRETARY and req.status == m.ST_MATCH_PROPOSED)
            am = req.active_match
            am.status, am.responded_at = "withdrawn", utcnow()
            req.status = m.ST_MATCHING
            audit("Withdrew match", req, am.provider.full_name)
            notify(am.provider, "Match withdrawn", "The barangay withdrew a proposed match.", None, "match")

        # ---------------- handover (both paths)
        elif action == "handover":
            need(role in HANDOVER_ROLES and req.status in (m.ST_SCHEDULED, m.ST_MATCH_ACCEPTED),
                 "Handover can be recorded once a release is scheduled or a provider has accepted.")
            need(req.status != m.ST_SCHEDULED or req.stock_available,
                 "Stock is not yet available. Update the stock check first.")
            qty = f.get("quantity_supplied", type=int)
            need(qty is not None and 0 <= qty <= req.quantity, f"Enter the amount handed over (0 to {req.quantity}).")
            record_handover(req, qty, (f.get("handover_notes") or "").strip(), request.files.get("proof"))

        # ---------------- Path B: an official verifies what the donor delivered
        elif action == "verify_delivery":
            am = req.active_match
            need(role in m.VERIFIER_ROLES and req.status == m.ST_DELIVERY_CHECK and am and am.status == "delivered",
                 "There is no reported delivery to verify.")
            qty = f.get("quantity_supplied", type=int)
            need(qty is not None and 0 <= qty <= req.quantity, f"Enter the amount actually received (0 to {req.quantity}).")
            notes = (f.get("handover_notes") or "").strip()
            am.verified_by_id, am.verified_at, am.verification_note = u.id, utcnow(), notes or None
            audit("Verified donation", req, f"{am.provider.full_name} reported {am.reported_quantity}, "
                  f"{qty} {req.unit} received")
            record_handover(req, qty, notes, request.files.get("proof"))
            notify(am.provider, "Your donation was verified",
                   f"The barangay confirmed it received {qty} {req.unit} for {req.ref}. Thank you.",
                   url_for("resources.match_detail", mid=am.id), "check")

        elif action == "dispute_delivery":
            am = req.active_match
            need(role in m.VERIFIER_ROLES and req.status == m.ST_DELIVERY_CHECK and am and am.status == "delivered",
                 "There is no reported delivery to check.")
            reason = (f.get("reason") or "").strip()
            need(reason, "Say what is wrong with the delivery, so the donor can fix it.")
            am.status, am.verification_note = "accepted", reason
            req.status = m.ST_MATCH_ACCEPTED
            audit("Could not verify donation", req, f"{am.provider.full_name}: {reason}")
            notify(am.provider, "Delivery not verified",
                   f"The barangay could not verify your delivery for {req.ref}: {reason}",
                   url_for("resources.match_detail", mid=am.id), "file")

        # ---------------- resident
        elif action == "acknowledge":
            need(role == m.RESIDENT and req.resident_id == u.id and req.status == m.ST_COMPLETED and not req.received_ack_at)
            req.received_ack_at = utcnow()
            audit("Resident acknowledged receipt", req)

        elif action == "cancel":
            need((role == m.RESIDENT and req.resident_id == u.id or role in (m.KAGAWAD, m.SECRETARY))
                 and req.status in (m.ST_SUBMITTED, m.ST_INTAKE, m.ST_EVALUATION),
                 "A request can be withdrawn only before the captain's decision.")
            reason = (f.get("reason") or "").strip()
            need(reason, "Say why the request is being withdrawn.")
            req.status = m.ST_CANCELLED
            audit("Withdrew request", req, reason)

        elif action == "upload":
            need(req.is_open and (role in HANDOVER_ROLES or (role == m.RESIDENT and req.resident_id == u.id)))
            need(request.files.get("document") and request.files["document"].filename, "Choose a file to upload.")
            att = attach(req, request.files["document"], f.get("kind") if f.get("kind") in ("purok_clearance", "supporting") else "supporting")
            audit("Uploaded document", req, att.filename)
        else:
            abort(404)
        db.session.commit()
        flash("Saved.", "success")
    except _Stop:
        db.session.rollback()
    except StorageError as e:
        db.session.rollback()
        flash(str(e), "danger")
    if request.form.get("next") == "verify" and action in ("verify_delivery", "dispute_delivery"):
        return redirect(url_for("resources.verify_list"))
    return redirect(url_for("requests.detail", ref=req.ref))


def record_handover(req, qty, notes, proof=None):
    """Recorded by barangay staff: directly (both paths) or when verifying a donor's delivery (Path B)."""
    req.quantity_supplied = qty
    req.handover_notes = notes
    req.handed_over_by_id = current_user.id
    req.handed_over_at = utcnow()
    req.status = m.ST_COMPLETED
    am = req.active_match
    if am and am.status in ("accepted", "delivered"):
        am.status = "handed_over"
        if am.verified_at is None:  # an official recorded it directly, which is their verification
            am.verified_by_id, am.verified_at = current_user.id, utcnow()
        res = am.resource
        res.quantity_available = max(res.quantity_available - qty, 0)
    attach(req, proof, "handover")
    short = req.quantity - qty
    audit("Recorded handover", req, f"{qty} of {req.quantity} {req.unit} supplied" + (f"; shortfall {short}" if short else "")
          + (f". {notes}" if notes else ""))
    notify(req.resident, "Assistance handed over",
           f"{req.ref}: {qty} of {req.quantity} {req.unit} recorded as handed over. Please confirm you received them.",
           request_link(req), "check", category="delivery")


def propose_match(req, res, actor):
    """Ask a donor to give for an approved request. Quantity is what is still free on the listing."""
    e = explain(req, res)
    need(e["free"] > 0, f"{res.provider.full_name} has no free {res.unit} of {res.name} left.")
    match = Match(request_id=req.id, provider_id=res.provider_id, resource_id=res.id, match_score=e["score"],
                  quantity=e["give"], proposed_by_id=actor.id, origin="barangay")
    db.session.add(match)
    db.session.flush()
    req.status = m.ST_MATCH_PROPOSED
    audit("Proposed provider match", req, f"{res.provider.full_name} · {res.name} · {e['give']} {req.unit} · match {e['score']}%")
    notify(res.provider, "New proposed match", f"A verified {req.category_label.lower()} request may fit your "
           f"{res.name}. You can accept or decline.", url_for("resources.match_detail", mid=match.id), "match")
    return match


def close_other_offers(req, keep):
    for x in req.matches:
        if x.id != keep.id and x.status == "offered":
            x.status, x.responded_at = "not_used", utcnow()
            notify(x.provider, "Offer not needed",
                   f"Another donor is covering {req.ref}. Thank you for offering.", None, "match")
