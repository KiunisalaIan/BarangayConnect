"""Business rules: IDs, audit, notifications, advisory scoring, matching, duplicate alerts."""
import uuid
from datetime import timedelta

from flask import url_for
from flask_login import current_user

from .extensions import db
from .models import (
    ID_PREFIX, OPEN_STATUSES, SEVERITY, URGENCY, AssistanceRequest, AuditLog, DonationDrive, Match,
    Notification, Resource, User, utcnow,
)

# Advisory priority score weights, from the Figma prototype (total 100).
WEIGHTS = {"urgency": 30, "vulnerability": 25, "severity": 30, "waiting": 15}
POINTS_PER_VULNERABILITY_FACTOR = 5   # GUESS: 5 per factor, capped at 25
WAITING_DAYS_FOR_FULL_POINTS = 15     # GUESS: 1 point per day waited, capped at 15


# ---------------------------------------------------------------------------- IDs

def temp_id():
    return "TMP-" + uuid.uuid4().hex[:12]


def assign_account_id(user: User):
    """Call after flush so user.id exists. Residents RES-YYYY-0001, providers ORG-0001, staff BRG-0001."""
    year = utcnow().year
    prefix = ID_PREFIX.get(user.role, "BRG")
    user.account_id = f"{prefix}-{year}-{user.id:04d}" if prefix == "RES" else f"{prefix}-{user.id:04d}"


def assign_request_ref(req: AssistanceRequest):
    req.ref = f"REQ-{utcnow().year}-{req.id:04d}"


# ---------------------------------------------------------------- audit + notify

SYSTEM = "system"


def audit(action, entity=None, details="", actor=None):
    """Append to the audit history. actor defaults to the signed-in user; pass SYSTEM for automatic steps."""
    if actor == SYSTEM:
        actor = None
    elif actor is None:
        actor = current_user if current_user and current_user.is_authenticated else None
    entity_type = entity_ref = None
    if isinstance(entity, AssistanceRequest):
        entity_type, entity_ref = "request", entity.ref
    elif isinstance(entity, User):
        entity_type, entity_ref = "user", entity.account_id
    elif isinstance(entity, Resource):
        entity_type, entity_ref = "resource", f"RSC-{entity.id:04d}"
    elif isinstance(entity, DonationDrive):
        entity_type, entity_ref = "drive", f"DRV-{entity.id:04d}"
    elif isinstance(entity, Match):
        entity_type, entity_ref = "request", entity.request.ref
    db.session.add(AuditLog(
        actor_id=actor.id if actor else None,
        actor_name=actor.full_name if actor else "System",
        actor_role=actor.role if actor else "system",
        action=action, entity_type=entity_type, entity_ref=entity_ref, details=details or "",
    ))


def notify(user, title, message, link=None, icon="bell", category=None):
    """In-app notification. For residents, `category` (a key of NOTIFY_CATEGORIES) also sends a phone
    alert after the transaction commits, if their notification settings allow it."""
    if user is None:
        return
    db.session.add(Notification(user_id=user.id, title=title, message=message, link=link, icon=icon,
                                category=category))
    from .push import queue
    queue(user, title, message, link, category)


def notify_role(role, title, message, link=None, icon="bell"):
    for u in User.query.filter_by(role=role, status="verified").all():
        notify(u, title, message, link, icon)


def notify_officials(title, message, link=None, icon="bell"):
    """Tell every verified barangay official (kagawad, secretary, captain, treasurer)."""
    from .models import VERIFIER_ROLES
    for role in VERIFIER_ROLES:
        notify_role(role, title, message, link, icon)


def request_link(req):
    return url_for("requests.detail", ref=req.ref)


def unread_count(user):
    return Notification.query.filter_by(user_id=user.id, read_at=None).count()


# --------------------------------------------------------------- priority score

def compute_score(req: AssistanceRequest, now=None):
    """Advisory only. Returns a dict of factor -> (points, max, note)."""
    now = now or utcnow()
    urgency_pts = URGENCY.get(req.urgency, ("", 0))[1]
    factors = req.vulnerability_list
    vuln_pts = min(WEIGHTS["vulnerability"], POINTS_PER_VULNERABILITY_FACTOR * len(factors))
    sev_pts = SEVERITY.get(req.severity or "", ("", 0))[1]
    days = max((now - req.created_at).days, 0)
    wait_pts = min(WEIGHTS["waiting"], round(WEIGHTS["waiting"] * days / WAITING_DAYS_FOR_FULL_POINTS))
    return {
        "urgency": (urgency_pts, WEIGHTS["urgency"], req.urgency_label),
        "vulnerability": (vuln_pts, WEIGHTS["vulnerability"], f"{len(factors)} factor(s) recorded"),
        "severity": (sev_pts, WEIGHTS["severity"], SEVERITY.get(req.severity or "", ("Not assessed",))[0]),
        "waiting": (wait_pts, WEIGHTS["waiting"], f"{days} day(s) since filing"),
    }


def apply_score(req: AssistanceRequest):
    s = compute_score(req)
    req.score_urgency = s["urgency"][0]
    req.score_vulnerability = s["vulnerability"][0]
    req.score_severity = s["severity"][0]
    req.score_waiting = s["waiting"][0]
    req.score_total = sum(v[0] for v in s.values())
    req.scored_at = utcnow()
    return req.score_total


# ---------------------------------------------------------------------- matching
# Matching lives in dss.py; these names stay for the views that already use them.
from .dss import name_similarity, rank_donors as rank_providers  # noqa: E402,F401


def barangay_stock_for(req):
    return (Resource.query.filter(Resource.provider_id.is_(None), Resource.category == req.category,
                                  Resource.is_active.is_(True))
            .order_by(Resource.name).all())


# --------------------------------------------------------------- duplicates

def find_duplicate(resident_id, category, item_name, exclude_id=None):
    """Flag, never block: an open request by the same resident in the same category,
    or any request of theirs for a similar item in the last 30 days."""
    since = utcnow() - timedelta(days=30)
    q = AssistanceRequest.query.filter(AssistanceRequest.resident_id == resident_id)
    if exclude_id:
        q = q.filter(AssistanceRequest.id != exclude_id)
    for other in q.order_by(AssistanceRequest.created_at.desc()).limit(20).all():
        if other.category == category and other.status in OPEN_STATUSES:
            return other
        if other.created_at >= since and name_similarity(other.item_name, item_name) >= 0.6:
            return other
    return None
