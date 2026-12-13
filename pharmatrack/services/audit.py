from flask import has_request_context, request
from flask_login import current_user

from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog


def log_activity(
    action: str,
    details: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    user_id: int | None = None,
    commit: bool = False,
) -> ActivityLog:
    """Record important actions in Logs & History (Section 5.1.3)."""
    resolved_user_id = user_id
    if resolved_user_id is None and has_request_context() and current_user.is_authenticated:
        resolved_user_id = current_user.id

    ip_addr = None
    if has_request_context():
        ip_addr = request.headers.get("X-Forwarded-For", request.remote_addr)

    entry = ActivityLog(
        user_id=resolved_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details[:500],
        ip_address=ip_addr,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry
