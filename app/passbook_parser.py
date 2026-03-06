# import re
# from app.pdf_utils import extract_pdf_text_lines


# def parse_passbook(ocr_lines=None, file_url=None):

#     # =====================================================
#     # ✅ PDF → pdfplumber
#     # =====================================================
#     if file_url and file_url.lower().endswith(".pdf"):
#         pdf_lines = extract_pdf_text_lines(file_url)

#         if pdf_lines:
#             ocr_lines = pdf_lines
#         else:
#             print("⚠️ pdfplumber found no text, using OCR fallback")

#     if not ocr_lines:
#         raise ValueError("No OCR lines provided")

#     # =====================================================
#     # TEXT PREP
#     # =====================================================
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
#         "customer_id": None,
#         "email": None,
#         "mobile": None,
#         "micr": None,
#         "address": None,
#         "raw_text": texts
#     }

#     # =====================================================
#     # ✅ PREPROCESSING: Build label-value map for structured docs
#     # =====================================================
#     label_value_map = {}
    
#     # Detect if this is a structured table format (IOB-style)
#     is_structured = any("CUSTOMER DETAILS" in line for line in lines)
    
#     if is_structured:
#         print("📋 Detected structured document format - building label-value map")
        
#         i = 0
#         while i < len(lines):
#             line = lines[i]
            
#             # Check if this line is a label (ends with colon or is a known label)
#             is_label = (
#                 line.endswith(':') or
#                 line in ['CUSTOMER ID', 'ACCOUNT NO', 'ACCOUNT HOLDER NAME', 
#                         'CONTACT NO', 'EMAIL ID', 'IFS CODE', 'BRANCH CODE',
#                         'BRANCH ADDRESS', 'ADDRESS OF CUSTOMER']
#             )
            
#             if is_label:
#                 # Clean the label
#                 label = line.rstrip(':').strip()
                
#                 # Look for value in next line(s)
#                 value_parts = []
#                 j = i + 1
                
#                 # Collect value lines (those starting with colon or immediate next line)
#                 while j < len(lines):
#                     next_line = lines[j].strip()
                    
#                     # If starts with colon, it's definitely the value
#                     if next_line.startswith(':'):
#                         value_parts.append(next_line[1:].strip())
#                         j += 1
#                         continue
                    
#                     # If it's another label, stop
#                     if (next_line.endswith(':') or 
#                         next_line in ['CUSTOMER ID', 'ACCOUNT NO', 'ACCOUNT HOLDER NAME',
#                                      'CONTACT NO', 'EMAIL ID', 'IFS CODE', 'BRANCH CODE',
#                                      'BRANCH ADDRESS', 'ADDRESS OF CUSTOMER']):
#                         break
                    
#                     # If we already have a value and this looks like address continuation
#                     if value_parts and j == i + 1:
#                         value_parts.append(next_line)
#                         j += 1
#                         continue
                    
#                     # For multi-line values (like address), keep collecting
#                     if value_parts and not next_line.startswith(':'):
#                         # Check if it could be a continuation
#                         if len(next_line) > 5 and not re.search(r'^\d{15,}$', next_line):
#                             value_parts.append(next_line)
#                             j += 1
#                             continue
                    
#                     # Single value line after label
#                     if j == i + 1 and not next_line.startswith(':'):
#                         value_parts.append(next_line)
#                         j += 1
                    
#                     break
                
#                 if value_parts:
#                     label_value_map[label] = ' '.join(value_parts).strip()
#                     print(f"  📌 {label}: {label_value_map[label][:50]}...")
                
#                 i = j
#             else:
#                 i += 1
        
#         print(f"✅ Built map with {len(label_value_map)} entries\n")

#     # =====================================================
#     # 1. IFSC
#     # =====================================================
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["ifsc"]:
#         if 'IFS CODE' in label_value_map:
#             m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', label_value_map['IFS CODE'])
#             if m:
#                 result["ifsc"] = m.group(0)
#                 print(f"✅ IFSC from map: {result['ifsc']}")
    
#     # ✅ IMPROVED: Better IFSC pattern with IOB-specific handling
#     if not result["ifsc"]:
#         normalized_raw = re.sub(
#             r'\b([A-Z]{4})O([A-Z0-9]{6})\b',
#             r'\g<1>0\g<2>',
#             raw
#         )

#         # Look for IFS Code label (IOB format)
#         if "INDIAN OVERSEAS BANK" in raw or "IOB" in raw:
#             for i, line in enumerate(lines):
#                 if re.search(r'IFS\s*CODE', line, re.I):
#                     m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', line)
#                     if m:
#                         result["ifsc"] = m.group(0)
#                         print(f"✅ IOB IFSC found (same line): {result['ifsc']}")
#                         break
#                     if i+1 < len(lines):
#                         m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', lines[i+1])
#                         if m:
#                             result["ifsc"] = m.group(0)
#                             print(f"✅ IOB IFSC found (next line): {result['ifsc']}")
#                             break

#         # General IFSC pattern
#         if not result["ifsc"]:
#             m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', normalized_raw)
#             if m:
#                 result["ifsc"] = m.group(0)

#     # =====================================================
#     # 2. Bank name
#     # =====================================================
#     banks = [
#         ("KOTAK MAHINDRA BANK", ["KOTAK MAHINDRA", "KOTAK"]),
#         ("HDFC BANK", ["HDFC BANK", "HDFC"]),
#         ("ICICI BANK", ["ICICI BANK", "ICICI"]),
#         ("STATE BANK OF INDIA", ["STATE BANK OF INDIA", "STATE BANK", "SBI"]),
#         ("AXIS BANK", ["AXIS BANK", "AXIS"]),
#         ("INDUSIND BANK", ["INDUSIND BANK", "INDUSIND"]),
#         ("INDIAN OVERSEAS BANK", ["INDIAN OVERSEAS BANK", "INDIAN OVERSEAS", "IOB"])
#     ]

#     for bank_name, patterns in banks:
#         for pattern in patterns:
#             if pattern in raw:
#                 result["bank_name"] = bank_name.title()
#                 print(f"✅ Bank detected: {result['bank_name']}")
#                 break
#         if result["bank_name"]:
#             break

