import csv
import os
from datetime import date, timedelta
from io import StringIO
from typing import Any

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

st.set_page_config(page_title="PharmaTrack", page_icon=":material/medication:", layout="wide")


def _configure_runtime() -> None:
    secret_names = (
        "DATABASE_URL",
        "SECRET_KEY",
        "BOOTSTRAP_ADMIN_EMAIL",
        "BOOTSTRAP_ADMIN_PASSWORD",
        "BOOTSTRAP_ADMIN_NAME",
        "BOOTSTRAP_ADMIN_ORGANIZATION",
        "DEFAULT_WARNING_DAYS",
        "DEFAULT_LOW_STOCK_THRESHOLD",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "SMS_WEBHOOK_URL",
    )
    try:
        secrets = st.secrets
        for name in secret_names:
            if name in secrets:
                os.environ.setdefault(name, str(secrets[name]))
    except StreamlitSecretNotFoundError:
        pass

    os.environ["AUTO_SEED_DEMO"] = "false"
    os.environ.setdefault("ENABLE_ALERT_SCHEDULER", "false")


_configure_runtime()

from pharmatrack import create_app
from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Alert, Medicine, User, utcnow
from pharmatrack.routes.main import scoped_alerts_query, scoped_medicines_query
from pharmatrack.services.audit import log_activity
from pharmatrack.services.expiry_engine import evaluate_medicine_record, sync_inventory_statuses
from pharmatrack.services.ocr_barcode import lookup_barcode_or_qr, parse_ocr_packaging_text
from pharmatrack.services.validation import validate_medicine_payload, validate_registration_payload


@st.cache_resource
def _get_flask_app():
    app = create_app("production")
    with app.app_context():
        _provision_bootstrap_admin()
    return app


def _provision_bootstrap_admin() -> None:
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email and not password:
        return
    if not email or not password:
        raise RuntimeError("Set both BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD.")
    if len(password) < 12:
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD must be at least 12 characters.")

    admin = User.query.filter_by(email=email).first()
    if admin is None:
        admin = User(
            full_name=os.environ.get("BOOTSTRAP_ADMIN_NAME", "PharmaTrack Administrator").strip(),
            email=email,
            role=User.ROLE_ADMIN,
            organization_name=os.environ.get("BOOTSTRAP_ADMIN_ORGANIZATION", "").strip() or None,
        )
        admin.set_password(password)
        db.session.add(admin)
        db.session.flush()
        log_activity(
            "BOOTSTRAP_ADMIN",
            "Created administrator from deployment configuration.",
            "User",
            admin.id,
            user_id=admin.id,
        )
        db.session.commit()
    elif admin.role != User.ROLE_ADMIN:
        admin.role = User.ROLE_ADMIN
        admin.is_active = True
        admin.set_password(password)
        log_activity(
            "BOOTSTRAP_ADMIN",
            "Promoted configured bootstrap account to administrator.",
            "User",
            admin.id,
            user_id=admin.id,
        )
        db.session.commit()


def _current_user() -> User | None:
    user_id = st.session_state.get("user_id")
    if user_id is None:
        return None
    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        st.session_state.pop("user_id", None)
        return None
    return user


