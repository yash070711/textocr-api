import re

def parse_passbook(ocr_lines):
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
    # 1. IFSC (OCR-safe + same-line + fallback)
    # =====================================================

    # Fix OCR mistake: O → 0 only for IFSC-like pattern
    normalized_raw = re.sub(
        r'\b([A-Z]{4})O([A-Z0-9]{6})\b',
        r'\g<1>0\g<2>',
        raw
    )

    # Same-line IFSC: "IFSC : IDFB0080253"
    m = re.search(r'IFSC\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})', normalized_raw)
    if m:
        result["ifsc"] = m.group(1)

    # Generic fallback
    if not result["ifsc"]:
        m = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', normalized_raw)
        if m:
            result["ifsc"] = m.group(0)

    # Next-line fallback
    if not result["ifsc"]:
        for i, line in enumerate(lines):
            if "IFSC" in line and i + 1 < len(lines):
                candidate = lines[i + 1].replace("O", "0")
                m = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', candidate)
                if m:
                    result["ifsc"] = m.group(0)
                    break

    # =====================================================
    # 2. Bank name
    # =====================================================
    banks = [
        "AIRTEL PAYMENTS BANK", "STATE BANK OF INDIA", "PUNJAB NATIONAL BANK",
        "HDFC BANK", "ICICI BANK", "AXIS BANK", "BANK OF INDIA",
        "CENTRAL BANK OF INDIA", "UNION BANK OF INDIA", "CANARA BANK",
        "INDIAN BANK", "KOTAK MAHINDRA BANK", "YES BANK",
        "IDFC FIRST BANK", "INDUSIND BANK", "FEDERAL BANK",
        "RBL BANK", "TAMILNAD MERCANTILE BANK", "UCO BANK",
        "BANK OF BARODA", "BANK OF MAHARASHTRA",
        "JAMMU AND KASHMIR BANK", "SOUTH INDIAN BANK"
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
    r'ACCOUNT\s*#\s*(\d{9,18})',          # ✅ Kotak style
    r'ACC(?:OUNT)?\s*NO\.?\s*(\d{9,18})'  # ✅ OCR variations
]

    for pat in acc_patterns:
        m = re.search(pat, raw)
        if m:
            result["account_number"] = m.group(m.lastindex)
        break

# 🔁 Fallback: label on one line, number on next
    if not result["account_number"]:
        for i, line in enumerate(lines):
            if "ACCOUNT" in line and ("NO" in line or "#" in line):
                if i + 1 < len(lines) and re.fullmatch(r'\d{9,18}', lines[i + 1]):
                 result["account_number"] = lines[i + 1]
                break

    # =====================================================
    # 4. Branch
    # =====================================================
    branch_patterns = [
        r'ACCOUNT\s*BRANCH\s*[:\-]?\s*([A-Z ]{3,})',
        r'BRANCH\s*NAME\s*[:\-]?\s*([A-Z ]{3,})'
    ]

    for pat in branch_patterns:
        m = re.search(pat, raw)
        if m:
            result["branch"] = m.group(1).title().strip()
            break

    # =====================================================
    # 5. CIF / Customer ID
    # =====================================================
    cif_match = re.search(
        r'(CUSTOMER\s*ID|CIF)\s*[:\-]?\s*(\d{6,20})',
        raw
    )
    if cif_match:
        result["cif_number"] = cif_match.group(2)
        result["customer_id"] = cif_match.group(2)

   # =====================================================
    # 6. Account Holder Name
    # =====================================================

    # Case 1: CUSTOMER NAME : Mr. Xxxx Yyyy
    m = re.search(
        r'CUSTOMER\s*NAME\s*[:\-]?\s*([A-Z.\s]{5,})',
        raw
    )
    if m:
        result["account_holder_name"] = m.group(1).title().strip()

    # Case 2: ACCOUNT HOLDER NAME (next line)
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            if "ACCOUNT HOLDER NAME" in line and i + 1 < len(lines):
                name = lines[i + 1].strip()
                if re.fullmatch(r'[A-Z.\s]{5,}', name):
                    result["account_holder_name"] = name.title()
                    break

    # Case 3: Name before CRN / ACCOUNT (Kotak / HDFC PDFs)
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            if (
                re.fullmatch(r'[A-Z][A-Z\s\.]{4,}', line)
                and i + 1 < len(lines)
                and ("CRN" in lines[i + 1] or "ACCOUNT" in lines[i + 1])
            ):
                result["account_holder_name"] = line.title().strip()
                break
    if not result["account_holder_name"]:
     for i, line in enumerate(lines):
        if "ACCOUNT NAME" in line and i + 1 < len(lines):
            name = lines[i + 1].strip()

            # Remove Mr./Mrs./Ms. safely
            name = re.sub(r'^(MR|MRS|MS)\.?\s+', '', name)

            if re.fullmatch(r'[A-Z][A-Z\s\.]{4,}', name.upper()):
                result["account_holder_name"] = name.title().strip()
                break        
    # =====================================================
    # 7. Email
    # =====================================================
    email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', raw)
    if email_match:
        result["email"] = email_match.group(0).lower()

    # =====================================================
    # 8. Mobile
    # =====================================================
    mobile_match = re.search(r'\b[6-9]\d{9}\b', raw)
    if mobile_match:
        result["mobile"] = mobile_match.group(0)

    # =====================================================
    # 9. MICR
    # =====================================================
    micr_match = re.search(r'MICR\s*[:\-]?\s*(\d{9})', raw)
    if micr_match:
        result["micr"] = micr_match.group(1)

    # =====================================================
    # 10. Address
    # =====================================================
    addr_match = re.search(
        r'(BRANCHADDRESS|COMMUNICATION\s*ADDRESS)\s*[:\-]?\s*([A-Z0-9 ,\-]{10,})',
        raw
    )
    if addr_match:
        result["address"] = addr_match.group(2).title().strip()

    return result