#     # =====================================================
#     # 5. CIF (MOVED BEFORE ACCOUNT NUMBER - CRITICAL!)
#     # =====================================================
    
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map:
#         if 'CUSTOMER ID' in label_value_map:
#             result["cif_number"] = label_value_map['CUSTOMER ID']
#             result["customer_id"] = label_value_map['CUSTOMER ID']
#             print(f"✅ CIF from map: {result['cif_number']}")
    
#     # ✅ IOB-SPECIFIC: Customer ID with label
#     if not result["cif_number"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
#         for i, line in enumerate(lines):
#             if re.search(r'CUSTOMER\s*ID', line, re.I):
#                 # Check for colon-separated value
#                 m = re.search(r'CUSTOMER\s*ID\s*:\s*(\d{6,20})', line, re.I)
#                 if m:
#                     result["cif_number"] = m.group(1)
#                     result["customer_id"] = m.group(1)
#                     print(f"✅ IOB Customer ID found: {result['cif_number']}")
#                     break
                
#                 # Check next line
#                 if i+1 < len(lines):
#                     m = re.search(r':\s*(\d{6,20})', lines[i+1])
#                     if not m:
#                         m = re.search(r'\d{6,20}', lines[i+1])
#                     if m:
#                         result["cif_number"] = m.group(1) if ':' in lines[i+1] else m.group(0)
#                         result["customer_id"] = result["cif_number"]
#                         print(f"✅ IOB Customer ID found (next line): {result['cif_number']}")
#                         break
    
#     # ✅ SBI-SPECIFIC: Positional extraction based on known structure
#     if not result["cif_number"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
#         print("🏦 Detected SBI passbook - using positional extraction")
        
#         for i, line in enumerate(lines):
#             # Look for MOP indicator - CIF usually follows
#             if "MOP" in line.upper() and "SINGLE" in line.upper():
#                 # Check next few lines for a 10-15 digit number (CIF)
#                 for j in range(1, 4):
#                     if i+j < len(lines):
#                         m = re.search(r'^\d{10,15}$', lines[i+j].strip())
#                         if m and not result["cif_number"]:
#                             result["cif_number"] = m.group(0)
#                             result["customer_id"] = m.group(0)
#                             print(f"✅ SBI CIF found after MOP: {result['cif_number']}")
#                             break
            
#             # Look for A/c Opening - Account number usually follows
#             if re.search(r'A/C.*OPENING', line.upper()):
#                 # Check next few lines for a 10-15 digit number (Account)
#                 for j in range(1, 4):
#                     if i+j < len(lines):
#                         m = re.search(r'^\d{10,15}$', lines[i+j].strip())
#                         if m and not result["account_number"]:
#                             # Make sure it's not the CIF we just found
#                             if not result.get("cif_number") or m.group(0) != result["cif_number"]:
#                                 result["account_number"] = m.group(0)
#                                 print(f"✅ SBI Account found after Opening Date: {result['account_number']}")
#                                 break
    
#     # Original pattern
#     if not result["cif_number"]:
#         m = re.search(r'(CUSTOMER\s*ID|CIF)\s*[:\-]?\s*(\d{6,20})', raw)
#         if m:
#             result["cif_number"] = m.group(2)
#             result["customer_id"] = m.group(2)

#     # ✅ ENHANCED: Label-based CIF extraction for various formats
#     if not result["cif_number"]:
#         for i, line in enumerate(lines):
#             # Look for "CIF Number" or "Customer ID" labels
#             if re.search(r'(CIF|CUSTOMER\s*ID).*NUMBER', line, re.I):
#                 # Check same line first
#                 m = re.search(r'\d{10,15}', line)
#                 if m:
#                     result["cif_number"] = m.group(0)
#                     result["customer_id"] = m.group(0)
#                     print(f"✅ CIF extracted (same line): {result['cif_number']}")
#                     break
#                 # Check next line
#                 if i+1 < len(lines):
#                     m = re.search(r'\d{10,15}', lines[i+1])
#                     if m:
#                         result["cif_number"] = m.group(0)
#                         result["customer_id"] = m.group(0)
#                         print(f"✅ CIF extracted (next line): {result['cif_number']}")
#                         break

#     # ✅ ADDITIONAL: Check for standalone CIF in structured format
#     if not result["cif_number"]:
#         for i, line in enumerate(lines):
#             if line.strip() in ["CIF NUMBER", "CIF NUMBER:", "CUSTOMER ID", "CUSTOMER ID:"]:
#                 if i+1 < len(lines):
#                     m = re.search(r'\d{10,15}', lines[i+1])
#                     if m:
#                         result["cif_number"] = m.group(0)
#                         result["customer_id"] = m.group(0)
#                         print(f"✅ CIF extracted (standalone): {result['cif_number']}")
#                         break

#     # =====================================================
#     # 3. Account Number (IMPROVED WITH PRIORITY LOGIC)
#     # =====================================================

#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["account_number"]:
#         if 'ACCOUNT NO' in label_value_map:
#             # Extract digits from the value
#             m = re.search(r'\d{10,18}', label_value_map['ACCOUNT NO'])
#             if m:
#                 result["account_number"] = m.group(0)
#                 print(f"✅ Account from map: {result['account_number']}")

#     # ✅ IOB-SPECIFIC: Direct label extraction with colon
#     if not result["account_number"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
#         print("🏦 Detected IOB passbook - using label extraction")
        
#         # Look for "Account No" with colon
#         for i, line in enumerate(lines):
#             if re.search(r'ACCOUNT\s*NO', line, re.I):
#                 # Check for colon-separated value on same line
#                 m = re.search(r'ACCOUNT\s*NO\s*:\s*(\d{10,18})', line, re.I)
#                 if m:
#                     result["account_number"] = m.group(1)
#                     print(f"✅ IOB Account found (same line): {result['account_number']}")
#                     break
                
#                 # Check next line
#                 if i+1 < len(lines):
#                     m = re.search(r':\s*(\d{10,18})', lines[i+1])
#                     if not m:
#                         m = re.search(r'\d{10,18}', lines[i+1])
#                     if m:
#                         result["account_number"] = m.group(1) if ':' in lines[i+1] else m.group(0)
#                         print(f"✅ IOB Account found (next line): {result['account_number']}")
#                         break

