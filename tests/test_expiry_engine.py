from datetime import date, timedelta

from pharmatrack.extensions import db
from pharmatrack.models import Alert, Medicine
from pharmatrack.services.expiry_engine import (
    build_alert_message,
    calculate_remaining_days,
    classify_expiry_status,
    evaluate_medicine_record,
)


def test_expiry_boundary_classification():
    # Paper default warning period = 4 days
    assert classify_expiry_status(5, warning_days=4) == Medicine.STATUS_SAFE
    assert classify_expiry_status(4, warning_days=4) == Medicine.STATUS_EXPIRING_SOON
    assert classify_expiry_status(0, warning_days=4) == Medicine.STATUS_EXPIRING_SOON
    assert classify_expiry_status(-1, warning_days=4) == Medicine.STATUS_EXPIRED


def test_remaining_days_calculation():
    today = date(2026, 10, 11)
    assert calculate_remaining_days(date(2026, 10, 15), today=today) == 4
    assert calculate_remaining_days(date(2026, 10, 11), today=today) == 0
    assert calculate_remaining_days(date(2026, 10, 10), today=today) == -1


def test_paper_alert_messages():
    med = Medicine(
        user_id=1,
        name="Paracetamol",
        batch_number="B1",
        mfg_date=date(2025, 10, 15),
        exp_date=date(2026, 10, 15),
        quantity=2,
        unit="strips",
    )
    assert (
        build_alert_message(med, Alert.TYPE_WARNING)
        == "Paracetamol will expire on 15 October 2026. Please check the medicine before its expiry date."
    )
    assert (
        build_alert_message(med, Alert.TYPE_EXPIRED)
        == "Paracetamol expired on 15 October 2026."
    )
    med_single_bottle = Medicine(
        user_id=1,
        name="Cough Syrup",
        batch_number="CS-1",
        mfg_date=date(2025, 10, 15),
        exp_date=date(2026, 10, 15),
        quantity=1,
        unit="bottles",
    )
    assert (
        build_alert_message(med_single_bottle, Alert.TYPE_LOW_STOCK)
        == "Cough Syrup (Batch CS-1) is low on stock: 1 bottle remaining."
    )
    med_single_box = Medicine(
        user_id=1,
        name="Bandage Kit",
        batch_number="BK-1",
        mfg_date=date(2025, 10, 15),
        exp_date=date(2026, 10, 15),
        quantity=1,
        unit="boxes",
    )
    assert (
        build_alert_message(med_single_box, Alert.TYPE_LOW_STOCK)
        == "Bandage Kit (Batch BK-1) is low on stock: 1 box remaining."
    )
    assert (
        build_alert_message(med, Alert.TYPE_LOW_STOCK)
        == "Paracetamol (Batch B1) is low on stock: 2 strips remaining."
    )
    assert med_single_bottle.formatted_quantity == "1 bottle"
    assert med.formatted_quantity == "2 strips"


def test_evaluate_medicine_transitions_and_deduplication(app, users):
    owner = users["household"]
    today = date(2026, 10, 11)
    med = Medicine(
        user_id=owner.id,
        inventory_scope=Medicine.SCOPE_HOUSEHOLD,
        name="Paracetamol 500mg",
        batch_number="PCM-01",
        mfg_date=today - timedelta(days=200),
        exp_date=date(2026, 10, 15),  # 4 days away -> Expiring Soon
        quantity=3,
        low_stock_threshold=1,
    )
    db.session.add(med)
    db.session.flush()

    created = evaluate_medicine_record(med, warning_days=4, today=today, owner=owner)
    db.session.commit()
    assert created == 1
    assert med.status == Medicine.STATUS_EXPIRING_SOON
    assert med.remaining_days == 4

    # Re-evaluating on the same day must not create duplicate alerts
    created_again = evaluate_medicine_record(med, warning_days=4, today=today, owner=owner)
    db.session.commit()
    assert created_again == 0
    assert Alert.query.filter_by(medicine_id=med.id, is_acknowledged=False).count() == 1

    # Advancing date past expiry transitions to Expired and resolves old warning
    created_expired = evaluate_medicine_record(med, warning_days=4, today=date(2026, 10, 16), owner=owner)
    db.session.commit()
    assert created_expired == 1
    assert med.status == Medicine.STATUS_EXPIRED
    active_alerts = Alert.query.filter_by(medicine_id=med.id, is_acknowledged=False).all()
    assert len(active_alerts) == 1
    assert active_alerts[0].alert_type == Alert.TYPE_EXPIRED
