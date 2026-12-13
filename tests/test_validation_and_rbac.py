from datetime import date, timedelta

from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Medicine
from pharmatrack.services.validation import validate_medicine_payload


def test_medicine_input_validation_rules():
    _, errors = validate_medicine_payload(
        {
            "name": "",
            "batch_number": "",
            "mfg_date": "2026-10-10",
            "exp_date": "2026-10-05",  # earlier than MFG
            "quantity": "-2",
        }
    )
    assert any("Medicine name is required" in e for e in errors)
    assert any("Batch number is required" in e for e in errors)
    assert any("later than the manufacturing date" in e for e in errors)
    assert any("cannot be negative" in e for e in errors)


def test_household_isolation_and_admin_rbac(client, users):
    # Create a medicine owned by household user
    today = date.today()
    med = Medicine(
        user_id=users["household"].id,
        inventory_scope=Medicine.SCOPE_HOUSEHOLD,
        name="Private Home Med",
        batch_number="PH-1",
        mfg_date=today - timedelta(days=30),
        exp_date=today + timedelta(days=60),
        quantity=2,
    )
    db.session.add(med)
    db.session.commit()

    # Log in as other_household
    resp = client.post(
        "/login",
        data={"email": "other@test.local", "password": "Secret123"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    # Other household cannot view household's private record
    assert client.get(f"/medicines/{med.id}").status_code == 404
    # Non-admin cannot access /admin
    assert client.get("/admin").status_code == 403

    # Log in as admin -> can access /admin and see record
    client.get("/logout")
    client.post("/login", data={"email": "admin@test.local", "password": "Admin123"})
    assert client.get("/admin").status_code == 200
    assert client.get(f"/medicines/{med.id}").status_code == 200


def test_pharmacy_staff_shared_store_inventory(client, users):
    today = date.today()
    store_med = Medicine(
        user_id=users["shop_owner"].id,
        inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
        name="Store Amoxicillin",
        batch_number="STR-99",
        mfg_date=today - timedelta(days=60),
        exp_date=today + timedelta(days=3),
        quantity=10,
    )
    db.session.add(store_med)
    db.session.commit()

    # Pharmacist can inspect and dispose medical store inventory
    client.post("/login", data={"email": "pharma@test.local", "password": "Secret123"})
    assert client.get(f"/medicines/{store_med.id}").status_code == 200

    dispose_resp = client.post(
        f"/medicines/{store_med.id}/dispose",
        data={"disposal_notes": "Quarantined for vendor return"},
        follow_redirects=True,
    )
    assert dispose_resp.status_code == 200
    db.session.refresh(store_med)
    assert store_med.is_disposed is True
    assert store_med.quantity == 0
    assert ActivityLog.query.filter_by(action="DISPOSE_MEDICINE", entity_id=store_med.id).first() is not None
