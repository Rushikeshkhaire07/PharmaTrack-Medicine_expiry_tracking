from datetime import date
from typing import Any

from pharmatrack.models import Medicine, User


def parse_iso_date(value: Any, field_label: str) -> tuple[date | None, str | None]:
    if isinstance(value, date):
        return value, None
    raw = str(value or "").strip()
    if not raw:
        return None, f"{field_label} is required."
    try:
        return date.fromisoformat(raw), None
    except ValueError:
        return None, f"{field_label} must be a valid YYYY-MM-DD date."


def validate_medicine_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """
    Step 3: Input Validation (Section 5.1.4).
    Checks completeness, format, and logical consistency (e.g., expiry > manufacturing).
    """
    errors: list[str] = []

    name = str(payload.get("name") or "").strip()
    composition = str(payload.get("composition") or "").strip()
    dosage_form = str(payload.get("dosage_form") or "Tablet").strip() or "Tablet"
    category = str(payload.get("category") or "Other").strip() or "Other"
    batch_number = str(payload.get("batch_number") or "").strip()
    unit = str(payload.get("unit") or "strips").strip() or "strips"
    storage_location = str(payload.get("storage_location") or "").strip()
    barcode_value = str(payload.get("barcode_value") or "").strip()
    notes = str(payload.get("notes") or "").strip()
    inventory_scope = str(payload.get("inventory_scope") or Medicine.SCOPE_HOUSEHOLD).strip()

    if not name:
        errors.append("Medicine name is required.")
    elif len(name) > 160:
        errors.append("Medicine name must be 160 characters or fewer.")

    if not batch_number:
        errors.append("Batch number is required.")
    elif len(batch_number) > 80:
        errors.append("Batch number must be 80 characters or fewer.")

    if inventory_scope not in (Medicine.SCOPE_HOUSEHOLD, Medicine.SCOPE_MEDICAL_STORE):
        errors.append("Inventory mode must be either 'household' or 'medical_store'.")

    mfg_date, mfg_err = parse_iso_date(payload.get("mfg_date"), "Manufacturing date")
    exp_date, exp_err = parse_iso_date(payload.get("exp_date"), "Expiry date")
    if mfg_err:
        errors.append(mfg_err)
    if exp_err:
        errors.append(exp_err)

    if mfg_date and exp_date and exp_date <= mfg_date:
        errors.append("Expiry date must be later than the manufacturing date.")

    raw_qty = payload.get("quantity", "")
    quantity = 0
    if raw_qty is None or str(raw_qty).strip() == "":
        errors.append("Quantity is required.")
    else:
        try:
            quantity = int(raw_qty)
            if quantity < 0:
                errors.append("Quantity cannot be negative.")
        except (TypeError, ValueError):
            errors.append("Quantity must be a valid whole number.")

    raw_threshold = payload.get("low_stock_threshold", "")
    low_stock_threshold: int | None = None
    if raw_threshold is not None and str(raw_threshold).strip() != "":
        try:
            low_stock_threshold = int(raw_threshold)
            if low_stock_threshold < 0:
                errors.append("Low-stock threshold cannot be negative.")
        except (TypeError, ValueError):
            errors.append("Low-stock threshold must be a whole number.")

    cleaned = {
        "name": name,
        "composition": composition or None,
        "dosage_form": dosage_form,
        "category": category,
        "batch_number": batch_number,
        "mfg_date": mfg_date,
        "exp_date": exp_date,
        "quantity": quantity,
        "unit": unit,
        "low_stock_threshold": low_stock_threshold,
        "storage_location": storage_location or None,
        "barcode_value": barcode_value or None,
        "notes": notes or None,
        "inventory_scope": inventory_scope,
    }
    return cleaned, errors


def validate_registration_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    full_name = str(payload.get("full_name") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    confirm_password = str(payload.get("confirm_password") or "")
    role = str(payload.get("role") or User.ROLE_HOUSEHOLD).strip()
    organization_name = str(payload.get("organization_name") or "").strip()

    if not full_name:
        errors.append("Full name is required.")
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        errors.append("A valid email address is required.")
    if len(password) < 6:
        errors.append("Password must be at least 6 characters long.")
    if confirm_password != "" and password != confirm_password:
        errors.append("Passwords do not match.")

    # Self-registration permits Household, Medical Shop Owner, and Pharmacist;
    # Admin accounts are seeded or promoted by an existing Administrator.
    allowed_signup_roles = (User.ROLE_HOUSEHOLD, User.ROLE_SHOP_OWNER, User.ROLE_PHARMACIST)
    if role not in allowed_signup_roles:
        errors.append("Selected account role is invalid for self-registration.")

    raw_warning_days = payload.get("warning_days", 4)
    warning_days = 4
    try:
        warning_days = int(raw_warning_days)
        if warning_days < 1 or warning_days > 365:
            errors.append("Warning period must be between 1 and 365 days.")
    except (TypeError, ValueError):
        errors.append("Warning period must be a valid number of days.")

    cleaned = {
        "full_name": full_name,
        "email": email,
        "password": password,
        "role": role,
        "organization_name": organization_name or None,
        "warning_days": warning_days,
    }
    return cleaned, errors
