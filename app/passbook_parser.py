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

    # -------------------
    # 1. IFSC
    # -------------------
    match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', raw)
    if match:
        result["ifsc"] = match.group(0)

    # -------------------
    # 2. Bank name
    # -------------------
    banks = [
    "AIRTEL PAYMENTS BANK",
    "STATE BANK OF INDIA",
    "PUNJAB NATIONAL BANK",
    "HDFC BANK",
    "ICICI BANK",
    "AXIS BANK",
    "BANK OF INDIA",
    "CENTRAL BANK OF INDIA",
    "UNION BANK OF INDIA",
    "CANARA BANK",
    "INDIAN BANK",
    "KOTAK MAHINDRA BANK"
]

    for b in banks:
        if b in raw:
            result["bank_name"] = b.title()
            break

    # -------------------
    # 3. Account Number
    # -------------------
    acc_patterns = [
        r'ACCOUNT\s*NO\s*[:\-]?\s*(\d{9,18})',
        r'ACCOUNT\s*NUMBER\s*[:\-]?\s*(\d{9,18})',
        r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})'
    ]

    # Try inline format
    for pat in acc_patterns:
        match = re.search(pat, raw)
        if match:
            result["account_number"] = match.group(1)
            break

    # Fallback: split label/value
    if not result["account_number"]:
        for i, line in enumerate(lines):
            if "ACCOUNT NO" in line or "ACCOUNT NUMBER" in line:
                for j in range(i + 1, min(i + 6, len(lines))):
                    if re.fullmatch(r'\d{9,18}', lines[j]):
                        result["account_number"] = lines[j]
                        break
            if result["account_number"]:
                break

    # -------------------
    # 4. Branch
    # -------------------
    branch_match = re.search(r'BRANCH\s*[:\-]?\s*([A-Z\- ]{3,})', raw)
    if branch_match:
        result["branch"] = branch_match.group(1).strip().title()

    # -------------------
    # 5. CIF / Customer ID
    # -------------------
    cif_match = re.search(
        r'(CIF\s*(NO|NUMBER)?\.?|CUSTOMER\s*ID|CUST\.?\s*RELN\.?\s*NO\.?)\s*[:\-]?\s*(\d{6,20})',
        raw
    )

    if cif_match:
        cif_value = cif_match.group(3)
        result["cif_number"] = cif_value
        result["customer_id"] = cif_value

    # -------------------
    # 6. Account Holder Name
    # -------------------

    # Structured format:
    # Account Holder Name
    # Mukesh
    # Kumar
    for i, line in enumerate(lines):
        if "ACCOUNT HOLDER NAME" in line:
            name_parts = []

            if i + 1 < len(lines) and lines[i + 1].replace(" ", "").isalpha():
                name_parts.append(lines[i + 1].title())

            if i + 2 < len(lines) and lines[i + 2].replace(" ", "").isalpha():
                name_parts.append(lines[i + 2].title())

            full_name = " ".join(name_parts).strip()
            if len(full_name) > 3:
                result["account_holder_name"] = full_name
                break

    # Fallback logic
    if not result["account_holder_name"]:
        skip_words = [
            "BANK", "BRANCH", "ADDRESS", "IFSC", "MICR", "STATEMENT",
            "ACCOUNT", "PERIOD", "DATE", "BALANCE", "DEPOSIT",
            "TRANSACTION", "SUMMARY", "DETAILS"
        ]

        for line in lines:
            clean = line.strip()

            if (
                clean.isupper()
                and 1 <= len(clean.split()) <= 4
                and len(clean) > 4
                and not any(w in clean for w in skip_words)
                and clean.replace(" ", "").isalpha()
            ):
                result["account_holder_name"] = clean.title()
                break

    # -------------------
    # 7. Email
    # -------------------
    email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', raw)
    if email_match:
        result["email"] = email_match.group(0).lower()

    # -------------------
    # 8. Mobile
    # -------------------
    mobile_match = re.search(r'\b[6-9]\d{9}\b', raw)
    if mobile_match:
        result["mobile"] = mobile_match.group(0)

    # -------------------
    # 9. MICR
    # -------------------
    micr_match = re.search(r'MICR\s*CODE\s*[:\-]?\s*(\d{9})', raw)
    if micr_match:
        result["micr"] = micr_match.group(1)

    # -------------------
    # 10. Address
    # -------------------
    if result["account_holder_name"]:
        try:
            name_index = lines.index(result["account_holder_name"].upper())
            addr_lines = lines[name_index + 1:name_index + 5]
            address = " ".join(addr_lines)
            if len(address) > 10:
                result["address"] = address.title()
        except:
            pass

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
