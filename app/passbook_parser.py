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
    # 3. Account Number (STRICT, no global fallback)
    # -------------------
    acc_patterns = [
        r'ACCOUNT\s*NO\s*[:\-]?\s*(\d{9,18})',
        r'ACCOUNT\s*NUMBER\s*[:\-]?\s*(\d{9,18})',
        r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})'
    ]

    for pat in acc_patterns:
        match = re.search(pat, raw)
        if match:
            result["account_number"] = match.group(1)
            break

    # -------------------
    # 4. Branch
    # -------------------
    branch_match = re.search(
        r'BRANCH\s*[:\-]?\s*([A-Z\- ]{3,})',
        raw
    )
    if branch_match:
        result["branch"] = branch_match.group(1).strip().title()

    # -------------------
    # 5. CIF
    # -------------------
    cif_match = re.search(r'(CIF|CUSTOMER\s*ID|CUST\.RELN\.NO)\s*[:\-]?\s*(\d{6,12})', raw)
    if cif_match:
        result["cif_number"] = cif_match.group(2)

    # -------------------
    # 6. Account Holder Name (smart detection)
    # -------------------
    skip_words = [
        "BANK", "BRANCH", "ADDRESS", "IFSC", "MICR", "STATEMENT",
        "ACCOUNT", "PERIOD", "DATE", "BALANCE", "DEPOSIT"
    ]

    for line in lines:
        clean = line.strip()

        if (
            clean.isupper()
            and 2 <= len(clean.split()) <= 5
            and len(clean) > 8
            and not any(w in clean for w in skip_words)
        ):
            result["account_holder_name"] = clean.title()
            break

    return result