def _sign_in_page() -> None:
    st.title("PharmaTrack")
    st.caption("Medicine expiry tracking and alert system")
    mode = st.segmented_control(
        "Account",
        ("Sign in", "Create account"),
        default="Sign in",
        key="account_mode",
    )

    if mode == "Sign in":
        with st.form("sign_in_form"):
            email = st.text_input("Email", key="login_email").strip().lower()
            password = st.text_input("Password", type="password", key="login_password")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            user = User.query.filter_by(email=email).first()
            if user is None or not user.check_password(password):
                st.error("Invalid email or password.")
            elif not user.is_active:
                st.error("This account has been deactivated.")
            else:
                st.session_state["user_id"] = user.id
                st.session_state.pop("login_password", None)
                log_activity(
                    "LOGIN",
                    f"User {user.email} ({user.role_label}) logged in.",
                    "User",
                    user.id,
                    user_id=user.id,
                    commit=True,
                )
                sync_inventory_statuses(user)
                st.rerun()
    else:
        with st.form("register_form"):
            full_name = st.text_input("Full name")
            email = st.text_input("Email address")
            role_labels = {
                User.ROLE_HOUSEHOLD: User.ROLE_LABELS[User.ROLE_HOUSEHOLD],
                User.ROLE_SHOP_OWNER: User.ROLE_LABELS[User.ROLE_SHOP_OWNER],
                User.ROLE_PHARMACIST: User.ROLE_LABELS[User.ROLE_PHARMACIST],
            }
            role = st.selectbox(
                "Account type",
                tuple(role_labels),
                format_func=lambda value: role_labels[value],
            )
            organization = st.text_input("Organization (optional)")
            warning_days = st.number_input("Expiry warning period (days)", 1, 365, 4)
            password = st.text_input("Password (at least 6 characters)", type="password")
            confirm_password = st.text_input("Confirm password", type="password")
            submitted = st.form_submit_button("Create account", type="primary")

        if submitted:
            cleaned, errors = validate_registration_payload(
                {
                    "full_name": full_name,
                    "email": email,
                    "role": role,
                    "organization_name": organization,
                    "warning_days": warning_days,
                    "password": password,
                    "confirm_password": confirm_password,
                }
            )
            if User.query.filter_by(email=cleaned["email"]).first():
                errors.append("An account with this email address already exists.")
            if errors:
                for error in errors:
                    st.error(error)
            else:
                user = User(
                    full_name=cleaned["full_name"],
                    email=cleaned["email"],
                    role=cleaned["role"],
                    organization_name=cleaned["organization_name"],
                    warning_days=cleaned["warning_days"],
                )
                user.set_password(cleaned["password"])
                db.session.add(user)
                db.session.flush()
                log_activity(
                    "REGISTER",
                    f"Registered new {user.role_label} account ({user.email}).",
                    "User",
                    user.id,
                    user_id=user.id,
                )
                db.session.commit()
                st.session_state["user_id"] = user.id
                st.success("Account created.")
                st.rerun()


def _inventory(user: User, include_disposed: bool = False) -> list[Medicine]:
    query = scoped_medicines_query(user)
    if not include_disposed:
        query = query.filter(Medicine.is_disposed.is_(False))
    return query.order_by(Medicine.exp_date.asc(), Medicine.name.asc()).all()


def _medicine_rows(medicines: list[Medicine]) -> list[dict[str, Any]]:
    return [
        {
            "Medicine": med.name,
            "Batch": med.batch_number,
            "Category": med.category,
            "Expiry date": med.exp_date.isoformat(),
            "Days remaining": med.remaining_days,
            "Status": "Disposed" if med.is_disposed else med.status,
            "Quantity": f"{med.quantity} {med.unit}",
            "Low stock": med.is_low_stock,
            "Scope": med.inventory_scope.replace("_", " ").title(),
        }
        for med in medicines
    ]


def _render_bar_chart(data: dict[str, int], alt: str) -> None:
    source = [["Category", "Count"], *[[label, value] for label, value in data.items()]]
    st.echarts_chart(
        {
            "dataset": {"source": source},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "encode": {"x": "Category", "y": "Count"}}],
        },
        alt=alt,
    )


