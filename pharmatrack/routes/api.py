from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required
from sqlalchemy import text

from pharmatrack.extensions import db
from pharmatrack.models import Alert, Medicine
from pharmatrack.services.audit import log_activity
from pharmatrack.services.expiry_engine import (
    dispense_medicine_stock,
    evaluate_medicine_record,
    sync_inventory_statuses,
)
from pharmatrack.services.ocr_barcode import lookup_barcode_or_qr, parse_ocr_packaging_text
from pharmatrack.services.scoping import scoped_alerts_query, scoped_medicines_query
from pharmatrack.services.validation import validate_medicine_payload

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")


@api_bp.route("/health", methods=["GET"])
def health():
    db.session.execute(text("SELECT 1"))
    return jsonify({"status": "ok", "service": "PharmaTrack", "database": "connected"})


@api_bp.route("/medicines", methods=["GET", "POST"])
@login_required
def api_medicines():
    if request.method == "GET":
        sync_inventory_statuses(current_user)
        status = request.args.get("status")
        q = (request.args.get("q") or "").strip()
        query = scoped_medicines_query(current_user).filter(Medicine.is_disposed.is_(False))
        if status:
            query = query.filter(Medicine.status == status)
        if q:
            query = query.filter(Medicine.name.ilike(f"%{q}%"))
        items = query.order_by(Medicine.exp_date.asc()).all()
        return jsonify({"count": len(items), "medicines": [m.to_dict() for m in items]})

    payload = request.get_json(silent=True) or {}
    if "inventory_scope" not in payload:
        payload["inventory_scope"] = (
            Medicine.SCOPE_MEDICAL_STORE
            if current_user.is_pharmacy_staff
            else Medicine.SCOPE_HOUSEHOLD
        )
    cleaned, errors = validate_medicine_payload(payload)
    if errors:
        return jsonify({"errors": errors}), 400

    med = Medicine(user_id=current_user.id, **cleaned)
    db.session.add(med)
    db.session.flush()
    evaluate_medicine_record(med, warning_days=current_user.warning_days, owner=current_user)
    log_activity("API_ADD_MEDICINE", f"API created medicine {med.name} (Batch {med.batch_number}).", "Medicine", med.id)
    db.session.commit()
    return jsonify({"medicine": med.to_dict()}), 201


@api_bp.route("/medicines/<int:med_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
@login_required
def api_medicine_detail(med_id: int):
    med = scoped_medicines_query(current_user).filter(Medicine.id == med_id).first()
    if not med:
        return jsonify({"error": "Medicine not found"}), 404

    if request.method == "GET":
        owner = med.owner or current_user
        evaluate_medicine_record(med, warning_days=owner.warning_days, owner=owner)
        db.session.commit()
        return jsonify({"medicine": med.to_dict()})

    if request.method == "DELETE":
        log_activity("API_DELETE_MEDICINE", f"API deleted {med.name} (Batch {med.batch_number}).", "Medicine", med.id)
        db.session.delete(med)
        db.session.commit()
        return jsonify({"deleted": True, "id": med_id})

    payload = request.get_json(silent=True) or {}
    merged = {
        "name": payload.get("name", med.name),
        "composition": payload.get("composition", med.composition),
        "dosage_form": payload.get("dosage_form", med.dosage_form),
        "category": payload.get("category", med.category),
        "batch_number": payload.get("batch_number", med.batch_number),
        "mfg_date": payload.get("mfg_date", med.mfg_date.isoformat()),
        "exp_date": payload.get("exp_date", med.exp_date.isoformat()),
        "quantity": payload.get("quantity", med.quantity),
        "unit": payload.get("unit", med.unit),
        "low_stock_threshold": payload.get("low_stock_threshold", med.low_stock_threshold),
        "storage_location": payload.get("storage_location", med.storage_location),
        "barcode_value": payload.get("barcode_value", med.barcode_value),
        "notes": payload.get("notes", med.notes),
        "inventory_scope": payload.get("inventory_scope", med.inventory_scope),
    }
    cleaned, errors = validate_medicine_payload(merged)
    if errors:
        return jsonify({"errors": errors}), 400

    for k, v in cleaned.items():
        setattr(med, k, v)
    owner = med.owner or current_user
    evaluate_medicine_record(med, warning_days=owner.warning_days, owner=owner)
    log_activity("API_UPDATE_MEDICINE", f"API updated {med.name}.", "Medicine", med.id)
    db.session.commit()
    return jsonify({"medicine": med.to_dict()})


@api_bp.route("/medicines/<int:med_id>/dispense", methods=["POST"])
@login_required
def api_dispense_medicine(med_id: int):
    med = scoped_medicines_query(current_user).filter(Medicine.id == med_id).first()
    if not med:
        return jsonify({"error": "Medicine not found"}), 404

    payload = request.get_json(silent=True) or {}
    try:
        qty = int(payload.get("quantity", 1))
    except (TypeError, ValueError):
        return jsonify({"error": "Dispense quantity must be a whole number."}), 400

    visible_active = scoped_medicines_query(current_user).filter(Medicine.is_disposed.is_(False)).all()
    ok, msg, earlier = dispense_medicine_stock(med, qty, current_user, visible_medicines=visible_active)
    if not ok:
        return jsonify({"error": msg}), 400
    return jsonify(
        {
            "message": msg,
            "medicine": med.to_dict(),
            "earlier_fefo_batch_id": earlier.id if earlier else None,
        }
    )


@api_bp.route("/alerts", methods=["GET"])
@login_required
def api_alerts():
    sync_inventory_statuses(current_user)
    alerts = (
        scoped_alerts_query(current_user)
        .filter(Alert.is_acknowledged.is_(False))
        .order_by(Alert.created_at.desc())
        .all()
    )
    return jsonify({"count": len(alerts), "alerts": [a.to_dict() for a in alerts]})


@api_bp.route("/alerts/sync", methods=["POST"])
@login_required
def api_alerts_sync():
    result = sync_inventory_statuses(current_user)
    return jsonify(result)


@api_bp.route("/analytics/summary", methods=["GET"])
@login_required
def api_analytics_summary():
    sync_inventory_statuses(current_user)
    active = scoped_medicines_query(current_user).filter(Medicine.is_disposed.is_(False)).all()
    return jsonify(
        {
            "total": len(active),
            "safe": sum(1 for m in active if m.status == Medicine.STATUS_SAFE),
            "expiring_soon": sum(1 for m in active if m.status == Medicine.STATUS_EXPIRING_SOON),
            "expired": sum(1 for m in active if m.status == Medicine.STATUS_EXPIRED),
            "low_stock": sum(1 for m in active if m.is_low_stock),
        }
    )


@api_bp.route("/extensions/barcode/<code>", methods=["GET"])
@login_required
def api_barcode_lookup(code: str):
    return jsonify(lookup_barcode_or_qr(code))


@api_bp.route("/extensions/parse-ocr", methods=["POST"])
@login_required
def api_parse_ocr():
    payload = request.get_json(silent=True) or {}
    return jsonify(parse_ocr_packaging_text(payload.get("text", "")))
