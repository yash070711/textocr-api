"""
Improved Cheque Parser with OCR Error Handling

This parser handles common OCR errors and extracts:
- Bank Name
- IFSC Code
- Account Number
- Branch
- MICR Code
- Cheque Number
- Account Holder Name (both companies and individuals)

Author: Enhanced version
Date: 2024
"""

import re
from typing import Dict, List, Optional


def normalize_ocr_errors(text: str) -> str:
    """
    Fix common OCR errors in cheque text
    
    Common mistakes:
    - Letter O instead of digit 0
    - Letter I/l instead of digit 1
    - Letter S instead of digit 5
    - Letter B instead of digit 8
    """
    if not text:
        return text
    
    # Fix IFSC codes specifically (format: XXXX0XXXXXX)
    # Replace O with 0 when it appears after 4 letters
    text = re.sub(r'([A-Z]{4})O(\d{6})', r'\g<1>0\2', text)
    text = re.sub(r'([A-Z]{4})o(\d{6})', r'\g<1>0\2', text)
    
    return text


def extract_ifsc(text: str) -> Optional[str]:
    """
    Extract IFSC code with OCR error tolerance
    
    IFSC format: XXXX0XXXXXX (4 letters, digit 0, 6 alphanumeric)
    Common OCR error: Letter O instead of 0 at position 5
    """
    if not text:
        return None
    
    # Normalize common OCR errors
    normalized = normalize_ocr_errors(text)
    
    # Standard IFSC pattern
    match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', normalized.upper())
    if match:
        return match.group(0)
    
    # Fallback: Accept O instead of 0 and fix it
    match = re.search(r'\b([A-Z]{4})[O0]([A-Z0-9]{6})\b', text.upper())
    if match:
        return f"{match.group(1)}0{match.group(2)}"
    
    # Look near "IFSC" keyword
    ifsc_match = re.search(r'IFSC[:\s]*([A-Z]{4}[O0][A-Z0-9]{6})', text.upper())
    if ifsc_match:
        code = ifsc_match.group(1)
        # Replace O with 0 at position 5
        if len(code) == 11:
            code = code[:4] + '0' + code[5:]
        return code
    
    return None


def extract_account_number(text: str) -> Optional[str]:
    """
    Extract account number with improved detection
    
    Account numbers are typically 9-18 digits
    Common locations:
    - Near "A/C No." or "Account No." labels
    - Standalone numeric lines
    """
    if not text:
        return None

    raw = text.upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    # Method 1: Strong anchored detection with various patterns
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
    
    # Method 2: Look for "A/C" or "Account" label in line
    for line in lines:
        if re.search(r'A\s*[\/\\|-]?\s*C|ACCOUNT', line, re.IGNORECASE):
            nums = re.findall(r'\b\d{9,18}\b', line)
            if nums:
                return max(nums, key=len)

    # Method 3: Prefer standalone numeric lines (9-18 digits)
    standalone = [
        l for l in lines
        if re.fullmatch(r'\d{9,18}', l)
    ]
    
    if standalone:
        # Return the longest one (most likely account number)
        return max(standalone, key=len)

    # Method 4: Global scan with smart filters
    candidates = re.findall(r'\b\d{9,18}\b', raw)
    
    clean = []
    for num in candidates:
        # Reject if part of MICR line (contains colon nearby)
        context = raw[max(0, raw.find(num)-20):min(len(raw), raw.find(num)+len(num)+20)]
        if ':' in context:
            continue
        
        # Reject if it's a PIN code (preceded by location or "PIN")
        location_keywords = ['JHARKHAND', 'DELHI', 'MUMBAI', 'BANGALORE', 'CHENNAI', 
                           'KOLKATA', 'HYDERABAD', 'PUNE', 'AHMEDABAD', 'PIN']
        if any(re.search(rf'{kw}[,\s\-]+\d*{num}', raw) for kw in location_keywords):
            continue
        
        # Reject short cheque numbers
        if len(num) <= 6:
            continue
        
        clean.append(num)

    if not clean:
        return None

    # Prefer realistic account length (10-16 digits)
    preferred = [n for n in clean if 10 <= len(n) <= 16]
    if preferred:
        return max(preferred, key=len)

    return max(clean, key=len)