#     # ✅ PRIORITY 1: Explicit "Account No" with colon or nearby
#     if not result["account_number"]:
#         for i, line in enumerate(lines):
#             if re.search(r'ACCOUNT\s*NO\.?[:\-]?', line, re.I):
#                 # Check same line first
#                 parts = re.split(r'[:\-]', line)
#                 if len(parts) > 1:
#                     m = re.search(r'\d{10,18}', parts[-1])
#                     if m:
#                         result["account_number"] = m.group(0)
#                         print(f"✅ Account extracted (same line with delimiter): {result['account_number']}")
#                         break
                
#                 # Check same line without delimiter
#                 m = re.search(r'\d{10,18}', line)
#                 if m:
#                     result["account_number"] = m.group(0)
#                     print(f"✅ Account extracted (same line): {result['account_number']}")
#                     break
                
#                 # Check next line
#                 if i+1 < len(lines):
#                     m = re.search(r'\d{10,18}', lines[i+1])
#                     if m:
#                         result["account_number"] = m.group(0)
#                         print(f"✅ Account extracted (next line after label): {result['account_number']}")
#                         break

#     # PRIORITY 2: Pattern matching on raw text
#     if not result["account_number"]:
#         acc_patterns = [
#             r'ACCOUNT\s*(NO|NUMBER)\s*[:\-]?\s*(\d{9,18})',
#             r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})',
#             r'ACCOUNT\s*#\s*(\d{9,18})',
#             r'ACC(?:OUNT)?\s*NO\.?\s*[:\-]?\s*(\d{9,18})'
#         ]
        
#         for pat in acc_patterns:
#             m = re.search(pat, raw)
#             if m:
#                 result["account_number"] = m.group(m.lastindex)
#                 print(f"✅ Account extracted (pattern match): {result['account_number']}")
#                 break

#     # FALLBACK 1: "ACCOUNT" followed by number on next line
#     if not result["account_number"]:
#         for i, line in enumerate(lines):
#             if "ACCOUNT" in line and i + 1 < len(lines):
#                 m = re.search(r'\d{9,18}', lines[i + 1])
#                 if m:
#                     result["account_number"] = m.group(0)
#                     print(f"✅ Account extracted (fallback 1): {result['account_number']}")
#                     break

#     # FALLBACK 2: "A/C" or "ACCOUNT" with "NO" 
#     if not result["account_number"]:
#         for i, line in enumerate(lines):
#             if re.search(r'(A\/C|ACCOUNT).*NO', line, re.I):
#                 for j in range(1, 3):
#                     if i + j < len(lines):
#                         candidate = lines[i + j].replace(":", "").strip()
#                         m = re.search(r'\d{9,18}', candidate)
#                         if m:
#                             result["account_number"] = m.group(0)
#                             print(f"✅ Account extracted (fallback 2): {result['account_number']}")
#                             break
#                 if result["account_number"]:
#                     break

#     # =====================================================
#     # 4. Branch
#     # =====================================================
    
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["branch"]:
#         if 'BRANCH ADDRESS' in label_value_map:
#             branch = label_value_map['BRANCH ADDRESS']
#             # Clean up if it accidentally got account number
#             if not re.search(r'^\d{10,}$', branch):
#                 result["branch"] = branch.title()
#                 print(f"✅ Branch from map: {result['branch']}")
    
#     # ✅ IOB-SPECIFIC: Branch from "Branch Address" label
#     if not result["branch"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
#         for i, line in enumerate(lines):
#             if re.search(r'BRANCH\s*ADDRESS', line, re.I):
#                 # Branch address is usually on next lines
#                 branch_parts = []
#                 for j in range(1, 4):
#                     if i+j < len(lines):
#                         next_line = lines[i+j].strip()
#                         # Stop at "Address of Customer" or other major sections
#                         if any(x in next_line.upper() for x in ["ADDRESS OF CUSTOMER", "S/O", "CUSTOMER DETAILS"]):
#                             break
#                         # Clean colons
#                         if next_line.startswith(':'):
#                             next_line = next_line[1:].strip()
#                         # Skip if it's a long digit-only string (account number)
#                         if re.search(r'^\d{10,}$', next_line):
#                             continue
#                         if len(next_line) > 2 and not re.search(r'^\d+$', next_line):
#                             branch_parts.append(next_line)
                
#                 if branch_parts:
#                     # First line is usually the main branch name
#                     result["branch"] = branch_parts[0].title()
#                     print(f"✅ IOB Branch found: {result['branch']}")
#                     break
    
#     # ✅ SBI-SPECIFIC: Branch appears in format "Branch: ACB BRANCHNAME"
#     if not result["branch"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
#         # Look for "ACB" or "AT & PO" patterns
#         m = re.search(r'(ACB|BRANCH:)\s*([A-Z\s]+)', raw)
#         if m:
#             result["branch"] = m.group(2).strip().title()
#             print(f"✅ SBI Branch found: {result['branch']}")
        
#         if not result["branch"]:
#             m = re.search(r'AT\s*&\s*PO\s*:\s*([A-Z\s]+)', raw)
#             if m:
#                 result["branch"] = m.group(1).strip().title()
#                 print(f"✅ SBI Branch found (AT & PO): {result['branch']}")
    
#     # General pattern
#     if not result["branch"]:
#         m = re.search(r'BRANCH\s*[:\-]?\s*([A-Z\- ]+)', raw)
#         if m:
#             result["branch"] = m.group(1).title().strip()

#     # LABEL-BASED BRANCH FIX
#     if not result["branch"]:
#         for i, line in enumerate(lines):
#             if "BRANCH ADDRESS" in line.upper():
#                 if i+1 < len(lines):
#                     result["branch"] = lines[i+1].title()
#                 break

#     # =====================================================
#     # 6. Account Holder Name
#     # =====================================================
    
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["account_holder_name"]:
#         if 'ACCOUNT HOLDER NAME' in label_value_map:
#             name = label_value_map['ACCOUNT HOLDER NAME']
#             # Clean up titles
#             name = re.sub(r'\bMR\.?\s*', '', name, flags=re.I)
#             name = re.sub(r'\bMRS\.?\s*', '', name, flags=re.I)
#             name = re.sub(r'\bMS\.?\s*', '', name, flags=re.I)
#             # Extract only text, not numbers
#             if not re.search(r'^\d+$', name) and len(name) > 2:
#                 result["account_holder_name"] = name.title()
#                 print(f"✅ Name from map: {result['account_holder_name']}")
    