def _dashboard_page() -> None:
    user = _current_user()
    if user is None:
        st.warning("Please sign in again.")
        return

    sync_inventory_statuses(user)
    medicines = _inventory(user)
    disposed_count = scoped_medicines_query(user).filter(Medicine.is_disposed.is_(True)).count()
    safe = sum(med.status == Medicine.STATUS_SAFE for med in medicines)
    expiring = sum(med.status == Medicine.STATUS_EXPIRING_SOON for med in medicines)
    expired = sum(med.status == Medicine.STATUS_EXPIRED for med in medicines)
    low_stock = sum(med.is_low_stock for med in medicines)

    st.title("Dashboard")
    st.caption(f"Signed in as {user.full_name} · {user.role_label}")
    metric_columns = st.columns(5)
    for column, label, value in zip(
        metric_columns,
        ("Active medicines", "Safe", "Expiring soon", "Expired", "Low stock"),
        (len(medicines), safe, expiring, expired, low_stock),
    ):
        column.metric(label, value)
    st.caption(f"Disposed records: {disposed_count}")

    status_counts = {
        "Safe": safe,
        "Expiring Soon": expiring,
        "Expired": expired,
    }
    chart_columns = st.columns(2)
    chart_columns[0].subheader("Expiry status")
    with chart_columns[0]:
        _render_bar_chart(status_counts, "Medicine counts by expiry status")

    category_counts: dict[str, int] = {}
    for med in medicines:
        category_counts[med.category] = category_counts.get(med.category, 0) + 1
    chart_columns[1].subheader("Inventory by category")
    if category_counts:
        with chart_columns[1]:
            _render_bar_chart(category_counts, "Medicine counts by category")
    else:
        chart_columns[1].info("Add medicines to see category totals.")

    attention = [
        med for med in medicines
        if med.status in (Medicine.STATUS_EXPIRING_SOON, Medicine.STATUS_EXPIRED)
    ][:8]
    st.subheader("Needs attention")
    if attention:
        st.dataframe(
            _medicine_rows(attention),
            hide_index=True,
            width="stretch",
            alt="Medicines that are expired or expiring soon",
        )
    else:
        st.success("No medicines need expiry attention.")

    alerts = (
        scoped_alerts_query(user)
        .filter(Alert.is_acknowledged.is_(False))
        .order_by(Alert.created_at.desc())
        .limit(5)
        .all()
    )
    if alerts:
        st.subheader("Recent alerts")
        for alert in alerts:
            st.warning(alert.message)


def _medicine_form(medicine: Medicine | None, user: User, key_prefix: str) -> None:
    staff = user.is_pharmacy_staff
    default_scope = (
        medicine.inventory_scope
        if medicine
        else Medicine.SCOPE_MEDICAL_STORE if staff else Medicine.SCOPE_HOUSEHOLD
    )
    scope_options = (
        (Medicine.SCOPE_HOUSEHOLD, Medicine.SCOPE_MEDICAL_STORE)
        if staff
        else (medicine.inventory_scope,) if medicine else (Medicine.SCOPE_HOUSEHOLD,)
    )
    with st.form(f"{key_prefix}_form"):
        name = st.text_input("Medicine name", value=medicine.name if medicine else "")
        composition = st.text_input(
            "Composition", value=(medicine.composition or "") if medicine else ""
        )
        form_columns = st.columns(2)
        dosage_form = form_columns[0].selectbox(
            "Dosage form",
            Medicine.DOSAGE_FORMS,
            index=(
                Medicine.DOSAGE_FORMS.index(medicine.dosage_form)
                if medicine and medicine.dosage_form in Medicine.DOSAGE_FORMS else 0
            ),
        )
        category = form_columns[1].selectbox(
            "Category",
            Medicine.CATEGORIES,
            index=(
                Medicine.CATEGORIES.index(medicine.category)
                if medicine and medicine.category in Medicine.CATEGORIES else 0
            ),
        )
        batch_number = st.text_input(
            "Batch number", value=medicine.batch_number if medicine else ""
        )
        dates = st.columns(2)
        mfg_date = dates[0].date_input(
            "Manufacturing date", value=medicine.mfg_date if medicine else date.today()
        )
        exp_date = dates[1].date_input(
            "Expiry date",
            value=medicine.exp_date if medicine else date.today() + timedelta(days=30),
        )
        quantities = st.columns(3)
        quantity = quantities[0].number_input(
            "Quantity", min_value=0, step=1, value=medicine.quantity if medicine else 1
        )
        unit = quantities[1].text_input(
            "Unit", value=medicine.unit if medicine else "strips"
        )
        raw_threshold = quantities[2].text_input(
            "Low-stock threshold (optional)",
            value=(
                str(medicine.low_stock_threshold)
                if medicine and medicine.low_stock_threshold is not None
                else "5" if staff else "1"
            ),
        )
        extra_columns = st.columns(2)
        storage_location = extra_columns[0].text_input(
            "Storage location", value=(medicine.storage_location or "") if medicine else ""
        )
        barcode_value = extra_columns[1].text_input(
            "Barcode / QR value", value=(medicine.barcode_value or "") if medicine else ""
        )
        notes = st.text_area("Notes", value=(medicine.notes or "") if medicine else "")
        inventory_scope = st.selectbox(
            "Inventory scope",
            scope_options,
            index=scope_options.index(default_scope),
            format_func=lambda value: value.replace("_", " ").title(),
            disabled=len(scope_options) == 1,
        )
        submitted = st.form_submit_button(
            "Save medicine" if medicine else "Add medicine", type="primary"
        )

    if not submitted:
        return

    cleaned, errors = validate_medicine_payload(
        {
            "name": name,
            "composition": composition,
            "dosage_form": dosage_form,
            "category": category,
            "batch_number": batch_number,
            "mfg_date": mfg_date,
            "exp_date": exp_date,
            "quantity": quantity,
            "unit": unit,
            "low_stock_threshold": raw_threshold,
            "storage_location": storage_location,
            "barcode_value": barcode_value,
            "notes": notes,
            "inventory_scope": inventory_scope,
        }
    )
    if not user.is_pharmacy_staff:
        allowed_scope = medicine.inventory_scope if medicine else Medicine.SCOPE_HOUSEHOLD
        if cleaned["inventory_scope"] != allowed_scope:
            errors.append("You do not have permission to change this inventory scope.")
    if errors:
        for error in errors:
            st.error(error)
        return

    if medicine is None:
        medicine = Medicine(user_id=user.id, **cleaned)
        db.session.add(medicine)
        db.session.flush()
        evaluate_medicine_record(
            medicine, warning_days=user.warning_days, owner=user
        )
        action = "ADD_MEDICINE"
        detail = f"Added {medicine.name} (Batch {medicine.batch_number})."
    else:
        for field, value in cleaned.items():
            setattr(medicine, field, value)
        owner = db.session.get(User, medicine.user_id) or user
        evaluate_medicine_record(medicine, warning_days=owner.warning_days, owner=owner)
        action = "UPDATE_MEDICINE"
        detail = f"Updated {medicine.name} (Batch {medicine.batch_number})."

    log_activity(action, detail, "Medicine", medicine.id, user_id=user.id)
    db.session.commit()
    st.success("Medicine saved.")
    st.rerun()


