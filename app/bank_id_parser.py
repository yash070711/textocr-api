import re


# -------------------------
# 🧹 CLEAN LINES
# -------------------------
def clean_lines(lines):
    cleaned = []

    for l in lines:
        l = l.upper().strip()

        # Remove junk chars but keep useful symbols
        l = re.sub(r"[^\w\s:/.\-]", " ", l)
        l = re.sub(r"\s+", " ", l)

        if l and len(l) > 1:
            cleaned.append(l)

    return cleaned


# -------------------------
# 🔍 FIND VALUE GENERIC
# -------------------------
def find_value(label_patterns, lines, max_offset=3):

    for i, line in enumerate(lines):

        for pat in label_patterns:

            # SAME LINE
            m = re.search(rf"{pat}\s*[:\-]?\s*(.+)", line)
            if m and len(m.group(1)) > 1:
                return m.group(1).strip()

            # NEXT LINES
            if re.search(pat, line):
                for j in range(1, max_offset + 1):
                    if i + j < len(lines):
                        val = lines[i + j].strip()
                        if len(val) > 2 and not re.search(pat, val):
                            return val

    return None


# -------------------------
# 🏦 MAIN PARSER
# -------------------------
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
    if "SBI" in full_text or "STATE BANK OF INDIA" in full_text:
        result["bank_name"] = "STATE BANK OF INDIA"

    # -------------------------
    # 👤 NAME (FIRST + LAST)
    # -------------------------
    first = None
    last = None

    for i, line in enumerate(lines):

        if line == "FIRST" and i + 1 < len(lines):
            first = lines[i + 1]

        if line == "LAST" and i + 1 < len(lines):
            last = lines[i + 1]

    if first or last:
        result["customer_name"] = f"{first or ''} {last or ''}".strip()

    # -------------------------
    # 👨‍👩‍👧 FATHER/SPOUSE
    # -------------------------
    for line in lines:
        if re.search(r"\b(S/O|W/O|D/O|FATHER|HUSBAND)\b", line):
            result["father_spouse_name"] = line
            break

    # -------------------------
    # 💳 ACCOUNT NUMBER (STRICT)
    # -------------------------
    account_number = None

    for i, line in enumerate(lines):
        if "ACCOUNT" in line:

            # Look next lines for digits
            for j in range(1, 4):
                if i + j < len(lines):
                    m = re.search(r"\d{9,18}", lines[i + j])
                    if m:
                        account_number = m.group(0)
                        break

    result["account_number"] = account_number

    # -------------------------
    # 🆔 CIF NUMBER (STRICT)
    # -------------------------
    for i, line in enumerate(lines):
        if "CIF" in line:

            for j in range(1, 4):
                if i + j < len(lines):
                    m = re.search(r"\d{6,15}", lines[i + j])
                    if m:
                        result["cif_number"] = m.group(0)
                        break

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
    # 🏠 ADDRESS
    # -------------------------
    addr_lines = []
    capture = False

    for line in lines:

        if "ADDRESS" in line:
            capture = True
            continue

        if capture:
            if re.search(r"PIN|DIST|IFSC|MOBILE", line):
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
    # 🧑‍💼 KO NAME
    # -------------------------
    result["ko_name"] = find_value(
        [r"KO\s*NAME", r"BC\s*NAME"],
        lines
    )

    # -------------------------
    # 📍 KO LOCATION
    # -------------------------
    result["ko_location"] = find_value(
        [r"KO\s*LOCATION", r"BC\s*LOCATION"],
        lines
    )

    return {
        "raw_text": raw_text,
        "parsed_data": result,
    }
