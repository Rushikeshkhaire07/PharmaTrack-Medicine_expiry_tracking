import json
import logging
import smtplib
from email.message import EmailMessage
from urllib import request as urlrequest

from flask import current_app

from pharmatrack.models import Alert, User

logger = logging.getLogger(__name__)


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
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[PharmaTrack Alert] {alert.alert_type.replace('_', ' ').title()}"
            msg["From"] = current_app.config.get("SMTP_FROM", "alerts@pharmatrack.local")
            msg["To"] = user.email
            msg.set_content(alert.message)

            with smtplib.SMTP(
                current_app.config["SMTP_HOST"],
                current_app.config.get("SMTP_PORT", 587),
                timeout=5,
            ) as server:
                server.starttls()
                smtp_user = current_app.config.get("SMTP_USER")
                smtp_pass = current_app.config.get("SMTP_PASSWORD")
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
            results["email_sent"] = True
        except Exception as exc:
            logger.warning("Email alert dispatch skipped/failed for %s: %s", user.email, exc)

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
