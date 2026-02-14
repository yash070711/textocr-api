import re


def clean_lines(lines):
    cleaned = []
    for l in lines:
        l = l.upper().strip()

        # Remove junk characters
        l = re.sub(r"[^\w\s:/.-]", " ", l)
        l = re.sub(r"\s+", " ", l)

        if l and len(l) > 2:
            cleaned.append(l)

    return cleaned


def find_value(label_patterns, lines, max_offset=3):
    """
    Find value after label (same line or next lines)
    """
    for i, line in enumerate(lines):

        for pat in label_patterns:

            # SAME LINE
            m = re.search(rf"{pat}\s*[:\-]?\s*(.+)", line)
            if m:
                return m.group(1).strip()

            # NEXT LINES
            if re.search(pat, line):
                for j in range(1, max_offset + 1):
                    if i + j < len(lines):
                        val = lines[i + j].strip()
                        if len(val) > 3:
                            return val
    return None


def parse_bank_id(ocr_lines):

    lines = clean_lines(ocr_lines)

    raw_text = "\n".join(lines)
    full_text = " ".join(lines)

    result = {
        "bank_name": None,
        "customer_name": None,
        "father_spouse_name": None,
        "account_number": None,
        "cif_number": None,
        "ifsc_code": None,
        "aadhaar": None,
        "mobile": None,
        "address": None,
        "district": None,
        "pincode": None,
        "ko_name": None,
        "ko_location": None,
    }

    # -------------------------
    # 🏦 BANK NAME
    # -------------------------
    banks = [
        "STATE BANK OF INDIA",
        "UNION BANK OF INDIA",
        "CENTRAL BANK OF INDIA",
        "BANK OF INDIA",
        "INDUSIND BANK",
        "HDFC BANK",
        "ICICI BANK",
    ]

    for b in banks:
        if b in full_text:
            result["bank_name"] = b
            break

    # -------------------------
    # 👤 CUSTOMER NAME
    # -------------------------
    name = find_value([r"\bNAME\b"], lines)

    if name and not re.search(r"BANK|BRANCH|IFSC", name):
        result["customer_name"] = name

    # -------------------------
    # 👨‍👩‍👧 FATHER / SPOUSE
    # -------------------------
    for line in lines:
        if re.search(r"\b(S/O|W/O|D/O|HUSBAND|FATHER)\b", line):
            result["father_spouse_name"] = line
            break

    # -------------------------
    # 💳 ACCOUNT NUMBER
    # -------------------------
    acc = find_value(
        [r"ACCOUNT\s*NUMBER", r"A/C\s*NO", r"ACCOUNT\s*NO"],
        lines
    )

    if acc:
        m = re.search(r"\d{9,18}", acc)
        if m:
            result["account_number"] = m.group(0)

    # Fallback global search
    if not result["account_number"]:
        m = re.search(r"\b\d{10,18}\b", full_text)
        if m:
            result["account_number"] = m.group(0)

    # -------------------------
    # 🆔 CIF
    # -------------------------
    cif = find_value([r"CIF"], lines)
    if cif:
        m = re.search(r"\d{6,15}", cif)
        if m:
            result["cif_number"] = m.group(0)

    # -------------------------
    # 🏦 IFSC
    # -------------------------
    m = re.search(r"[A-Z]{4}0\d{6}", full_text)
    if m:
        result["ifsc_code"] = m.group(0)

    # -------------------------
    # 🪪 AADHAAR
    # -------------------------
    m = re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", full_text)
    if m:
        result["aadhaar"] = m.group(0).replace(" ", "")

    # -------------------------
    # 📱 MOBILE
    # -------------------------
    m = re.search(r"\b[6-9]\d{9}\b", full_text)
    if m:
        result["mobile"] = m.group(0)

    # -------------------------
    # 🏠 ADDRESS BLOCK
    # -------------------------
    addr_lines = []
    capture = False

    for line in lines:

        if "ADDRESS" in line:
            capture = True
            continue

        if capture:
            if re.search(r"PIN|DIST|MOBILE|IFSC", line):
                break
            addr_lines.append(line)

    if addr_lines:
        result["address"] = " ".join(addr_lines)

    # -------------------------
    # 📍 DISTRICT
    # -------------------------
    for line in lines:
        m = re.search(r"DIST[:\-]?\s*([A-Z\s]+)", line)
        if m:
            result["district"] = m.group(1).strip()

    # -------------------------
    # 📮 PINCODE
    # -------------------------
    m = re.search(r"\b\d{6}\b", full_text)
    if m:
        result["pincode"] = m.group(0)

    # -------------------------
    # 🧑‍💼 KO / BC DETAILS
    # -------------------------
    result["ko_name"] = find_value(
        [r"BC\s*NAME", r"KO\s*NAME"],
        lines
    )

    result["ko_location"] = find_value(
        [r"BC\s*LOCATION", r"KO\s*LOCATION"],
        lines
    )

    return {
        "raw_text": raw_text,
        "parsed_data": result,
    }
