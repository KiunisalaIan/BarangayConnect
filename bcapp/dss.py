"""Decision support: explainable donor matching, a priority-ordered matching board, and path advice.

Everything here is advisory. It ranks and explains; people decide (the captain approves, personnel
propose or confirm, donors accept or decline).
"""
import re
from datetime import date
from difflib import SequenceMatcher

from sqlalchemy import func

from . import models as m
from .extensions import db
from .models import AssistanceRequest as Req
from .models import Match, Resource, User

# Match score weights (total 100). GUESS, to be reviewed with the barangay.
W_FIT, W_QTY, W_COVER, W_RECORD = 35, 35, 15, 15
OPEN_MATCH = ("offered", "proposed", "accepted", "delivered")  # statuses that hold a donor's stock

_word = re.compile(r"[a-z0-9]+")
_stop = {"for", "and", "the", "of", "a", "an", "kit", "kits", "set", "sets", "pcs", "pack", "packs", "with"}


def tokens(text):
    return {w for w in _word.findall((text or "").lower()) if w not in _stop and len(w) > 1}


def name_similarity(a, b):
    ta, tb = tokens(a), tokens(b)
    overlap = len(ta & tb) / len(ta | tb) if ta and tb else 0
    # A listing that contains every word of the request ("school supply set (grade school)") is a full fit.
    contains = 1.0 if ta and ta <= tb else 0
    return max(overlap, contains, SequenceMatcher(None, (a or "").lower(), (b or "").lower()).ratio())


def covers_purok(coverage, purok):
    puroks = m.parse_puroks(coverage)
    return not puroks or purok in puroks


def committed_quantity(resource_id, exclude_request_id=None):
    """Units of a listing already promised to other requests through open matches."""
    q = db.session.query(func.coalesce(func.sum(Match.quantity), 0)).filter(
        Match.resource_id == resource_id, Match.status.in_(OPEN_MATCH))
    if exclude_request_id:
        q = q.filter(Match.request_id != exclude_request_id)
    return int(q.scalar() or 0)


def track_record(provider_id):
    """Share of past proposals the donor accepted. New donors get a neutral 0.5."""
    rows = dict(db.session.query(Match.status, func.count()).filter(Match.provider_id == provider_id)
                .group_by(Match.status).all())
    yes = rows.get("accepted", 0) + rows.get("delivered", 0) + rows.get("handed_over", 0)
    no = rows.get("declined", 0)
    return (yes / (yes + no), yes, no) if yes + no else (0.5, 0, 0)


def explain(req, resource, free=None):
    """Score one listing for one request, with the reason behind each part."""
    free = resource.quantity_available - committed_quantity(resource.id, req.id) if free is None else free
    free = max(free, 0)
    fit = name_similarity(req.item_name, resource.name)
    qty_ratio = min(1.0, free / max(req.quantity, 1))
    cov = covers_purok(resource.coverage, req.purok)
    rec, yes, no = track_record(resource.provider_id) if resource.provider_id else (1.0, 0, 0)
    parts = [
        ("Item fit", round(W_FIT * fit), W_FIT,
         f"“{resource.name}” vs “{req.item_name}”" + (" (same item)" if fit >= .99 else "")),
        ("Quantity", round(W_QTY * qty_ratio), W_QTY,
         f"{min(free, req.quantity)} of {req.quantity} {req.unit} free" +
         (f" ({resource.quantity_available - free} already promised elsewhere)" if free < resource.quantity_available else "")),
        ("Coverage", W_COVER if cov else 0, W_COVER,
         f"Serves Purok {req.purok}" if cov else f"Coverage “{resource.coverage}” may not include Purok {req.purok}"),
        ("Track record", round(W_RECORD * rec), W_RECORD,
         "New donor, no history yet" if yes + no == 0 else f"Accepted {yes} of {yes + no} past proposals"),
    ]
    return {
        "resource": resource, "provider": resource.provider, "score": sum(p[1] for p in parts), "parts": parts,
        "free": free, "give": min(free, req.quantity), "qty_ok": free >= req.quantity, "covers": cov,
        "fit": round(fit * 100),
    }


def not_expired():
    """Food past its expiry date can't be given out."""
    return (Resource.expiry_date.is_(None)) | (Resource.expiry_date >= date.today())


def donor_listings(category):
    return (Resource.query.join(User, Resource.provider_id == User.id)
            .filter(Resource.category == category, Resource.is_active.is_(True), Resource.quantity_available > 0,
                    Resource.verification_status == "verified",
                    User.status == "verified", User.role == m.PROVIDER, not_expired())
            .all())


