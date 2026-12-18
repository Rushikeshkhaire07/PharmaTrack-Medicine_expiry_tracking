import csv
import io
from collections import Counter
from datetime import date, timedelta
from functools import wraps

from flask import (
    Blueprint,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import or_

from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Alert, Medicine, User, utcnow
from pharmatrack.services.audit import log_activity
from pharmatrack.services.csv_import import build_sample_csv, import_medicines_from_csv
from pharmatrack.services.expiry_engine import (
    compute_fefo_priority_map,
    dispense_medicine_stock,
    evaluate_medicine_record,
    find_earlier_fefo_batch,
    sync_inventory_statuses,
)
from pharmatrack.services.ocr_barcode import lookup_barcode_or_qr, parse_ocr_packaging_text
from pharmatrack.services.scoping import scoped_alerts_query, scoped_medicines_query
from pharmatrack.services.validation import validate_medicine_payload

main_bp = Blueprint("main", __name__)


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return view_func(*args, **kwargs)

    return wrapped


def get_authorized_medicine(med_id: int) -> Medicine:
    med = scoped_medicines_query(current_user).filter(Medicine.id == med_id).first()
    if not med:
        abort(404)
    return med


@main_bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return render_template("landing.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    sync_inventory_statuses(current_user)
    active_meds = (
        scoped_medicines_query(current_user)
        .filter(Medicine.is_disposed.is_(False))
        .order_by(Medicine.exp_date.asc())
        .all()
    )
    disposed_count = (
        scoped_medicines_query(current_user)
        .filter(Medicine.is_disposed.is_(True))
        .count()
    )

    total_count = len(active_meds)
    safe_count = sum(1 for m in active_meds if m.status == Medicine.STATUS_SAFE)
    expiring_count = sum(1 for m in active_meds if m.status == Medicine.STATUS_EXPIRING_SOON)
    expired_count = sum(1 for m in active_meds if m.status == Medicine.STATUS_EXPIRED)
    low_stock_count = sum(1 for m in active_meds if m.is_low_stock)

    attention_meds = [
        m for m in active_meds if m.status in (Medicine.STATUS_EXPIRED, Medicine.STATUS_EXPIRING_SOON)
    ][:8]

    recent_alerts = (
        scoped_alerts_query(current_user)
        .filter(Alert.is_acknowledged.is_(False))
        .order_by(Alert.created_at.desc())
        .limit(6)
        .all()
    )

    calendar_events = [
        {
            "id": m.id,
            "name": m.name,
            "batch": m.batch_number,
            "exp_date": m.exp_date.isoformat(),
            "status": m.status,
            "remaining_days": m.remaining_days,
            "url": url_for("main.medicine_detail", med_id=m.id),
        }
        for m in active_meds
    ]

    category_counts = Counter(m.category for m in active_meds)
    chart_data = {
        "status": {
            "labels": ["Safe", "Expiring Soon", "Expired"],
            "values": [safe_count, expiring_count, expired_count],
        },
        "categories": {
            "labels": list(category_counts.keys()),
            "values": list(category_counts.values()),
        },
    }

    return render_template(
        "dashboard.html",
        summary={
            "total": total_count,
            "safe": safe_count,
            "expiring_soon": expiring_count,
            "expired": expired_count,
            "low_stock": low_stock_count,
            "disposed": disposed_count,
        },
        attention_meds=attention_meds,
        recent_alerts=recent_alerts,
        calendar_events=calendar_events,
        chart_data=chart_data,
        today=date.today(),
    )


@main_bp.route("/medicines")
@login_required
def medicine_list():
    sync_inventory_statuses(current_user)
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "").strip()
    status = (request.args.get("status") or "").strip()
    stock_filter = (request.args.get("stock") or "").strip()
    show_disposed = request.args.get("disposed") == "1"

    query = scoped_medicines_query(current_user)
    if not show_disposed:
        query = query.filter(Medicine.is_disposed.is_(False))

    if q:
        pattern = f"%{q}%"
        query = query.filter(
            or_(
                Medicine.name.ilike(pattern),
                Medicine.composition.ilike(pattern),
                Medicine.batch_number.ilike(pattern),
                Medicine.barcode_value.ilike(pattern),
            )
        )
    if category:
        query = query.filter(Medicine.category == category)
    if status in (Medicine.STATUS_SAFE, Medicine.STATUS_EXPIRING_SOON, Medicine.STATUS_EXPIRED):
        query = query.filter(Medicine.status == status)

    medicines = query.order_by(Medicine.exp_date.asc(), Medicine.name.asc()).all()
    if stock_filter == "low":
        medicines = [m for m in medicines if m.is_low_stock]

    all_visible = scoped_medicines_query(current_user).filter(Medicine.is_disposed.is_(False)).all()
    fefo_ids = {m.id for m in compute_fefo_priority_map(all_visible).values()}

    return render_template(
        "medicines/list.html",
        medicines=medicines,
        fefo_ids=fefo_ids,
        categories=Medicine.CATEGORIES,
        filters={
            "q": q,
            "category": category,
            "status": status,
            "stock": stock_filter,
            "disposed": show_disposed,
        },
    )


@main_bp.route("/medicines/import", methods=["GET", "POST"])
@login_required
def bulk_import_medicines():
    import_result = None
    if request.method == "POST":
        uploaded = request.files.get("csv_file")
        if not uploaded or not uploaded.filename:
            flash("Please choose a CSV file to import.", "warning")
        else:
            import_result = import_medicines_from_csv(uploaded.read(), current_user)
            if import_result["imported"] > 0:
                flash(
                    f"Imported {import_result['imported']} medicine batch(es) ({import_result['skipped']} skipped).",
                    "success",
                )
            elif import_result["errors"]:
                flash("No records imported. Please review the row errors below.", "danger")
            else:
                flash("No medicine rows were found in the uploaded CSV.", "warning")

    return render_template("medicines/import.html", import_result=import_result)


@main_bp.route("/medicines/import/template.csv")
@login_required
def download_import_template():
    return Response(
        build_sample_csv(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=pharmatrack_import_template.csv"},
    )


@main_bp.route("/medicines/add", methods=["GET", "POST"])
@login_required
def add_medicine():
    default_scope = (
        Medicine.SCOPE_MEDICAL_STORE
        if current_user.is_pharmacy_staff
        else Medicine.SCOPE_HOUSEHOLD
    )

    if request.method == "POST":
        cleaned, errors = validate_medicine_payload(request.form.to_dict())
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "medicines/form.html",
                    mode="add",
                    form_data=request.form,
                    dosage_forms=Medicine.DOSAGE_FORMS,
                    categories=Medicine.CATEGORIES,
                ),
                400,
            )

        med = Medicine(user_id=current_user.id, **cleaned)
        db.session.add(med)
        db.session.flush()
        evaluate_medicine_record(med, warning_days=current_user.warning_days, owner=current_user)
        log_activity(
            "ADD_MEDICINE",
            f"Added {med.name} (Batch {med.batch_number}, Exp {med.exp_date.isoformat()}, Status {med.status}).",
            "Medicine",
            med.id,
        )
        db.session.commit()
        flash(f"{med.name} added and classified as '{med.status}'.", "success")
        return redirect(url_for("main.medicine_detail", med_id=med.id))

    prefill = {
        "name": request.args.get("name", ""),
        "composition": request.args.get("composition", ""),
        "dosage_form": request.args.get("dosage_form", "Tablet"),
        "category": request.args.get("category", "Other"),
        "batch_number": request.args.get("batch_number", ""),
        "mfg_date": request.args.get("mfg_date", ""),
        "exp_date": request.args.get("exp_date", ""),
        "quantity": request.args.get("quantity", "1"),
        "unit": request.args.get("unit", "strips"),
        "low_stock_threshold": request.args.get("low_stock_threshold", "5" if current_user.is_pharmacy_staff else "1"),
        "barcode_value": request.args.get("barcode_value", ""),
        "inventory_scope": default_scope,
    }
    return render_template(
        "medicines/form.html",
        mode="add",
        form_data=prefill,
        dosage_forms=Medicine.DOSAGE_FORMS,
        categories=Medicine.CATEGORIES,
    )