def extract_micr_code(lines: List[str], raw_text: str) -> Optional[str]:
    """
    Extract MICR code from cheque
    
    MICR is typically at the bottom in format:
    - Two-part: 123456789:0285001
    - Three-part: 026831:825016650:001031
    
    Note: MICR uses special magnetic ink and may be misread by OCR
    """
    
    # Method 1: Standard two-part pattern with colon
    micr_pattern = r'\b(\d{6,11})\s*:\s*(\d{7,11})\b'
    match = re.search(micr_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"
    
    # Method 2: Look specifically in last 3 lines
    if len(lines) >= 3:
        bottom_text = " ".join(lines[-3:])
        match = re.search(micr_pattern, bottom_text)
        if match:
            return f"{match.group(1)}:{match.group(2)}"
    
    # Method 3: Quoted pattern (HDFC and some other banks)
    quoted_pattern = r'"(\d+)"\s*[:\s]\s*(\d+)'
    match = re.search(quoted_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"
    
    # Method 4: Three-part MICR (cheque:sort:account)
    three_part = r'\b(\d{6})\s*(\d{9})\s*(\d{6,7})\b'
    match = re.search(three_part, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}:{match.group(3)}"
    
    return None


def extract_cheque_number(lines: List[str], raw_text: str) -> Optional[str]:
    """
    Extract cheque number with validation
    
    Cheque numbers are typically:
    - 6 digits
    - First 6 digits of MICR code
    - Found at bottom or top-right of cheque
    
    Must NOT be:
    - PIN codes
    - Part of address
    """
    
    # Method 1: From MICR code (most reliable)
    micr_pattern = r'"?(\d{6})\d*"?\s*[:\s]\s*\d{7,11}'
    micr_match = re.search(micr_pattern, raw_text)
    if micr_match:
        return micr_match.group(1)
    
    # Method 2: Look in bottom 3 lines for 6-digit numbers
    if len(lines) >= 3:
        bottom_lines = lines[-3:]
        
        for line in bottom_lines:
            # Skip MICR line itself (has colon)
            if ':' in line:
                continue
            
            # Find 6-digit numbers
            matches = re.findall(r'\b(\d{6})\b', line)
            for match in matches:
                # Validate it's not a PIN code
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
    
    # Method 3: Look in top 5 lines (top-right corner)
    text_lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
    
    for i in range(min(5, len(text_lines))):
        line = text_lines[i]
        
        # Skip lines with location/address keywords
        skip_keywords = ['BRANCH', 'IFSC', 'BANK', 'FLOOR', 'SECTOR', 'ROAD', 
                        'STREET', 'NAGAR', 'CITY', 'STATE', 'PAYABLE']
        
        # Also skip Indian states and major cities
        skip_keywords.extend(['JHARKHAND', 'MAHARASHTRA', 'KARNATAKA', 'DELHI', 
                            'MUMBAI', 'BANGALORE', 'CHENNAI', 'KOLKATA', 'HYDERABAD'])
        
        if any(word in line.upper() for word in skip_keywords):
            continue
        
        # Find 6-digit numbers
        matches = re.findall(r'(?<!\d)(\d{6})(?!\d)', line)
        for match in matches:
            # Make sure it's not part of IFSC or near PIN keyword
            if not re.search(rf'([A-Z]{{4}}0[A-Z0-9]*{match}|PIN)', line, re.IGNORECASE):
                return match
    
    return None


def extract_account_holder_name(texts: List[str], raw_text: str) -> Optional[str]:
    """
    Extract account holder name
    
    Works for:
    - Company names (with LIMITED, PVT, LTD, etc.)
    - Individual names (2-4 uppercase words)
    
    Common locations:
    - After "FOR" keyword
    - Middle section of cheque
    - Near signature area
    """
    
    original_text = "\n".join(texts)
    
    # Method 1: Company names with "FOR" prefix
    for_pattern = re.compile(
        r'FOR\s+([A-Z][A-Z\s&\.]+(?:PRIVATE|PUBLIC|LIMITED|LTD|LLP|PVT|COMPANY|CORP|CORPORATION|INC|BANK|TRUST|ASSOCIATION|SOCIETY|SERVICE|SERVICES|WORKS|ENTERPRISES|TRADERS|TRADING)(?:\s+(?:LIMITED|LTD|LLP|PVT|WORKS))*)',
        re.IGNORECASE
    )
    
    for_match = for_pattern.search(original_text)
    if for_match:
        name = for_match.group(1).strip()
        name = re.sub(r'\s+', ' ', name)
        
        # Remove stop words
        stop_words = ['PAYABLE', 'AT', 'PAR', 'THROUGH', 'CLEARING', 'TRANSFER', 
                     'BRANCHES', 'A/C', 'ACCOUNT']
        for stop in stop_words:
            if stop in name.upper():
                name = name[:name.upper().index(stop)].strip()
                break
        
        return name.title()
    
    # Method 2: Company names without "FOR"
    company_pattern = re.compile(
        r'\b([A-Z][A-Z\s&\.]{10,60}(?:PRIVATE|PUBLIC|LIMITED|LTD|LLP|PVT|COMPANY|CORP|SERVICE|SERVICES|WORKS|ENTERPRISES|TRADERS|TRADING)(?:\s+(?:LIMITED|LTD|LLP|PVT|WORKS))*)\b',
        re.IGNORECASE
    )
    
    for line in texts:
        # Skip junk lines
        skip_keywords = ['PAYABLE', 'SIGN', 'IFSC', 'BANK OF', 'FLOOR', 'WARD', 'PIN', 
                        'BRANCH', 'VALID FOR', 'MONTHS ONLY', 'BEARER', 'RUPEES']
        if any(x in line.upper() for x in skip_keywords):
            continue
        
        match = company_pattern.search(line)
        if match:
            name = match.group(1).strip()
            name = re.sub(r'\s+', ' ', name)
            if len(name) > 10:
                return name.title()
    
    # Method 3: Individual names (2-4 uppercase words)
    individual_pattern = re.compile(
        r'\b([A-Z]{2,}(?:\s+[A-Z]{2,}){1,3})\b'
    )
    
    # Search in middle section (skip header/footer)
    for i, line in enumerate(texts):
        # Skip first 3 and last 3 lines (header/footer)
        if i < 3 or i > len(texts) - 3:
            continue
        
        # Skip lines with junk keywords
        skip_keywords = ['PAYABLE', 'SIGN', 'ABOVE', 'IFSC', 'BANK', 'FLOOR', 'WARD', 
                        'PIN', 'BRANCH', 'VALID', 'MONTHS', 'ONLY', 'BEARER', 'RUPEES',
                        'CENTRAL', 'STATE', 'PUNJAB', 'NATIONAL', 'INDIA', 'LIMITED',
                        'HAZARIBAGH', 'JHARKHAND', 'CHARHI', 'MUMBAI', 'DELHI',
                        'BANGALORE', 'CHENNAI', 'KOLKATA', 'HYDERABAD']
        
        if any(x in line.upper() for x in skip_keywords):
            continue
        
        # Look for name pattern
        matches = individual_pattern.findall(line)
        for match in matches:
            # Must have 2+ words and be at least 8 characters
            words = match.split()
            if len(words) >= 2 and len(match) >= 8:
                # Must not contain digits
                if not re.search(r'\d', match):
                    return match.title()
    
    return None


def extract_branch(raw_text: str) -> Optional[str]:
    """
    Extract branch information
    
    Typical format:
    - BRANCH_NAME BRANCH, CITY, STATE - PIN
    - Example: CHARHI BRANCH, HAZARIBAGH, JHARKHAND - 825336
    """
    
    # Pattern 1: Branch with location details
    branch_pattern1 = re.compile(
        r'([A-Z\s]+)\s+BRANCH[,\s]+([A-Z\s,]+?)(?=\s*[-\d]|\s*IFSC|\s*$)',
        re.IGNORECASE
    )
    
    match = branch_pattern1.search(raw_text)
    if match:
        branch_name = match.group(1).strip()
        location = match.group(2).strip()
        
        # Combine them
        branch = f"{branch_name} Branch, {location}"
        branch = re.sub(r'\s+', ' ', branch)
        
        # Clean up junk phrases
        junk = ['PLEASE SIGN ABOVE', 'SIGN ABOVE', 'AUTHORISED', 'SIGNATURE', 
                'VALID FOR', 'MONTHS ONLY', 'PAYABLE AT ALL', 'DD MM YY']
        
        for j in junk:
            if j in branch.upper():
                branch = branch[:branch.upper().index(j)].strip()
        
        # Remove trailing commas
        branch = branch.rstrip(',').strip()
        
        if len(branch) > 5:
            return branch.title()
    
    # Pattern 2: Location format (City, State - PIN)
    location_pattern = re.compile(
        r'([A-Z][A-Z\s]+),\s*([A-Z][A-Z\s]+),\s*([A-Z][A-Z\s]+)\s*[-\s]*\d{6}',
        re.IGNORECASE
    )
    
    match = location_pattern.search(raw_text)
    if match:
        # Typically: Branch, City, State - PIN
        branch = f"{match.group(1).strip()}, {match.group(2).strip()}, {match.group(3).strip()}"
        return branch.title()
    
    return None


def parse_cheque(ocr_lines: List[Dict[str, str]]) -> Dict[str, any]:
    """
    Parse cheque information from OCR output
    
    Args:
        ocr_lines: List of dicts with 'text' key
                  Example: [{"text": "line1"}, {"text": "line2"}]
    
    Returns:
        Dictionary with extracted cheque information:
        {
            "bank_name": str or None,
            "branch": str or None,
            "account_number": str or None,
            "ifsc": str or None,
            "micr_code": str or None,
            "cheque_number": str or None,
            "account_holder_name": str or None,
            "raw_text": list of original text lines
        }
    """
    # Extract text from OCR output
    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    # Initialize result dictionary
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

    # Extract IFSC code (with OCR error correction)
    result["ifsc"] = extract_ifsc(raw)

    # Extract bank name from IFSC prefix
    bank_map = {
        "IDIB": "Indian Bank / Allahabad Bank",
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
        "CORP": "Corporation Bank"
    }

    if result["ifsc"]:
        prefix = result["ifsc"][:4]
        result["bank_name"] = bank_map.get(prefix)

    # Extract other fields
    result["account_number"] = extract_account_number(raw)
    result["micr_code"] = extract_micr_code(lines, raw)
    result["cheque_number"] = extract_cheque_number(lines, raw)
    result["branch"] = extract_branch(raw)
    result["account_holder_name"] = extract_account_holder_name(texts, raw)

    return result


