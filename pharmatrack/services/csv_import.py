import csv
import io

from pharmatrack.extensions import db
from pharmatrack.models import Medicine, User
from pharmatrack.services.audit import log_activity
from pharmatrack.services.expiry_engine import evaluate_medicine_record
from pharmatrack.services.ocr_barcode import parse_flexible_date
from pharmatrack.services.validation import validate_medicine_payload

CSV_TEMPLATE_HEADERS = [
    "name",
    "composition",
    "dosage_form",
    "category",
    "batch_number",
    "mfg_date",
    "exp_date",
    "quantity",
    "unit",
    "low_stock_threshold",
    "storage_location",
    "barcode_value",
    "notes",
    "inventory_scope",
]

_HEADER_ALIASES = {
    "medicine name": "name",
    "medicine": "name",
    "name": "name",
    "composition": "composition",
    "generic name": "composition",
    "dosage form": "dosage_form",
    "form": "dosage_form",
    "dosage_form": "dosage_form",
    "category": "category",
    "batch number": "batch_number",
    "batch no": "batch_number",
    "batch": "batch_number",
    "batch_number": "batch_number",
    "mfg date": "mfg_date",
    "mfg": "mfg_date",
    "mfg_date": "mfg_date",
    "exp date": "exp_date",
    "exp": "exp_date",
    "expiry date": "exp_date",
    "exp_date": "exp_date",
    "quantity": "quantity",
    "qty": "quantity",
    "unit": "unit",
    "low stock threshold": "low_stock_threshold",
    "low_stock_threshold": "low_stock_threshold",
    "threshold": "low_stock_threshold",
    "storage location": "storage_location",
    "location": "storage_location",
    "storage_location": "storage_location",
    "barcode": "barcode_value",
    "barcode value": "barcode_value",
    "barcode_value": "barcode_value",
    "notes": "notes",
    "inventory scope": "inventory_scope",
    "scope": "inventory_scope",
    "inventory_scope": "inventory_scope",
}


def build_sample_csv() -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_TEMPLATE_HEADERS)
    writer.writerow(
        [
            "Paracetamol 500mg",
            "Acetaminophen 500 mg",
            "Tablet",
            "Analgesic / Antipyretic",
            "PCM-2701A",
            "2026-01-15",
            "2027-12-31",
            "10",
            "strips",
            "3",
            "Rack A-1",
            "8901234560011",
            "Imported sample batch",
            "medical_store",
        ]
    )
    return output.getvalue()


def _normalize_row(raw_row: dict, default_scope: str) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for raw_key, raw_val in raw_row.items():
        if raw_key is None:
            continue
        canonical = _HEADER_ALIASES.get(raw_key.strip().lower())
        if canonical:
            normalized[canonical] = (raw_val or "").strip()

    if not normalized.get("inventory_scope"):
        normalized["inventory_scope"] = default_scope
    if normalized.get("mfg_date"):
        parsed_mfg = parse_flexible_date(normalized["mfg_date"], use_month_end=False)
        if parsed_mfg:
            normalized["mfg_date"] = parsed_mfg
    if normalized.get("exp_date"):
        parsed_exp = parse_flexible_date(normalized["exp_date"], use_month_end=True)
        if parsed_exp:
            normalized["exp_date"] = parsed_exp
    return normalized


def import_medicines_from_csv(raw_bytes: bytes, user: User) -> dict:
    """Parse and validate a CSV upload, persisting valid batches for `user`."""
    if not raw_bytes:
        return {"imported": 0, "skipped": 0, "errors": ["Uploaded CSV file is empty."]}

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return {"imported": 0, "skipped": 0, "errors": ["CSV file is missing a header row."]}

    default_scope = (
        Medicine.SCOPE_MEDICAL_STORE
        if user.is_pharmacy_staff
        else Medicine.SCOPE_HOUSEHOLD
    )

    imported = 0
    row_errors: list[str] = []
    created_meds: list[Medicine] = []

    for row_num, raw_row in enumerate(reader, start=2):
        if not any((v or "").strip() for v in raw_row.values()):
            continue
        payload = _normalize_row(raw_row, default_scope)
        cleaned, errors = validate_medicine_payload(payload)
        if errors:
            label = payload.get("name") or f"Row {row_num}"
            row_errors.append(f"Row {row_num} ({label}): {'; '.join(errors)}")
            continue

        med = Medicine(user_id=user.id, **cleaned)
        db.session.add(med)
        created_meds.append(med)
        imported += 1

    if created_meds:
        db.session.flush()
        for med in created_meds:
            evaluate_medicine_record(med, warning_days=user.warning_days, owner=user)
        log_activity(
            "BULK_IMPORT_MEDICINES",
            f"Imported {imported} medicine batch(es) via CSV ({len(row_errors)} skipped).",
            "Medicine",
            user_id=user.id,
        )
        db.session.commit()

    return {
        "imported": imported,
        "skipped": len(row_errors),
        "errors": row_errors[:25],
    }