@main_bp.route("/medicines/<int:med_id>")
@login_required
def medicine_detail(med_id: int):
    med = get_authorized_medicine(med_id)
    owner = med.owner or current_user
    evaluate_medicine_record(med, warning_days=owner.warning_days, owner=owner)
    db.session.commit()

    alerts = (
        Alert.query.filter_by(medicine_id=med.id)
        .order_by(Alert.created_at.desc())
        .all()
    )
    logs = (
        ActivityLog.query.filter_by(entity_type="Medicine", entity_id=med.id)
        .order_by(ActivityLog.created_at.desc())
        .limit(10)
        .all()
    )
    visible_active = scoped_medicines_query(current_user).filter(Medicine.is_disposed.is_(False)).all()
    earlier_fefo_batch = find_earlier_fefo_batch(med, visible_active)
    return render_template(
        "medicines/detail.html",
        med=med,
        alerts=alerts,
        logs=logs,
        earlier_fefo_batch=earlier_fefo_batch,
    )


@main_bp.route("/medicines/<int:med_id>/edit", methods=["GET", "POST"])
@login_required
def edit_medicine(med_id: int):
    med = get_authorized_medicine(med_id)

    if request.method == "POST":
        cleaned, errors = validate_medicine_payload(request.form.to_dict())
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "medicines/form.html",
                    mode="edit",
                    med=med,
                    form_data=request.form,
                    dosage_forms=Medicine.DOSAGE_FORMS,
                    categories=Medicine.CATEGORIES,
                ),
                400,
            )

        for key, value in cleaned.items():
            setattr(med, key, value)

        owner = med.owner or current_user
        evaluate_medicine_record(med, warning_days=owner.warning_days, owner=owner)
        log_activity(
            "UPDATE_MEDICINE",
            f"Updated {med.name} (Batch {med.batch_number}, Qty {med.quantity}, Exp {med.exp_date.isoformat()}).",
            "Medicine",
            med.id,
        )
        db.session.commit()
        flash(f"{med.name} updated successfully.", "success")
        return redirect(url_for("main.medicine_detail", med_id=med.id))

    form_data = {
        "name": med.name,
        "composition": med.composition or "",
        "dosage_form": med.dosage_form,
        "category": med.category,
        "batch_number": med.batch_number,
        "mfg_date": med.mfg_date.isoformat(),
        "exp_date": med.exp_date.isoformat(),
        "quantity": med.quantity,
        "unit": med.unit,
        "low_stock_threshold": "" if med.low_stock_threshold is None else med.low_stock_threshold,
        "storage_location": med.storage_location or "",
        "barcode_value": med.barcode_value or "",
        "notes": med.notes or "",
        "inventory_scope": med.inventory_scope,
    }
    return render_template(
        "medicines/form.html",
        mode="edit",
        med=med,
        form_data=form_data,
        dosage_forms=Medicine.DOSAGE_FORMS,
        categories=Medicine.CATEGORIES,
    )


