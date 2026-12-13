import json
import re
from datetime import date, datetime

# Sample catalog for Barcode / QR lookup demo (Section VIII Optional Extensions)
BARCODE_CATALOG = {
    "8901234560011": {
        "name": "Paracetamol 500mg",
        "composition": "Acetaminophen 500 mg",
        "dosage_form": "Tablet",
        "category": "Analgesic / Antipyretic",
        "unit": "strips",
    },
    "8901234560028": {
        "name": "Amoxicillin 250mg",
        "composition": "Amoxicillin Trihydrate 250 mg",
        "dosage_form": "Capsule",
        "category": "Antibiotic",
        "unit": "strips",
    },
    "8901234560035": {
        "name": "Cetirizine 10mg",
        "composition": "Cetirizine Hydrochloride 10 mg",
        "dosage_form": "Tablet",
        "category": "Antihistamine",
        "unit": "strips",
    },
    "8901234560042": {
        "name": "ORS Electrolyte Solution",
        "composition": "Sodium Chloride, Potassium Chloride, Glucose",
        "dosage_form": "Powder",
        "category": "Gastrointestinal",
        "unit": "sachets",
    },
    "8901234560059": {
        "name": "Cough Relief Syrup",
        "composition": "Dextromethorphan + Chlorpheniramine",
        "dosage_form": "Syrup",
        "category": "Respiratory",
        "unit": "bottles",
    },
}

_MONTH_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def lookup_barcode_or_qr(raw_code: str) -> dict:
    """
    Parse a barcode number or QR JSON payload.
    Always includes a physical verification reminder per Section VIII of the paper.
    """
    cleaned = (raw_code or "").strip()
    if not cleaned:
        return {"found": False, "error": "Please enter or scan a barcode/QR value."}

    # Try JSON QR payload first
    if cleaned.startswith("{") and cleaned.endswith("}"):
        try:
            data = json.loads(cleaned)
            return {
                "found": True,
                "source": "qr_json",
                "data": data,
                "verification_notice": (
                    "Verify extracted fields against the physical medicine package "
                    "before saving, as QR/barcode data may omit batch-specific expiry dates."
                ),
            }
        except json.JSONDecodeError:
            pass

    if cleaned in BARCODE_CATALOG:
        return {
            "found": True,
            "source": "catalog",
            "data": {**BARCODE_CATALOG[cleaned], "barcode_value": cleaned},
            "verification_notice": (
                "Product metadata matched from catalog. Always verify Batch No., MFG, "
                "and EXP dates directly on the physical package."
            ),
        }

    return {
        "found": False,
        "barcode_value": cleaned,
        "verification_notice": (
            "Barcode not found in built-in catalog. You can still attach this barcode "
            "and fill in the medicine details manually after checking the physical package."
        ),
    }


def _parse_flexible_date(token: str) -> str | None:
    token = token.strip().upper()
    # YYYY-MM-DD or YYYY/MM/DD
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", token)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None

    # DD/MM/YYYY or DD-MM-YYYY
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$", token)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            return None

    # MM/YYYY or MM-YYYY -> use last/first day as approximate month-year date
    m = re.match(r"^(\d{1,2})[-/](\d{4})$", token)
    if m:
        try:
            return date(int(m.group(2)), int(m.group(1)), 1).isoformat()
        except ValueError:
            return None

    # MMM YYYY or MMM-YYYY (e.g. OCT 2026)
    m = re.match(r"^([A-Z]{3})[-\s](\d{4})$", token)
    if m and m.group(1) in _MONTH_MAP:
        return date(int(m.group(2)), _MONTH_MAP[m.group(1)], 1).isoformat()

    # DD MMM YYYY (e.g. 15 OCT 2026)
    m = re.match(r"^(\d{1,2})[-\s]([A-Z]{3})[-\s](\d{4})$", token)
    if m and m.group(2) in _MONTH_MAP:
        try:
            return date(int(m.group(3)), _MONTH_MAP[m.group(2)], int(m.group(1))).isoformat()
        except ValueError:
            return None

    return None


def parse_ocr_packaging_text(raw_text: str) -> dict:
    """
    Section VIII Optional Extension: OCR Text Extraction Parser.
    Extracts batch number, MFG date, EXP date, and probable medicine name from packaging text.
    """
    text = (raw_text or "").strip()
    if not text:
        return {"error": "Paste or provide packaging text to extract fields."}

    batch_match = re.search(
        r"(?:BATCH|B\.?\s*NO\.?|LOT)\s*[:#\-]?\s*([A-Z0-9\-/]{3,30})",
        text,
        re.IGNORECASE,
    )
    mfg_match = re.search(
        r"(?:MFG|MFD|MANUFACTURED)\s*(?:DATE)?\s*[:\-]?\s*([0-9]{1,4}[-/][0-9]{1,2}(?:[-/][0-9]{2,4})?|\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|[A-Za-z]{3}[-\s]\d{4})",
        text,
        re.IGNORECASE,
    )
    exp_match = re.search(
        r"(?:EXP|EXPIRY|USE\s*BEFORE)\s*(?:DATE)?\s*[:\-]?\s*([0-9]{1,4}[-/][0-9]{1,2}(?:[-/][0-9]{2,4})?|\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|[A-Za-z]{3}[-\s]\d{4})",
        text,
        re.IGNORECASE,
    )

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    probable_name = None
    for line in lines:
        if not re.search(r"^(BATCH|B\.?\s*NO|LOT|MFG|MFD|EXP|MRP)", line, re.IGNORECASE):
            probable_name = line[:120]
            break

    extracted = {
        "name": probable_name,
        "batch_number": batch_match.group(1).upper() if batch_match else None,
        "mfg_date": _parse_flexible_date(mfg_match.group(1)) if mfg_match else None,
        "exp_date": _parse_flexible_date(exp_match.group(1)) if exp_match else None,
        "verification_notice": (
            "OCR/text extraction is an assistive helper. Confirm all extracted values "
            "against the physical medicine strip or bottle before saving."
        ),
    }
    return extracted
