import logging
import threading
import time

from flask import Flask

from pharmatrack.services.expiry_engine import sync_inventory_statuses
from pharmatrack.services.notification_service import dispatch_daily_digests

logger = logging.getLogger(__name__)
_scheduler_started = False
_scheduler_lock = threading.Lock()


def start_expiry_scheduler(app: Flask, interval_seconds: int = 3600) -> None:
    """
    Start a lightweight daemon thread that periodically evaluates medicine records
    and dispatches near-expiry alerts and daily expiry digest emails.
    """
    global _scheduler_started
    if app.config.get("TESTING", False):
        return

    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    def _worker() -> None:
        while True:
            time.sleep(max(30, interval_seconds))
            try:
                with app.app_context():
                    result = sync_inventory_statuses()
                    digest_res = dispatch_daily_digests()
                    if result["new_alerts"] > 0 or digest_res["sent"] > 0:
                        logger.info(
                            "Expiry scheduler evaluated %s records (%s alert(s), %s digest(s)).",
                            result["evaluated"],
                            result["new_alerts"],
                            digest_res["sent"],
                        )
            except Exception as exc:
                logger.warning("Expiry scheduler iteration error: %s", exc)

    thread = threading.Thread(target=_worker, name="pharmatrack-expiry-scheduler", daemon=True)
    thread.start()