@main_bp.route("/medicines/<int:med_id>/check", methods=["POST"])
@login_required
def check_medicine(med_id: int):
    med = get_authorized_medicine(med_id)
    med.last_checked_at = utcnow()
    log_activity(
        "CHECK_MEDICINE",
        f"Verified stock for {med.name} (Batch {med.batch_number}, Status: {med.status}).",
        "Medicine",
        med.id,
    )
    db.session.commit()
    flash(f"Recorded physical stock check for {med.name}.", "success")
    return redirect(url_for("main.medicine_detail", med_id=med.id))


@main_bp.route("/medicines/<int:med_id>/dispense", methods=["POST"])
@login_required
def dispense_medicine(med_id: int):
    med = get_authorized_medicine(med_id)
    raw_qty = request.form.get("dispense_qty", "1")
    try:
        qty = int(raw_qty)
    except (TypeError, ValueError):
        flash("Dispense quantity must be a whole number.", "danger")
        return redirect(request.referrer or url_for("main.medicine_detail", med_id=med.id))

    visible_active = scoped_medicines_query(current_user).filter(Medicine.is_disposed.is_(False)).all()
    ok, msg, earlier_batch = dispense_medicine_stock(med, qty, current_user, visible_medicines=visible_active)
    flash(msg, "success" if ok else "danger")
    if ok and earlier_batch:
        flash(
            f"FEFO Advisory: Batch {earlier_batch.batch_number} of {earlier_batch.name} "
            f"expires earlier ({earlier_batch.exp_date.strftime('%d %b %Y')}).",
            "warning",
        )
    return redirect(request.referrer or url_for("main.medicine_detail", med_id=med.id))


@main_bp.route("/medicines/<int:med_id>/dispose", methods=["POST"])
@login_required
def dispose_medicine(med_id: int):
    med = get_authorized_medicine(med_id)
    disposal_notes = (request.form.get("disposal_notes") or "").strip() or "Removed per pharmacy/household disposal procedure."
    med.is_disposed = True
    med.disposed_at = utcnow()
    med.disposal_notes = disposal_notes[:255]
    med.quantity = 0

    evaluate_medicine_record(med, warning_days=(med.owner.warning_days if med.owner else 4), owner=med.owner)
    log_activity(
        "DISPOSE_MEDICINE",
        f"Disposed {med.name} (Batch {med.batch_number}): {med.disposal_notes}",
        "Medicine",
        med.id,
    )
    db.session.commit()
    flash(f"{med.name} marked as disposed and active alerts resolved.", "info")
    return redirect(url_for("main.medicine_detail", med_id=med.id))