#     # ✅ IOB-SPECIFIC: Account Holder Name with label
#     if not result["account_holder_name"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
#         for i, line in enumerate(lines):
#             if re.search(r'ACCOUNT\s*HOLDER\s*NAME', line, re.I):
#                 # Check for colon-separated value
#                 m = re.search(r'ACCOUNT\s*HOLDER\s*NAME\s*:\s*(.+)', line, re.I)
#                 if m:
#                     name = m.group(1).strip()
#                     # Clean up
#                     name = re.sub(r'\bMR\.?\s*', '', name, flags=re.I)
#                     name = re.sub(r'\bMRS\.?\s*', '', name, flags=re.I)
#                     name = re.sub(r'\bMS\.?\s*', '', name, flags=re.I)
#                     if len(name) > 2 and not re.search(r'^\d+$', name):
#                         result["account_holder_name"] = name.title()
#                         print(f"✅ IOB Name found: {result['account_holder_name']}")
#                         break
                
#                 # Check next line
#                 if i+1 < len(lines):
#                     next_line = lines[i+1].strip()
#                     if ':' in next_line:
#                         name = next_line.split(':')[-1].strip()
#                     else:
#                         name = next_line
                    
#                     # Clean up
#                     name = re.sub(r'\bMR\.?\s*', '', name, flags=re.I)
#                     name = re.sub(r'\bMRS\.?\s*', '', name, flags=re.I)
#                     name = re.sub(r'\bMS\.?\s*', '', name, flags=re.I)
                    
#                     if len(name) > 2 and not re.search(r'^\d+$', name):
#                         result["account_holder_name"] = name.title()
#                         print(f"✅ IOB Name found (next line): {result['account_holder_name']}")
#                         break
    
#     # ✅ SBI-SPECIFIC: Name appears after "Name:" label or before S/D/H/o
#     if not result["account_holder_name"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
#         for i, line in enumerate(lines):
#             # Look for "Name:" label
#             if re.search(r'NAME\s*:', line, re.I):
#                 parts = re.split(r':', line)
#                 if len(parts) > 1:
#                     name_candidate = parts[1].strip()
#                     # Clean up common OCR artifacts
#                     name_candidate = re.sub(r'\bMR\.?\s*', '', name_candidate, flags=re.I)
#                     name_candidate = re.sub(r'\bMD\.?\s*', '', name_candidate, flags=re.I)
#                     if len(name_candidate) > 3 and not re.search(r'\d', name_candidate):
#                         result["account_holder_name"] = name_candidate.title()
#                         print(f"✅ SBI Name found (after label): {result['account_holder_name']}")
#                         break
            
#             # Look for S/D/H/o pattern (Son/Daughter/Husband of)
#             if re.search(r'S/D/H/O', line, re.I):
#                 # Name should be on previous line or at start of this line
#                 if i > 0:
#                     prev_line = lines[i-1].strip()
#                     # Clean up
#                     prev_line = re.sub(r'\bMR\.?\s*', '', prev_line, flags=re.I)
#                     prev_line = re.sub(r'\bMD\.?\s*', '', prev_line, flags=re.I)
#                     if len(prev_line) > 3 and not re.search(r'\d', prev_line):
#                         if not any(x in prev_line.upper() for x in ["BANK", "STATEMENT", "ADDRESS", "BRANCH"]):
#                             result["account_holder_name"] = prev_line.title()
#                             print(f"✅ SBI Name found (before S/D/H/o): {result['account_holder_name']}")
#                             break
    
#     # General pattern matching
#     if not result["account_holder_name"]:
#         for line in lines[:12]:
#             if re.fullmatch(r'[A-Z][A-Z\s\.]{5,}', line):
#                 if not any(x in line for x in [
#                     "BANK","STATEMENT","ADDRESS",
#                     "BRANCH","IFSC","MICR","TIPS","SECURE"
#                 ]):
#                     result["account_holder_name"] = line.title()
#                     break

#     # LABEL-BASED NAME FIX
#     if not result["account_holder_name"]:
#         for i, line in enumerate(lines):

#             if re.search(r'(ACCOUNT\s*HOLDER|NAME)\s*[:\-]?', line, re.I):

#                 parts = re.split(r':', line)
#                 if len(parts) > 1 and parts[1].strip():
#                     result["account_holder_name"] = parts[1].title().strip()
#                     break

#                 if i+1 < len(lines):
#                     name = lines[i+1].strip()
#                     if not re.search(r'\d', name) and len(name) > 3:
#                         result["account_holder_name"] = name.title()
#                         break

#     # =====================================================
#     # 7. Email
#     # =====================================================
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["email"]:
#         if 'EMAIL ID' in label_value_map:
#             email_text = label_value_map['EMAIL ID']
#             # Look for email pattern
#             m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', email_text.lower())
#             if m:
#                 result["email"] = m.group(0)
#                 print(f"✅ Email from map: {result['email']}")
    
#     # ✅ IMPROVED: Better email pattern matching
#     if not result["email"]:
#         emails = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', raw)
#         if emails:
#             # Filter out invalid emails
#             valid_emails = [e.lower() for e in emails if not e.startswith(('http', 'www'))]
#             if valid_emails:
#                 result["email"] = valid_emails[0]

#     # =====================================================
#     # 8. Mobile
#     # =====================================================
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["mobile"]:
#         if 'CONTACT NO' in label_value_map:
#             m = re.search(r'[6-9]\d{9}', label_value_map['CONTACT NO'])
#             if m:
#                 result["mobile"] = m.group(0)
#                 print(f"✅ Mobile from map: {result['mobile']}")
    
#     # ✅ IMPROVED: Better mobile pattern with label checking
#     if not result["mobile"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
#         for i, line in enumerate(lines):
#             if re.search(r'CONTACT\s*NO', line, re.I):
#                 m = re.search(r'[6-9]\d{9}', line)
#                 if m:
#                     result["mobile"] = m.group(0)
#                     break
#                 if i+1 < len(lines):
#                     m = re.search(r'[6-9]\d{9}', lines[i+1])
#                     if m:
#                         result["mobile"] = m.group(0)
#                         break
    
