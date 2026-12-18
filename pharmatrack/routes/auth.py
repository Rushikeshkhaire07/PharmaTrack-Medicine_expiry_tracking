from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from pharmatrack.extensions import db
from pharmatrack.models import User
from pharmatrack.services.audit import log_activity
from pharmatrack.services.expiry_engine import sync_inventory_statuses
from pharmatrack.services.notification_service import send_daily_expiry_digest
from pharmatrack.services.validation import validate_registration_payload

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        remember = request.form.get("remember") == "on"

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email or password. Please check your credentials.", "danger")
            return render_template("auth/login.html", email=email), 401

        if not user.is_active:
            flash("Your account has been deactivated by an administrator.", "danger")
            return render_template("auth/login.html", email=email), 403

        login_user(user, remember=remember)
        log_activity("LOGIN", f"User {user.email} ({user.role_label}) logged in.", "User", user.id, user.id, commit=True)
        sync_inventory_statuses(user)

        next_page = request.args.get("next")
        if next_page and next_page.startswith("/"):
            return redirect(next_page)
        return redirect(url_for("main.dashboard"))

    return render_template("auth/login.html")


@auth_bp.route("/demo-login/<role>", methods=["POST"])
def demo_login(role: str):
    demo_emails = {
        User.ROLE_HOUSEHOLD: "anushka@pharmatrack.demo",
        User.ROLE_SHOP_OWNER: "sampada@pharmatrack.demo",
        User.ROLE_PHARMACIST: "pranali@pharmatrack.demo",
        User.ROLE_ADMIN: "admin@pharmatrack.demo",
    }
    target_email = demo_emails.get(role)
    if not target_email:
        flash("Unknown demo role requested.", "danger")
        return redirect(url_for("auth.login"))

    user = User.query.filter_by(email=target_email).first()
    if not user:
        flash("Demo accounts are not seeded yet.", "warning")
        return redirect(url_for("auth.login"))

    login_user(user)
    log_activity("DEMO_LOGIN", f"Demo login as {user.role_label} ({user.email}).", "User", user.id, user.id, commit=True)
    sync_inventory_statuses(user)
    flash(f"Signed in as {user.full_name} ({user.role_label}).", "success")
    return redirect(url_for("main.dashboard"))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        cleaned, errors = validate_registration_payload(request.form.to_dict())
        if User.query.filter_by(email=cleaned["email"]).first():
            errors.append("An account with this email address already exists.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/register.html", form=request.form), 400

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
            user.id,
        )
        db.session.commit()

        login_user(user)
        flash("Welcome to PharmaTrack! Your account is ready.", "success")
        return redirect(url_for("main.dashboard"))

    return render_template("auth/register.html", form={})


@auth_bp.route("/logout", methods=["POST", "GET"])
@login_required
def logout():
    log_activity("LOGOUT", f"User {current_user.email} logged out.", "User", current_user.id, commit=True)
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    new_api_token = None
    if request.method == "POST":
        action = request.form.get("action") or "save_settings"

        if action == "generate_token":
            new_api_token = current_user.generate_api_token()
            log_activity("API_TOKEN_GENERATED", f"Generated personal API token for {current_user.email}.", "User", current_user.id)
            db.session.commit()
            flash("Generated a new API token. Copy it now—it will not be shown again.", "success")
            return render_template("auth/settings.html", new_api_token=new_api_token)

        if action == "revoke_token":
            current_user.revoke_api_token()
            log_activity("API_TOKEN_REVOKED", f"Revoked API token for {current_user.email}.", "User", current_user.id)
            db.session.commit()
            flash("API token revoked.", "info")
            return redirect(url_for("auth.settings"))

        if action == "send_digest_now":
            ok, msg = send_daily_expiry_digest(current_user)
            flash(msg, "success" if ok else "info")
            return redirect(url_for("auth.settings"))

        full_name = (request.form.get("full_name") or "").strip()
        organization_name = (request.form.get("organization_name") or "").strip()
        phone_number = (request.form.get("phone_number") or "").strip()
        email_alerts = request.form.get("email_alerts_enabled") == "on"
        sms_alerts = request.form.get("sms_alerts_enabled") == "on"
        daily_digest = request.form.get("daily_digest_enabled") == "on"

        errors = []
        if not full_name:
            errors.append("Full name cannot be empty.")

        try:
            warning_days = int(request.form.get("warning_days", current_user.warning_days))
            if warning_days < 1 or warning_days > 365:
                errors.append("Warning threshold must be between 1 and 365 days.")
        except ValueError:
            warning_days = current_user.warning_days
            errors.append("Warning threshold must be a whole number.")

        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        if new_password:
            if len(new_password) < 6:
                errors.append("New password must be at least 6 characters.")
            elif new_password != confirm_password:
                errors.append("New passwords do not match.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/settings.html", new_api_token=new_api_token), 400

        current_user.full_name = full_name
        current_user.organization_name = organization_name or None
        current_user.warning_days = warning_days
        current_user.phone_number = phone_number or None
        current_user.email_alerts_enabled = email_alerts
        current_user.sms_alerts_enabled = sms_alerts
        current_user.daily_digest_enabled = daily_digest
        if new_password:
            current_user.set_password(new_password)

        log_activity(
            "UPDATE_SETTINGS",
            f"Updated profile & warning threshold ({warning_days} days).",
            "User",
            current_user.id,
        )
        db.session.commit()
        sync_inventory_statuses(current_user)
        flash("Settings saved and expiry thresholds recalculated.", "success")
        return redirect(url_for("auth.settings"))

    return render_template("auth/settings.html", new_api_token=new_api_token)
