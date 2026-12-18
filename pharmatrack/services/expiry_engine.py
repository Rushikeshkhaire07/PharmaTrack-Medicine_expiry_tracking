from datetime import date
from typing import Iterable

from pharmatrack.extensions import db
from pharmatrack.models import Alert, Medicine, User, format_quantity_unit, utcnow
from pharmatrack.services.audit import log_activity
from pharmatrack.services.notification_service import dispatch_external_notification


def format_paper_date(target_date: date) -> str:
    """Format date cleanly as '15 October 2026' (matching Section VI examples)."""
    return f"{target_date.day} {target_date.strftime('%B %Y')}"


def calculate_remaining_days(exp_date: date, today: date | None = None) -> int:
    ref_date = today or date.today()
    return (exp_date - ref_date).days


def classify_expiry_status(remaining_days: int, warning_days: int = 4) -> str:
    """
    Section VI Status Classification:
    - remaining_days < 0 -> Expired (Red / Expired)
    - 0 <= remaining_days <= warning_days -> Expiring Soon (Yellow / Warning)
    - remaining_days > warning_days -> Safe (Green / Safe)
    """
    if remaining_days < 0:
        return Medicine.STATUS_EXPIRED
    if remaining_days <= warning_days:
        return Medicine.STATUS_EXPIRING_SOON
    return Medicine.STATUS_SAFE


def build_alert_message(medicine: Medicine, alert_type: str) -> str:
    date_str = format_paper_date(medicine.exp_date)
    if alert_type == Alert.TYPE_WARNING:
        return (
            f"{medicine.name} will expire on {date_str}. "
            "Please check the medicine before its expiry date."
        )
    if alert_type == Alert.TYPE_EXPIRED:
        return f"{medicine.name} expired on {date_str}."
    if alert_type == Alert.TYPE_LOW_STOCK:
        return (
            f"{medicine.name} (Batch {medicine.batch_number}) is low on stock: "
            f"{format_quantity_unit(medicine.quantity, medicine.unit)} remaining."
        )
    return f"{medicine.name} requires attention."


def _upsert_active_alert(
    medicine: Medicine,
    alert_type: str,
    message: str,
    owner: User | None,
) -> bool:
    """Create or update an active alert for a medicine without creating duplicates."""
    existing = Alert.query.filter_by(
        medicine_id=medicine.id,
        user_id=medicine.user_id,
        alert_type=alert_type,
        is_acknowledged=False,
    ).first()

    if existing:
        if existing.message != message:
            existing.message = message
            existing.is_read = False
        return False

    alert = Alert(
        medicine_id=medicine.id,
        user_id=medicine.user_id,
        alert_type=alert_type,
        message=message,
        channel=Alert.CHANNEL_IN_APP,
    )
    db.session.add(alert)
    if owner:
        dispatch_external_notification(owner, alert)
    return True


def _resolve_obsolete_alerts(medicine_id: int, obsolete_types: Iterable[str]) -> None:
    types = list(obsolete_types)
    if not types:
        return
    Alert.query.filter(
        Alert.medicine_id == medicine_id,
        Alert.alert_type.in_(types),
        Alert.is_acknowledged.is_(False),
    ).update({"is_acknowledged": True, "is_read": True}, synchronize_session=False)


def evaluate_medicine_record(
    medicine: Medicine,
    warning_days: int = 4,
    today: date | None = None,
    owner: User | None = None,
) -> int:
    """
    Steps 5-8 of the Proposed Methodology:
    Calculate remaining days, classify status, update DB fields, and generate alerts.
    Returns count of newly created alerts.
    """
    ref_date = today or date.today()
    remaining = calculate_remaining_days(medicine.exp_date, ref_date)
    status = classify_expiry_status(remaining, warning_days)

    medicine.remaining_days = remaining
    medicine.status = status

    if medicine.is_disposed:
        _resolve_obsolete_alerts(
            medicine.id,
            (Alert.TYPE_WARNING, Alert.TYPE_EXPIRED, Alert.TYPE_LOW_STOCK),
        )
        return 0

    created_count = 0
    if status == Medicine.STATUS_EXPIRED:
        _resolve_obsolete_alerts(medicine.id, (Alert.TYPE_WARNING,))
        msg = build_alert_message(medicine, Alert.TYPE_EXPIRED)
        if _upsert_active_alert(medicine, Alert.TYPE_EXPIRED, msg, owner):
            created_count += 1
    elif status == Medicine.STATUS_EXPIRING_SOON:
        _resolve_obsolete_alerts(medicine.id, (Alert.TYPE_EXPIRED,))
        msg = build_alert_message(medicine, Alert.TYPE_WARNING)
        if _upsert_active_alert(medicine, Alert.TYPE_WARNING, msg, owner):
            created_count += 1
    else:
        _resolve_obsolete_alerts(medicine.id, (Alert.TYPE_WARNING, Alert.TYPE_EXPIRED))

    if medicine.is_low_stock:
        msg = build_alert_message(medicine, Alert.TYPE_LOW_STOCK)
        if _upsert_active_alert(medicine, Alert.TYPE_LOW_STOCK, msg, owner):
            created_count += 1
    else:
        _resolve_obsolete_alerts(medicine.id, (Alert.TYPE_LOW_STOCK,))

    return created_count


