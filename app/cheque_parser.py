import re


def extract_ifsc(text: str):
    match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', text.upper())
    return match.group(0) if match else None

def extract_account_number(text: str):
    if not text:
        return None

    raw = text.upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    # -----------------------------
    # 1. Strong anchored detection
    # -----------------------------
    anchor_regex = re.compile(
        r'(A\s*[\/\\|-]?\s*C|ACCOUNT|A\/C\.?\s*NO\.?)',
        re.IGNORECASE
    )

    for line in lines:
        if anchor_regex.search(line):
            nums = re.findall(r'\b\d{9,18}\b', line)
            if nums:
                return max(nums, key=len)

    # -----------------------------
    # 2. Prefer standalone numeric lines
    # -----------------------------
    standalone = [
        l for l in lines
        if re.fullmatch(r'\d{9,18}', l)  # only digits, full line
    ]

    if standalone:
        # choose the longest standalone number
        return max(standalone, key=len)

    # -----------------------------
    # 3. Fallback: global clean scan
    # -----------------------------
    candidates = re.findall(r'\b\d{9,18}\b', raw)

    clean = []
    for num in candidates:
        # reject if part of MICR style line (near :)
        if f":{num}" in raw or f"{num}:" in raw:
            continue

        # reject too short (cheque numbers)
        if len(num) == 6:
            continue

        clean.append(num)

    if not clean:
        return None

    # Prefer realistic account length
    preferred = [n for n in clean if 10 <= len(n) <= 16]
    if preferred:
        return max(preferred, key=len)

    return max(clean, key=len)

def parse_cheque(ocr_lines):
    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    result = {
        "bank_name": None,
        "branch": None,
        "account_number": None,
        "ifsc": None,
        "cheque_number": None,
        "account_holder_name": None,
        "raw_text": texts
    }

    # 1. IFSC
    result["ifsc"] = extract_ifsc(raw)

    # 2. Bank name via IFSC prefix
    bank_map = {
        "IDIB": "Indian Bank / Allahabad",
        "SBIN": "State Bank of India",
        "PUNB": "Punjab National Bank",
        "ICIC": "ICICI Bank",
        "HDFC": "HDFC Bank",
        "BARB": "Bank of Baroda",
        "BKID": "Bank of India",
        "CBIN": "Central Bank of India"
    }

    if result["ifsc"]:
        prefix = result["ifsc"][:4]
        result["bank_name"] = bank_map.get(prefix)

    # 3. Account number
    result["account_number"] = extract_account_number(raw)

    # 4. Branch
    branch_pattern = re.compile(
        r'(?:BRANCH|BR|BAZAR)[:\s\-]*([A-Z\s,]+?)(?=\s\d{6}|\sIFSC|\sIFS|$)'
    )
    branch_match = branch_pattern.search(raw)
    if branch_match:
        result["branch"] = branch_match.group(1).strip()

    # 5. Cheque number (from bottom lines)
    bottom_lines = " ".join(lines[-2:])
    cheque_match = re.search(r'\b(\d{6})\b', bottom_lines)
    if cheque_match:
        potential = cheque_match.group(1)
        if f"P.O. {potential}" not in raw:
            result["cheque_number"] = potential

    # 6. Account holder name (bottom-up near SIGN)
    sign_index = next((i for i, l in enumerate(lines) if re.search(r'SIGN|AUTH', l)), -1)

    noise = re.compile(r'SECURITY|PRINTERS|CTS|PAYABLE|BRANCH|DATE|RUPEES|AMOUNT|BEARER')

    if sign_index > 0:
        for i in range(1, 4):
            idx = sign_index - i
            if idx < 0:
                break
            candidate = re.sub(r'[^A-Z\s]', '', lines[idx]).strip()

            if (
                len(candidate) > 3
                and not noise.search(candidate)
                and len(candidate.split()) >= 2
            ):
                result["account_holder_name"] = candidate.title()
                break

    return result
