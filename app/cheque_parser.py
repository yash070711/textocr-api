"""
Improved Cheque Parser with OCR Error Handling + Smart Name Extraction

Extracts:
- Bank Name
- IFSC Code
- Account Number
- Branch
- MICR Code
- Cheque Number
- Account Holder Name (individuals + companies)
"""

import re
from typing import Dict, List, Optional
from app.name_extractor import extract_customer_name


def normalize_ocr_errors(text: str) -> str:
    if not text:
        return text
    text = re.sub(r'([A-Z]{4})O(\d{6})', r'\g<1>0\2', text)
    text = re.sub(r'([A-Z]{4})o(\d{6})', r'\g<1>0\2', text)
    return text


def extract_ifsc(text: str) -> Optional[str]:
    if not text:
        return None

    normalized = normalize_ocr_errors(text)

    match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', normalized.upper())
    if match:
        return match.group(0)

    match = re.search(r'\b([A-Z]{4})[O0]([A-Z0-9]{6})\b', text.upper())
    if match:
        return f"{match.group(1)}0{match.group(2)}"

    ifsc_match = re.search(r'IFSC[:\s]*([A-Z]{4}[O0][A-Z0-9]{6})', text.upper())
    if ifsc_match:
        code = ifsc_match.group(1)
        if len(code) == 11:
            code = code[:4] + '0' + code[5:]
        return code

    return None


def extract_account_number(text: str) -> Optional[str]:
    if not text:
        return None

    raw = text.upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    anchor_patterns = [
        r'A\s*[\/\\|-]?\s*C\s*\.?\s*NO?\.?\s*[:\s]*(\d{9,18})',
        r'ACCOUNT\s*NO?\.?\s*[:\s]*(\d{9,18})',
        r'A\/C\s*NO?\.?\s*[:\s]*(\d{9,18})',
        r'ACC\s*NO?\.?\s*[:\s]*(\d{9,18})',
        r'ACCT\s*\.?\s*[:\s]*(\d{9,18})',
    ]

    for pattern in anchor_patterns:
        match = re.search(pattern, raw, re.IGNORECASE)
        if match:
            return match.group(1)

    for line in lines:
        if re.search(r'A\s*[\/\\|-]?\s*C|ACCOUNT', line, re.IGNORECASE):
            nums = re.findall(r'\b\d{9,18}\b', line)
            if nums:
                return max(nums, key=len)

    standalone = [l for l in lines if re.fullmatch(r'\d{9,18}', l)]
    if standalone:
        return max(standalone, key=len)

    candidates = re.findall(r'\b\d{9,18}\b', raw)
    clean = []
    for num in candidates:
        context = raw[max(0, raw.find(num)-20):min(len(raw), raw.find(num)+len(num)+20)]
        if ':' in context:
            continue
        location_keywords = ['JHARKHAND', 'DELHI', 'MUMBAI', 'BANGALORE', 'CHENNAI',
                              'KOLKATA', 'HYDERABAD', 'PUNE', 'AHMEDABAD', 'PIN']
        if any(re.search(rf'{kw}[,\s\-]+\d*{num}', raw) for kw in location_keywords):
            continue
        if len(num) <= 6:
            continue
        clean.append(num)

    if not clean:
        return None

    preferred = [n for n in clean if 10 <= len(n) <= 16]
    if preferred:
        return max(preferred, key=len)

    return max(clean, key=len)


