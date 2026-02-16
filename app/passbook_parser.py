import re
from app.pdf_utils import extract_pdf_text_lines


def parse_passbook(ocr_lines=None, file_url=None):

    # =====================================================
    # ✅ PDF → pdfplumber
    # =====================================================
    if file_url and file_url.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(file_url)

        if pdf_lines:
            ocr_lines = pdf_lines
        else:
            print("⚠️ pdfplumber found no text, using OCR fallback")

    if not ocr_lines:
        raise ValueError("No OCR lines provided")

    # =====================================================
    # TEXT PREP
    # =====================================================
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
    # 1. IFSC
    # =====================================================
    normalized_raw = re.sub(
        r'\b([A-Z]{4})O([A-Z0-9]{6})\b',
        r'\g<1>0\g<2>',
        raw
    )

    m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', normalized_raw)
    if m:
        result["ifsc"] = m.group(0)

    # =====================================================
    # 2. Bank name
    # =====================================================
    banks = [
        ("KOTAK MAHINDRA BANK", ["KOTAK MAHINDRA", "KOTAK"]),
        ("HDFC BANK", ["HDFC BANK", "HDFC"]),
        ("ICICI BANK", ["ICICI BANK", "ICICI"]),
        ("STATE BANK OF INDIA", ["STATE BANK OF INDIA", "STATE BANK", "SBI"]),
        ("AXIS BANK", ["AXIS BANK", "AXIS"]),
        ("INDUSIND BANK", ["INDUSIND BANK", "INDUSIND"]),
        ("INDIAN OVERSEAS BANK", ["INDIAN OVERSEAS BANK", "INDIAN OVERSEAS", "IOB"])
    ]

    for bank_name, patterns in banks:
        for pattern in patterns:
            if pattern in raw:
                result["bank_name"] = bank_name.title()
                print(f"✅ Bank detected: {result['bank_name']}")
                break
        if result["bank_name"]:
            break

    # =====================================================
    # 5. CIF (MOVED BEFORE ACCOUNT NUMBER - CRITICAL!)
    # =====================================================
    
    # ✅ SBI-SPECIFIC: Positional extraction based on known structure
    # In SBI passbooks, CIF appears right after "MOP: SINGLE" or similar
    # and Account Number appears after "A/c Opening Dt"
    if "STATE BANK OF INDIA" in raw or "SBIN" in raw:
        print("🏦 Detected SBI passbook - using positional extraction")
        
        for i, line in enumerate(lines):
            # Look for MOP indicator - CIF usually follows
            if "MOP" in line.upper() and "SINGLE" in line.upper():
                # Check next few lines for a 10-15 digit number (CIF)
                for j in range(1, 4):
                    if i+j < len(lines):
                        m = re.search(r'^\d{10,15}$', lines[i+j].strip())
                        if m and not result["cif_number"]:
                            result["cif_number"] = m.group(0)
                            result["customer_id"] = m.group(0)
                            print(f"✅ SBI CIF found after MOP: {result['cif_number']}")
                            break
            
            # Look for A/c Opening - Account number usually follows
            if re.search(r'A/C.*OPENING', line.upper()):
                # Check next few lines for a 10-15 digit number (Account)
                for j in range(1, 4):
                    if i+j < len(lines):
                        m = re.search(r'^\d{10,15}$', lines[i+j].strip())
                        if m and not result["account_number"]:
                            # Make sure it's not the CIF we just found
                            if not result.get("cif_number") or m.group(0) != result["cif_number"]:
                                result["account_number"] = m.group(0)
                                print(f"✅ SBI Account found after Opening Date: {result['account_number']}")
                                break
    
    # Original pattern
    if not result["cif_number"]:
        m = re.search(r'(CUSTOMER\s*ID|CIF)\s*[:\-]?\s*(\d{6,20})', raw)
        if m:
            result["cif_number"] = m.group(2)
            result["customer_id"] = m.group(2)

    # ✅ ENHANCED: Label-based CIF extraction for various formats
    if not result["cif_number"]:
        for i, line in enumerate(lines):
            # Look for "CIF Number" or "Customer ID" labels
            if re.search(r'(CIF|CUSTOMER\s*ID).*NUMBER', line, re.I):
                # Check same line first
                m = re.search(r'\d{10,15}', line)
                if m:
                    result["cif_number"] = m.group(0)
                    result["customer_id"] = m.group(0)
                    print(f"✅ CIF extracted (same line): {result['cif_number']}")
                    break
                # Check next line
                if i+1 < len(lines):
                    m = re.search(r'\d{10,15}', lines[i+1])
                    if m:
                        result["cif_number"] = m.group(0)
                        result["customer_id"] = m.group(0)
                        print(f"✅ CIF extracted (next line): {result['cif_number']}")
                        break

    # ✅ ADDITIONAL: Check for standalone CIF in structured format
    if not result["cif_number"]:
        for i, line in enumerate(lines):
            if line.strip() in ["CIF NUMBER", "CIF NUMBER:", "CUSTOMER ID", "CUSTOMER ID:"]:
                if i+1 < len(lines):
                    m = re.search(r'\d{10,15}', lines[i+1])
                    if m:
                        result["cif_number"] = m.group(0)
                        result["customer_id"] = m.group(0)
                        print(f"✅ CIF extracted (standalone): {result['cif_number']}")
                        break

    # =====================================================
    # 3. Account Number (IMPROVED WITH PRIORITY LOGIC)
    # =====================================================

    # ✅ PRIORITY 1: Explicit "Account No" with colon or nearby
    for i, line in enumerate(lines):
        if re.search(r'ACCOUNT\s*NO\.?[:\-]?', line, re.I):
            # Check same line first
            parts = re.split(r'[:\-]', line)
            if len(parts) > 1:
                m = re.search(r'\d{10,18}', parts[-1])
                if m:
                    result["account_number"] = m.group(0)
                    print(f"✅ Account extracted (same line with delimiter): {result['account_number']}")
                    break
            
            # Check same line without delimiter
            m = re.search(r'\d{10,18}', line)
            if m:
                result["account_number"] = m.group(0)
                print(f"✅ Account extracted (same line): {result['account_number']}")
                break
            
            # Check next line
            if i+1 < len(lines):
                m = re.search(r'\d{10,18}', lines[i+1])
                if m:
                    result["account_number"] = m.group(0)
                    print(f"✅ Account extracted (next line after label): {result['account_number']}")
                    break

    # PRIORITY 2: Pattern matching on raw text
    if not result["account_number"]:
        acc_patterns = [
            r'ACCOUNT\s*(NO|NUMBER)\s*[:\-]?\s*(\d{9,18})',
            r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})',
            r'ACCOUNT\s*#\s*(\d{9,18})',
            r'ACC(?:OUNT)?\s*NO\.?\s*[:\-]?\s*(\d{9,18})'
        ]
        
        for pat in acc_patterns:
            m = re.search(pat, raw)
            if m:
                result["account_number"] = m.group(m.lastindex)
                print(f"✅ Account extracted (pattern match): {result['account_number']}")
                break

    # FALLBACK 1: "ACCOUNT" followed by number on next line
    if not result["account_number"]:
        for i, line in enumerate(lines):
            if "ACCOUNT" in line and i + 1 < len(lines):
                m = re.search(r'\d{9,18}', lines[i + 1])
                if m:
                    result["account_number"] = m.group(0)
                    print(f"✅ Account extracted (fallback 1): {result['account_number']}")
                    break

    # FALLBACK 2: "A/C" or "ACCOUNT" with "NO" 
    if not result["account_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(A\/C|ACCOUNT).*NO', line, re.I):
                for j in range(1, 3):
                    if i + j < len(lines):
                        candidate = lines[i + j].replace(":", "").strip()
                        m = re.search(r'\d{9,18}', candidate)
                        if m:
                            result["account_number"] = m.group(0)
                            print(f"✅ Account extracted (fallback 2): {result['account_number']}")
                            break
                if result["account_number"]:
                    break

    # =====================================================
    # 4. Branch
    # =====================================================
    
    # ✅ SBI-SPECIFIC: Branch appears in format "Branch: ACB BRANCHNAME"
    if "STATE BANK OF INDIA" in raw or "SBIN" in raw:
        # Look for "ACB" or "AT & PO" patterns
        m = re.search(r'(ACB|BRANCH:)\s*([A-Z\s]+)', raw)
        if m:
            result["branch"] = m.group(2).strip().title()
            print(f"✅ SBI Branch found: {result['branch']}")
        
        if not result["branch"]:
            m = re.search(r'AT\s*&\s*PO\s*:\s*([A-Z\s]+)', raw)
            if m:
                result["branch"] = m.group(1).strip().title()
                print(f"✅ SBI Branch found (AT & PO): {result['branch']}")
    
    # General pattern
    if not result["branch"]:
        m = re.search(r'BRANCH\s*[:\-]?\s*([A-Z\- ]+)', raw)
        if m:
            result["branch"] = m.group(1).title().strip()

    # LABEL-BASED BRANCH FIX
    if not result["branch"]:
        for i, line in enumerate(lines):
            if "BRANCH ADDRESS" in line.upper():
                if i+1 < len(lines):
                    result["branch"] = lines[i+1].title()
                break

    # =====================================================
    # 6. Account Holder Name
    # =====================================================
    
    # ✅ SBI-SPECIFIC: Name appears after "Name:" label or before S/D/H/o
    if "STATE BANK OF INDIA" in raw or "SBIN" in raw:
        for i, line in enumerate(lines):
            # Look for "Name:" label
            if re.search(r'NAME\s*:', line, re.I):
                parts = re.split(r':', line)
                if len(parts) > 1:
                    name_candidate = parts[1].strip()
                    # Clean up common OCR artifacts
                    name_candidate = re.sub(r'\bMR\.?\s*', '', name_candidate, flags=re.I)
                    name_candidate = re.sub(r'\bMD\.?\s*', '', name_candidate, flags=re.I)
                    if len(name_candidate) > 3 and not re.search(r'\d', name_candidate):
                        result["account_holder_name"] = name_candidate.title()
                        print(f"✅ SBI Name found (after label): {result['account_holder_name']}")
                        break
            
            # Look for S/D/H/o pattern (Son/Daughter/Husband of)
            if re.search(r'S/D/H/O', line, re.I):
                # Name should be on previous line or at start of this line
                if i > 0:
                    prev_line = lines[i-1].strip()
                    # Clean up
                    prev_line = re.sub(r'\bMR\.?\s*', '', prev_line, flags=re.I)
                    prev_line = re.sub(r'\bMD\.?\s*', '', prev_line, flags=re.I)
                    if len(prev_line) > 3 and not re.search(r'\d', prev_line):
                        if not any(x in prev_line.upper() for x in ["BANK", "STATEMENT", "ADDRESS", "BRANCH"]):
                            result["account_holder_name"] = prev_line.title()
                            print(f"✅ SBI Name found (before S/D/H/o): {result['account_holder_name']}")
                            break
    
    # General pattern matching
    if not result["account_holder_name"]:
        for line in lines[:12]:
            if re.fullmatch(r'[A-Z][A-Z\s\.]{5,}', line):
                if not any(x in line for x in [
                    "BANK","STATEMENT","ADDRESS",
                    "BRANCH","IFSC","MICR","TIPS","SECURE"
                ]):
                    result["account_holder_name"] = line.title()
                    break

    # LABEL-BASED NAME FIX
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):

            if re.search(r'(ACCOUNT\s*HOLDER|NAME)\s*[:\-]?', line, re.I):

                parts = re.split(r':', line)
                if len(parts) > 1 and parts[1].strip():
                    result["account_holder_name"] = parts[1].title().strip()
                    break

                if i+1 < len(lines):
                    name = lines[i+1].strip()
                    if not re.search(r'\d', name) and len(name) > 3:
                        result["account_holder_name"] = name.title()
                        break

    # =====================================================
    # 7. Email
    # =====================================================
    m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', raw)
    if m:
        result["email"] = m.group(0).lower()

    # =====================================================
    # 8. Mobile
    # =====================================================
    m = re.search(r'\b[6-9]\d{9}\b', raw)
    if m:
        result["mobile"] = m.group(0)

    # =====================================================
    # 9. MICR
    # =====================================================
    m = re.search(r'MICR.*?(\d{9})', raw)
    if m:
        result["micr"] = m.group(1)

    # =====================================================
    # 10. Address
    # =====================================================
    
    # ✅ SBI-SPECIFIC: Address often in S/O: format
    if "STATE BANK OF INDIA" in raw or "SBIN" in raw:
        for i, line in enumerate(lines):
            if re.search(r'S/O:', line, re.I):
                # Extract everything after S/O:
                parts = re.split(r'S/O:', line, flags=re.I)
                if len(parts) > 1:
                    addr_parts = [parts[1].strip()]
                    # Check next few lines for continuation
                    for j in range(1, 4):
                        if i+j < len(lines):
                            next_line = lines[i+j].strip()
                            # Stop at certain keywords
                            if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "DATE"]):
                                break
                            # Check if it looks like address continuation
                            if re.search(r'(WARD|DIST|BLOCK|VILLAGE|TOWN)', next_line, re.I):
                                addr_parts.append(next_line)
                    
                    if addr_parts:
                        result["address"] = " ".join(addr_parts).title()
                        print(f"✅ SBI Address found: {result['address']}")
                        break
    
    # General pattern
    if not result["address"]:
        addr = []
        capture = False

        for line in lines:
            if "ADDRESS OF CUSTOMER" in line.upper() or "ADDRESS" in line.upper():
                capture = True
                continue

            if capture:
                if any(x in line for x in [
                    "PHONE","MICR","IFSC","ACCOUNT","BRANCH CODE"
                ]):
                    break
                addr.append(line)

        if addr:
            result["address"] = " ".join(addr).title()

    # =====================================================
    # ✅ ENHANCED DYNAMIC ACCOUNT NUMBER FALLBACK
    # =====================================================

    if not result["account_number"]:
        print("⚠️ Entering dynamic account number fallback...")

        candidates = []

        for i, line in enumerate(lines):

            # find all 10–18 digit numbers
            for m in re.finditer(r'\b\d{10,18}\b', line):

                num = m.group(0)

                # ✅ Skip obvious junk
                if num.startswith("0000"):
                    continue
                
                # ✅ CRITICAL: Skip if this is the CIF number
                if result.get("cif_number") and num == result["cif_number"]:
                    print(f"  ⏭️ Skipping CIF number: {num}")
                    continue

                score = 0
                context = line.upper()

                # ✅ Positive signals
                if any(k in context for k in ["ACCOUNT","A/C","AC NO"]):
                    score += 8
                    print(f"  ✅ Found {num} with ACCOUNT context (+8)")

                # Build window of nearby lines for context
                window = " ".join(
                    lines[max(0,i-2):min(len(lines),i+3)]
                ).upper()

                if "ACCOUNT" in window and "NO" in window:
                    score += 5
                    print(f"  ✅ Found {num} near 'ACCOUNT NO' (+5)")

                if "NAME" in window:
                    score += 1

                # ❌ Strong negative signals
                penalty_terms = [
                    "NOM", "MICR", "IFSC", "PIN", "OTP",
                    "HELPLINE", "AADHAAR", "PAN", "DOB", 
                    "DATE", "PHONE", "CIF", "CUSTOMER ID",
                    "OPENING", "REG NO", "CODE"
                ]
                
                for term in penalty_terms:
                    if term in window:
                        score -= 10
                        print(f"  ❌ Found {num} near '{term}' (-10)")
                        break

                # ✅ Length preference (typical account numbers)
                if 11 <= len(num) <= 14:
                    score += 3
                elif len(num) == 10:
                    score += 1

                print(f"  📊 Candidate: {num} | Score: {score}")
                candidates.append((num, score))

        if candidates:
            candidates.sort(key=lambda x: x[1], reverse=True)

            best_num, best_score = candidates[0]

            print(f"\n🏆 Best candidate: {best_num} with score {best_score}")

            if best_score > 0:
                result["account_number"] = best_num
                print(f"✅ Dynamic Account Selected: {best_num}")
            else:
                print(f"⚠️ Best score is {best_score}, not selecting any account number")

    return result