def _medicines_page() -> None:
    user = _current_user()
    if user is None:
        st.warning("Please sign in again.")
        return

    st.title("Medicine inventory")
    with st.expander("Add a medicine"):
        _medicine_form(None, user, "add_medicine")

    filters = st.columns(4)
    search = filters[0].text_input("Search name, composition, batch, or barcode")
    category = filters[1].selectbox("Category", ("All",) + Medicine.CATEGORIES)
    status = filters[2].selectbox(
        "Expiry status",
        ("All", Medicine.STATUS_SAFE, Medicine.STATUS_EXPIRING_SOON, Medicine.STATUS_EXPIRED),
    )
    stock_filter = filters[3].selectbox("Stock", ("All", "Low stock only"))
    show_disposed = st.checkbox("Include disposed records")

    medicines = _inventory(user, include_disposed=show_disposed)
    search_lower = search.strip().lower()
    medicines = [
        med for med in medicines
        if (not search_lower or search_lower in " ".join(
            (med.name, med.composition or "", med.batch_number, med.barcode_value or "")
        ).lower())
        and (category == "All" or med.category == category)
        and (status == "All" or med.status == status)
        and (stock_filter == "All" or med.is_low_stock)
    ]
    if not medicines:
        st.info("No medicines match these filters.")
        return

    st.dataframe(
        _medicine_rows(medicines),
        hide_index=True,
        width="stretch",
        alt="Filtered medicine inventory",
    )
    med_id = st.selectbox(
        "Select a record to view or edit",
        [med.id for med in medicines],
        format_func=lambda value: next(
            f"{med.name} · Batch {med.batch_number}" for med in medicines if med.id == value
        ),
    )
    med = next(med for med in medicines if med.id == med_id)
    with st.expander(f"Manage {med.name} · Batch {med.batch_number}", expanded=True):
        _medicine_form(med, user, f"edit_medicine_{med.id}")
        buttons = st.columns(3)
        if buttons[0].button("Record stock check", key=f"check_{med.id}"):
            med.last_checked_at = utcnow()
            log_activity(
                "CHECK_MEDICINE",
                f"Verified stock for {med.name} (Batch {med.batch_number}).",
                "Medicine",
                med.id,
                user_id=user.id,
            )
            db.session.commit()
            st.success("Stock check recorded.")
            st.rerun()
        if not med.is_disposed and buttons[1].button("Mark disposed", key=f"dispose_{med.id}"):
            med.is_disposed = True
            med.disposed_at = utcnow()
            med.disposal_notes = "Removed per pharmacy/household disposal procedure."
            med.quantity = 0
            owner = db.session.get(User, med.user_id) or user
            evaluate_medicine_record(med, warning_days=owner.warning_days, owner=owner)
            log_activity(
                "DISPOSE_MEDICINE",
                f"Disposed {med.name} (Batch {med.batch_number}).",
                "Medicine",
                med.id,
                user_id=user.id,
            )
            db.session.commit()
            st.success("Medicine marked as disposed.")
            st.rerun()

        confirm_delete = st.checkbox("Confirm permanent deletion", key=f"confirm_delete_{med.id}")
        if buttons[2].button(
            "Delete record",
            key=f"delete_{med.id}",
            disabled=not confirm_delete,
        ):
            log_activity(
                "DELETE_MEDICINE",
                f"Deleted medicine record {med.name} (Batch {med.batch_number}).",
                "Medicine",
                med.id,
                user_id=user.id,
            )
            db.session.delete(med)
            db.session.commit()
            st.success("Medicine record deleted.")
            st.rerun()


