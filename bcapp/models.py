"""Database models for BarangayConnect.

Statuses and role names are plain strings so they read clearly in Postgres and in reports.
"""
import re
from datetime import date, datetime, timezone

from flask_login import UserMixin
from sqlalchemy import event
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- roles

RESIDENT = "resident"
PROVIDER = "provider"
KAGAWAD = "kagawad"
SECRETARY = "secretary"
CAPTAIN = "captain"
TREASURER = "treasurer"
ADMIN = "admin"

STAFF_ROLES = (KAGAWAD, SECRETARY, CAPTAIN, TREASURER)
# Barangay officials who are told about donations and can verify them.
VERIFIER_ROLES = STAFF_ROLES
ROLE_LABELS = {
    RESIDENT: "Resident",
    PROVIDER: "Verified provider",
    KAGAWAD: "Barangay kagawad",
    SECRETARY: "Barangay secretary",
    CAPTAIN: "Barangay captain",
    TREASURER: "Barangay treasurer",
    ADMIN: "Technical administrator",
}
ID_PREFIX = {RESIDENT: "RES", PROVIDER: "ORG", ADMIN: "ADM"}  # staff use BRG

# ------------------------------------------------------------------------ categories

CATEGORIES = {
    "health": ("Health-related supplies", "Wheelchairs, hygiene kits, first-aid kits, approved non-prescription items"),
    "education": ("Education", "Books, school supplies, learning materials, approved devices"),
    "relief": ("Emergency / disaster relief", "Food packs, blankets, hygiene kits, permitted relief items"),
    "other": ("Others", "Eligible physical items that don't fit the categories above"),
}
CATEGORY_ICONS = {"health": "heart", "education": "file", "relief": "shield", "other": "resource"}

# Puroks of the pilot barangay (Gusa has 18).
PUROK_COUNT = 18
ALL_PUROKS = "All puroks"


def puroks_text(puroks):
    """Canonical coverage text for a set of purok numbers: "All puroks" or "Puroks 1, 4, 7"."""
    nums = sorted({int(p) for p in puroks if 1 <= int(p) <= PUROK_COUNT})
    if not nums or len(nums) == PUROK_COUNT:
        return ALL_PUROKS
    return ("Purok " if len(nums) == 1 else "Puroks ") + ", ".join(str(n) for n in nums)


def parse_puroks(text):
    """Purok numbers named in a coverage text ("Puroks 1-10", "Puroks 2, 5"). Empty set means all."""
    c = (text or "").lower()
    if not c or "all" in c or "gusa" in c or "barangay-wide" in c:
        return set()
    out = set()
    for lo, hi in re.findall(r"(\d+)\s*(?:-|–|to)\s*(\d+)", c):
        out.update(range(int(lo), int(hi) + 1))
    c = re.sub(r"(\d+)\s*(?:-|–|to)\s*(\d+)", " ", c)
    out.update(int(n) for n in re.findall(r"\d+", c))
    return {n for n in out if 1 <= n <= PUROK_COUNT}

URGENCY = {
    "urgent": ("Urgent, within 2 days", 30),
    "soon": ("Soon, within 1 week", 18),
    "standard": ("Standard, can wait 2+ weeks", 8),
}

# --------------------------------------------------------------------- request flow

ST_SUBMITTED = "submitted"            # waiting for a kagawad to take it
ST_INTAKE = "intake"                  # kagawad checking purok clearance, interviewing
ST_EVALUATION = "evaluation"          # secretary evaluating documents
ST_DECISION = "for_decision"          # captain decides, score attached
ST_REJECTED = "rejected"
ST_STOCK_CHECK = "stock_check"        # Path A: treasurer checks barangay stock
ST_SCHEDULED = "scheduled"            # Path A: release date set (stock ready or awaited)
ST_MATCHING = "matching"              # Path B: staff to propose a provider
ST_MATCH_PROPOSED = "match_proposed"  # Path B: waiting for provider
ST_MATCH_ACCEPTED = "match_accepted"  # Path B: provider will hand over
ST_DELIVERY_CHECK = "delivery_check"  # Path B: donor reported the delivery, an official verifies it
ST_COMPLETED = "completed"            # handover recorded
ST_CANCELLED = "cancelled"