#     if not result["mobile"]:
#         m = re.search(r'\b[6-9]\d{9}\b', raw)
#         if m:
#             result["mobile"] = m.group(0)

#     # =====================================================
#     # 9. MICR
#     # =====================================================
#     m = re.search(r'MICR.*?(\d{9})', raw)
#     if m:
#         result["micr"] = m.group(1)

#     # =====================================================
#     # 10. Address
#     # =====================================================
    
#     # ✅ STRUCTURED DOCS: Use label-value map first
#     if label_value_map and not result["address"]:
#         if 'ADDRESS OF CUSTOMER' in label_value_map:
#             address = label_value_map['ADDRESS OF CUSTOMER']
#             # Clean up if it accidentally got account number
#             if not re.search(r'^\d{10,}$', address):
#                 result["address"] = address.title()
#                 print(f"✅ Address from map: {result['address']}")
    
#     # ✅ IOB-SPECIFIC: Address from "Address of Customer" label
#     if not result["address"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
#         for i, line in enumerate(lines):
#             if re.search(r'ADDRESS\s*OF\s*CUSTOMER', line, re.I):
#                 # Collect next few lines as address
#                 addr_parts = []
#                 for j in range(1, 5):
#                     if i+j < len(lines):
#                         next_line = lines[i+j].strip()
#                         # Stop at certain keywords
#                         if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "BRANCH CODE", "CUSTOMER"]):
#                             break
#                         # Clean colons if present
#                         if next_line.startswith(':'):
#                             next_line = next_line[1:].strip()
#                         # Skip if it's account number
#                         if re.search(r'^\d{10,}$', next_line):
#                             continue
#                         if len(next_line) > 2:
#                             addr_parts.append(next_line)
                
#                 if addr_parts:
#                     result["address"] = " ".join(addr_parts).title()
#                     print(f"✅ IOB Address found: {result['address']}")
#                     break
    
#     # ✅ SBI-SPECIFIC: Address often in S/O: format
#     if not result["address"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
#         for i, line in enumerate(lines):
#             if re.search(r'S/O:', line, re.I):
#                 # Extract everything after S/O:
#                 parts = re.split(r'S/O:', line, flags=re.I)
#                 if len(parts) > 1:
#                     addr_parts = [parts[1].strip()]
#                     # Check next few lines for continuation
#                     for j in range(1, 4):
#                         if i+j < len(lines):
#                             next_line = lines[i+j].strip()
#                             # Stop at certain keywords
#                             if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "DATE"]):
#                                 break
#                             # Check if it looks like address continuation
#                             if re.search(r'(WARD|DIST|BLOCK|VILLAGE|TOWN)', next_line, re.I):
#                                 addr_parts.append(next_line)
                    
#                     if addr_parts:
#                         result["address"] = " ".join(addr_parts).title()
#                         print(f"✅ SBI Address found: {result['address']}")
#                         break
    
#     # General pattern
#     if not result["address"]:
#         addr = []
#         capture = False

#         for line in lines:
#             if "ADDRESS OF CUSTOMER" in line.upper() or "ADDRESS" in line.upper():
#                 capture = True
#                 continue

#             if capture:
#                 if any(x in line for x in [
#                     "PHONE","MICR","IFSC","ACCOUNT","BRANCH CODE"
#                 ]):
#                     break
#                 addr.append(line)

#         if addr:
#             result["address"] = " ".join(addr).title()

#     # =====================================================
#     # ✅ ENHANCED DYNAMIC ACCOUNT NUMBER FALLBACK
#     # =====================================================

#     if not result["account_number"]:
#         print("⚠️ Entering dynamic account number fallback...")

#         candidates = []

#         for i, line in enumerate(lines):

#             # find all 10–18 digit numbers
#             for m in re.finditer(r'\b\d{10,18}\b', line):

#                 num = m.group(0)

#                 # ✅ Skip obvious junk
#                 if num.startswith("0000"):
#                     continue
                
#                 # ✅ CRITICAL: Skip if this is the CIF number
#                 if result.get("cif_number") and num == result["cif_number"]:
#                     print(f"  ⏭️ Skipping CIF number: {num}")
#                     continue

#                 score = 0
#                 context = line.upper()

#                 # ✅ Positive signals
#                 if any(k in context for k in ["ACCOUNT","A/C","AC NO"]):
#                     score += 8
#                     print(f"  ✅ Found {num} with ACCOUNT context (+8)")

#                 # Build window of nearby lines for context
#                 window = " ".join(
#                     lines[max(0,i-2):min(len(lines),i+3)]
#                 ).upper()

#                 if "ACCOUNT" in window and "NO" in window:
#                     score += 5
#                     print(f"  ✅ Found {num} near 'ACCOUNT NO' (+5)")

#                 if "NAME" in window:
#                     score += 1

#                 # ❌ Strong negative signals
#                 penalty_terms = [
#                     "NOM", "MICR", "IFSC", "PIN", "OTP",
#                     "HELPLINE", "AADHAAR", "PAN", "DOB", 
#                     "DATE", "PHONE", "CIF", "CUSTOMER ID",
#                     "OPENING", "REG NO", "CODE"
#                 ]
                
#                 for term in penalty_terms:
#                     if term in window:
#                         score -= 10
#                         print(f"  ❌ Found {num} near '{term}' (-10)")
#                         break

#                 # ✅ Length preference (typical account numbers)
#                 if 11 <= len(num) <= 14:
#                     score += 3
#                 elif len(num) == 10:
#                     score += 1

#                 print(f"  📊 Candidate: {num} | Score: {score}")
#                 candidates.append((num, score))

#         if candidates:
#             candidates.sort(key=lambda x: x[1], reverse=True)

#             best_num, best_score = candidates[0]

#             print(f"\n🏆 Best candidate: {best_num} with score {best_score}")

#             if best_score > 0:
#                 result["account_number"] = best_num
#                 print(f"✅ Dynamic Account Selected: {best_num}")
#             else:
#                 print(f"⚠️ Best score is {best_score}, not selecting any account number")