def extract_micr_code(lines: List[str], raw_text: str) -> Optional[str]:
    micr_pattern = r'\b(\d{6,11})\s*:\s*(\d{7,11})\b'
    match = re.search(micr_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"

    if len(lines) >= 3:
        bottom_text = " ".join(lines[-3:])
        match = re.search(micr_pattern, bottom_text)
        if match:
            return f"{match.group(1)}:{match.group(2)}"

    quoted_pattern = r'"(\d+)"\s*[:\s]\s*(\d+)'
    match = re.search(quoted_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"

    three_part = r'\b(\d{6})\s*(\d{9})\s*(\d{6,7})\b'
    match = re.search(three_part, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}:{match.group(3)}"

    return None


def extract_cheque_number(lines: List[str], raw_text: str) -> Optional[str]:
    micr_pattern = r'"?(\d{6})\d*"?\s*[:\s]\s*\d{7,11}'
    micr_match = re.search(micr_pattern, raw_text)
    if micr_match:
        return micr_match.group(1)

    if len(lines) >= 3:
        bottom_lines = lines[-3:]
        for line in bottom_lines:
            if ':' in line:
                continue
            matches = re.findall(r'\b(\d{6})\b', line)
            for match in matches:
                pin_keywords = ['PIN', 'JHARKHAND', 'DELHI', 'MUMBAI', 'BANGALORE',
                                'CHENNAI', 'KOLKATA', 'HYDERABAD', 'PUNE', 'MAHARASHTRA',
                                'KARNATAKA', 'TAMIL', 'NADU', 'WEST', 'BENGAL']
                is_pin = False
                for keyword in pin_keywords:
                    if re.search(rf'{keyword}[,\s\-]+\d*{match}', raw_text, re.IGNORECASE):
                        is_pin = True
                        break
                if not is_pin:
                    return match

    text_lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
    for i in range(min(5, len(text_lines))):
        line = text_lines[i]
        skip_keywords = ['BRANCH', 'IFSC', 'BANK', 'FLOOR', 'SECTOR', 'ROAD',
                         'STREET', 'NAGAR', 'CITY', 'STATE', 'PAYABLE',
                         'JHARKHAND', 'MAHARASHTRA', 'KARNATAKA', 'DELHI',
                         'MUMBAI', 'BANGALORE', 'CHENNAI', 'KOLKATA', 'HYDERABAD']
        if any(word in line.upper() for word in skip_keywords):
            continue
        matches = re.findall(r'(?<!\d)(\d{6})(?!\d)', line)
        for match in matches:
            if not re.search(rf'([A-Z]{{4}}0[A-Z0-9]*{match}|PIN)', line, re.IGNORECASE):
                return match

    return None


def extract_branch(raw_text: str) -> Optional[str]:
    branch_pattern1 = re.compile(
        r'([A-Z\s]+)\s+BRANCH[,\s]+([A-Z\s,]+?)(?=\s*[-\d]|\s*IFSC|\s*$)',
        re.IGNORECASE
    )
    match = branch_pattern1.search(raw_text)
    if match:
        branch_name = match.group(1).strip()
        location = match.group(2).strip()
        branch = f"{branch_name} Branch, {location}"
        branch = re.sub(r'\s+', ' ', branch)
        junk = ['PLEASE SIGN ABOVE', 'SIGN ABOVE', 'AUTHORISED', 'SIGNATURE',
                'VALID FOR', 'MONTHS ONLY', 'PAYABLE AT ALL', 'DD MM YY']
        for j in junk:
            if j in branch.upper():
                branch = branch[:branch.upper().index(j)].strip()
        branch = branch.rstrip(',').strip()
        if len(branch) > 5:
            return branch.title()

    location_pattern = re.compile(
        r'([A-Z][A-Z\s]+),\s*([A-Z][A-Z\s]+),\s*([A-Z][A-Z\s]+)\s*[-\s]*\d{6}',
        re.IGNORECASE
    )
    match = location_pattern.search(raw_text)
    if match:
        branch = f"{match.group(1).strip()}, {match.group(2).strip()}, {match.group(3).strip()}"
        return branch.title()

    return None


def parse_cheque(ocr_lines: List[Dict[str, str]]) -> Dict[str, any]:
    # Extract text from OCR output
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

    # IFSC
    result["ifsc"] = extract_ifsc(raw)

    # Bank name from IFSC prefix
    bank_map = {
        "IDFB": "IDFC FIRST Bank",
        "IDFC": "IDFC FIRST Bank",
        "IDIB": "Indian Bank",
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
        "CNRB": "Canara Bank",
        "YESB": "Yes Bank",
        "INDB": "IndusInd Bank",
        "FDRL": "Federal Bank",
        "IOBA": "Indian Overseas Bank",
        "ALLA": "Allahabad Bank",
        "VIJB": "Vijaya Bank",
        "CORP": "Corporation Bank",
        "MAHB": "Bank of Maharashtra",
        "KVBL": "Karur Vysya Bank",
        "SIBL": "South Indian Bank",
        "DCBL": "DCB Bank",
        "RBIS": "RBL Bank",
        "NKGS": "NKGSB Bank",
        "SRCB": "Saraswat Bank",
        "TJSB": "TJSB Bank",
        "APGB": "Andhra Pradesh Grameena Vikas Bank",
        "ANDB": "Andhra Bank",
        "PSIB": "Punjab & Sind Bank",
        "UCBA": "UCO Bank",
        "ORBC": "Oriental Bank of Commerce",
    }

    if result["ifsc"]:
        prefix = result["ifsc"][:4]
        result["bank_name"] = bank_map.get(prefix)

    # If bank name not found from IFSC, try detecting from raw text
    if not result["bank_name"]:
        for name_key, bank_full in [
            ("IDFC FIRST", "IDFC FIRST Bank"),
            ("HDFC BANK", "HDFC Bank"),
            ("ICICI BANK", "ICICI Bank"),
            ("STATE BANK", "State Bank of India"),
            ("AXIS BANK", "Axis Bank"),
            ("KOTAK", "Kotak Mahindra Bank"),
            ("YES BANK", "Yes Bank"),
            ("CANARA", "Canara Bank"),
            ("UNION BANK", "Union Bank of India"),
            ("BANK OF BARODA", "Bank of Baroda"),
            ("PUNJAB NATIONAL", "Punjab National Bank"),
            ("CENTRAL BANK", "Central Bank of India"),
            ("BANK OF INDIA", "Bank of India"),
            ("INDIAN BANK", "Indian Bank"),
            ("IDBI", "IDBI Bank"),
            ("FEDERAL BANK", "Federal Bank"),
            ("INDUSIND", "IndusInd Bank"),
        ]:
            if name_key in raw:
                result["bank_name"] = bank_full
                break

    # Other fields
    result["account_number"] = extract_account_number(raw)
    result["micr_code"]      = extract_micr_code(lines, raw)
    result["cheque_number"]  = extract_cheque_number(lines, raw)
    result["branch"]         = extract_branch(raw)

    # ── Account holder name ─────────────────────────────────────────────

    # PRE-CHECK: scan for long full-name lines (3+ ALL-CAPS words, no junk)
    # catches "CHITTIREDDY VISHNU VARDHAN REDDY" style names
    _name_skip = {
        "PAYABLE","SIGN","ABOVE","IFSC","BANK","FLOOR","WARD","PIN","BRANCH",
        "VALID","MONTHS","ONLY","BEARER","RUPEES","CENTRAL","STATE","PUNJAB",
        "NATIONAL","INDIA","LIMITED","CANCELLED","ACCOUNT","PLEASE","BRANCHES",
        "RTGS","NEFT","CODE","DATE","PAY","OR","ANDHRA","UNION","KOTAK","HDFC",
        "ICICI","AXIS","SBI","IDFC","IDBI","YES","CANARA","BEARER","NOW",
    }
    for _line in texts:
        _stripped = _line.strip()
        _words = _stripped.split()
        if len(_words) >= 2 and _stripped.isupper() and len(_stripped) >= 8:
            if not re.search(r"\d", _stripped):
                if not any(w.upper() in _name_skip for w in _words):
                    result["account_holder_name"] = _stripped.title()
                    break

    # FALLBACK: spaCy NER + anchor regex + heuristic
    if not result["account_holder_name"]:
        result["account_holder_name"] = extract_customer_name(texts, raw)

    return result