def rank_donors(req, limit=5, min_fit=0.25):
    """Ranked, explained donor listings for one request. Skips donors who already declined it,
    listings with nothing free, and items that clearly don't match."""
    declined = {x.provider_id for x in req.matches if x.status in ("declined", "not_used")}
    out = []
    for r in donor_listings(req.category):
        if r.provider_id in declined:
            continue
        e = explain(req, r)
        if e["free"] <= 0 or e["fit"] < min_fit * 100:
            continue
        out.append(e)
    out.sort(key=lambda x: (x["score"], x["free"]), reverse=True)
    return out[:limit]


def matching_board():
    """Pair every request waiting for a donor with the best listing, highest priority first.

    Greedy allocation: a higher-priority request claims stock first, so the same units are never
    suggested twice. Returns one row per request with its suggestion, alternatives and any donor offers.
    """
    waiting = (Req.query.filter(Req.status == m.ST_MATCHING)
               .order_by(Req.score_total.desc().nullslast(), Req.created_at).all())
    remaining = {}  # resource id -> free units left on the board
    rows = []
    for req in waiting:
        offers = [x for x in req.matches if x.status == "offered"]
        candidates = []
        declined = {x.provider_id for x in req.matches if x.status in ("declined", "not_used")}
        for r in donor_listings(req.category):
            if r.provider_id in declined:
                continue
            if r.id not in remaining:
                remaining[r.id] = r.quantity_available - committed_quantity(r.id)
            e = explain(req, r, free=remaining[r.id])
            if e["free"] > 0 and e["fit"] >= 25:
                candidates.append(e)
        candidates.sort(key=lambda x: (x["score"], x["free"]), reverse=True)
        pick = candidates[0] if candidates and not offers else None
        if pick:
            remaining[pick["resource"].id] -= pick["give"]
        rows.append({"req": req, "pick": pick, "alternatives": candidates[1:3], "offers": offers})
    return rows


def recommend_path(req):
    """Advice for the captain: barangay stock (Path A) or an outside donor (Path B), with reasons."""
    stock = [r for r in Resource.query.filter(Resource.provider_id.is_(None), Resource.category == req.category,
                                              Resource.is_active.is_(True), not_expired()).all()
             if name_similarity(req.item_name, r.name) >= 0.5]
    best_stock = max(stock, key=lambda r: r.quantity_available, default=None)
    donors = rank_donors(req, limit=3)
    best_donor = donors[0] if donors else None
    reasons = []
    if best_stock and best_stock.quantity_available >= req.quantity:
        path = m.PATH_BARANGAY
        reasons.append(f"Barangay stock has {best_stock.quantity_available} {best_stock.unit} of {best_stock.name}.")
    elif best_donor and best_donor["score"] >= 60:
        path = m.PATH_PROVIDER
        reasons.append(f"{best_donor['provider'].full_name} lists {best_donor['resource'].name} "
                       f"({best_donor['free']} free, match {best_donor['score']}%).")
        if best_stock:
            reasons.append(f"Barangay stock has only {best_stock.quantity_available} of {req.quantity} needed.")
        else:
            reasons.append("Barangay stock has no matching item.")
    elif best_stock and best_stock.quantity_available > 0:
        path = m.PATH_BARANGAY
        reasons.append(f"Barangay stock can cover {best_stock.quantity_available} of {req.quantity}; no strong donor match.")
    else:
        path = None
        reasons.append("Neither barangay stock nor a verified donor lists this item right now.")
    if best_donor and path == m.PATH_BARANGAY:
        reasons.append(f"Alternative: {best_donor['provider'].full_name} (match {best_donor['score']}%).")
    return {"path": path, "reasons": reasons, "stock": best_stock, "donors": donors}


def open_needs_for(provider):
    """Approved requests waiting for a donor where this donor has a fitting listing (for donor offers)."""
    listings = [r for r in Resource.query.filter_by(provider_id=provider.id, is_active=True,
                                                    verification_status="verified").filter(not_expired()).all()
                if r.quantity_available > 0]
    out = []
    for req in Req.query.filter(Req.status == m.ST_MATCHING).order_by(Req.score_total.desc().nullslast()).all():
        if any(x.provider_id == provider.id and x.status in ("offered", "declined", "not_used") for x in req.matches):
            mine = next(x for x in req.matches if x.provider_id == provider.id)
            out.append({"req": req, "best": None, "mine": mine})
            continue
        scored = [explain(req, r) for r in listings if r.category == req.category]
        scored = [s for s in scored if s["free"] > 0 and s["fit"] >= 25]
        if scored:
            out.append({"req": req, "best": max(scored, key=lambda s: s["score"]), "mine": None})
    return out
