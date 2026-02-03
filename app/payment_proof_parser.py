import re

def parse_payment_proof(ocr_lines):

    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()

    result = {
        "document_type": "PAYMENT_PROOF",
        "payment_status": "SUCCESS" if "SUCCESS" in raw else None,
        "transaction_type": "UPI",

        "reference_number": None,
        "transaction_date": None,
        "transaction_time": None,

        "payee_name": None,
        "payee_upi_id": None,

        "payer_account": None,
        "payer_upi_id": None,

        "amount": None,
        "currency": "INR",

        "remarks": None,
        "raw_text": texts
    }

    # ------------------ Reference
    m = re.search(r'REFERENCE\s*NUMBER\s*[:\-]?\s*(\d{10,20})', raw)
    if m:
        result["reference_number"] = m.group(1)

    # ------------------ Date / Time
    m = re.search(
        r'(\d{1,2}\s+[A-Z]+\s+\d{4})\s+AT\s+(\d{1,2}:\d{2}\s*[AP]M)',
        raw
    )
    if m:
        result["transaction_date"] = m.group(1).title()
        result["transaction_time"] = m.group(2)

    # ------------------ Amount (LABEL + SYMBOL)
    m = re.search(r'₹\s*([\d,]+(?:\.\d+)?)', raw)

    if m:
        amt = m.group(1)
        amt = amt.replace(",", "").strip()
        result["amount"] = float(amt)

    else:
        for i, line in enumerate(texts):

            if line.strip().upper() == "AMOUNT" and i + 1 < len(texts):

                nxt = texts[i + 1]
                nxt = nxt.replace("₹", "").replace(",", "").strip()

                m2 = re.search(r'\d+(?:\.\d+)?', nxt)

                if m2:
                    result["amount"] = float(m2.group())
                    break

    # ------------------ Payee UPI ID
    for i, line in enumerate(texts):

        if line.strip().upper() == "TO UPI ID":
            if i + 1 < len(texts):
                m = re.search(r'[a-z0-9.\-_]+@[a-z]{3,}', texts[i + 1].lower())
                if m:
                    result["payee_upi_id"] = m.group()
                    break

        if "TO UPI ID" in line.upper():
            m = re.search(r'[a-z0-9.\-_]+@[a-z]{3,}', line.lower())
            if m:
                result["payee_upi_id"] = m.group()
                break

    # ------------------ Payer UPI ID
    for i, line in enumerate(texts):

        if line.strip().upper() == "FROM UPI ID" and i + 1 < len(texts):
            m = re.search(r'[a-z0-9.\-_]+@[a-z]{3,}', texts[i + 1].lower())
            if m:
                result["payer_upi_id"] = m.group()
                break

    # ------------------ Account mask
    m = re.search(r'X{4,}\d{2,4}', raw)
    if m:
        result["payer_account"] = m.group(0)

    # ------------------ Payee Name
    for i, line in enumerate(texts):

        if line.strip().upper() == "TO" and i + 1 < len(texts):
            nxt = texts[i + 1].strip()

            if nxt and "UPI" not in nxt.upper() and not re.search(r'@', nxt):
                result["payee_name"] = nxt.title()
                break

    # Fallback
    if not result["payee_name"]:
        for line in texts:
            if line.isupper() and ("PRIVATE" in line or "LIMITED" in line):
                result["payee_name"] = line.title()
                break

    # ------------------ Remarks
    for i, line in enumerate(texts):

        if line.strip().upper() == "REMARKS" and i + 1 < len(texts):
            result["remarks"] = texts[i + 1].title()
            break

    return result
