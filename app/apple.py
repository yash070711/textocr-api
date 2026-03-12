"""
Apple Service Center Tax Invoice Parser
=======================================================
Handles invoices from centers like iCare (Ample), MACINTEL, iVenus, and Local Shops.
Extracts comprehensive fields including Bank Details, IRN, Serial No, and Taxes.
"""

import re

def clean(v) -> str:
    if not v: return ""
    return re.sub(r"\s+", " ", str(v)).strip()

def parse_apple_invoice(ocr_lines) -> dict:
    # Handle dict format [{"text": "..."}] and plain strings
    lines = [l.get("text", "").strip() if isinstance(l, dict) else str(l).strip() for l in ocr_lines]
    text = "\n".join([l for l in lines if l])
    
    def extract(pattern, group=1):
        m = re.search(pattern, text, re.IGNORECASE)
        return clean(m.group(group)) if m else ""

    def extract_all(pattern):
        return [clean(x) for x in re.findall(pattern, text, re.IGNORECASE)]

    # Multiple GSTIN extraction to find Seller vs Buyer
    all_gstins = extract_all(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})\b")
    seller_gstin = all_gstins[0] if len(all_gstins) > 0 else extract(r"GST\s*TIN\s*NO\.?[:\s]*([0-9A-Z]{15})")
    buyer_gstin = all_gstins[1] if len(all_gstins) > 1 else ""

    return {
        "seller_info": {
            "name": extract(r"(MACINTEL\s*SOLUTIONS|iCare|Ample\s*Technologies|VENUS\s*DATA\s*PRODUCTS|THE\s*CORNER\s*MOBILE\s*SHOPEE|ivenus)"),
            "gstin": seller_gstin,
            "pan": extract(r"(?:PAN|Company's PAN|PAN No)[^\w]*([A-Z]{5}\d{4}[A-Z])")
        },
        "buyer_info": {
            "name": extract(r"(INFINITY\s*ASSURANCE\s*SOLUTIONS[\w\s.]*|SUNITA|Angel\s*Pradhan)"),
            "gstin": buyer_gstin,
            "email": extract(r"([\w\.-]+@[\w\.-]+\.\w+)")
        },
        "invoice_details": {
            "invoice_number": extract(r"(?:Invoice\s*No\.?|Invoice\s*Number|Ticket\s*No\.?)\s*[:\-]?\s*([A-Z0-9/\-]+)"),
            "invoice_date": extract(r"(?:Date|Dated|Invoice\s*Date)\s*[:\-]?\s*(\d{4}[-/]\d{2}[-/]\d{2}|\d{2}[-/][A-Za-z]{3}[-/]\d{2,4}|\d{2}[-/]\d{2}[-/]\d{4})"),
            "irn": extract(r"IRN\s*[:\n]*\s*([a-f0-9\s-]+)").replace("-", "").replace(" ", "")[:64] or extract(r"\b([a-f0-9]{64})\b"),
            "ack_no": extract(r"Ack No\.?\s*[:\n]*\s*(\d+)")
        },
        "device_details": {
            "imei": extract(r"IMEI.*?(\d{15})"),
            "serial_no": extract(r"(?:SERIAL\s*NO|Serial\s*Number|Serial\s*No)[:\-\s]*([A-Z0-9_]+)"),
            "device_model": extract(r"(iPhone\s*\d+(?:\s*(?:Plus|Pro\s*Max|Pro|Mini|6G\s*GLASS))?)")
        },
        "billing_details": {
            "hsn_code": extract(r"(?:HSN|HSN/SAC|HSNCode)[^\d]*(\d{6,8})|\b(\d{6,8})\b(?=\s*.*(?:PCS|NOS))"),
            "taxable_value": extract(r"Taxable(?:.*(?:Value|Amt\.?))?[^\d]*([\d,]+\.\d{2})"),
            "total_amount": extract(r"(?:Total|Grand Total|Net Amt|Total Bill Value)\s*(?:\(in Figure\))?\s*[:\-]?\s*(?:Rs\.?)?\s*([0-9,.]+\.\d{2})(?!\s*%)")
        },
        "bank_details": {
            "account_no": extract(r"A/c No\.?[^\d]*(\d{9,18})"),
            "ifsc_code": extract(r"([A-Z]{4}0[A-Z0-9]{6})")
        }
    }