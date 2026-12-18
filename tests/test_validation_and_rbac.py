import re
from datetime import date, timedelta

from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Medicine, User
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


def test_admin_can_update_user_name_org_and_role(client, users):
    target = users["household"]
    client.post("/login", data={"email": "admin@test.local", "password": "Admin123"})

    # Reject empty full_name
    bad_resp = client.post(
        f"/admin/users/{target.id}/update",
        data={
            "full_name": "   ",
            "organization_name": "Care Hub",
            "role": "pharmacist",
            "is_active": "on",
        },
        follow_redirects=True,
    )
    assert bad_resp.status_code == 200
    assert b"User full name cannot be empty." in bad_resp.data

    # Update name, organization, and role
    ok_resp = client.post(
        f"/admin/users/{target.id}/update",
        data={
            "full_name": "Rushikesh Khaire",
            "organization_name": "Wellness Pharmacy",
            "role": "pharmacist",
            "is_active": "on",
        },
        follow_redirects=True,
    )
    assert ok_resp.status_code == 200
    db.session.refresh(target)
    assert target.full_name == "Rushikesh Khaire"
    assert target.organization_name == "Wellness Pharmacy"
    assert target.role == "pharmacist"
    assert target.is_active is True


def test_multi_pharmacy_organization_isolation(client, users):
    # Create two pharmacies with distinct organization names
    pharmacy_a = User(
        full_name="Owner Alpha",
        email="alpha@store.local",
        role=User.ROLE_SHOP_OWNER,
        organization_name="Alpha Care Pharmacy",
    )
    pharmacy_a.set_password("Secret123")

    staff_a = User(
        full_name="Staff Alpha",
        email="staff_alpha@store.local",
        role=User.ROLE_PHARMACIST,
        organization_name="  alpha care pharmacy ",  # case/whitespace insensitive match
    )
    staff_a.set_password("Secret123")

    pharmacy_b = User(
        full_name="Owner Beta",
        email="beta@store.local",
        role=User.ROLE_SHOP_OWNER,
        organization_name="Beta Meds",
    )
    pharmacy_b.set_password("Secret123")

    db.session.add_all([pharmacy_a, staff_a, pharmacy_b])
    db.session.commit()

    today = date.today()
    med_a = Medicine(
        user_id=pharmacy_a.id,
        inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
        name="Alpha Exclusive Med",
        batch_number="ALP-1",
        mfg_date=today - timedelta(days=20),
        exp_date=today + timedelta(days=90),
        quantity=5,
    )
    db.session.add(med_a)
    db.session.commit()

    # Pharmacist at Alpha Care Pharmacy sees Alpha's stock
    client.post("/login", data={"email": "staff_alpha@store.local", "password": "Secret123"})
    assert client.get(f"/medicines/{med_a.id}").status_code == 200
    client.get("/logout")

    # Owner at Beta Meds cannot see or access Alpha's stock
    client.post("/login", data={"email": "beta@store.local", "password": "Secret123"})
    assert client.get(f"/medicines/{med_a.id}").status_code == 404
    beta_list = client.get("/medicines")
    assert b"Alpha Exclusive Med" not in beta_list.data


def test_csrf_protection_enforced_when_enabled(app, client, users):
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        # POST without CSRF token is rejected with 403
        blocked = client.post(
            "/login",
            data={"email": users["household"].email, "password": "Secret123"},
        )
        assert blocked.status_code == 403

        # Extract CSRF token from GET /login and submit validly
        page = client.get("/login")
        match = re.search(rb'name="csrf_token"\s+value="([^"]+)"', page.data)
        assert match is not None
        token = match.group(1).decode("utf-8")

        ok = client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": users["household"].email,
                "password": "Secret123",
            },
            follow_redirects=True,
        )
        assert ok.status_code == 200
        assert b"Expiry Monitoring Dashboard" in ok.data
    finally:
        app.config["WTF_CSRF_ENABLED"] = False
