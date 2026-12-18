import hashlib
import secrets
from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from pharmatrack.extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


_IRREGULAR_SINGULAR_UNITS = {
    "boxes": "box",
    "pouches": "pouch",
}


def format_unit(quantity: int | None, unit: str | None) -> str:
    """Return a singular unit label when quantity == 1 and plural otherwise."""
    qty = 0 if quantity is None else int(quantity)
    raw_unit = (unit or "").strip()
    if not raw_unit or qty != 1:
        return raw_unit
    lower = raw_unit.lower()
    if lower in _IRREGULAR_SINGULAR_UNITS:
        singular = _IRREGULAR_SINGULAR_UNITS[lower]
        return singular.title() if raw_unit[0].isupper() else singular
    if lower.endswith("s") and not lower.endswith("ss") and len(raw_unit) > 1:
        return raw_unit[:-1]
    return raw_unit


def format_quantity_unit(quantity: int | None, unit: str | None) -> str:
    """Format a numeric quantity with a properly singularized/pluralized unit."""
    qty = 0 if quantity is None else int(quantity)
    unit_label = format_unit(qty, unit)
    return f"{qty} {unit_label}" if unit_label else str(qty)


class User(UserMixin, db.Model):
    """User Layer supporting Household, Medical Shop Owner, Pharmacist, and Admin roles."""

    __tablename__ = "users"

    ROLE_HOUSEHOLD = "household"
    ROLE_SHOP_OWNER = "shop_owner"
    ROLE_PHARMACIST = "pharmacist"
    ROLE_ADMIN = "admin"

    VALID_ROLES = (ROLE_HOUSEHOLD, ROLE_SHOP_OWNER, ROLE_PHARMACIST, ROLE_ADMIN)
    ROLE_LABELS = {
        ROLE_HOUSEHOLD: "Household User",
        ROLE_SHOP_OWNER: "Medical Shop Owner",
        ROLE_PHARMACIST: "Pharmacist",
        ROLE_ADMIN: "Administrator",
    }

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(32), nullable=False, default=ROLE_HOUSEHOLD, index=True)
    organization_name = db.Column(db.String(160), nullable=True)
    warning_days = db.Column(db.Integer, nullable=False, default=4)
    email_alerts_enabled = db.Column(db.Boolean, nullable=False, default=False)
    sms_alerts_enabled = db.Column(db.Boolean, nullable=False, default=False)
    daily_digest_enabled = db.Column(db.Boolean, nullable=False, default=False)
    last_digest_sent_on = db.Column(db.Date, nullable=True)
    phone_number = db.Column(db.String(32), nullable=True)
    api_token_hash = db.Column(db.String(128), nullable=True, index=True)
    api_token_prefix = db.Column(db.String(16), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    medicines = db.relationship("Medicine", back_populates="owner", cascade="all, delete-orphan")
    alerts = db.relationship("Alert", back_populates="user", cascade="all, delete-orphan")
    activity_logs = db.relationship("ActivityLog", back_populates="user", cascade="all, delete-orphan")

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @staticmethod
    def hash_api_token(raw_token: str) -> str:
        return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()

    def generate_api_token(self) -> str:
        raw_token = f"pt_{secrets.token_urlsafe(32)}"
        self.api_token_hash = self.hash_api_token(raw_token)
        self.api_token_prefix = raw_token[:11]
        return raw_token

    def revoke_api_token(self) -> None:
        self.api_token_hash = None
        self.api_token_prefix = None

    @property
    def role_label(self) -> str:
        return self.ROLE_LABELS.get(self.role, self.role.title())

    @property
    def is_admin(self) -> bool:
        return self.role == self.ROLE_ADMIN

    @property
    def is_pharmacy_staff(self) -> bool:
        return self.role in (self.ROLE_SHOP_OWNER, self.ROLE_PHARMACIST, self.ROLE_ADMIN)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "role": self.role,
            "role_label": self.role_label,
            "organization_name": self.organization_name,
            "warning_days": self.warning_days,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Medicine(db.Model):
    """Combined Medicine Master, Batch Details, and Expiry Information record."""

    __tablename__ = "medicines"

    STATUS_SAFE = "Safe"
    STATUS_EXPIRING_SOON = "Expiring Soon"
    STATUS_EXPIRED = "Expired"

    SCOPE_HOUSEHOLD = "household"
    SCOPE_MEDICAL_STORE = "medical_store"

    DOSAGE_FORMS = (
        "Tablet",
        "Capsule",
        "Syrup",
        "Injection",
        "Ointment",
        "Drops",
        "Inhaler",
        "Powder",
        "Other",
    )

    CATEGORIES = (
        "Analgesic / Antipyretic",
        "Antibiotic",
        "Antihistamine",
        "Cardiovascular",
        "Diabetes Care",
        "Gastrointestinal",
        "Vitamins & Supplements",
        "Respiratory",
        "First Aid / Topical",
        "Other",
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    inventory_scope = db.Column(db.String(32), nullable=False, default=SCOPE_HOUSEHOLD, index=True)

    # Medicine Master fields (Fig. 1: Name, Composition, Form)
    name = db.Column(db.String(160), nullable=False, index=True)
    composition = db.Column(db.String(220), nullable=True)
    dosage_form = db.Column(db.String(64), nullable=False, default="Tablet")
    category = db.Column(db.String(80), nullable=False, default="Other", index=True)

    # Batch Details (Fig. 1: Batch No., Quantity)
    batch_number = db.Column(db.String(80), nullable=False, index=True)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit = db.Column(db.String(32), nullable=False, default="strips")
    low_stock_threshold = db.Column(db.Integer, nullable=True, default=5)
    storage_location = db.Column(db.String(120), nullable=True)
    barcode_value = db.Column(db.String(120), nullable=True, index=True)
    notes = db.Column(db.Text, nullable=True)

    # Expiry Information (Fig. 1: MFG Date, EXP Date)
    mfg_date = db.Column(db.Date, nullable=False)
    exp_date = db.Column(db.Date, nullable=False, index=True)

    # Computed by Expiry Analysis Engine
    status = db.Column(db.String(32), nullable=False, default=STATUS_SAFE, index=True)
    remaining_days = db.Column(db.Integer, nullable=False, default=0)

    # Operational action / Disposal records (Step 11 & Section VIII)
    is_disposed = db.Column(db.Boolean, nullable=False, default=False, index=True)
    disposed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    disposal_notes = db.Column(db.String(255), nullable=True)
    last_checked_at = db.Column(db.DateTime(timezone=True), nullable=True)

    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    owner = db.relationship("User", back_populates="medicines")
    alerts = db.relationship("Alert", back_populates="medicine", cascade="all, delete-orphan")

    @property
    def is_low_stock(self) -> bool:
        if self.is_disposed or self.low_stock_threshold is None:
            return False
        return self.quantity <= self.low_stock_threshold

    @property
    def unit_label(self) -> str:
        return format_unit(self.quantity, self.unit)

    @property
    def formatted_quantity(self) -> str:
        return format_quantity_unit(self.quantity, self.unit)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "inventory_scope": self.inventory_scope,
            "name": self.name,
            "composition": self.composition,
            "dosage_form": self.dosage_form,
            "category": self.category,
            "batch_number": self.batch_number,
            "quantity": self.quantity,
            "unit": self.unit,
            "low_stock_threshold": self.low_stock_threshold,
            "is_low_stock": self.is_low_stock,
            "storage_location": self.storage_location,
            "barcode_value": self.barcode_value,
            "notes": self.notes,
            "mfg_date": self.mfg_date.isoformat() if self.mfg_date else None,
            "exp_date": self.exp_date.isoformat() if self.exp_date else None,
            "status": self.status,
            "remaining_days": self.remaining_days,
            "is_disposed": self.is_disposed,
            "disposed_at": self.disposed_at.isoformat() if self.disposed_at else None,
            "disposal_notes": self.disposal_notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Alert(db.Model):
    """Generated alerts communicated in-app and via optional Email/SMS channels."""

    __tablename__ = "alerts"

    TYPE_WARNING = "warning"
    TYPE_EXPIRED = "expired"
    TYPE_LOW_STOCK = "low_stock"

    CHANNEL_IN_APP = "in_app"
    CHANNEL_EMAIL = "email"
    CHANNEL_SMS = "sms"

    id = db.Column(db.Integer, primary_key=True)
    medicine_id = db.Column(db.Integer, db.ForeignKey("medicines.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    alert_type = db.Column(db.String(32), nullable=False, index=True)
    message = db.Column(db.String(500), nullable=False)
    channel = db.Column(db.String(32), nullable=False, default=CHANNEL_IN_APP)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    is_acknowledged = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    medicine = db.relationship("Medicine", back_populates="alerts")
    user = db.relationship("User", back_populates="alerts")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "medicine_id": self.medicine_id,
            "medicine_name": self.medicine.name if self.medicine else None,
            "batch_number": self.medicine.batch_number if self.medicine else None,
            "exp_date": self.medicine.exp_date.isoformat() if self.medicine and self.medicine.exp_date else None,
            "alert_type": self.alert_type,
            "message": self.message,
            "channel": self.channel,
            "is_read": self.is_read,
            "is_acknowledged": self.is_acknowledged,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ActivityLog(db.Model):
    """Logs & History table for auditability and security monitoring (Section 5.1.3 & Fig. 1)."""

    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(64), nullable=False, index=True)
    entity_type = db.Column(db.String(64), nullable=True)
    entity_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.String(500), nullable=False)
    ip_address = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    user = db.relationship("User", back_populates="activity_logs")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "user_email": self.user.email if self.user else "System",
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "details": self.details,
            "ip_address": self.ip_address,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