def _alerts_page() -> None:
    user = _current_user()
    if user is None:
        st.warning("Please sign in again.")
        return
    sync_inventory_statuses(user)
    st.title("Alerts")
    filter_type = st.selectbox(
        "Show",
        ("Active", "Unread", "Expiry warning", "Expired", "Low stock", "Acknowledged"),
    )
    query = scoped_alerts_query(user)
    if filter_type == "Unread":
        query = query.filter(Alert.is_read.is_(False), Alert.is_acknowledged.is_(False))
    elif filter_type == "Expiry warning":
        query = query.filter(Alert.alert_type == Alert.TYPE_WARNING, Alert.is_acknowledged.is_(False))
    elif filter_type == "Expired":
        query = query.filter(Alert.alert_type == Alert.TYPE_EXPIRED, Alert.is_acknowledged.is_(False))
    elif filter_type == "Low stock":
        query = query.filter(Alert.alert_type == Alert.TYPE_LOW_STOCK, Alert.is_acknowledged.is_(False))
    elif filter_type == "Acknowledged":
        query = query.filter(Alert.is_acknowledged.is_(True))
    else:
        query = query.filter(Alert.is_acknowledged.is_(False))

    if st.button("Mark all as read"):
        for alert in scoped_alerts_query(user).filter(Alert.is_read.is_(False)).all():
            alert.is_read = True
        db.session.commit()
        st.rerun()

    alerts = query.order_by(Alert.created_at.desc()).all()
    if not alerts:
        st.info("No alerts in this view.")
        return
    for alert in alerts:
        with st.container(border=True):
            st.markdown(f"**{alert.alert_type.replace('_', ' ').title()}**")
            st.write(alert.message)
            st.caption(
                f"{alert.created_at.strftime('%Y-%m-%d %H:%M')} · "
                f"{'Read' if alert.is_read else 'Unread'}"
            )
            if not alert.is_acknowledged and st.button(
                "Acknowledge", key=f"ack_{alert.id}"
            ):
                alert.is_read = True
                alert.is_acknowledged = True
                log_activity(
                    "ACKNOWLEDGE_ALERT",
                    f"Acknowledged alert #{alert.id}: {alert.message}",
                    "Alert",
                    alert.id,
                    user_id=user.id,
                )
                db.session.commit()
                st.rerun()