@main_bp.route("/medicines/<int:med_id>/delete", methods=["POST"])
@login_required
def delete_medicine(med_id: int):
    med = get_authorized_medicine(med_id)
    med_name = med.name
    batch = med.batch_number
    log_activity(
        "DELETE_MEDICINE",
        f"Deleted medicine record {med_name} (Batch {batch}).",
        "Medicine",
        med.id,
    )
    db.session.delete(med)
    db.session.commit()
    flash(f"Deleted record for {med_name}.", "info")
    return redirect(url_for("main.medicine_list"))


@main_bp.route("/notifications")
@login_required
def notifications():
    sync_inventory_statuses(current_user)
    filter_type = (request.args.get("filter") or "active").strip()

    query = scoped_alerts_query(current_user)
    if filter_type == "unread":
        query = query.filter(Alert.is_read.is_(False), Alert.is_acknowledged.is_(False))
    elif filter_type in (Alert.TYPE_WARNING, Alert.TYPE_EXPIRED, Alert.TYPE_LOW_STOCK):
        query = query.filter(Alert.alert_type == filter_type, Alert.is_acknowledged.is_(False))
    elif filter_type == "archived":
        query = query.filter(Alert.is_acknowledged.is_(True))
    else:
        query = query.filter(Alert.is_acknowledged.is_(False))

    alerts = query.order_by(Alert.created_at.desc()).all()
    return render_template("notifications.html", alerts=alerts, current_filter=filter_type)


@main_bp.route("/notifications/<int:alert_id>/read", methods=["POST"])
@login_required
def mark_alert_read(alert_id: int):
    alert = scoped_alerts_query(current_user).filter(Alert.id == alert_id).first()
    if not alert:
        abort(404)
    alert.is_read = True
    db.session.commit()
    return redirect(request.referrer or url_for("main.notifications"))


@main_bp.route("/notifications/<int:alert_id>/acknowledge", methods=["POST"])
@login_required
def acknowledge_alert(alert_id: int):
    alert = scoped_alerts_query(current_user).filter(Alert.id == alert_id).first()
    if not alert:
        abort(404)
    alert.is_read = True
    alert.is_acknowledged = True
    log_activity("ACKNOWLEDGE_ALERT", f"Acknowledged alert #{alert.id}: {alert.message}", "Alert", alert.id)
    db.session.commit()
    flash("Alert acknowledged.", "success")
    return redirect(request.referrer or url_for("main.notifications"))


@main_bp.route("/notifications/mark-all-read", methods=["POST"])
@login_required
def mark_all_alerts_read():
    alerts = scoped_alerts_query(current_user).filter(Alert.is_read.is_(False)).all()
    for a in alerts:
        a.is_read = True
    db.session.commit()
    flash("All notifications marked as read.", "success")
    return redirect(url_for("main.notifications"))


@main_bp.route("/notifications/sync", methods=["POST"])
@login_required
def manual_sync_alerts():
    result = sync_inventory_statuses(current_user)
    flash(
        f"Expiry analysis completed across {result['evaluated']} medicine(s); {result['new_alerts']} new alert(s) generated.",
        "info",
    )
    return redirect(request.referrer or url_for("main.notifications"))


@main_bp.route("/reports")
@login_required
def reports():
    sync_inventory_statuses(current_user)
    medicines = scoped_medicines_query(current_user).order_by(Medicine.exp_date.asc()).all()
    active_meds = [m for m in medicines if not m.is_disposed]

    today = date.today()
    horizon_buckets = {
        "Expired": sum(1 for m in active_meds if m.remaining_days < 0),
        "0-4 Days": sum(1 for m in active_meds if 0 <= m.remaining_days <= 4),
        "5-30 Days": sum(1 for m in active_meds if 5 <= m.remaining_days <= 30),
        "31-90 Days": sum(1 for m in active_meds if 31 <= m.remaining_days <= 90),
        "90+ Days": sum(1 for m in active_meds if m.remaining_days > 90),
    }

    category_quantities: dict[str, int] = {}
    for m in active_meds:
        category_quantities[m.category] = category_quantities.get(m.category, 0) + m.quantity

    report_charts = {
        "horizon": {
            "labels": list(horizon_buckets.keys()),
            "values": list(horizon_buckets.values()),
        },
        "quantities": {
            "labels": list(category_quantities.keys()),
            "values": list(category_quantities.values()),
        },
    }

    return render_template(
        "reports.html",
        medicines=medicines,
        active_meds=active_meds,
        horizon_buckets=horizon_buckets,
        report_charts=report_charts,
        today=today,
        next_week=today + timedelta(days=7),
    )


