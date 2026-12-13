from datetime import date, timedelta

from pharmatrack.extensions import db
from pharmatrack.models import ActivityLog, Medicine, User
from pharmatrack.services.expiry_engine import evaluate_medicine_record


def seed_demo_data() -> bool:
    """
    Seed demo users across all 4 roles from Section 5.1.1 and sample medicines
    representing Safe, Expiring Soon (<=4 days), Expired, and Low Stock states.
    Returns True if seeded, False if users already exist.
    """
    if User.query.first() is not None:
        return False

    household_user = User(
        full_name="Anushka Khaire",
        email="anushka@pharmatrack.demo",
        role=User.ROLE_HOUSEHOLD,
        organization_name="Khaire Home Cabinet",
        warning_days=4,
    )
    household_user.set_password("Demo@123")

    shop_owner = User(
        full_name="Sampada Bagul",
        email="sampada@pharmatrack.demo",
        role=User.ROLE_SHOP_OWNER,
        organization_name="Nashik Care Medicals",
        warning_days=4,
    )
    shop_owner.set_password("Demo@123")

    pharmacist = User(
        full_name="Pranali Kulkarni",
        email="pranali@pharmatrack.demo",
        role=User.ROLE_PHARMACIST,
        organization_name="Nashik Care Medicals",
        warning_days=4,
    )
    pharmacist.set_password("Demo@123")

    admin_user = User(
        full_name="Shahela Momin",
        email="admin@pharmatrack.demo",
        role=User.ROLE_ADMIN,
        organization_name="PharmaTrack System Admin",
        warning_days=4,
    )
    admin_user.set_password("Admin@123")

    db.session.add_all([household_user, shop_owner, pharmacist, admin_user])
    db.session.flush()

    today = date.today()
    sample_medicines = [
        # Household medicines
        Medicine(
            user_id=household_user.id,
            inventory_scope=Medicine.SCOPE_HOUSEHOLD,
            name="Paracetamol 500mg",
            composition="Acetaminophen 500 mg",
            dosage_form="Tablet",
            category="Analgesic / Antipyretic",
            batch_number="PCM-2409A",
            quantity=2,
            unit="strips",
            low_stock_threshold=1,
            storage_location="Home First-Aid Box",
            barcode_value="8901234560011",
            mfg_date=today - timedelta(days=360),
            exp_date=today + timedelta(days=2),  # Expiring Soon (within 4 days)
            notes="Fever & pain relief.",
        ),
        Medicine(
            user_id=household_user.id,
            inventory_scope=Medicine.SCOPE_HOUSEHOLD,
            name="Cetirizine 10mg",
            composition="Cetirizine Hydrochloride 10 mg",
            dosage_form="Tablet",
            category="Antihistamine",
            batch_number="CTZ-2501B",
            quantity=3,
            unit="strips",
            low_stock_threshold=1,
            storage_location="Bedroom Drawer",
            barcode_value="8901234560035",
            mfg_date=today - timedelta(days=200),
            exp_date=today + timedelta(days=95),  # Safe
        ),
        Medicine(
            user_id=household_user.id,
            inventory_scope=Medicine.SCOPE_HOUSEHOLD,
            name="Cough Relief Syrup",
            composition="Dextromethorphan + Chlorpheniramine",
            dosage_form="Syrup",
            category="Respiratory",
            batch_number="CRS-2403C",
            quantity=1,
            unit="bottles",
            low_stock_threshold=1,
            storage_location="Kitchen Shelf",
            barcode_value="8901234560059",
            mfg_date=today - timedelta(days=400),
            exp_date=today - timedelta(days=5),  # Expired + Low Stock
        ),
        # Medical Store / Pharmacist inventory
        Medicine(
            user_id=shop_owner.id,
            inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
            name="Amoxicillin 250mg",
            composition="Amoxicillin Trihydrate 250 mg",
            dosage_form="Capsule",
            category="Antibiotic",
            batch_number="AMX-2511K",
            quantity=14,
            unit="strips",
            low_stock_threshold=10,
            storage_location="Rack A-04",
            barcode_value="8901234560028",
            mfg_date=today - timedelta(days=330),
            exp_date=today + timedelta(days=4),  # Boundary: exactly 4 days -> Expiring Soon
        ),
        Medicine(
            user_id=shop_owner.id,
            inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
            name="Metformin 500mg",
            composition="Metformin Hydrochloride IP 500 mg",
            dosage_form="Tablet",
            category="Diabetes Care",
            batch_number="MET-2602D",
            quantity=35,
            unit="strips",
            low_stock_threshold=10,
            storage_location="Rack B-11",
            mfg_date=today - timedelta(days=120),
            exp_date=today + timedelta(days=240),  # Safe
        ),
        Medicine(
            user_id=shop_owner.id,
            inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
            name="ORS Electrolyte Solution",
            composition="WHO Oral Rehydration Salts",
            dosage_form="Powder",
            category="Gastrointestinal",
            batch_number="ORS-2508M",
            quantity=3,
            unit="sachets",
            low_stock_threshold=8,
            storage_location="Counter Display",
            barcode_value="8901234560042",
            mfg_date=today - timedelta(days=180),
            exp_date=today + timedelta(days=45),  # Safe but Low Stock
        ),
        Medicine(
            user_id=pharmacist.id,
            inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
            name="Azithromycin 500mg",
            composition="Azithromycin IP 500 mg",
            dosage_form="Tablet",
            category="Antibiotic",
            batch_number="AZI-2401Z",
            quantity=6,
            unit="strips",
            low_stock_threshold=5,
            storage_location="Quarantine Bin Q-1",
            mfg_date=today - timedelta(days=520),
            exp_date=today - timedelta(days=12),  # Expired
        ),
        Medicine(
            user_id=pharmacist.id,
            inventory_scope=Medicine.SCOPE_MEDICAL_STORE,
            name="Vitamin D3 60000 IU",
            composition="Cholecalciferol 60000 IU",
            dosage_form="Capsule",
            category="Vitamins & Supplements",
            batch_number="VTD-2604R",
            quantity=22,
            unit="strips",
            low_stock_threshold=6,
            storage_location="Rack C-02",
            mfg_date=today - timedelta(days=90),
            exp_date=today + timedelta(days=180),  # Safe
        ),
    ]

    db.session.add_all(sample_medicines)
    db.session.flush()

    for med in sample_medicines:
        evaluate_medicine_record(med, warning_days=med.owner.warning_days, today=today, owner=med.owner)

    db.session.add(
        ActivityLog(
            user_id=admin_user.id,
            action="SYSTEM_SEED",
            entity_type="System",
            details="Initialized PharmaTrack demo records across Household, Medical Shop, Pharmacist, and Admin roles.",
        )
    )
    db.session.commit()
    return True