def _reports_page() -> None:
    user = _current_user()
    if user is None:
        st.warning("Please sign in again.")
        return
    sync_inventory_statuses(user)
    st.title("Reports")
    medicines = _inventory(user, include_disposed=True)
    active = [med for med in medicines if not med.is_disposed]
    horizons = {
        "Expired": sum(med.remaining_days < 0 for med in active),
        "0-4 days": sum(0 <= med.remaining_days <= 4 for med in active),
        "5-30 days": sum(5 <= med.remaining_days <= 30 for med in active),
        "31-90 days": sum(31 <= med.remaining_days <= 90 for med in active),
        "90+ days": sum(med.remaining_days > 90 for med in active),
    }
    st.subheader("Expiry horizon")
    _render_bar_chart(horizons, "Active medicines grouped by expiry horizon")
    st.dataframe(
        _medicine_rows(medicines),
        hide_index=True,
        width="stretch",
        alt="Inventory report including disposed medicines",
    )

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID", "Medicine Name", "Composition", "Dosage Form", "Category",
            "Batch Number", "MFG Date", "EXP Date", "Remaining Days", "Status",
            "Quantity", "Unit", "Low Stock", "Scope", "Storage Location", "Disposed",
        ]
    )
    for med in medicines:
        writer.writerow(
            [
                med.id, med.name, med.composition or "", med.dosage_form, med.category,
                med.batch_number, med.mfg_date.isoformat(), med.exp_date.isoformat(),
                med.remaining_days, med.status, med.quantity, med.unit,
                "Yes" if med.is_low_stock else "No", med.inventory_scope,
                med.storage_location or "", "Yes" if med.is_disposed else "No",
            ]
        )
    if st.download_button(
        "Download CSV report",
        data=output.getvalue(),
        file_name="pharmatrack_inventory_report.csv",
        mime="text/csv",
    ):
        log_activity(
            "EXPORT_REPORT",
            f"Exported CSV inventory report ({len(medicines)} records).",
            user_id=user.id,
            commit=True,
        )


def _tools_page() -> None:
    user = _current_user()
    if user is None:
        st.warning("Please sign in again.")
        return
    st.title("Barcode and packaging tools")
    barcode_tab, ocr_tab = st.tabs(("Barcode / QR", "Packaging text"))
    with barcode_tab:
        barcode_value = st.text_area("Barcode or QR data")
        if st.button("Look up barcode", key="barcode_lookup"):
            result = lookup_barcode_or_qr(barcode_value)
            st.json(result)
    with ocr_tab:
        packaging_text = st.text_area("Paste packaging text")
        if st.button("Extract fields", key="ocr_extract"):
            result = parse_ocr_packaging_text(packaging_text)
            st.json(result)
            if "verification_notice" in result:
                st.warning(result["verification_notice"])


def _settings_page() -> None:
    user = _current_user()
    if user is None:
        st.warning("Please sign in again.")
        return
    st.title("Account settings")
    with st.form("settings_form"):
        full_name = st.text_input("Full name", value=user.full_name)
        organization = st.text_input(
            "Organization", value=user.organization_name or ""
        )
        phone = st.text_input("Phone number", value=user.phone_number or "")
        warning_days = st.number_input(
            "Expiry warning period (days)", 1, 365, user.warning_days
        )
        email_alerts = st.checkbox("Enable email alerts", value=user.email_alerts_enabled)
        sms_alerts = st.checkbox("Enable SMS alerts", value=user.sms_alerts_enabled)
        new_password = st.text_input("New password (optional)", type="password")
        confirm_password = st.text_input("Confirm new password", type="password")
        submitted = st.form_submit_button("Save settings", type="primary")
    if not submitted:
        return
    errors = []
    if not full_name.strip():
        errors.append("Full name cannot be empty.")
    if not isinstance(warning_days, int) or not 1 <= warning_days <= 365:
        errors.append("Warning threshold must be between 1 and 365 days.")
    if new_password and len(new_password) < 6:
        errors.append("New password must be at least 6 characters.")
    if new_password != confirm_password:
        errors.append("New passwords do not match.")
    if errors:
        for error in errors:
            st.error(error)
        return

    user.full_name = full_name.strip()
    user.organization_name = organization.strip() or None
    user.phone_number = phone.strip() or None
    user.warning_days = warning_days
    user.email_alerts_enabled = email_alerts
    user.sms_alerts_enabled = sms_alerts
    if new_password:
        user.set_password(new_password)
    log_activity(
        "UPDATE_SETTINGS",
        f"Updated profile and warning threshold ({warning_days} days).",
        "User",
        user.id,
        user_id=user.id,
    )
    db.session.commit()
    sync_inventory_statuses(user)
    st.success("Settings saved.")
    st.rerun()