STATUS_LABELS = {
    ST_SUBMITTED: ("Submitted", "neutral"),
    ST_INTAKE: ("Kagawad intake", "amber"),
    ST_EVALUATION: ("Secretary evaluation", "amber"),
    ST_DECISION: ("Awaiting captain", "violet"),
    ST_REJECTED: ("Rejected", "red"),
    ST_STOCK_CHECK: ("Approved, stock check", "blue"),
    ST_SCHEDULED: ("Release scheduled", "blue"),
    ST_MATCHING: ("Approved, finding provider", "blue"),
    ST_MATCH_PROPOSED: ("Provider match proposed", "blue"),
    ST_MATCH_ACCEPTED: ("Provider accepted", "green"),
    ST_DELIVERY_CHECK: ("Donation delivered, verifying", "violet"),
    ST_COMPLETED: ("Completed", "green"),
    ST_CANCELLED: ("Cancelled", "neutral"),
}
OPEN_STATUSES = [s for s in STATUS_LABELS if s not in (ST_REJECTED, ST_COMPLETED, ST_CANCELLED)]

PATH_BARANGAY = "barangay"   # Path A
PATH_PROVIDER = "provider"   # Path B

VULNERABILITY_FACTORS = {
    "senior": "Senior citizen in household",
    "pwd": "Person with disability",
    "solo_parent": "Solo parent",
    "pregnant": "Pregnant or nursing",
    "child": "Infant or young child",
    "no_income": "No regular household income",
}
SEVERITY = {"high": ("High", 30), "moderate": ("Moderate", 18), "low": ("Low", 8)}


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=True)
    password_hash = db.Column(db.String(255), nullable=True)  # walk-in residents may have no login
    role = db.Column(db.String(20), nullable=False, index=True)
    full_name = db.Column(db.String(150), nullable=False)
    mobile = db.Column(db.String(30))
    address = db.Column(db.String(255))
    purok = db.Column(db.Integer)
    # Provider-only fields
    org_type = db.Column(db.String(80))
    contact_person = db.Column(db.String(150))
    coverage = db.Column(db.String(150))
    is_simulated = db.Column(db.Boolean, default=False, nullable=False)

    status = db.Column(db.String(20), default="pending", nullable=False)  # pending|verified|rejected|disabled
    verified_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    verified_at = db.Column(db.DateTime(timezone=True))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    # Set when an admin issues a temporary password; the user must pick their own at next sign-in.
    must_change_password = db.Column(db.Boolean, default=False, nullable=False)
    is_demo = db.Column(db.Boolean, default=False, nullable=False)
    last_login_at = db.Column(db.DateTime(timezone=True))

    def set_password(self, raw):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw):
        return bool(self.password_hash) and check_password_hash(self.password_hash, raw)

    @property
    def is_active(self):
        return self.status != "disabled"

    @property
    def is_staff(self):
        return self.role in STAFF_ROLES

    @property
    def role_label(self):
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def initials(self):
        parts = [p for p in self.full_name.split() if p[:1].isalpha()]
        return "".join(p[0] for p in parts[:2]).upper() or "?"

    @property
    def first_name(self):
        return self.full_name.split()[0] if self.full_name else ""