#     return result
import re
from app.pdf_utils import extract_pdf_text_lines
from app.name_extractor import extract_customer_name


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
    # ✅ PREPROCESSING: Build label-value map for structured docs
    # =====================================================
    label_value_map = {}

    is_structured = any("CUSTOMER DETAILS" in line for line in lines)

    if is_structured:
        print("📋 Detected structured document format - building label-value map")

        i = 0
        while i < len(lines):
            line = lines[i]

            is_label = (
                line.endswith(':') or
                line in ['CUSTOMER ID', 'ACCOUNT NO', 'ACCOUNT HOLDER NAME',
                         'CONTACT NO', 'EMAIL ID', 'IFS CODE', 'BRANCH CODE',
                         'BRANCH ADDRESS', 'ADDRESS OF CUSTOMER']
            )

            if is_label:
                label = line.rstrip(':').strip()
                value_parts = []
                j = i + 1

                while j < len(lines):
                    next_line = lines[j].strip()

                    if next_line.startswith(':'):
                        value_parts.append(next_line[1:].strip())
                        j += 1
                        continue

                    if (next_line.endswith(':') or
                            next_line in ['CUSTOMER ID', 'ACCOUNT NO', 'ACCOUNT HOLDER NAME',
                                          'CONTACT NO', 'EMAIL ID', 'IFS CODE', 'BRANCH CODE',
                                          'BRANCH ADDRESS', 'ADDRESS OF CUSTOMER']):
                        break

                    if value_parts and j == i + 1:
                        value_parts.append(next_line)
                        j += 1
                        continue

                    if value_parts and not next_line.startswith(':'):
                        if len(next_line) > 5 and not re.search(r'^\d{15,}$', next_line):
                            value_parts.append(next_line)
                            j += 1
                            continue

                    if j == i + 1 and not next_line.startswith(':'):
                        value_parts.append(next_line)
                        j += 1

                    break

                if value_parts:
                    label_value_map[label] = ' '.join(value_parts).strip()

                i = j
            else:
                i += 1

    # =====================================================
    # 1. IFSC
    # =====================================================
    if label_value_map and not result["ifsc"]:
        if 'IFS CODE' in label_value_map:
            m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', label_value_map['IFS CODE'])
            if m:
                result["ifsc"] = m.group(0)

    if not result["ifsc"]:
        normalized_raw = re.sub(r'\b([A-Z]{4})O([A-Z0-9]{6})\b', r'\g<1>0\g<2>', raw)

        if "INDIAN OVERSEAS BANK" in raw or "IOB" in raw:
            for i, line in enumerate(lines):
                if re.search(r'IFS\s*CODE', line, re.I):
                    m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', line)
                    if m:
                        result["ifsc"] = m.group(0)
                        break
                    if i + 1 < len(lines):
                        m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', lines[i + 1])
                        if m:
                            result["ifsc"] = m.group(0)
                            break

        if not result["ifsc"]:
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
        ("INDIAN OVERSEAS BANK", ["INDIAN OVERSEAS BANK", "INDIAN OVERSEAS", "IOB"]),
        ("IDFC FIRST BANK", ["IDFC FIRST", "IDFC"]),
        ("PUNJAB NATIONAL BANK", ["PUNJAB NATIONAL BANK", "PNB"]),
        ("BANK OF BARODA", ["BANK OF BARODA", "BOB"]),
        ("CANARA BANK", ["CANARA BANK", "CANARA"]),
        ("UNION BANK OF INDIA", ["UNION BANK OF INDIA", "UNION BANK"]),
        ("CENTRAL BANK OF INDIA", ["CENTRAL BANK OF INDIA", "CENTRAL BANK"]),
        ("BANK OF INDIA", ["BANK OF INDIA", "BOI"]),
        ("INDIAN BANK", ["INDIAN BANK"]),
        ("IDBI BANK", ["IDBI BANK", "IDBI"]),
        ("YES BANK", ["YES BANK"]),
        ("FEDERAL BANK", ["FEDERAL BANK"]),
        ("INDUSIND BANK", ["INDUSIND BANK", "INDUSIND"]),
        ("UCO BANK", ["UCO BANK", "UCO"]),
        ("KARUR VYSYA BANK", ["KARUR VYSYA"]),
    ]

    for bank_name, patterns in banks:
        for pattern in patterns:
            if pattern in raw:
                result["bank_name"] = bank_name.title()
                break
        if result["bank_name"]:
            break

    # =====================================================
    # 5. CIF (BEFORE ACCOUNT NUMBER)
    # =====================================================
    if label_value_map:
        if 'CUSTOMER ID' in label_value_map:
            result["cif_number"] = label_value_map['CUSTOMER ID']
            result["customer_id"] = label_value_map['CUSTOMER ID']

    if not result["cif_number"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'CUSTOMER\s*ID', line, re.I):
                m = re.search(r'CUSTOMER\s*ID\s*:\s*(\d{6,20})', line, re.I)
                if m:
                    result["cif_number"] = m.group(1)
                    result["customer_id"] = m.group(1)
                    break
                if i + 1 < len(lines):
                    m = re.search(r':\s*(\d{6,20})', lines[i + 1])
                    if not m:
                        m = re.search(r'\d{6,20}', lines[i + 1])
                    if m:
                        result["cif_number"] = m.group(1) if ':' in lines[i + 1] else m.group(0)
                        result["customer_id"] = result["cif_number"]
                        break

    if not result["cif_number"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if "MOP" in line.upper() and "SINGLE" in line.upper():
                for j in range(1, 4):
                    if i + j < len(lines):
                        m = re.search(r'^\d{10,15}$', lines[i + j].strip())
                        if m and not result["cif_number"]:
                            result["cif_number"] = m.group(0)
                            result["customer_id"] = m.group(0)
                            break

    if not result["cif_number"]:
        m = re.search(r'(CUSTOMER\s*ID|CIF)\s*[:\-]?\s*(\d{6,20})', raw)
        if m:
            result["cif_number"] = m.group(2)
            result["customer_id"] = m.group(2)

    if not result["cif_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(CIF|CUSTOMER\s*ID).*NUMBER', line, re.I):
                m = re.search(r'\d{10,15}', line)
                if m:
                    result["cif_number"] = m.group(0)
                    result["customer_id"] = m.group(0)
                    break
                if i + 1 < len(lines):
                    m = re.search(r'\d{10,15}', lines[i + 1])
                    if m:
                        result["cif_number"] = m.group(0)
                        result["customer_id"] = m.group(0)
                        break

    if not result["cif_number"]:
        for i, line in enumerate(lines):
            if line.strip() in ["CIF NUMBER", "CIF NUMBER:", "CUSTOMER ID", "CUSTOMER ID:"]:
                if i + 1 < len(lines):
                    m = re.search(r'\d{10,15}', lines[i + 1])
                    if m:
                        result["cif_number"] = m.group(0)
                        result["customer_id"] = m.group(0)
                        break

    # =====================================================
    # 3. Account Number
    # =====================================================
    if label_value_map and not result["account_number"]:
        if 'ACCOUNT NO' in label_value_map:
            m = re.search(r'\d{10,18}', label_value_map['ACCOUNT NO'])
            if m:
                result["account_number"] = m.group(0)

    if not result["account_number"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*NO', line, re.I):
                m = re.search(r'ACCOUNT\s*NO\s*:\s*(\d{10,18})', line, re.I)
                if m:
                    result["account_number"] = m.group(1)
                    break
                if i + 1 < len(lines):
                    m = re.search(r':\s*(\d{10,18})', lines[i + 1])
                    if not m:
                        m = re.search(r'\d{10,18}', lines[i + 1])
                    if m:
                        result["account_number"] = m.group(1) if ':' in lines[i + 1] else m.group(0)
                        break

    if not result["account_number"]:
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*NO\.?[:\-]?', line, re.I):
                parts = re.split(r'[:\-]', line)
                if len(parts) > 1:
                    m = re.search(r'\d{10,18}', parts[-1])
                    if m:
                        result["account_number"] = m.group(0)
                        break
                m = re.search(r'\d{10,18}', line)
                if m:
                    result["account_number"] = m.group(0)
                    break
                if i + 1 < len(lines):
                    m = re.search(r'\d{10,18}', lines[i + 1])
                    if m:
                        result["account_number"] = m.group(0)
                        break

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
                break

    if not result["account_number"]:
        for i, line in enumerate(lines):
            if "ACCOUNT" in line and i + 1 < len(lines):
                m = re.search(r'\d{9,18}', lines[i + 1])
                if m:
                    result["account_number"] = m.group(0)
                    break

    if not result["account_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(A\/C|ACCOUNT).*NO', line, re.I):
                for j in range(1, 3):
                    if i + j < len(lines):
                        candidate = lines[i + j].replace(":", "").strip()
                        m = re.search(r'\d{9,18}', candidate)
                        if m:
                            result["account_number"] = m.group(0)
                            break
                if result["account_number"]:
                    break

    # =====================================================
    # 4. Branch
    # =====================================================
    if label_value_map and not result["branch"]:
        if 'BRANCH ADDRESS' in label_value_map:
            branch = label_value_map['BRANCH ADDRESS']
            if not re.search(r'^\d{10,}$', branch):
                result["branch"] = branch.title()

    if not result["branch"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'BRANCH\s*ADDRESS', line, re.I):
                branch_parts = []
                for j in range(1, 4):
                    if i + j < len(lines):
                        next_line = lines[i + j].strip()
                        if any(x in next_line.upper() for x in ["ADDRESS OF CUSTOMER", "S/O", "CUSTOMER DETAILS"]):
                            break
                        if next_line.startswith(':'):
                            next_line = next_line[1:].strip()
                        if re.search(r'^\d{10,}$', next_line):
                            continue
                        if len(next_line) > 2 and not re.search(r'^\d+$', next_line):
                            branch_parts.append(next_line)
                if branch_parts:
                    result["branch"] = branch_parts[0].title()
                    break

    if not result["branch"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        m = re.search(r'(ACB|BRANCH:)\s*([A-Z\s]+)', raw)
        if m:
            result["branch"] = m.group(2).strip().title()
        if not result["branch"]:
            m = re.search(r'AT\s*&\s*PO\s*:\s*([A-Z\s]+)', raw)
            if m:
                result["branch"] = m.group(1).strip().title()

    if not result["branch"]:
        m = re.search(r'BRANCH\s*[:\-]?\s*([A-Z\- ]+)', raw)
        if m:
            result["branch"] = m.group(1).title().strip()

    if not result["branch"]:
        for i, line in enumerate(lines):
            if "BRANCH ADDRESS" in line.upper():
                if i + 1 < len(lines):
                    result["branch"] = lines[i + 1].title()
                break

    # =====================================================
    # 6. Account Holder Name — SMART EXTRACTOR
    # =====================================================

    # ✅ PRIORITY 1: Structured label-value map
    if label_value_map and not result["account_holder_name"]:
        if 'ACCOUNT HOLDER NAME' in label_value_map:
            name = label_value_map['ACCOUNT HOLDER NAME']
            name = re.sub(r'\b(MR|MRS|MS|DR|SHRI|SMT)\.?\s*', '', name, flags=re.I).strip()
            if not re.search(r'^\d+$', name) and len(name) > 2:
                result["account_holder_name"] = name.title()

    # ✅ PRIORITY 2: IOB label extraction
    if not result["account_holder_name"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*HOLDER\s*NAME', line, re.I):
                m = re.search(r'ACCOUNT\s*HOLDER\s*NAME\s*:\s*(.+)', line, re.I)
                if m:
                    name = re.sub(r'\b(MR|MRS|MS|DR|SHRI|SMT)\.?\s*', '', m.group(1).strip(), flags=re.I)
                    if len(name) > 2 and not re.search(r'^\d+$', name):
                        result["account_holder_name"] = name.title()
                        break
                if i + 1 < len(lines):
                    next_line = lines[i + 1].strip()
                    name = next_line.split(':')[-1].strip() if ':' in next_line else next_line
                    name = re.sub(r'\b(MR|MRS|MS|DR|SHRI|SMT)\.?\s*', '', name, flags=re.I).strip()
                    if len(name) > 2 and not re.search(r'^\d+$', name):
                        result["account_holder_name"] = name.title()
                        break

    # ✅ PRIORITY 3: SBI label extraction
    if not result["account_holder_name"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if re.search(r'NAME\s*:', line, re.I):
                parts = re.split(r':', line)
                if len(parts) > 1:
                    name = re.sub(r'\b(MR|MRS|MS|MD|DR)\.?\s*', '', parts[1].strip(), flags=re.I)
                    if len(name) > 3 and not re.search(r'\d', name):
                        result["account_holder_name"] = name.title()
                        break
            if re.search(r'S/D/H/O', line, re.I) and i > 0:
                prev = re.sub(r'\b(MR|MRS|MS|MD|DR)\.?\s*', '', lines[i - 1].strip(), flags=re.I)
                if len(prev) > 3 and not re.search(r'\d', prev):
                    if not any(x in prev.upper() for x in ["BANK", "STATEMENT", "ADDRESS", "BRANCH"]):
                        result["account_holder_name"] = prev.title()
                        break

    # ✅ PRIORITY 4: spaCy NER + anchor regex + heuristic (name_extractor)
    if not result["account_holder_name"]:
        result["account_holder_name"] = extract_customer_name(texts, raw)

    # ✅ PRIORITY 5: General pattern fallback
    if not result["account_holder_name"]:
        for line in lines[:12]:
            if re.fullmatch(r'[A-Z][A-Z\s\.]{5,}', line):
                if not any(x in line for x in [
                    "BANK", "STATEMENT", "ADDRESS",
                    "BRANCH", "IFSC", "MICR", "TIPS", "SECURE"
                ]):
                    result["account_holder_name"] = line.title()
                    break

    # ✅ PRIORITY 6: Label-based name fix
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            if re.search(r'(ACCOUNT\s*HOLDER|NAME)\s*[:\-]?', line, re.I):
                parts = re.split(r':', line)
                if len(parts) > 1 and parts[1].strip():
                    result["account_holder_name"] = parts[1].title().strip()
                    break
                if i + 1 < len(lines):
                    name = lines[i + 1].strip()
                    if not re.search(r'\d', name) and len(name) > 3:
                        result["account_holder_name"] = name.title()
                        break

    # =====================================================
    # 7. Email
    # =====================================================
    if label_value_map and not result["email"]:
        if 'EMAIL ID' in label_value_map:
            m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', label_value_map['EMAIL ID'].lower())
            if m:
                result["email"] = m.group(0)

    if not result["email"]:
        emails = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', raw)
        if emails:
            valid_emails = [e.lower() for e in emails if not e.startswith(('http', 'www'))]
            if valid_emails:
                result["email"] = valid_emails[0]

    # =====================================================
    # 8. Mobile
    # =====================================================
    if label_value_map and not result["mobile"]:
        if 'CONTACT NO' in label_value_map:
            m = re.search(r'[6-9]\d{9}', label_value_map['CONTACT NO'])
            if m:
                result["mobile"] = m.group(0)

    if not result["mobile"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'CONTACT\s*NO', line, re.I):
                m = re.search(r'[6-9]\d{9}', line)
                if m:
                    result["mobile"] = m.group(0)
                    break
                if i + 1 < len(lines):
                    m = re.search(r'[6-9]\d{9}', lines[i + 1])
                    if m:
                        result["mobile"] = m.group(0)
                        break

    if not result["mobile"]:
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
    if label_value_map and not result["address"]:
        if 'ADDRESS OF CUSTOMER' in label_value_map:
            address = label_value_map['ADDRESS OF CUSTOMER']
            if not re.search(r'^\d{10,}$', address):
                result["address"] = address.title()

    if not result["address"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ADDRESS\s*OF\s*CUSTOMER', line, re.I):
                addr_parts = []
                for j in range(1, 5):
                    if i + j < len(lines):
                        next_line = lines[i + j].strip()
                        if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "BRANCH CODE", "CUSTOMER"]):
                            break
                        if next_line.startswith(':'):
                            next_line = next_line[1:].strip()
                        if re.search(r'^\d{10,}$', next_line):
                            continue
                        if len(next_line) > 2:
                            addr_parts.append(next_line)
                if addr_parts:
                    result["address"] = " ".join(addr_parts).title()
                    break

    if not result["address"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if re.search(r'S/O:', line, re.I):
                parts = re.split(r'S/O:', line, flags=re.I)
                if len(parts) > 1:
                    addr_parts = [parts[1].strip()]
                    for j in range(1, 4):
                        if i + j < len(lines):
                            next_line = lines[i + j].strip()
                            if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "DATE"]):
                                break
                            if re.search(r'(WARD|DIST|BLOCK|VILLAGE|TOWN)', next_line, re.I):
                                addr_parts.append(next_line)
                    if addr_parts:
                        result["address"] = " ".join(addr_parts).title()
                        break

    if not result["address"]:
        addr = []
        capture = False
        for line in lines:
            if "ADDRESS OF CUSTOMER" in line.upper() or "ADDRESS" in line.upper():
                capture = True
                continue
            if capture:
                if any(x in line for x in ["PHONE", "MICR", "IFSC", "ACCOUNT", "BRANCH CODE"]):
                    break
                addr.append(line)
        if addr:
            result["address"] = " ".join(addr).title()

    # =====================================================
    # ✅ DYNAMIC ACCOUNT NUMBER FALLBACK
    # =====================================================
    if not result["account_number"]:
        print("⚠️ Entering dynamic account number fallback...")
        candidates = []

        for i, line in enumerate(lines):
            for m in re.finditer(r'\b\d{10,18}\b', line):
                num = m.group(0)

                if num.startswith("0000"):
                    continue
                if result.get("cif_number") and num == result["cif_number"]:
                    continue

                score = 0
                context = line.upper()
                window = " ".join(lines[max(0, i - 2):min(len(lines), i + 3)]).upper()

                if any(k in context for k in ["ACCOUNT", "A/C", "AC NO"]):
                    score += 8
                if "ACCOUNT" in window and "NO" in window:
                    score += 5
                if "NAME" in window:
                    score += 1

                penalty_terms = ["NOM", "MICR", "IFSC", "PIN", "OTP",
                                  "HELPLINE", "AADHAAR", "PAN", "DOB",
                                  "DATE", "PHONE", "CIF", "CUSTOMER ID",
                                  "OPENING", "REG NO", "CODE"]
                for term in penalty_terms:
                    if term in window:
                        score -= 10
                        break

                if 11 <= len(num) <= 14:
                    score += 3
                elif len(num) == 10:
                    score += 1

                candidates.append((num, score))

        if candidates:
            candidates.sort(key=lambda x: x[1], reverse=True)
            best_num, best_score = candidates[0]
            if best_score > 0:
                result["account_number"] = best_num

    return result
