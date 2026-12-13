from datetime import date, timedelta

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
