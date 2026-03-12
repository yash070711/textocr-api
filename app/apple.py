"""
Apple Service Center Tax Invoice Parser
=======================================================
Handles invoices from centers like iCare (Ample Technologies) and MACINTEL SOLUTIONS.
Extracts comprehensive fields including Bank Details, IRN, Serial No, and Taxes.
"""

import re

def clean(v) -> str:
    if not v: return ""
    return re.sub(r"\s+", " ", str(v)).strip()

def parse_apple_invoice(ocr_lines) -> dict:
    lines = [l.get("text", "").strip() if isinstance(l, dict) else str(l).strip() for l in ocr_lines]
    text = "\n".join([l for l in lines if l])
    
    def extract(pattern, group=1):
        m = re.search(pattern, text, re.IGNORECASE)
        return clean(m.group(group)) if m else ""

    # Yahan hum saari fields extract kar rahe hain jo aapne invoice mein bheji hain
    return {
        "seller_info": {
            "name": extract(r"(MACINTEL\s*SOLUTIONS|iCare|Ample\s*Technologies)"),
            "gstin": extract(r"GSTIN/UIN:?\s*([0-9A-Z]{15})"),
            "pan": extract(r"([A-Z]{5}\d{4}[A-Z])")
        },
        "invoice_details": {
            "invoice_number": extract(r"Invoice\s*No\.?\s*([A-Z0-9/-]+)"),
            "invoice_date": extract(r"(?:Date|Dated)\s*[:\-]?\s*(\d{2}[-/][A-Za-z]{3}[-/]\d{2,4}|\d{2}[-/]\d{2}[-/]\d{4})"),
            "irn": extract(r"IRN\s*:\s*([a-f0-9\s-]+)").replace("-", "").replace(" ", ""),
            "ack_no": extract(r"Ack No\.?\s*:\s*(\d+)")
        },
        "device_details": {
            "imei": extract(r"IMEI\s*NO-?(\d{15})"),
            "serial_no": extract(r"SERIAL\s*NO-?([A-Z0-9]+)"),
            "device_model": extract(r"(iPhone\s*\d+(?:\s*(?:Plus|Pro|Max|Mini))?)")
        },
        "billing_details": {
            "hsn_code": extract(r"(\d{8})"),
            "taxable_value": extract(r"(\d{2,}[,.]\d{2})"),
            "total_amount": extract(r"Total\s*([0-9,.]+\.\d{2})")
        },
        "bank_details": {
            "account_no": extract(r"A/c No\.?\s*(\d+)"),
            "ifsc_code": extract(r"([A-Z]{4}0[A-Z0-9]{6})")
        }
    }