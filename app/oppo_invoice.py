import re


# -----------------------
# CLEAN TEXT
# -----------------------
def clean_text(text: str) -> str:
    text = text.replace(",", "")
    text = text.replace("|", " ")
    text = re.sub(r"\n+", "\n", text)
    return text.upper()


# -----------------------
# 🔥 EXTRACT TABLE ROWS
# -----------------------
def extract_items(text: str):
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    items = []

    i = 0
    sl_no = 0

    while i < len(lines):

        line = lines[i]

        # Stop at total
        if line.startswith("TOTAL"):
            break

        # detect HSN row (key anchor)
        hsn_match = re.search(r"\b\d{6,8}\b", line)

        if hsn_match:

            hsn = hsn_match.group()

            # look forward for numeric values
            combined = " ".join(lines[i:i+3])

            # quantity
            qty_match = re.search(r"\b(\d+)\s*(UOM|NOS|PCS)\b", combined)

            # amounts
            amounts = re.findall(r"\d+\.\d{2}", combined)

            # description = previous line(s)
            description = lines[i-1] if i > 0 else "UNKNOWN ITEM"

            if len(description) < 3 and i > 1:
                description = lines[i-2]

            if qty_match and amounts:

                sl_no += 1

                items.append({
                    "slNo": sl_no,
                    "description": description.strip(),
                    "hsnSac": hsn,
                    "quantity": float(qty_match.group(1)),
                    "unit": qty_match.group(2),
                    "rate": float(amounts[0]),
                    "amount": float(amounts[-1])
                })

        i += 1

    return items


# -----------------------
# 🔥 TOTALS EXTRACTION
# -----------------------
def extract_totals(text: str):

    def get(pattern):
        m = re.search(pattern, text)
        return float(m.group(1)) if m else 0

    return {
        "taxableValue": get(r"TOTAL TAXABLE VALUE[:\s]*([\d.]+)"),
        "cgst": get(r"CGST TAX AMOUNT[:\s]*([\d.]+)"),
        "sgst": get(r"SGST TAX AMOUNT[:\s]*([\d.]+)"),
        "totalPayable": get(r"TOTAL PAYABLE BY CUSTOMER[:\s]*([\d.]+)"),
        "grandTotal": get(r"GRAND TOTAL.*?([\d.]+)")
    }


# -----------------------
# 🔥 EXTRA FIELDS
# -----------------------
def extract_extra(text: str):

    def safe(p):
        m = re.search(p, text)
        if not m:
            return None
        # Return group(1) if a capture group exists, else group(0)
        return m.group(1).strip() if m.lastindex and m.lastindex >= 1 else m.group(0).strip()

    return {
        "invoiceNumber": safe(r"INVOICE NO\.?\s*[:\-]?\s*([A-Z0-9]+)"),
        "invoiceDate": safe(r"DATE\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})"),
        "imei": safe(r"\b(\d{15})\b"),                          # ✅ added capture group
        "model": safe(r"OPPO\s+([A-Z0-9\s\(\)\+\-]+)")         # ✅ added capture group
    }


# -----------------------
# 🔥 MAIN FUNCTION
# -----------------------
def parse_oppo_invoice(text: str):

    if isinstance(text, list):
        text = "\n".join([str(x) for x in text])

    text = clean_text(text)

    if "INVOICE" not in text:
        return {"detected": False, "reason": "Not invoice"}

    items = extract_items(text)
    totals = extract_totals(text)
    extra = extract_extra(text)

    if not items:
        return {
            "detected": False,
            "reason": "Items not found",
            "preview": text[:300]
        }

    return {
        "detected": True,
        "invoiceNumber": extra["invoiceNumber"],
        "invoiceDate": extra["invoiceDate"],
        "device": {
            "model": extra["model"],
            "imei": extra["imei"]
        },
        "items": items,
        "summary": {
            "taxableValue": totals["taxableValue"],
            "cgst": totals["cgst"],
            "sgst": totals["sgst"],
            "totalPayable": totals["totalPayable"],
            "grandTotal": totals["grandTotal"]
        }
    }