class AssistanceRequest(db.Model):
    __tablename__ = "requests"

    id = db.Column(db.Integer, primary_key=True)
    ref = db.Column(db.String(32), unique=True, nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    filed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))  # staff filing on a resident's behalf
    category = db.Column(db.String(20), nullable=False)
    item_name = db.Column(db.String(150), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit = db.Column(db.String(30), default="pcs")
    urgency = db.Column(db.String(20), nullable=False)
    explanation = db.Column(db.Text, nullable=False)
    purok = db.Column(db.Integer, nullable=False)
    purok_clearance_no = db.Column(db.String(60))
    status = db.Column(db.String(30), default=ST_SUBMITTED, nullable=False, index=True)
    duplicate_of_id = db.Column(db.Integer, db.ForeignKey("requests.id"))

    # Step 1-2: kagawad intake
    kagawad_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    clearance_verified = db.Column(db.Boolean, default=False, nullable=False)
    clearance_verified_at = db.Column(db.DateTime(timezone=True))
    interview_notes = db.Column(db.Text)
    household_size = db.Column(db.Integer)
    vulnerability = db.Column(db.String(255), default="")  # comma-separated VULNERABILITY_FACTORS keys
    intake_at = db.Column(db.DateTime(timezone=True))

    # Step 3: secretary evaluation
    secretary_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    severity = db.Column(db.String(20))
    evaluation_notes = db.Column(db.Text)
    evaluated_at = db.Column(db.DateTime(timezone=True))

    # Advisory priority score (snapshot taken when forwarded to the captain)
    score_urgency = db.Column(db.Integer)
    score_vulnerability = db.Column(db.Integer)
    score_severity = db.Column(db.Integer)
    score_waiting = db.Column(db.Integer)
    score_total = db.Column(db.Integer, index=True)
    scored_at = db.Column(db.DateTime(timezone=True))

    # Step 4: captain decision
    decision = db.Column(db.String(20))  # approved|rejected|returned
    decision_reason = db.Column(db.Text)
    decided_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    decided_at = db.Column(db.DateTime(timezone=True))
    fulfillment_path = db.Column(db.String(20))

    # Step 5A: treasurer
    stock_resource_id = db.Column(db.Integer, db.ForeignKey("resources.id"))
    stock_available = db.Column(db.Boolean)
    release_date = db.Column(db.Date)
    treasurer_notes = db.Column(db.Text)

    # Step 6: handover
    quantity_supplied = db.Column(db.Integer)
    handover_notes = db.Column(db.Text)
    handed_over_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    handed_over_at = db.Column(db.DateTime(timezone=True))
    received_ack_at = db.Column(db.DateTime(timezone=True))

    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    resident = db.relationship("User", foreign_keys=[resident_id])
    filed_by = db.relationship("User", foreign_keys=[filed_by_id])
    kagawad = db.relationship("User", foreign_keys=[kagawad_id])
    secretary = db.relationship("User", foreign_keys=[secretary_id])
    decided_by = db.relationship("User", foreign_keys=[decided_by_id])
    handed_over_by = db.relationship("User", foreign_keys=[handed_over_by_id])
    stock_resource = db.relationship("Resource", foreign_keys=[stock_resource_id])
    duplicate_of = db.relationship("AssistanceRequest", remote_side=[id])
    attachments = db.relationship("Attachment", back_populates="request", order_by="Attachment.created_at")
    matches = db.relationship("Match", back_populates="request", order_by="Match.created_at.desc()")

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status, (self.status, "neutral"))[0]

    @property
    def status_tone(self):
        return STATUS_LABELS.get(self.status, (self.status, "neutral"))[1]

    @property
    def category_label(self):
        return CATEGORIES.get(self.category, (self.category,))[0]

    @property
    def urgency_label(self):
        return URGENCY.get(self.urgency, (self.urgency,))[0]

    @property
    def vulnerability_list(self):
        return [v for v in (self.vulnerability or "").split(",") if v]

    @property
    def shortfall(self):
        if self.quantity_supplied is None:
            return None
        return max(self.quantity - self.quantity_supplied, 0)

    @property
    def active_match(self):
        for m in self.matches:
            if m.status in ("proposed", "accepted", "delivered", "handed_over"):
                return m
        return None

    @property
    def is_open(self):
        return self.status in OPEN_STATUSES