@main_bp.route("/reports/export.csv")
@login_required
def export_reports_csv():
    sync_inventory_statuses(current_user)
    medicines = scoped_medicines_query(current_user).order_by(Medicine.exp_date.asc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Medicine Name",
            "Composition",
            "Dosage Form",
            "Category",
            "Batch Number",
            "MFG Date",
            "EXP Date",
            "Remaining Days",
            "Status",
            "Quantity",
            "Unit",
            "Low Stock",
            "Scope",
            "Storage Location",
            "Disposed",
        ]
    )
    for m in medicines:
        writer.writerow(
            [
                m.id,
                m.name,
                m.composition or "",
                m.dosage_form,
                m.category,
                m.batch_number,
                m.mfg_date.isoformat(),
                m.exp_date.isoformat(),
                m.remaining_days,
                m.status,
                m.quantity,
                m.unit,
                "Yes" if m.is_low_stock else "No",
                m.inventory_scope,
                m.storage_location or "",
                "Yes" if m.is_disposed else "No",
            ]
        )

    log_activity("EXPORT_REPORT", f"Exported CSV inventory report ({len(medicines)} records).", commit=True)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=pharmatrack_inventory_report.csv"},
    )


@main_bp.route("/extensions/scanner", methods=["GET", "POST"])
@login_required
def scanner_extension():
    barcode_result = None
    ocr_result = None
    barcode_input = ""
    ocr_text = ""

    if request.method == "POST":
        action = request.form.get("action")
        if action == "barcode":
            barcode_input = request.form.get("barcode_value") or ""
            barcode_result = lookup_barcode_or_qr(barcode_input)
        elif action == "ocr":
            ocr_text = request.form.get("ocr_text") or ""
            ocr_result = parse_ocr_packaging_text(ocr_text)

    return render_template(
        "extensions/scanner.html",
        barcode_result=barcode_result,
        ocr_result=ocr_result,
        barcode_input=barcode_input,
        ocr_text=ocr_text,
    )


@main_bp.route("/admin")
@login_required
@admin_required
def admin_panel():
    users = User.query.order_by(User.created_at.desc()).all()
    logs = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(60).all()
    total_medicines = Medicine.query.count()
    total_active_alerts = Alert.query.filter_by(is_acknowledged=False).count()
    return render_template(
        "admin.html",
        users=users,
        logs=logs,
        valid_roles=User.VALID_ROLES,
        role_labels=User.ROLE_LABELS,
        total_medicines=total_medicines,
        total_active_alerts=total_active_alerts,
    )


@main_bp.route("/admin/users/<int:user_id>/update", methods=["POST"])
@login_required
@admin_required
def admin_update_user(user_id: int):
    target = User.query.get_or_404(user_id)
    new_role = request.form.get("role", target.role)
    is_active = request.form.get("is_active") == "on"

    if "full_name" in request.form:
        new_name = (request.form.get("full_name") or "").strip()
        if not new_name:
            flash("User full name cannot be empty.", "danger")
            return redirect(url_for("main.admin_panel"))
        target.full_name = new_name[:120]

    if "organization_name" in request.form:
        new_org = (request.form.get("organization_name") or "").strip()
        target.organization_name = new_org[:160] or None

    if new_role not in User.VALID_ROLES:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("main.admin_panel"))

    if target.id == current_user.id and not is_active:
        flash("You cannot deactivate your own administrator account.", "warning")
        return redirect(url_for("main.admin_panel"))

    target.role = new_role
    target.is_active = is_active
    log_activity(
        "ADMIN_UPDATE_USER",
        f"Updated user {target.email}: name={target.full_name}, role={target.role_label}, active={target.is_active}.",
        "User",
        target.id,
    )
    db.session.commit()
    flash(f"Updated {target.full_name} ({target.role_label}).", "success")
    return redirect(url_for("main.admin_panel"))