# def parse_passbook(ocr_lines):
#     texts = [x["text"] for x in ocr_lines if x.get("text")]
#     raw = "\n".join(texts).upper()
#     lines = [l.strip() for l in raw.split("\n") if l.strip()]

#     result = {
#         "bank_name": None,
#         "branch": None,
#         "account_number": None,
#         "ifsc": None,
#         "account_holder_name": None,
#         "cif_number": None,
#         "raw_text": texts
#     }

#     # -------------------
#     # 1. IFSC
#     # -------------------
#     match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', raw)
#     if match:
#         result["ifsc"] = match.group(0)

#     # -------------------
#     # 2. Bank name
#     # -------------------
#     banks = [
#         "STATE BANK OF INDIA",
#         "PUNJAB NATIONAL BANK",
#         "HDFC BANK",
#         "ICICI BANK",
#         "AXIS BANK",
#         "BANK OF INDIA",
#         "CENTRAL BANK OF INDIA",
#         "UNION BANK OF INDIA",
#         "CANARA BANK",
#         "INDIAN BANK",
#         "KOTAK MAHINDRA BANK"
#     ]

#     for b in banks:
#         if b in raw:
#             result["bank_name"] = b.title()
#             break

#     # -------------------
#     # 3. Account Number (STRICT, no global fallback)
#     # -------------------
#     acc_patterns = [
#         r'ACCOUNT\s*NO\s*[:\-]?\s*(\d{9,18})',
#         r'ACCOUNT\s*NUMBER\s*[:\-]?\s*(\d{9,18})',
#         r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})'
#     ]

#     for pat in acc_patterns:
#         match = re.search(pat, raw)
#         if match:
#             result["account_number"] = match.group(1)
#             break

#     # -------------------
#     # 4. Branch
#     # -------------------
#     branch_match = re.search(
#         r'BRANCH\s*[:\-]?\s*([A-Z\- ]{3,})',
#         raw
#     )
#     if branch_match:
#         result["branch"] = branch_match.group(1).strip().title()

#     # -------------------
#     # 5. CIF
#     # -------------------
#     cif_match = re.search(r'(CIF|CUSTOMER\s*ID|CUST\.RELN\.NO)\s*[:\-]?\s*(\d{6,12})', raw)
#     if cif_match:
#         result["cif_number"] = cif_match.group(2)

#     # -------------------
#     # 6. Account Holder Name (smart detection)
#     # -------------------
#     skip_words = [
#         "BANK", "BRANCH", "ADDRESS", "IFSC", "MICR", "STATEMENT",
#         "ACCOUNT", "PERIOD", "DATE", "BALANCE", "DEPOSIT"
#     ]

#     for line in lines:
#         clean = line.strip()

#         if (
#             clean.isupper()
#             and 2 <= len(clean.split()) <= 5
#             and len(clean) > 8
#             and not any(w in clean for w in skip_words)
#         ):
#             result["account_holder_name"] = clean.title()
#             break

#     return result