class Attachment(db.Model):
    __tablename__ = "attachments"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.Integer, db.ForeignKey("requests.id"), index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)  # account verification documents
    kind = db.Column(db.String(30), nullable=False)  # purok_clearance|supporting|verification|handover
    filename = db.Column(db.String(255), nullable=False)
    storage_key = db.Column(db.String(512), nullable=False)
    content_type = db.Column(db.String(100))
    size = db.Column(db.Integer)
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    request = db.relationship("AssistanceRequest", back_populates="attachments")
    uploaded_by = db.relationship("User", foreign_keys=[uploaded_by_id])

    KIND_LABELS = {
        "purok_clearance": "Purok clearance",
        "supporting": "Supporting document",
        "verification": "Verification document",
        "handover": "Handover proof",
    }

    @property
    def kind_label(self):
        return self.KIND_LABELS.get(self.kind, self.kind)


class Resource(db.Model):
    """An item listing. provider_id NULL means barangay-managed stock (Path A)."""

    __tablename__ = "resources"

    id = db.Column(db.Integer, primary_key=True)
    provider_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(20), nullable=False)
    quantity_available = db.Column(db.Integer, nullable=False, default=0)
    unit = db.Column(db.String(30), default="pcs")
    coverage = db.Column(db.String(150), default="All puroks")
    notes = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_simulated = db.Column(db.Boolean, default=False, nullable=False)
    # A listing is what the donor pledges. delivery_date is when the items actually reach the barangay
    # for distribution; food items also carry an expiry date (non-food items have none).
    delivery_date = db.Column(db.Date)
    is_food = db.Column(db.Boolean, default=False, nullable=False)
    expiry_date = db.Column(db.Date)
    # A donor's pledge goes through two checks by barangay officials:
    #   pending -> (pledge verified) verified -> (items arrive, delivery checked) received
    #   pending -> rejected (pledge sent back);  verified -> returned (delivery sent back)
    # Only verified or received pledges can be matched or offered. Barangay stock is always verified.
    verification_status = db.Column(db.String(20), default="verified", nullable=False)
    verification_note = db.Column(db.Text)
    verified_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    verified_at = db.Column(db.DateTime(timezone=True))
    delivery_note = db.Column(db.Text)
    delivery_checked_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    delivery_checked_at = db.Column(db.DateTime(timezone=True))
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    provider = db.relationship("User", foreign_keys=[provider_id])
    verified_by = db.relationship("User", foreign_keys=[verified_by_id])
    delivery_checked_by = db.relationship("User", foreign_keys=[delivery_checked_by_id])

    USABLE = ("verified", "received")
    VERIFICATION_LABELS = {"pending": ("Pledge waiting for verification", "amber"),
                           "verified": ("Verified, delivery to check", "blue"),
                           "received": ("Delivered and accepted", "green"),
                           "rejected": ("Pledge sent back", "red"),
                           "returned": ("Delivery sent back", "red")}

    @property
    def is_verified(self):
        return self.verification_status in self.USABLE

    @property
    def verification_label(self):
        return self.VERIFICATION_LABELS.get(self.verification_status, (self.verification_status, "neutral"))

    @property
    def is_expired(self):
        return bool(self.is_food and self.expiry_date and self.expiry_date < date.today())

    @property
    def target_puroks(self):
        return parse_puroks(self.coverage)

    @property
    def category_label(self):
        return CATEGORIES.get(self.category, (self.category,))[0]

    @property
    def owner_label(self):
        return self.provider.full_name if self.provider else "Barangay stock"


