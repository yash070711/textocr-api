import re
from app.pdf_utils import extract_pdf_text_lines


def parse_passbook(ocr_lines=None, file_url=None):

    # =====================================================
    # ✅ PDF → pdfplumber
    # =====================================================
    if file_url and file_url.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(file_url)

        if pdf_lines:
            ocr_lines = pdf_lines
        else:
            print("⚠️ pdfplumber found no text, using OCR fallback")

    if not ocr_lines:
        raise ValueError("No OCR lines provided")

    # =====================================================
    # TEXT PREP
    # =====================================================
    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    result = {
        "bank_name": None,
        "branch": None,
        "account_number": None,
        "ifsc": None,
        "account_holder_name": None,
        "cif_number": None,
        "customer_id": None,
        "email": None,
        "mobile": None,
        "micr": None,
        "address": None,
        "raw_text": texts
    }

    # =====================================================
    # 1. IFSC
    # =====================================================
    normalized_raw = re.sub(
        r'\b([A-Z]{4})O([A-Z0-9]{6})\b',
        r'\g<1>0\g<2>',
        raw
    )

    m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', normalized_raw)
    if m:
        result["ifsc"] = m.group(0)

    # =====================================================
    # 2. Bank name
    # =====================================================
    banks = [
        "KOTAK MAHINDRA BANK",
        "HDFC BANK",
        "ICICI BANK",
        "STATE BANK OF INDIA",
        "AXIS BANK",
        "INDUSIND BANK",
        "INDIAN OVERSEAS BANK"
    ]

    for b in banks:
        if b in raw:
            result["bank_name"] = b.title()
            break

    # =====================================================
    # 3. Account Number
    # =====================================================

    acc_patterns = [
        r'ACCOUNT\s*(NO|NUMBER)\s*[:\-]?\s*(\d{9,18})',
        r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})',
        r'ACCOUNT\s*#\s*(\d{9,18})',
        r'ACC(?:OUNT)?\s*NO\.?\s*(\d{9,18})'
    ]

    # SAME LINE
    for pat in acc_patterns:
        m = re.search(pat, raw)
        if m:
            result["account_number"] = m.group(m.lastindex)
            break

    # FALLBACK 1
    if not result["account_number"]:
        for i, line in enumerate(lines):
            if "ACCOUNT" in line and i + 1 < len(lines):
                m = re.search(r'\d{9,18}', lines[i + 1])
                if m:
                    result["account_number"] = m.group(0)
                    break

    # EXTRA FALLBACK
    if not result["account_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(A\/C|ACCOUNT).*NO', line, re.I):
                for j in range(1, 3):
                    if i + j < len(lines):
                        candidate = lines[i + j].replace(":", "").strip()
                        m = re.search(r'\d{9,18}', candidate)
                        if m:
                            result["account_number"] = m.group(0)
                            break

    # ✅ STRICT LABEL-BASED FIX
    if not result["account_number"]:
        for i, line in enumerate(lines):

            if re.search(r'ACCOUNT\s*NO', line, re.I):

                # same line
                m = re.search(r'\d{10,18}', line)
                if m:
                    result["account_number"] = m.group(0)
                    break

                # next line
                if i+1 < len(lines):
                    m = re.search(r'\d{10,18}', lines[i+1])
                    if m:
                        result["account_number"] = m.group(0)
                        break

                # next 2 lines
                if i+2 < len(lines):
                    m = re.search(r'\d{10,18}', lines[i+2])
                    if m:
                        result["account_number"] = m.group(0)
                        break

    # =====================================================
    # 4. Branch
    # =====================================================
    m = re.search(r'BRANCH\s*[:\-]?\s*([A-Z\- ]+)', raw)
    if m:
        result["branch"] = m.group(1).title().strip()

    # LABEL-BASED BRANCH FIX
    if not result["branch"]:
        for i, line in enumerate(lines):
            if "BRANCH ADDRESS" in line.upper():
                if i+1 < len(lines):
                    result["branch"] = lines[i+1].title()
                break

    # =====================================================
    # 5. CIF
    # =====================================================
    m = re.search(r'(CUSTOMER\s*ID|CIF)\s*[:\-]?\s*(\d{6,20})', raw)
    if m:
        result["cif_number"] = m.group(2)
        result["customer_id"] = m.group(2)

    # =====================================================
    # 6. Account Holder Name
    # =====================================================
    for line in lines[:12]:
        if re.fullmatch(r'[A-Z][A-Z\s\.]{5,}', line):
            if not any(x in line for x in [
                "BANK","STATEMENT","ADDRESS",
                "BRANCH","IFSC","MICR"
            ]):
                result["account_holder_name"] = line.title()
                break

    # LABEL-BASED NAME FIX
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):

            if re.search(r'ACCOUNT\s*HOLDER\s*NAME', line, re.I):

                parts = re.split(r':', line)
                if len(parts) > 1 and parts[1].strip():
                    result["account_holder_name"] = parts[1].title().strip()
                    break

                if i+1 < len(lines):
                    name = lines[i+1].strip()
                    if not re.search(r'\d', name):
                        result["account_holder_name"] = name.title()
                        break

    # =====================================================
    # 7. Email
    # =====================================================
    m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', raw)
    if m:
        result["email"] = m.group(0).lower()

    # =====================================================
    # 8. Mobile
    # =====================================================
    m = re.search(r'\b[6-9]\d{9}\b', raw)
    if m:
        result["mobile"] = m.group(0)

    # =====================================================
    # 9. MICR
    # =====================================================
    m = re.search(r'MICR.*?(\d{9})', raw)
    if m:
        result["micr"] = m.group(1)

    # =====================================================
    # 10. Address
    # =====================================================
    addr = []
    capture = False

    for line in lines:
        if "ADDRESS OF CUSTOMER" in line.upper() or "ADDRESS" in line.upper():
            capture = True
            continue

        if capture:
            if any(x in line for x in [
                "PHONE","MICR","IFSC","ACCOUNT","BRANCH CODE"
            ]):
                break
            addr.append(line)

    if addr:
        result["address"] = " ".join(addr).title()

    return result
