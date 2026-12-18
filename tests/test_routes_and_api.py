from datetime import date, timedelta
import io

from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Medicine, User
from pharmatrack.services.notification_service import dispatch_daily_digests
from pharmatrack.services.ocr_barcode import lookup_barcode_or_qr, parse_ocr_packaging_text


def test_health_endpoint(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"


def test_end_to_end_user_workflow_and_api(client):
    # 1. Register a new household user
    reg_resp = client.post(
        "/register",
        data={
            "full_name": "Rushikesh Khaire",
            "email": "rushikesh@test.local",
            "role": "household",
            "warning_days": "4",
            "organization_name": "Rushi Medicine",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert reg_resp.status_code == 200
    assert b"Expiry Monitoring Dashboard" in reg_resp.data

    # 2. Add a medicine expiring in 2 days (should become Expiring Soon + create Alert)
    today = date.today()
    mfg = (today - timedelta(days=100)).isoformat()
    exp = (today + timedelta(days=2)).isoformat()
    add_resp = client.post(
        "/medicines/add",
        data={
            "name": "Dolo 650",
            "composition": "Paracetamol 650 mg",
            "dosage_form": "Tablet",
            "category": "Analgesic / Antipyretic",
            "batch_number": "DL-650A",
            "inventory_scope": "household",
            "mfg_date": mfg,
            "exp_date": exp,
            "quantity": "2",
            "unit": "strips",
            "low_stock_threshold": "1",
        },
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    assert b"Dolo 650" in add_resp.data
    assert b"Yellow / Warning" in add_resp.data

    # 3. Search & filter medicines
    list_resp = client.get("/medicines?q=DL-650A&status=Expiring+Soon")
    assert list_resp.status_code == 200
    assert b"Dolo 650" in list_resp.data

    # 4. Notifications & Reports CSV export
    notif_resp = client.get("/notifications")
    assert notif_resp.status_code == 200
    assert b"Dolo 650 will expire on" in notif_resp.data

    csv_resp = client.get("/reports/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    assert b"DL-650A" in csv_resp.data

    # 5. JSON API endpoints
    api_list = client.get("/api/v1/medicines")
    assert api_list.status_code == 200
    assert api_list.get_json()["count"] == 1

    api_alerts = client.get("/api/v1/alerts")
    assert api_alerts.status_code == 200
    assert api_alerts.get_json()["count"] == 1


def test_barcode_and_ocr_helpers():
    res = lookup_barcode_or_qr("8901234560011")
    assert res["found"] is True
    assert res["data"]["name"] == "Paracetamol 500mg"

    ocr = parse_ocr_packaging_text(
        "Paracetamol 500mg Tablets\nB.No: PCM-991\nMFG: 15/10/2025\nEXP: 20/12/2026"
    )
    assert ocr["name"] == "Paracetamol 500mg Tablets"
    assert ocr["batch_number"] == "PCM-991"
    assert ocr["mfg_date"] == "2025-10-15"
    assert ocr["exp_date"] == "2026-12-20"

    # MM/YYYY expiry must resolve to the last day of the month, MFG to the 1st
    ocr_month_year = parse_ocr_packaging_text(
        "Cough Syrup\nBatch: CS-22\nMFG: 02/2026\nEXP: 02/2026"
    )
    assert ocr_month_year["mfg_date"] == "2026-02-01"
    assert ocr_month_year["exp_date"] == "2026-02-28"

    ocr_leap = parse_ocr_packaging_text("Vitamin D\nEXP: 02/2028")
    assert ocr_leap["exp_date"] == "2028-02-29"

    ocr_oct = parse_ocr_packaging_text("Amoxicillin\nEXP: OCT 2026")
    assert ocr_oct["exp_date"] == "2026-10-31"


def test_fefo_dispense_and_bulk_csv_import(client, users):
    pharma = users["pharmacist"]
    client.post("/login", data={"email": pharma.email, "password": "Secret123"})

    today = date.today()
    early_batch = Medicine(
        user_id=pharma.id,
        inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
        name="Azithromycin 500mg",
        batch_number="AZI-EARLY",
        mfg_date=today - timedelta(days=90),
        exp_date=today + timedelta(days=10),
        quantity=3,
        unit="strips",
        low_stock_threshold=2,
    )
    later_batch = Medicine(
        user_id=pharma.id,
        inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
        name="Azithromycin 500mg",
        batch_number="AZI-LATE",
        mfg_date=today - timedelta(days=30),
        exp_date=today + timedelta(days=120),
        quantity=5,
        unit="strips",
        low_stock_threshold=2,
    )
    expired_batch = Medicine(
        user_id=pharma.id,
        inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
        name="Azithromycin 500mg",
        batch_number="AZI-EXP",
        mfg_date=today - timedelta(days=200),
        exp_date=today - timedelta(days=2),
        quantity=4,
        unit="strips",
    )
    db.session.add_all([early_batch, later_batch, expired_batch])
    db.session.commit()

    # Inventory list highlights FEFO Next on earliest non-expired batch
    list_resp = client.get("/medicines")
    assert list_resp.status_code == 200
    assert b"FEFO Next" in list_resp.data

    # Dispensing later batch warns about earlier FEFO batch
    disp_later = client.post(
        f"/medicines/{later_batch.id}/dispense",
        data={"dispense_qty": "1"},
        follow_redirects=True,
    )
    assert disp_later.status_code == 200
    assert b"FEFO Advisory" in disp_later.data
    assert b"AZI-EARLY" in disp_later.data
    db.session.refresh(later_batch)
    assert later_batch.quantity == 4

    # Dispensing early batch deducts stock and logs actor
    disp_early = client.post(
        f"/medicines/{early_batch.id}/dispense",
        data={"dispense_qty": "1"},
        follow_redirects=True,
    )
    assert disp_early.status_code == 200
    db.session.refresh(early_batch)
    assert early_batch.quantity == 2
    assert ActivityLog.query.filter_by(action="DISPENSE_MEDICINE", entity_id=early_batch.id).count() == 1

    # Expired batch cannot be dispensed
    disp_exp = client.post(
        f"/medicines/{expired_batch.id}/dispense",
        data={"dispense_qty": "1"},
        follow_redirects=True,
    )
    assert disp_exp.status_code == 200
    assert b"batch is expired" in disp_exp.data
    db.session.refresh(expired_batch)
    assert expired_batch.quantity == 4

    # Bulk CSV import template + upload (1 valid, 1 invalid)
    tpl_resp = client.get("/medicines/import/template.csv")
    assert tpl_resp.status_code == 200
    assert b"batch_number" in tpl_resp.data

    csv_body = (
        "name,batch_number,mfg_date,exp_date,quantity,unit\n"
        f"Ibuprofen 400mg,IBU-100,{(today - timedelta(days=30)).isoformat()},12/2028,8,strips\n"
        f"Bad Med,BAD-1,{(today + timedelta(days=10)).isoformat()},{(today - timedelta(days=5)).isoformat()},2,strips\n"
    ).encode("utf-8")
    imp_resp = client.post(
        "/medicines/import",
        data={"csv_file": (io.BytesIO(csv_body), "batches.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert imp_resp.status_code == 200
    assert b"Imported: 1" in imp_resp.data
    assert b"Skipped: 1" in imp_resp.data
    imported_med = Medicine.query.filter_by(batch_number="IBU-100").first()
    assert imported_med is not None
    assert imported_med.exp_date == date(2028, 12, 31)


def test_api_token_auth_and_daily_digest(app, client, users, monkeypatch):
    shop = users["shop_owner"]
    shop.email_alerts_enabled = True
    shop.daily_digest_enabled = True
    raw_token = shop.generate_api_token()
    db.session.commit()

    today = date.today()
    med = Medicine(
        user_id=shop.id,
        inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
        name="Metformin 500mg",
        batch_number="MET-1",
        mfg_date=today - timedelta(days=100),
        exp_date=today + timedelta(days=2),
        quantity=6,
        unit="strips",
    )
    db.session.add(med)
    db.session.commit()

    # Unauthenticated API request is redirected/rejected; Bearer token succeeds
    unauth = client.get("/api/v1/medicines")
    assert unauth.status_code in (302, 401)

    auth_headers = {"Authorization": f"Bearer {raw_token}"}
    api_resp = client.get("/api/v1/medicines", headers=auth_headers)
    assert api_resp.status_code == 200
    assert api_resp.get_json()["count"] == 1

    disp_resp = client.post(
        f"/api/v1/medicines/{med.id}/dispense",
        json={"quantity": 2},
        headers=auth_headers,
    )
    assert disp_resp.status_code == 200
    assert disp_resp.get_json()["medicine"]["quantity"] == 4

    # Revoking token denies further Bearer access
    shop.revoke_api_token()
    db.session.commit()
    revoked_resp = client.get("/api/v1/medicines", headers=auth_headers)
    assert revoked_resp.status_code in (302, 401)

    # Daily digest sends once per day for opted-in users
    sent_messages = []

    def fake_send_email(to_email, subject, body):
        sent_messages.append((to_email, subject, body))
        return True, "ok"

    monkeypatch.setattr("pharmatrack.services.notification_service.send_email_message", fake_send_email)
    first_run = dispatch_daily_digests(today=today)
    assert first_run["sent"] == 1
    assert len(sent_messages) == 1
    assert "Metformin 500mg" in sent_messages[0][2]

    # Second run on same day skips duplicate digest
    second_run = dispatch_daily_digests(today=today)
    assert second_run["sent"] == 0
    assert len(sent_messages) == 1