class Match(db.Model):
    """A proposed external donation (Path B). Advisory: the provider decides."""

    __tablename__ = "matches"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.Integer, db.ForeignKey("requests.id"), nullable=False, index=True)
    provider_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    resource_id = db.Column(db.Integer, db.ForeignKey("resources.id"), nullable=False)
    match_score = db.Column(db.Integer)
    quantity = db.Column(db.Integer, nullable=False)
    # offered (donor volunteered, personnel to confirm) | proposed (personnel asked, donor to answer) |
    # accepted | declined | withdrawn | not_used (offer the barangay did not take) |
    # delivered (donor says the items reached the barangay, an official still has to verify) | handed_over
    status = db.Column(db.String(20), default="proposed", nullable=False)
    origin = db.Column(db.String(20), default="barangay", nullable=False)  # barangay | donor
    proposed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    response_note = db.Column(db.Text)
    delivery_date = db.Column(db.Date)  # when the donor will actually deliver these units to the barangay
    responded_at = db.Column(db.DateTime(timezone=True))
    # What the donor reported delivering, and the official who checked it.
    reported_quantity = db.Column(db.Integer)
    reported_note = db.Column(db.Text)
    reported_at = db.Column(db.DateTime(timezone=True))
    verified_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    verified_at = db.Column(db.DateTime(timezone=True))
    verification_note = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    request = db.relationship("AssistanceRequest", back_populates="matches")
    verified_by = db.relationship("User", foreign_keys=[verified_by_id])
    provider = db.relationship("User", foreign_keys=[provider_id])
    resource = db.relationship("Resource")
    proposed_by = db.relationship("User", foreign_keys=[proposed_by_id])


class DonationDrive(db.Model):
    """An announcement by barangay officials that a donation drive is open for selected puroks."""

    __tablename__ = "donation_drives"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(20), nullable=False)
    details = db.Column(db.Text, nullable=False)
    puroks = db.Column(db.String(150), nullable=False, default=ALL_PUROKS)  # same format as Resource.coverage
    starts_on = db.Column(db.Date, nullable=False)
    ends_on = db.Column(db.Date)
    status = db.Column(db.String(20), default="open", nullable=False)  # open | closed
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    closed_at = db.Column(db.DateTime(timezone=True))

    created_by = db.relationship("User", foreign_keys=[created_by_id])

    @property
    def purok_set(self):
        return parse_puroks(self.puroks)

    @property
    def category_label(self):
        return CATEGORIES.get(self.category, (self.category,))[0]

    def covers(self, purok):
        return not self.purok_set or purok in self.purok_set

    @property
    def is_open(self):
        return self.status == "open" and (self.ends_on is None or self.ends_on >= date.today())


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    link = db.Column(db.String(255))
    icon = db.Column(db.String(20), default="bell")
    # Which resident setting governs phone alerts for this notification (see NOTIFY_CATEGORIES).
    category = db.Column(db.String(20))
    read_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)


# Resident notification settings. key -> (label, description). Every notification still lands in the
# inbox; these settings decide which ones also send a push notification to the resident app.
NOTIFY_CATEGORIES = {
    "request": ("Request progress", "Received, assigned to a kagawad, interviewed, evaluated, returned for review."),
    "decision": ("Captain's decision", "When your request is approved or not approved."),
    "delivery": ("Release and handover", "Release schedule, donor pairing, and when items are handed over."),
    "drives": ("Donation drives", "New donation drives announced for your purok."),
    "account": ("Account", "When your account is verified or needs attention."),
}
QUIET_START_HOUR, QUIET_END_HOUR = 21, 6  # Manila time