def _admin_page() -> None:
    user = _current_user()
    if user is None or not user.is_admin:
        st.error("Administrator access is required.")
        return
    st.title("Administration")
    users = User.query.order_by(User.created_at.desc()).all()
    logs = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(60).all()
    st.metric("Registered users", len(users))
    st.metric("Medicine records", Medicine.query.count())
    st.metric(
        "Active alerts",
        Alert.query.filter_by(is_acknowledged=False).count(),
    )
    st.subheader("Users")
    if users:
        st.dataframe(
            [
                {
                    "Name": target.full_name,
                    "Email": target.email,
                    "Role": target.role_label,
                    "Active": target.is_active,
                    "Organization": target.organization_name or "",
                }
                for target in users
            ],
            hide_index=True,
            width="stretch",
            alt="Registered user roles and account status",
        )
    if users:
        target_id = st.selectbox(
            "Select user",
            [target.id for target in users],
            format_func=lambda value: next(
                f"{target.full_name} · {target.email}"
                for target in users if target.id == value
            ),
        )
        target = next(target for target in users if target.id == target_id)
        with st.form("admin_user_form"):
            role = st.selectbox(
                "Role",
                User.VALID_ROLES,
                index=User.VALID_ROLES.index(target.role),
                format_func=lambda value: User.ROLE_LABELS[value],
            )
            is_active = st.checkbox("Account active", value=target.is_active)
            submitted = st.form_submit_button("Update account")
        if submitted:
            if role not in User.VALID_ROLES:
                st.error("Invalid role selected.")
            elif target.id == user.id and not is_active:
                st.error("You cannot deactivate your own administrator account.")
            else:
                target.role = role
                target.is_active = is_active
                log_activity(
                    "ADMIN_UPDATE_USER",
                    f"Updated user {target.email}: role={target.role_label}, active={target.is_active}.",
                    "User",
                    target.id,
                    user_id=user.id,
                )
                db.session.commit()
                st.success("User updated.")
                st.rerun()

    st.subheader("Recent activity")
    if logs:
        st.dataframe(
            [
                {
                    "Time": entry.created_at.strftime("%Y-%m-%d %H:%M"),
                    "User": entry.user.email if entry.user else "System",
                    "Action": entry.action,
                    "Details": entry.details,
                }
                for entry in logs
            ],
            hide_index=True,
            width="stretch",
            alt="Recent administrative activity log",
        )


def main() -> None:
    app = _get_flask_app()
    with app.app_context():
        user = _current_user()
        if user is None:
            _sign_in_page()
            return

        with st.sidebar:
            st.title("PharmaTrack")
            st.caption(f"{user.full_name} · {user.role_label}")
            if st.button("Sign out", width="stretch"):
                log_activity(
                    "LOGOUT",
                    f"User {user.email} logged out.",
                    "User",
                    user.id,
                    user_id=user.id,
                    commit=True,
                )
                st.session_state.pop("user_id", None)
                st.rerun()

        inventory_pages = [
            st.Page(
                _dashboard_page,
                title="Dashboard",
                icon=":material/dashboard:",
                help="Expiry status, stock metrics, and medicines needing attention.",
                default=True,
            ),
            st.Page(
                _medicines_page,
                title="Medicines",
                icon=":material/medication:",
                help="Search, add, update, check, dispose, or remove medicine batches.",
            ),
            st.Page(
                _alerts_page,
                title="Alerts",
                icon=":material/notifications:",
                help="Review, filter, and acknowledge expiry and low-stock alerts.",
            ),
        ]
        pages: dict[str, list[Any]] = {
            "Inventory": inventory_pages,
            "Reports and tools": [
                st.Page(
                    _reports_page,
                    title="Reports",
                    icon=":material/assessment:",
                    help="Review expiry horizons and export the visible inventory as CSV.",
                ),
                st.Page(
                    _tools_page,
                    title="Barcode / OCR",
                    icon=":material/qr_code_scanner:",
                    help="Parse barcode, QR, and pasted packaging text before manual verification.",
                ),
            ],
            "Account": [
                st.Page(
                    _settings_page,
                    title="Settings",
                    icon=":material/settings:",
                    help="Update profile details, alert preferences, and expiry warning days.",
                ),
            ],
        }
        if user.is_admin:
            pages["Administration"] = [
                st.Page(
                    _admin_page,
                    title="Admin",
                    icon=":material/admin_panel_settings:",
                    help="Manage accounts and review recent system activity.",
                )
            ]
        st.navigation(pages, position="sidebar").run()


main()
