import re


def extract_ifsc(text: str):
    match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', text.upper())
    return match.group(0) if match else None


def extract_account_number(text: str):
    if not text:
        return None

    raw = text.upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    # ------------------------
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


def extract_micr_code(lines, raw_text):
    """
    Extract MICR code from cheque.
    MICR is typically in the last 3 lines and has format: number:number
    Example: "5832591021:0285001"
    """
    # Method 1: Look for pattern with colon (most common MICR format)
    # Pattern: 9-11 digits : 7-9 digits
    micr_pattern = r'\b(\d{9,11})\s*:\s*(\d{7,9})\b'
    match = re.search(micr_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"
    
    # Method 2: Look in last 3 lines specifically
    if len(lines) >= 3:
        bottom_text = " ".join(lines[-3:])
        match = re.search(micr_pattern, bottom_text)
        if match:
            return f"{match.group(1)}:{match.group(2)}"
    
    # Method 3: Look for quoted pattern (HDFC style)
    quoted_pattern = r'"(\d+)"\s*:\s*(\d+)'
    match = re.search(quoted_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"
    
    return None


def extract_cheque_number(lines, raw_text):
    """
    Extract cheque number from cheque.
    Priority order:
    1. From MICR line area (bottom 3 lines) - look for 6-9 digit numbers
    2. MICR code's first 6 digits
    3. Top right corner (6 digits)
    """
    
    # Method 1: Look in bottom 3 lines for cheque number
    # Cheque numbers are typically 6-9 digits
    if len(lines) >= 3:
        bottom_lines = lines[-3:]
        
        for line in bottom_lines:
            # Skip the MICR code line itself (has colon)
            if ':' in line:
                continue
            
            # Look for 6-9 digit numbers
            matches = re.findall(r'\b(\d{6,9})\b', line)
            for match in matches:
                # Skip if it looks like account number (too long)
                if len(match) >= 10:
                    continue
                # Skip if it's part of address/PIN
                if not re.search(rf'(PIN|P\.O\.)[:\s\-]*{match}', raw_text, re.IGNORECASE):
                    return match
    
    # Method 2: Extract from MICR line (first 6 digits of MICR code)
    # Pattern: quoted number at the bottom with : separator
    micr_pattern = r'"(\d{6})\d*"\s*:\s*\d+'
    micr_match = re.search(micr_pattern, raw_text)
    if micr_match:
        return micr_match.group(1)
    
    # Method 3: Look for number before colon in MICR
    # Sometimes cheque number is embedded in the first part
    micr_pattern2 = r'\b(\d{6})\d*\s*:\s*\d{7,9}\b'
    micr_match2 = re.search(micr_pattern2, raw_text)
    if micr_match2:
        return micr_match2.group(1)
    
    # Method 4: Look in top 5 lines for standalone 6-digit number
    text_lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
    
    for i in range(min(5, len(text_lines))):
        line = text_lines[i]
        
        # Skip address lines
        if any(word in line.upper() for word in ['RAIPUR', 'DELHI', 'MUMBAI', 'BANGALORE', 'CHENNAI', 
                                                   'KOLKATA', 'HYDERABAD', 'PUNE', 'AHMEDABAD', 'BELLARY',
                                                   'FLOOR', 'SECTOR', 'ROAD', 'STREET', 'NAGAR', 'COMPLEX']):
            continue
        
        # Find 6-digit numbers
        matches = re.findall(r'(?<!\d)(\d{6})(?!\d)', line)
        for match in matches:
            # Make sure it's not part of IFSC code or PIN
            if not re.search(rf'([A-Z]{{4}}0[A-Z0-9]*{match}|PIN.*{match})', line, re.IGNORECASE):
                return match
    
    return None


def parse_cheque(ocr_lines):
    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    result = {
        "bank_name": None,
        "branch": None,
        "account_number": None,
        "ifsc": None,
        "micr_code": None,
        "cheque_number": None,
        "account_holder_name": None,
        "raw_text": texts
    }

    # 1. IFSC
    result["ifsc"] = extract_ifsc(raw)

    # 2. Bank name via IFSC prefix
    bank_map = {
        "IDIB": "Indian Bank / Allahabad",
        "IBKL": "IDBI Bank",
        "SBIN": "State Bank of India",
        "PUNB": "Punjab National Bank",
        "ICIC": "ICICI Bank",
        "HDFC": "HDFC Bank",
        "BARB": "Bank of Baroda",
        "BKID": "Bank of India",
        "CBIN": "Central Bank of India",
        "UTIB": "Axis Bank",
        "KKBK": "Kotak Mahindra Bank",
        "UBIN": "Union Bank of India",
        "CNRB": "Canara Bank"
    }

    if result["ifsc"]:
        prefix = result["ifsc"][:4]
        result["bank_name"] = bank_map.get(prefix)

    # 3. Account number
    result["account_number"] = extract_account_number(raw)

    # 4. MICR code
    result["micr_code"] = extract_micr_code(lines, raw)

    # 5. Cheque number
    result["cheque_number"] = extract_cheque_number(lines, raw)

    # 6. Branch (IMPROVED - avoid picking up junk)
    branch_pattern = re.compile(
        r'(?:BRANCH|BR)[:\s\-]*([A-Z\s,]+?)(?=\s*\d{6}|\s*IFSC|\s*IFS|\s*PIN|$)',
        re.IGNORECASE
    )
    branch_match = branch_pattern.search(raw)
    if branch_match:
        branch = branch_match.group(1).strip()
        # Clean up branch name
        branch = re.sub(r'\s+', ' ', branch)
        # Remove junk phrases
        junk = ['PLEASE SIGN ABOVE', 'SIGN ABOVE', 'AUTHORISED', 'SIGNATURE']
        for j in junk:
            if j in branch.upper():
                branch = branch[:branch.upper().index(j)].strip()
        
        if len(branch) > 3 and not any(x in branch.upper() for x in ['SIGN', 'PLEASE']):
            result["branch"] = branch

    # 7. Account holder name (IMPROVED)
    # Look for lines that start with "FOR" or are near company identifiers
    for_pattern = re.compile(
        r'FOR\s+([A-Z][A-Z\s]+(?:PRIVATE|PUBLIC|LIMITED|LTD|LLP|PVT|COMPANY|CORP|CORPORATION|INC|BANK|TRUST|ASSOCIATION|SOCIETY|SERVICE|SERVICES|WORKS|ENTERPRISES|TRADERS|TRADING)(?:\s+(?:LIMITED|LTD|LLP|PVT|WORKS|NET\s+WORKS))*)',
        re.IGNORECASE
    )
    
    # Search in original texts (with proper case)
    original_text = "\n".join(texts)
    
    # First try FOR pattern
    for_match = for_pattern.search(original_text)
    if for_match:
        name = for_match.group(1).strip()
        name = re.sub(r'\s+', ' ', name)
        stop_words = ['PAYABLE', 'AT', 'PAR', 'THROUGH', 'CLEARING', 'TRANSFER', 'BRANCHES', 'A/C', 'ACCOUNT']
        for stop in stop_words:
            if stop in name.upper():
                name = name[:name.upper().index(stop)].strip()
                break
        result["account_holder_name"] = name.title()
    else:
        # Look for company name patterns without "FOR"
        company_pattern = re.compile(
            r'\b([A-Z][A-Z\s]{10,60}(?:PRIVATE|PUBLIC|LIMITED|LTD|LLP|PVT|COMPANY|CORP|SERVICE|SERVICES|WORKS|ENTERPRISES|TRADERS|TRADING|NET\s+WORKS)(?:\s+(?:LIMITED|LTD|LLP|PVT|WORKS|NET\s+WORKS))*)\b',
            re.IGNORECASE
        )
        
        for line in texts:
            # Skip lines with junk keywords
            if any(x in line.upper() for x in ['PAYABLE', 'SIGN', 'IFSC', 'BANK', 'FLOOR', 'WARD', 'PIN']):
                continue
                
            match = company_pattern.search(line)
            if match:
                name = match.group(1).strip()
                name = re.sub(r'\s+', ' ', name)
                if len(name) > 10:
                    result["account_holder_name"] = name.title()
                    break

    return result