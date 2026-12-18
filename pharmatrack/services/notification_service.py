import json
import logging
import smtplib
from datetime import date
from email.message import EmailMessage
from urllib import request as urlrequest

from flask import current_app

from pharmatrack.extensions import db
from pharmatrack.models import Alert, Medicine, User
from pharmatrack.services.audit import log_activity

logger = logging.getLogger(__name__)


def send_email_message(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    """Send a single email using configured SMTP settings. Returns (ok, status_message)."""
    if not current_app or not current_app.config.get("SMTP_HOST"):
        return False, "SMTP_HOST is not configured. Email delivery skipped."

    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = current_app.config.get("SMTP_FROM", "alerts@pharmatrack.local")
        msg["To"] = to_email
        msg.set_content(body)

        with smtplib.SMTP(
            current_app.config["SMTP_HOST"],
            current_app.config.get("SMTP_PORT", 587),
            timeout=8,
        ) as server:
            server.starttls()
            smtp_user = current_app.config.get("SMTP_USER")
            smtp_pass = current_app.config.get("SMTP_PASSWORD")
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return True, f"Email sent successfully to {to_email}."
    except Exception as exc:
        logger.warning("Email send failed for %s: %s", to_email, exc)
        return False, f"Email delivery failed: {exc}"


def dispatch_external_notification(user: User, alert: Alert) -> dict[str, bool]:
    """
    Optional External Services (Fig. 1 & Section 5.1.4 Step 9):
    Attempts SMTP email and/or SMS webhook dispatch when explicitly enabled and configured.
    Never fails the core workflow if external credentials are absent.
    """
    results = {"email_sent": False, "sms_sent": False}
    if not current_app:
        return results

    if user.email_alerts_enabled and current_app.config.get("SMTP_HOST"):
        ok, _ = send_email_message(
            user.email,
            f"[PharmaTrack Alert] {alert.alert_type.replace('_', ' ').title()}",
            alert.message,
        )
        results["email_sent"] = ok

    if user.sms_alerts_enabled and user.phone_number and current_app.config.get("SMS_WEBHOOK_URL"):
        try:
            payload = json.dumps({"to": user.phone_number, "message": alert.message}).encode("utf-8")
            req = urlrequest.Request(
                current_app.config["SMS_WEBHOOK_URL"],
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlrequest.urlopen(req, timeout=5):
                results["sms_sent"] = True
        except Exception as exc:
            logger.warning("SMS alert dispatch skipped/failed for %s: %s", user.phone_number, exc)

    return results


def build_daily_digest_body(user: User, today: date | None = None) -> tuple[str, int]:
    """Build a daily expiry and low-stock digest email body and return (body, attention_count)."""
    from pharmatrack.services.scoping import scoped_medicines_query

    ref_date = today or date.today()
    active = (
        scoped_medicines_query(user)
        .filter(Medicine.is_disposed.is_(False))
        .order_by(Medicine.exp_date.asc())
        .all()
    )
    expired = [m for m in active if m.status == Medicine.STATUS_EXPIRED]
    expiring = [m for m in active if m.status == Medicine.STATUS_EXPIRING_SOON]
    low_stock = [m for m in active if m.is_low_stock]

    attention: list[Medicine] = []
    seen_ids: set[int] = set()
    for med in expired + expiring + low_stock:
        if med.id not in seen_ids:
            seen_ids.add(med.id)
            attention.append(med)

    if not attention:
        return "", 0

    lines = [
        f"Hello {user.full_name},",
        "",
        f"Here is your PharmaTrack Daily Expiry & Stock Digest for {ref_date.isoformat()}:",
        f"- Expired: {len(expired)}",
        f"- Expiring Soon (<= {user.warning_days} days): {len(expiring)}",
        f"- Low Stock: {len(low_stock)}",
        "",
        "Items Requiring Attention:",
    ]
    for med in attention[:25]:
        lines.append(
            f"* {med.name} (Batch {med.batch_number}) | Status: {med.status} | "
            f"EXP: {med.exp_date.isoformat()} | Stock: {med.formatted_quantity}"
        )
    if len(attention) > 25:
        lines.append(f"...and {len(attention) - 25} more item(s) in your dashboard.")
    lines.extend(["", "Please sign in to PharmaTrack to review, dispense, or dispose of these items."])
    return "\n".join(lines), len(attention)


def send_daily_expiry_digest(user: User, today: date | None = None) -> tuple[bool, str]:
    """Send a daily digest email for a single user if attention items exist."""
    ref_date = today or date.today()
    body, count = build_daily_digest_body(user, today=ref_date)
    if count == 0:
        return False, "No expired, near-expiry, or low-stock medicines require a digest right now."

    subject = f"[PharmaTrack Daily Digest] {count} medicine item(s) need attention"
    ok, status_msg = send_email_message(user.email, subject, body)
    if ok:
        user.last_digest_sent_on = ref_date
        log_activity(
            "DAILY_DIGEST_SENT",
            f"Sent daily expiry digest email ({count} item(s)) to {user.email}.",
            "User",
            user.id,
            user_id=user.id,
        )
        db.session.commit()
    return ok, status_msg


def dispatch_daily_digests(today: date | None = None) -> dict[str, int]:
    """Send scheduled daily expiry digests once per day for opted-in users."""
    ref_date = today or date.today()
    candidates = User.query.filter(
        User.is_active.is_(True),
        User.email_alerts_enabled.is_(True),
        User.daily_digest_enabled.is_(True),
    ).all()

    sent = 0
    for user in candidates:
        if user.last_digest_sent_on == ref_date:
            continue
        ok, _ = send_daily_expiry_digest(user, today=ref_date)
        if ok:
            sent += 1
    return {"checked": len(candidates), "sent": sent}