def sync_inventory_statuses(
    user: User | None = None,
    today: date | None = None,
) -> dict[str, int]:
    """
    Run the Expiry Analysis Engine across the relevant inventory scope.
    When `user` is None or Admin, evaluates all records; otherwise evaluates records visible to `user`.
    """
    if user is None or user.role == User.ROLE_ADMIN:
        query = Medicine.query
    else:
        from pharmatrack.services.scoping import scoped_medicines_query

        query = scoped_medicines_query(user)

    medicines = query.all()
    new_alerts = 0
    for med in medicines:
        owner = med.owner
        threshold = owner.warning_days if owner else 4
        new_alerts += evaluate_medicine_record(med, warning_days=threshold, today=today, owner=owner)

    db.session.commit()
    return {"evaluated": len(medicines), "new_alerts": new_alerts}


def compute_fefo_priority_map(medicines: Iterable[Medicine]) -> dict[str, Medicine]:
    """
    Identify the First-Expired, First-Out (FEFO) batch for each medicine name
    among active, non-expired, in-stock records.
    """
    earliest_by_name: dict[str, Medicine] = {}
    for med in medicines:
        if med.is_disposed or med.quantity <= 0 or med.remaining_days < 0:
            continue
        key = (med.name or "").strip().lower()
        if not key:
            continue
        current = earliest_by_name.get(key)
        if current is None or (med.exp_date, med.id or 0) < (current.exp_date, current.id or 0):
            earliest_by_name[key] = med
    return earliest_by_name


def find_earlier_fefo_batch(medicine: Medicine, visible_medicines: Iterable[Medicine]) -> Medicine | None:
    """Return an earlier-expiring non-expired batch of the same medicine if one exists."""
    priority_map = compute_fefo_priority_map(visible_medicines)
    key = (medicine.name or "").strip().lower()
    preferred = priority_map.get(key)
    if preferred and preferred.id != medicine.id and preferred.exp_date <= medicine.exp_date:
        return preferred
    return None


def dispense_medicine_stock(
    medicine: Medicine,
    quantity: int,
    actor: User,
    visible_medicines: Iterable[Medicine] | None = None,
) -> tuple[bool, str, Medicine | None]:
    """
    Deduct stock for dispensing/usage, log who dispensed it, re-evaluate alerts,
    and report if an earlier FEFO batch existed.
    """
    if medicine.is_disposed:
        return False, f"Cannot dispense {medicine.name}: this batch is marked as disposed.", None

    owner = medicine.owner or actor
    evaluate_medicine_record(medicine, warning_days=owner.warning_days, owner=owner)
    if medicine.status == Medicine.STATUS_EXPIRED or medicine.remaining_days < 0:
        return False, f"Cannot dispense {medicine.name} (Batch {medicine.batch_number}): batch is expired.", None

    if quantity < 1:
        return False, "Dispense quantity must be at least 1.", None
    if quantity > medicine.quantity:
        return (
            False,
            f"Cannot dispense {format_quantity_unit(quantity, medicine.unit)}: only {medicine.formatted_quantity} in stock.",
            None,
        )

    earlier_batch = find_earlier_fefo_batch(medicine, visible_medicines) if visible_medicines is not None else None

    medicine.quantity -= quantity
    medicine.last_checked_at = utcnow()
    evaluate_medicine_record(medicine, warning_days=owner.warning_days, owner=owner)

    dispensed_str = format_quantity_unit(quantity, medicine.unit)
    remaining_str = format_quantity_unit(medicine.quantity, medicine.unit)
    log_activity(
        "DISPENSE_MEDICINE",
        f"{actor.full_name} ({actor.email}) dispensed {dispensed_str} of {medicine.name} "
        f"(Batch {medicine.batch_number}); {remaining_str} remaining.",
        "Medicine",
        medicine.id,
        user_id=actor.id,
    )
    db.session.commit()
    return (
        True,
        f"Dispensed {dispensed_str} of {medicine.name} (Batch {medicine.batch_number}). {remaining_str} remaining.",
        earlier_batch,
    )
