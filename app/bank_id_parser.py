import re


def clean_lines(lines):
    cleaned = []
    for l in lines:
        l = l.upper().strip()
        l = re.sub(r"[^\w\s:/.-]", " ", l)
        l = re.sub(r"\s+", " ", l)
        if l:
            cleaned.append(l)
    return cleaned


def find_inline(label, lines):
    for line in lines:
        m = re.search(rf"{label}\s*[:\-]\s*(.+)", line)
        if m:
            return m.group(1).strip()
    return None


def find_after(label_patterns, lines, max_offset=2):
    for i, line in enumerate(lines):
        for pat in label_patterns:
            if re.search(pat, line):
                for j in range(1, max_offset + 1):
                    if i + j < len(lines):
                        return lines[i + j].strip()
    return None


def parse_bank_id(ocr_lines):
    lines = clean_lines(ocr_lines)

    # 👇 RAW TEXT (LINE-PRESERVED)
    raw_text = "\n".join(lines)

    text = " ".join(lines)

    result = {
        "bank_name": None,
        "customer_name": None,
        "father_spouse_name": None,
        "account_number": None,
        "cif_number": None,
        "ifsc_code": None,
        "uid_number": None,
        "address": None,
        "district": None,
        "pincode": None,
        "ko_name": None,
        "ko_location": None,
    }

    # -------------------
    # BANK DETECTION
    # -------------------
    if "STATE BANK OF INDIA" in text or "SBI" in text:
        result["bank_name"] = "STATE BANK OF INDIA"
    elif "UNION BANK" in text:
        result["bank_name"] = "UNION BANK OF INDIA"
    elif "CENTRAL BANK OF INDIA" in text:
        result["bank_name"] = "CENTRAL BANK OF INDIA"

    # -------------------
    # NAME
    # -------------------
    result["customer_name"] = (
        find_inline("NAME", lines)
        or find_after([r"FIRST\s*NAME"], lines)
    )

    # -------------------
    # FATHER / SPOUSE
    # -------------------
    for line in lines:
        if re.search(r"\b(S/O|W/O|D/O)\b", line):
            result["father_spouse_name"] = line
            break

    # -------------------
    # ACCOUNT NUMBER
    # -------------------
    result["account_number"] = (
        find_inline("ACCOUNT\s*NUMBER", lines)
        or find_after([r"ACCOUNT\s*NUMBER"], lines)
    )

    # -------------------
    # CIF (SBI)
    # -------------------
    result["cif_number"] = find_after([r"CIF\s*NUMBER"], lines)

    # -------------------
    # IFSC
    # -------------------
    ifsc = (
        find_inline("IFSC\s*CODE", lines)
        or find_after([r"IFSC\s*CODE"], lines)
    )
    if ifsc:
        m = re.search(r"[A-Z]{4}0[0-9]{6}", ifsc)
        if m:
            result["ifsc_code"] = m.group(0)

    # -------------------
    # UID (Union Bank)
    # -------------------
    uid = find_inline("UID\s*NO", lines)
    if uid:
        result["uid_number"] = uid

    # -------------------
    # ADDRESS BLOCK
    # -------------------
    addr = []
    started = False

    for line in lines:
        if re.search(r"\b(S/O|W/O|D/O)\b", line):
            started = True
            continue

        if started:
            if "DIST" in line or "PIN" in line:
                break
            addr.append(line)

    if addr:
        result["address"] = " ".join(addr)

    # -------------------
    # DISTRICT & PIN
    # -------------------
    for line in lines:
        m = re.search(r"DIST[:\-]?\s*([A-Z\s]+)", line)
        if m:
            result["district"] = m.group(1).strip()

        m2 = re.search(r"\b([0-9]{6})\b", line)
        if m2:
            result["pincode"] = m2.group(1)

    # -------------------
    # BC / KO DETAILS
    # -------------------
    result["ko_name"] = (
        find_inline("BC\s*NAME", lines)
        or find_inline("KO\s*NAME", lines)
    )

    result["ko_location"] = (
        find_inline("BC\s*LOCATION", lines)
        or find_inline("KO\s*LOCATION", lines)
    )

    # ✅ RETURN BOTH
    return {
        "raw_text": raw_text,
        "parsed_data": result,
    }