class NotificationSetting(db.Model):
    """One row per resident. Missing row = defaults (every category on, quiet hours off)."""

    __tablename__ = "notification_settings"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    push_enabled = db.Column(db.Boolean, default=True, nullable=False)
    muted = db.Column(db.String(200), default="", nullable=False)  # comma-separated category keys
    quiet_hours = db.Column(db.Boolean, default=False, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    @property
    def muted_set(self):
        return {c for c in (self.muted or "").split(",") if c}

    def wants(self, category):
        return self.push_enabled and category not in self.muted_set


class PushDevice(db.Model):
    """An Android phone with the resident app, registered for push through Firebase Cloud Messaging."""

    __tablename__ = "push_devices"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token = db.Column(db.Text, nullable=False, unique=True)  # FCM registration token
    platform = db.Column(db.String(20))  # android | ios
    device = db.Column(db.String(120))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    last_sent_at = db.Column(db.DateTime(timezone=True))


class PushSubscription(db.Model):
    """Web push for residents on iPhone: the website added to the home screen (iOS 16.4+). Free, no Apple account."""

    __tablename__ = "push_subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    endpoint = db.Column(db.Text, nullable=False, unique=True)
    p256dh = db.Column(db.String(200), nullable=False)
    auth = db.Column(db.String(100), nullable=False)
    device = db.Column(db.String(120))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    last_sent_at = db.Column(db.DateTime(timezone=True))

    @property
    def platform(self):
        return "web"

    def info(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}


class AppSetting(db.Model):
    """Small key/value store for values the app creates for itself (the web push key pair)."""

    __tablename__ = "app_settings"

    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.Text, nullable=False)


class ApiToken(db.Model):
    """Sign-in of the mobile app. Only a SHA-256 of the token is stored."""

    __tablename__ = "api_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    device = db.Column(db.String(120))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    last_used_at = db.Column(db.DateTime(timezone=True))

    user = db.relationship("User", foreign_keys=[user_id])


class AuditLog(db.Model):
    """Append-only. Updates and deletes are refused by the ORM and by a Postgres trigger."""

    __tablename__ = "audit_logs"

    id = db.Column(db.BigInteger, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    actor_name = db.Column(db.String(150), nullable=False)  # kept even if the account changes
    actor_role = db.Column(db.String(20))
    action = db.Column(db.String(80), nullable=False)
    entity_type = db.Column(db.String(30))
    entity_ref = db.Column(db.String(40), index=True)
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class AuditLogImmutable(Exception):
    pass


@event.listens_for(AuditLog, "before_update")
def _no_audit_update(mapper, connection, target):
    raise AuditLogImmutable("Audit history is append-only")


@event.listens_for(AuditLog, "before_delete")
def _no_audit_delete(mapper, connection, target):
    raise AuditLogImmutable("Audit history is append-only")


# Supabase publishes the public schema through its REST API. Turning on row level security with no
# policies closes that door: only this app's own database login (the table owner) can read the tables.
RLS_TABLES = ("users", "requests", "attachments", "resources", "matches", "notifications", "audit_logs",
              "donation_drives", "notification_settings", "push_devices", "api_tokens",
              "push_subscriptions", "app_settings")
RLS_SQL = "".join(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;\n" for t in RLS_TABLES)

# Columns added after the first release. create_all() only creates missing tables, so existing
# databases get new columns here. Every statement must be safe to run again.
SCHEMA_UPGRADES_SQL = """
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_demo boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS origin varchar(20) NOT NULL DEFAULT 'barangay';
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_date date;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS is_food boolean NOT NULL DEFAULT false;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS expiry_date date;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS delivery_date date;
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS category varchar(20);
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verification_status varchar(20) NOT NULL DEFAULT 'verified';
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verification_note text;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verified_by_id integer REFERENCES users (id);
ALTER TABLE resources ADD COLUMN IF NOT EXISTS verified_at timestamptz;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_note text;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_checked_by_id integer REFERENCES users (id);
ALTER TABLE resources ADD COLUMN IF NOT EXISTS delivery_checked_at timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reported_quantity integer;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reported_note text;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS reported_at timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS verified_by_id integer REFERENCES users (id);
ALTER TABLE matches ADD COLUMN IF NOT EXISTS verified_at timestamptz;
ALTER TABLE matches ADD COLUMN IF NOT EXISTS verification_note text;
UPDATE users SET is_demo = true WHERE email LIKE '%@example.com' AND is_demo = false;
"""

AUDIT_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION bc_audit_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_logs is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;
CREATE TRIGGER audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION bc_audit_append_only();
"""
