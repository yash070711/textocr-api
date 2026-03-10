import os
import re
import logging

import cv2
import numpy as np
import pdfplumber
from paddleocr import PaddleOCR


# -----------------------
# INIT OCR ENGINE (singleton)
# -----------------------
logging.getLogger("ppocr").setLevel(logging.ERROR)

_ocr_engine = PaddleOCR(lang="en")


# -----------------------
# NORMALIZE
# -----------------------
def normalize_ocr_text(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"\(CID:\d+\)", "", text)        # strip OCR noise tags like (CID:13)
    text = re.sub(r"[|₹€©]", " ", text)
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    text = text.replace(",", "")
    return text.upper().strip()


# -----------------------
# IMAGE PREPROCESS
# -----------------------
def preprocess_image(image_path: str) -> str:
    img  = cv2.imread(image_path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    gray = cv2.convertScaleAbs(gray, alpha=1.5, beta=10)
    gray = cv2.fastNlMeansDenoising(gray)

    thresh = cv2.adaptiveThreshold(
        gray, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        11, 2,
    )

    temp_path = image_path + "_processed.jpg"
    cv2.imwrite(temp_path, thresh)
    return temp_path


# -----------------------
# OCR IMAGE
# -----------------------
def ocr_image(image_path: str) -> str:
    processed = preprocess_image(image_path)

    try:
        lines = []

        result = _ocr_engine.ocr(processed)
        for page in result:
            if not page:
                continue
            for line in page:
                text = line[1][0]
                if text.strip():
                    lines.append(text.strip())

        result2 = _ocr_engine.ocr(image_path)
        for page in result2:
            if not page:
                continue
            for line in page:
                text = line[1][0]
                if text.strip():
                    lines.append(text.strip())

        return "\n".join(list(set(lines)))

    finally:
        if os.path.exists(processed):
            os.remove(processed)


# -----------------------
# OCR PDF
# -----------------------
def ocr_pdf(pdf_path: str) -> str:
    text_lines = []

    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):

            text = page.extract_text()
            if text and len(text.strip()) > 50:
                text_lines.append(text)
                continue

            img    = page.to_image(resolution=300)
            img_np = np.array(img.original)

            temp_path = f"temp_page_{i}.jpg"
            cv2.imwrite(temp_path, img_np)

            ocr_text = ocr_image(temp_path)
            text_lines.append(ocr_text)

            os.remove(temp_path)

    return "\n".join(text_lines)


# -----------------------
# MAIN OCR FUNCTION
# -----------------------
def extract_text(file_path: str) -> str:
    if file_path.lower().endswith(".pdf"):
        text = ocr_pdf(file_path)
    else:
        text = ocr_image(file_path)

    if not text.strip():
        raise Exception("Empty OCR output")

    return normalize_ocr_text(text)


def extract_invoice_header(text: str) -> dict:
    # ── Normalise ─────────────────────────────────────────────────────────────
    # Keep one version without commas (for matching) and work in UPPER.
    clean = re.sub(r"\n+", "\n", text.replace("\r", "").replace(",", "").upper())
    lines = clean.split("\n")

    # ── Helpers ───────────────────────────────────────────────────────────────
    def safe(pattern, src=None, flags=0):
        m = re.search(pattern, src or clean, flags)
        return m.group(1).strip() if m else None

    DATE_A   = r"\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4}"
    DATE_N   = r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
    DATE_ANY = rf"(?:{DATE_A}|{DATE_N})"

    # ── IRN ───────────────────────────────────────────────────────────────────
    # IRN = 64-char hex; PDF often splits it across lines with a hyphen.
    def get_irn():
        m = re.search(r"IRN\s*[:\-]?\s*([A-F0-9a-f]{64})", clean, re.IGNORECASE)
        if m:
            return m.group(1).upper()
        for i, line in enumerate(lines):
            if re.match(r"^IRN\b", line, re.IGNORECASE):
                combined = ""
                for j in range(i, min(i + 3, len(lines))):
                    combined += re.sub(r"[^A-Fa-f0-9]", "", lines[j])
                    if len(combined) >= 64:
                        break
                if combined:
                    return combined[:64].upper() if len(combined) >= 64 else combined.upper()
        m = re.search(r"\b([A-F0-9a-f]{64})\b", clean, re.IGNORECASE)
        if m:
            return m.group(1).upper()
        return None

    # ── Ack No / Ack Date ─────────────────────────────────────────────────────
    def get_ack_no():
        return (
            safe(r"ACK(?:NOWLEDGEMENT)?\s*NO\.?\s*[:\-+\.]*\s*(\d{10,})")
            or safe(r"ACK\s*NO\.?\s*[:\-+\.]*\s*(\d{10,})")
        )

    def get_ack_date():
        for pat in [
            rf"ACK(?:NOWLEDGEMENT)?\s*DATE\s*[:\-]?\s*({DATE_A})",
            rf"ACK\s*DATE\s*[:\-]?\s*({DATE_A})",
            rf"ACK(?:NOWLEDGEMENT)?\s*DATE\s*[:\-]?\s*({DATE_N})",
            rf"ACK\s*DATE\s*[:\-]?\s*([\d\-A-Z]{{5,}})",
        ]:
            v = safe(pat)
            if v:
                return v
        return None





    def get_invoice_number():
        BLACKLIST = re.compile(
             r"FLOOR|ROAD|EMAIL|GSTIN|STATE|CIN|PLACE|CONSIGNEE|BUYER|E-WAY|EWAY|BILL",
            re.IGNORECASE,
        )

        # Pass 1: "Invoice No. AMCPL/25-26/1485" or "H/25-26/B2B/2697" inline
        m = re.search(
            r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z]{1,}[A-Z0-9\/\-]{3,})",
            clean,
            re.IGNORECASE,
        )
        if m:
            val = m.group(1).strip()
            if not BLACKLIST.search(val):
                val = re.split(
                   r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
                   val,
                    flags=re.IGNORECASE,
                )[0].strip()
                if len(val) >= 3:
                    return val

        # Pass 2: scan each line — find label line, then look for value on same or next line
        for i, line in enumerate(lines):
            if re.search(r"\bINVOICE\s*NO\b", line, re.IGNORECASE):
                # Inline value — allow single-letter prefix (e.g. H/25-26/B2B/2697)
                m = re.search(
                    r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z]{1,}[A-Z0-9\/\-]{2,})",
                    line,
                    re.IGNORECASE,
                )
                if m:
                    val = re.split(
                         r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
                        m.group(1),
                        flags=re.IGNORECASE,
                    )[0].strip()
                    if val and not BLACKLIST.search(val):
                        return val
                # Next-line value — allow single-letter prefix (e.g. H/25-26/B2B/2697)
                for j in range(i + 1, min(i + 3, len(lines))):
                    nxt = lines[j]
                    m = re.search(r"([A-Z]{1,}[0-9\/\-]{2,}[A-Z0-9\/\-]*)", nxt, re.IGNORECASE)
                    if m:
                        val = re.split(
                            r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
                            m.group(1),
                            flags=re.IGNORECASE,
                        )[0].strip()
                        if val and not BLACKLIST.search(val) and len(val) >= 5:
                            return val
                break
        return None

    def get_invoice_date():
        # Glued pattern: "Dated19-Jan-26" or "Dated 19-Jan-26"
        for pat in [
            rf"DATED\s*({DATE_A})",
            rf"DATED\s*({DATE_N})",
            rf"INVOICE\s*DATE\s*[:\-]?\s*({DATE_A})",
            rf"INVOICE\s*DATE\s*[:\-]?\s*({DATE_N})",
        ]:
            v = safe(pat)
            if v:
                return v

        # Value-row approach: the invoice number and date are on the SAME line.
        # Find the line that contains the invoice number value and extract the date from it.
        inv_no = get_invoice_number()
        if inv_no:
            for line in lines:
                if inv_no in line:
                    # Remove the invoice number itself, then find a date
                    remainder = line.replace(inv_no, " ").strip()
                    m = re.search(rf"({DATE_A})", remainder, re.IGNORECASE)
                    if m:
                        return m.group(1)
                    m = re.search(rf"({DATE_N})", remainder, re.IGNORECASE)
                    if m:
                        return m.group(1)

        # Standalone "Dated" label on its own line → next line has date
        for i, line in enumerate(lines):
            if re.match(r"^DATED$", line.strip(), re.IGNORECASE):
                if i + 1 < len(lines):
                    m = re.search(rf"({DATE_ANY})", lines[i + 1], re.IGNORECASE)
                    if m:
                        return m.group(1)

        # Fallback: "Dated" appears as a column header; its value is on the
        # same line as the invoice number value (right-column layout).
        # Scan all lines for a bare date that follows a line containing the invoice no.
        inv_no = get_invoice_number()
        if inv_no:
            for i, line in enumerate(lines):
                if inv_no in line:
                    # Check same line for a date after the invoice number
                    remainder = line[line.index(inv_no) + len(inv_no):]
                    m = re.search(rf"({DATE_ANY})", remainder, re.IGNORECASE)
                    if m:
                        return m.group(1)
                    # Check immediately adjacent lines (invoice no & date may be
                    # on consecutive lines in two-column OCR output)
                    for delta in range(1, 4):
                        if i + delta < len(lines):
                            m = re.search(rf"({DATE_ANY})", lines[i + delta], re.IGNORECASE)
                            if m:
                                return m.group(1)
                    break

        return None

    def get_seller():
        NAME_PAT = re.compile(
            r"([A-Z][A-Z &\.]{5,}"
            r"(?:PVT\.?\s*LTD|LLP|MOTORS|WORKS|GARAGE|AUTO"
            r"|ENTERPRISES|SOLUTIONS|ASSURANCE|MOBILE\s*CARE))",
            re.IGNORECASE,
        )

        # Right-col labels that may appear on the same line as left-col content
        RIGHT_STRIP = re.compile(
            r"\s*(?:INVOICE\s*NO|INVOICE\s*DATE|DATED|DELIVERY\s*NOTE"
            r"|MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO"
            r"|BUYER[\'S\s]*ORDER|DISPATCH\s*DOC|DISPATCHED|DESTINATION"
            r"|TERMS\s*OF\s*DELIVERY|OTHER\s*REFERENCES).*$",
            re.IGNORECASE,
        )

        STOP_PAT = re.compile(
            r"GSTIN|CIN|STATE\s*NAME|E[-\s]?MAIL|PHONE|CONSIGNEE|BUYER\b"
            r"|INVOICE\s*NO|DISPATCH|DELIVERY\s*NOTE|ACK\b|IRN\b",
            re.IGNORECASE,
        )

        # Find seller name (first company-like name in doc)
        name = None
        m = NAME_PAT.search(clean)
        if m:
            name = m.group(1).strip()

        # Seller-specific GSTIN/state/CIN/email: first occurrence in doc
        gstin = safe(r"GSTIN\/UIN\s*[:\-]?\s*([A-Z0-9]{15})")

        raw_state  = safe(r"STATE\s*NAME\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)")
        state      = (
            re.sub(r"\s*CODE\s*$", "", raw_state, flags=re.IGNORECASE).strip()
            if raw_state
            else None
        )
        state_code = safe(r"CODE\s*[:\-]?\s*(\d{2})\b")
        cin        = safe(r"CIN\s*[:\-]?\s*([A-Z0-9]{21})")
        email      = safe(r"E[-\s]?MAIL\s*[:\-]?\s*([A-Z0-9@._\-]+)")
        phone      = safe(r"(?:PHONE|PH|MOB|MOBILE|TEL)\s*[:\-]?\s*([\d\s\-+()]{7,15})")

        # Address lines: between seller name line and first stop-keyword line
        address_lines = []
        if name:
            capture = False
            for line in lines:
                if name.upper() in line.upper() and not capture:
                    capture = True
                    continue
                if capture:
                    if STOP_PAT.search(line):
                        break
                    # Strip right-column content that bled onto this line
                    stripped = RIGHT_STRIP.sub("", line).strip()
                    # Also strip invoice-number values and date values that
                    # bleed in when OCR collapses two columns without labels
                    stripped = re.sub(
                        r"\b[A-Z]{1,4}[\/\-]\d{2,4}[\/\-][A-Z0-9\/\-]{3,}\b", "", stripped
                    ).strip()
                    stripped = re.sub(
                        r"\b\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4}\b"
                        r"|\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b",
                        "", stripped, flags=re.IGNORECASE
                    ).strip()
                    stripped = re.sub(r"\s{2,}", " ", stripped).strip()
                    if stripped:
                        address_lines.append(stripped)

        return {
            "name":      name,
            "address":   " ".join(address_lines) if address_lines else None,
            "gstin":     gstin,
            "state":     state,
            "stateCode": state_code,
            "cin":       cin,
            "email":     email,
            "phone":     phone,
        }

    def get_party_block(label_patterns):
        RIGHT_STRIP = re.compile(
            r"\s*(?:INVOICE\s*NO|INVOICE\s*DATE|DATED|DELIVERY\s*NOTE"
            r"|MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO"
            r"|BUYER[\'S\s]*ORDER|DISPATCH\s*DOC\s*NO|DISPATCHED\s*THROUGH"
            r"|DESTINATION|TERMS\s*OF\s*DELIVERY|OTHER\s*REFERENCES"
            r"|[0-9]{8,}\s*(?:DISPATCHED|DELIVERY|DESTINATION)"
            r"|\b\d{8,}\b.*$).*$",
            re.IGNORECASE,
        )

        SECTION_STOP = re.compile(
            r"^(CONSIGNEE|BUYER|BILL\s*TO|SHIP\s*TO|PLACE\s*OF\s*SUPPLY"
            r"|TERMS\s*OF\s*DELIVERY|SL[\.\s]*NO|SL\s+DESCRIPTION|S\.?\s*NO"
            r"|DESCRIPTION\s*OF|INVOICE\s*NO|ACK\b|IRN\b|HSN)",
            re.IGNORECASE,
        )

        for i, line in enumerate(lines):
            for pat in label_patterns:
                if re.search(pat, line, re.IGNORECASE):
                    name       = None
                    addr_parts = []
                    gstin      = None
                    state      = None
                    state_code = None

                    for j in range(i + 1, min(i + 14, len(lines))):
                        l = lines[j]

                        # GSTIN line
                        if re.search(r"GSTIN|UIN", l, re.IGNORECASE):
                            gm = re.search(r"([A-Z0-9]{15})", l)
                            if gm:
                                gstin = gm.group(1)
                            continue

                        # State / Code line
                        if re.search(r"STATE\s*NAME", l, re.IGNORECASE):
                            sm = re.search(
                                r"STATE\s*NAME\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)",
                                l,
                                re.IGNORECASE,
                            )
                            if sm:
                                state = re.sub(
                                    r"\s*CODE\s*$", "", sm.group(1), flags=re.IGNORECASE
                                ).strip().upper()
                            cm = re.search(r"CODE\s*[:\-]?\s*(\d{2})\b", l)
                            if cm:
                                state_code = cm.group(1)
                            continue

                        # Stop at a new section
                        if SECTION_STOP.match(l.strip()):
                            break

                        # Strip right-column bleeding before using as address
                        stripped = RIGHT_STRIP.sub("", l).strip()
                        if stripped:
                            if not name:
                                name = stripped
                            else:
                                addr_parts.append(stripped)

                    if name or gstin:
                        return {
                            "name":      name,
                            "address":   " ".join(addr_parts) if addr_parts else None,
                            "gstin":     gstin,
                            "state":     state,
                            "stateCode": state_code,
                        }
        return {}

    # ── Place of Supply ───────────────────────────────────────────────────────
    place_of_supply = None
    m_pos = re.search(r"PLACE\s*OF\s*SUPPLY\s*[:\-]?\s*([A-Z]+)", clean, re.IGNORECASE)
    if m_pos:
        place_of_supply = m_pos.group(1).strip()

    # ── Reverse Charge ────────────────────────────────────────────────────────
    reverse_charge = safe(r"REVERSE\s*CHARGE\s*[:\-]?\s*(YES|NO|Y|N)")

    RC_LABELS = re.compile(
        r"(?:INVOICE\s*NO\.?|DATED|DELIVERY\s*NOTE(?:\s*DATE)?|"
        r"MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO\.?\s*(?:&|AND)?\s*DATE\.?|"
        r"OTHER\s*REFERENCES?|BUYER[\'S\s]*ORDER\s*NO\.?|"
        r"DISPATCH\s*DOC\s*NO\.?|DISPATCHED?\s*THROUGH|DESTINATION|"
        r"TERMS\s*OF\s*DELIVERY)",
        re.IGNORECASE,
    )

    def right_col_val(label_re, value_re=r"([A-Z0-9][A-Z0-9\/\-\.]{1,})"):
        """
        Find a right-column value for the given label.
        Returns None when the field is blank (label exists but no value).
        """
        for i, line in enumerate(lines):
            if not re.search(label_re, line, re.IGNORECASE):
                continue

            # --- Try to extract value INLINE after the label ---
            after = re.split(label_re, line, maxsplit=1, flags=re.IGNORECASE)
            if len(after) > 1:
                remainder = after[-1].strip()
                remainder = re.sub(r"^[:\-\.\s]+", "", remainder)
                remainder = RC_LABELS.split(remainder)[0].strip()
                if remainder:
                    m = re.match(r"^" + value_re, remainder, re.IGNORECASE)
                    if m and m.group(1).strip():
                        return m.group(1).strip()

            # --- Try value on the NEXT line ---
            if i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                if RC_LABELS.match(nxt):
                    continue
                if re.search(
                    r"FLOOR|BUILDING|BRANCH|COMPLEX|ROAD|DELHI|PATNA|MUMBAI",
                    nxt,
                    re.IGNORECASE,
                ):
                    continue
                # Accept digits-only value
                m = re.match(r"^(\d{5,})\b", nxt)
                if m:
                    return m.group(1)
                # Accept invoice-style alphanumeric
                m = re.match(r"^([A-Z]{2,}[0-9\/\-]{2,}[A-Z0-9\/\-]*)", nxt, re.IGNORECASE)
                if m:
                    val = RC_LABELS.split(m.group(1))[0].strip()
                    if val:
                        return val
            break
        return None

    def get_dispatch_doc_no():
        v = right_col_val(r"DISPATCH\s*DOC\s*NO\.?", r"(\d{5,})")
        if v:
            return v
        # Direct scan: look for the number on the line after the label
        for i, line in enumerate(lines):
            if re.search(r"DISPATCH\s*DOC\s*NO", line, re.IGNORECASE):
                for j in range(i + 1, min(i + 3, len(lines))):
                    m = re.match(r"^(\d{5,})", lines[j].strip())
                    if m:
                        return m.group(1)
                # Also check if number is glued: "867792074308630Dispatched"
                m = re.search(r"(\d{8,})", line)
                if m:
                    return m.group(1)
        # Final fallback: any very long number near dispatch keywords
        m = re.search(r"DISPATCH[^\n]*?(\d{10,})", clean, re.IGNORECASE)
        if m:
            return m.group(1)
        # Standalone long number line between dispatch labels
        for i, line in enumerate(lines):
            if re.search(r"DISPATCH\s*DOC\s*NO", line, re.IGNORECASE):
                if i + 1 < len(lines):
                    m = re.match(r"^(\d{8,})", lines[i + 1])
                    if m:
                        return m.group(1)
        return None

    delivery_note      = right_col_val(r"DELIVERY\s*NOTE(?!\s*DATE)")
    mode_of_payment    = right_col_val(r"MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT", r"([A-Z][A-Z\s\/]+[A-Z])")
    reference_no_date  = right_col_val(r"REFERENCE\s*NO\.?\s*(?:&|AND)?\s*DATE\.?", r"([A-Z0-9][A-Z0-9\/\-\s\.]*[A-Z0-9])")
    buyer_order_no     = right_col_val(r"BUYER[\'S\s]*ORDER\s*NO\.?")
    dispatch_doc_no    = get_dispatch_doc_no()
    dispatched_through = right_col_val(r"DISPATCHED?\s*THROUGH", r"([A-Z][A-Z\s]+[A-Z])")
    destination        = right_col_val(r"\bDESTINATION\b", r"([A-Z][A-Z\s]+[A-Z])")
    terms_of_delivery  = right_col_val(r"TERMS\s*OF\s*DELIVERY", r"([A-Z\s\/]+[A-Z])")

    RC_KEYWORD = re.compile(
        r"^(DATED|MODE|OTHER|DESTINATION|DELIVERY|REFERENCE|DISPATCH)$",
        re.IGNORECASE,
    )

    def clean_rc(val):
        if val is None:
            return None
        if RC_KEYWORD.match(val.strip()):
            return None
        return val

    delivery_note      = clean_rc(delivery_note)
    mode_of_payment    = clean_rc(mode_of_payment)
    reference_no_date  = clean_rc(reference_no_date)
    buyer_order_no     = clean_rc(buyer_order_no)
    dispatched_through = clean_rc(dispatched_through)
    destination        = clean_rc(destination)
    terms_of_delivery  = clean_rc(terms_of_delivery)

    return {
        # ── e-Invoice ─────────────────────────────────────────────────────────
        "irn":     get_irn(),
        "ackNo":   get_ack_no(),
        "ackDate": get_ack_date(),

        # ── Invoice identity ──────────────────────────────────────────────────
        "invoiceNumber": get_invoice_number(),
        "invoiceDate":   get_invoice_date(),

        # ── Delivery / dispatch ───────────────────────────────────────────────
        "deliveryNote":       delivery_note,
        "modeOfPayment":      mode_of_payment,
        "referenceNoAndDate": reference_no_date,
        "buyerOrderNo":       buyer_order_no,
        "dispatchDocNo":      dispatch_doc_no,
        "dispatchedThrough":  dispatched_through,
        "destination":        destination,
        "termsOfDelivery":    terms_of_delivery,

        # ── Supply ────────────────────────────────────────────────────────────
        "placeOfSupply": place_of_supply,
        "reverseCharge": reverse_charge,

        # ── Parties ───────────────────────────────────────────────────────────
        "seller":    get_seller(),
        "consignee": get_party_block([
            r"CONSIGNEE\s*\(SHIP\s*TO\)",
            r"CONSIGNEE",
            r"SHIP\s*TO",
        ]),
        "buyer":     get_party_block([
            r"BUYER\s*\(BILL\s*TO\)",
            r"BUYER",
            r"BILL\s*TO",
        ]),
    }


# -----------------------
# HELPERS
# -----------------------
def is_service_charge_line(line: str) -> bool:
    return bool(
        re.search(r"SERVICE\s+CHARGE", line, re.IGNORECASE)
        and re.search(r"\b\d{6}\b", line)
        and re.search(r"\d+\.\d{2}", line)
    )


def normalize_part_code_ocr(code: str) -> str:
    if re.match(r"^51\d{4,8}$", code):
        return "54" + code[2:]
    return code


def normalize_amount(raw: str) -> float:
    if re.match(r"^\d+\.\d{2}$", raw):
        return float(raw)

    if re.match(r"^\d+\.\d{3,}$", raw):
        parts   = raw.split(".")
        decimal = parts.pop()
        integer = "".join(parts)
        return float(f"{integer}.{decimal[-2:]}")

    try:
        return float(raw)
    except Exception:
        return 0.0


def fix_broken_amount(value: float, description: str) -> float:
    if not value or value != value:
        return value
    if value >= 100:
        return value
    if 0 < value < 100 and "SERVICE CHARGE" not in description.upper():
        return round(value * 100000) / 100
    return value


# -----------------------
# EXTRACT INVOICE ITEMS
# ✅ NOS unit support — architecture unchanged
# -----------------------
UNIT_PATTERN = r"PCS|SET|NOS"


def extract_invoice_items(text: str) -> list:
    items = []

    lines = [
        l.strip()
        for l in text.replace("\r", "").replace("|", " ").replace(",", "").split("\n")
        if l.strip()
    ]

    buffer        = []
    sl_no         = 0
    in_item_table = False

    def is_table_header(line):
        return re.search(r"HSN[/\s-]*SAC", line, re.IGNORECASE) and (
            re.search(r"QTY|QUANT|QNT|QUANTITY", line, re.IGNORECASE)
            or re.search(r"AMOUNT|RATE", line, re.IGNORECASE)
        )

    def is_pricing_line(line):
        return (
            re.search(rf"\b\d+\.?\d*\s*({UNIT_PATTERN})\b", line, re.IGNORECASE)
            and (
                re.search(r"\d+\.\d{2}", line)
                or re.search(r"\d{3,}\.\d+", line)
            )
        )

    i = 0
    while i < len(lines):
        raw_line = lines[i]

        line = re.sub(rf"(\d)({UNIT_PATTERN})", r"\1 \2", raw_line, flags=re.IGNORECASE)
        line = re.sub(r"\(CID:\d+\)", "", line)   # strip OCR noise tags like (CID:13)
        line = re.sub(r"[()]", "", line)

        # 1️⃣ Detect table start
        if not in_item_table:
            if is_table_header(line):
                in_item_table = True
                buffer        = []
            else:
                if (
                    re.search(r"\b\d{4,8}\b", line)
                    and re.search(rf"\b\d+\.?\d*\s*({UNIT_PATTERN})\b", line, re.IGNORECASE)
                    and re.search(r"\d+\.\d{2}", line)
                ):
                    in_item_table = True
                    buffer        = []
            i += 1
            continue

        # 2️⃣ Service charge line
        if is_service_charge_line(line):
            sl_no    += 1
            hsn_match = re.search(r"\b\d{6}\b", line)
            amt_match = re.search(r"\d+\.\d{2}", line)

            if hsn_match and amt_match:
                amount = float(amt_match.group(0))
                items.append({
                    "slNo":        sl_no,
                    "description": "SERVICE CHARGE",
                    "partCode":    None,
                    "hsnSac":      hsn_match.group(0),
                    "quantity":    1,
                    "unit":        "PCS",
                    "rate":        amount,
                    "amount":      amount,
                    "imei":        None,
                })
            i += 1
            continue

        # ⛔ Stop conditions
        if (
            re.match(r"^IGST\b",                line, re.IGNORECASE)
            or re.match(r"^TOTAL\b",             line, re.IGNORECASE)
            or re.match(r"^AMOUNT\s+CHARGEABLE", line, re.IGNORECASE)
        ):
            break

        # 3️⃣ Description buffer
        if not is_pricing_line(line):
            if (
                not re.search(r"NO[\W]*\s*GOODS",        line, re.IGNORECASE)
                and not re.search(r"^GOODS\s+AND\s+SERVICES$", line, re.IGNORECASE)
                and not re.search(r"HSN[/\s-]*SAC",      line, re.IGNORECASE)
                and not re.search(r"^SL[\.\s]*NO\b",     line, re.IGNORECASE)
                and not re.search(r"^INVOICE\s*NO\.?$",  line, re.IGNORECASE)
                and not re.search(r"^DATED$",             line, re.IGNORECASE)
            ):
                buffer.append(line)
            i += 1
            continue

        # 4️⃣ Extract pricing — 3-path matching to handle Part No. column
        hsn_sac = quantity = unit = rate = amount = inline_part = None

        # Path A: HSN + PartNo + qty + unit  (invoice has a Part No. column)
        # e.g. "85177990  5437781  1.00 PCS  2966.10  PCS  2966.10"
        m = re.search(
            rf"(\d{{4,8}})\s+(\d{{4,10}})\s+(\d+\.?\d*)\s+({UNIT_PATTERN})\b",
            line, re.IGNORECASE,
        )
        if m:
            hsn_sac     = m.group(1)
            inline_part = m.group(2)          # Part No. from dedicated column
            quantity    = float(m.group(3))
            unit        = m.group(4).upper()
            rest        = line[m.end():]
            _amts       = re.findall(r"\d+\.\d{2}", rest)
            if len(_amts) >= 2:
                rate   = fix_broken_amount(normalize_amount(_amts[0]), " ".join(buffer))
                amount = fix_broken_amount(normalize_amount(_amts[1]), " ".join(buffer))
            elif len(_amts) == 1:
                rate = amount = fix_broken_amount(normalize_amount(_amts[0]), " ".join(buffer))

        # Path B: HSN + qty + unit + unit + amount  (two UNIT tokens)
        if not hsn_sac:
            m = re.search(
                rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}).*?([\d.]+).*?({UNIT_PATTERN}).*?([\d.]+)",
                line, re.IGNORECASE,
            )
            if m:
                hsn_sac  = m.group(1)
                quantity = float(m.group(2))
                unit     = m.group(3).upper()
                rate     = fix_broken_amount(normalize_amount(m.group(4)), " ".join(buffer))
                amount   = fix_broken_amount(normalize_amount(m.group(6)), " ".join(buffer))

        # Path C: HSN + qty + unit + rate + amount  (short fallback)
        if not hsn_sac:
            m = re.search(
                rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}).*?([\d.]+)\s+([\d.]+)",
                line, re.IGNORECASE,
            )
            if m:
                hsn_sac  = m.group(1)
                quantity = float(m.group(2))
                unit     = m.group(3).upper()
                rate     = fix_broken_amount(normalize_amount(m.group(4)), " ".join(buffer))
                amount   = fix_broken_amount(normalize_amount(m.group(5)), " ".join(buffer))

        if not hsn_sac or not amount:
            print("❌ ITEM DROPPED:", line)
            buffer = []
            i     += 1
            continue

        sl_no += 1

        line_description = re.sub(r"^\d+\s*\|?\s*", "", line)
        line_description = re.sub(r"\b\d{4,8}\b.*$", "", line_description).strip()

        # ✅ Unified description extraction — handles 3 OCR layouts:
        #   1. Single-line: entire description on same line as HSN/pricing
        #   2. Multi-line:  description split across lines BEFORE pricing line
        #   3. Partial:     some desc lines before + tail fragment on pricing line
        #
        # Clean sl-number prefix from buffer lines
        clean_buf = []
        for b in buffer:
            b = re.sub(r"^\d+\s*\|?\s*", "", b).strip()
            if b:
                clean_buf.append(b)

        # Discard line_description if it is only quantity/unit noise
        ld = line_description.strip()
        if re.match(rf"^[\d\s\.]*({UNIT_PATTERN})?[\d\s\.]*$", ld, re.IGNORECASE):
            ld = ""

        if clean_buf and ld:
            description = " ".join(clean_buf) + " " + ld   # Partial
        elif clean_buf:
            description = " ".join(clean_buf)               # Multi-line
        else:
            description = ld or line_description.strip()    # Single-line

        # Final safety
        if not description:
            description = line_description.strip()

        # Rate fallback
        if not rate:
            rate = amount

        # ✅ Clear buffer AFTER using it
        buffer = []

        # Part code detection
        # Priority 1: inline_part captured from dedicated Part No. column (Path A)
        # Priority 2: scan inline numbers on the pricing line
        # Priority 3: next line is a standalone part number
        candidate_part = inline_part  # already set by Path A, else None

        if not candidate_part:
            inline_parts = re.findall(r"\b\d{6,10}\b", line)
            for p in inline_parts:
                if p != hsn_sac:
                    candidate_part = p
                    break

        if not candidate_part:
            for j in range(1, 4):
                if i + j >= len(lines):
                    break
                next_line = lines[i + j]
                m = re.match(r"^\d{6,10}$", next_line)
                if m and m.group(0) != hsn_sac:
                    candidate_part = m.group(0)
                    i += j
                    break

        part_code = normalize_part_code_ocr(candidate_part) if candidate_part else None

        items.append({
            "slNo":        sl_no,
            "description": description,
            "partCode":    part_code,
            "hsnSac":      hsn_sac,
            "quantity":    quantity,
            "unit":        unit,
            "rate":        rate,
            "amount":      amount,
            "imei":        None,
        })

        i += 1

        # ✅ Collect description continuation lines AND IMEI that appear AFTER
        # the pricing line (e.g. "X200 FE Blue PD2465CF" / "(SH)" / "869540077640758").
        # Stop at the next pricing line, stop keyword, or section boundary.
        cont_parts = []
        while i < len(lines):
            nxt = lines[i]
            nxt_clean = re.sub(r"\(CID:\d+\)", "", nxt).strip()
            nxt_clean = re.sub(r"[()]", "", nxt_clean).strip()

            # Stop conditions
            if re.match(r"^(IGST|TOTAL|AMOUNT\s+CHARGEABLE|LABOUR|OUTPUT|REMARKS|DECLARATION)", nxt_clean, re.IGNORECASE):
                break
            if is_pricing_line(nxt_clean):
                break
            if re.match(r"^\d{4,8}$", nxt_clean):     # standalone HSN
                break

            # ── IMEI detection (15-digit bare OR labeled "IMEI:...") ──────
            # Must check BEFORE the letter-check so bare numeric IMEI isn't skipped
            imei_m = re.search(r"IMEI\s*[:\-]?\s*(\d{15})", nxt_clean, re.IGNORECASE)
            if imei_m:
                items[-1]["imei"] = imei_m.group(1)
                i += 1
                continue
            if re.match(r"^\d{15}$", nxt_clean):
                items[-1]["imei"] = nxt_clean
                i += 1
                continue

            # Accept if it looks like product text (letters, model numbers)
            if nxt_clean and re.search(r"[A-Z]{2,}", nxt_clean, re.IGNORECASE):
                # Reject header/label lines
                if not re.search(
                    r"NO[\W]*\s*GOODS|^GOODS\s+AND\s+SERVICES$|^HSN|^SL[\.\s]*NO\b"
                    r"|^INVOICE\s*NO|^DATED$|GSTIN|STATE\s*NAME",
                    nxt_clean, re.IGNORECASE
                ):
                    cont_parts.append(nxt_clean)
                    i += 1
                    continue
            break

        if cont_parts:
            items[-1]["description"] = items[-1]["description"] + " " + " ".join(cont_parts)

    return items


# -----------------------
# INVOICE TOTALS
# ✅ Added NOS to grand total unit pattern
# -----------------------
def extract_invoice_totals(text: str) -> dict:
    clean = text.replace(",", "").upper()

    grand_total_match = re.search(
        rf"TOTAL\s+\d+\.?\d*\s*({UNIT_PATTERN})\s+ *(\d+\.\d{{2}})", clean
    )
    grand_total = float(grand_total_match.group(2)) if grand_total_match else None

    # Fallback: last bold-looking total line
    if not grand_total:
        m = re.search(r"TOTAL\b[^\n]*?(\d+\.\d{2})\s*$", clean, re.MULTILINE)
        if m:
            grand_total = float(m.group(1))

    tax_match  = re.search(r"IGST\s+(\d+\.\d{2})", clean)
    tax_amount = float(tax_match.group(1)) if tax_match else None

    sub_total_match = re.search(r"TOTAL\s+(\d+\.\d{2})\s+18%", clean)
    sub_total       = float(sub_total_match.group(1)) if sub_total_match else None

    # Amount in words — first "INR ... Only" = grand total in words
    # Tax amount in words — second "INR ... Only" = tax in words
    all_inr             = re.findall(r"INR\s+[A-Z\s]+?\s+ONLY", clean)
    amount_in_words     = all_inr[0].strip() if len(all_inr) >= 1 else None
    tax_amount_in_words = all_inr[1].strip() if len(all_inr) >= 2 else None

    return {
        "subTotal":         sub_total,
        "taxAmount":        tax_amount,
        "grandTotal":       grand_total,
        "amountInWords":    amount_in_words,
        "taxAmountInWords": tax_amount_in_words,
    }


# -----------------------
# HSN TAX TABLE
# ✅ Captures HSN, Taxable Value, Rate%, IGST Amount, Total Tax Amount
# -----------------------
def extract_hsn_tax_table(text: str) -> list:
    rows  = []
    clean = re.sub(r"\n+", "\n", text.replace(",", "").replace("\r", "").upper())

    # Standard: 85177990  4661.02  18%  838.98  [total tax col]
    pattern_full = re.compile(
        r"(\d{4,8})\s+(\d+\.\d{2})\s+(\d{1,2}%?)\s+(\d+\.\d{2})\s+(\d+\.\d{2})"
    )
    for m in pattern_full.finditer(clean):
        rows.append({
            "hsnSac":         m.group(1),
            "taxableValue":   float(m.group(2)),
            "taxRate":        int(m.group(3).replace("%", "")),
            "igstAmount":     float(m.group(4)),
            "totalTaxAmount": float(m.group(5)),
        })

    # Fallback: 85177990  4661.02  18%  838.98  (no separate total col)
    if not rows:
        pattern_short = re.compile(r"(\d{4,8})\s+(\d+\.\d{2})\s+(18%?)\s+(\d+\.\d{2})")
        for m in pattern_short.finditer(clean):
            rows.append({
                "hsnSac":         m.group(1),
                "taxableValue":   float(m.group(2)),
                "taxRate":        18,
                "igstAmount":     float(m.group(4)),
                "totalTaxAmount": float(m.group(4)),
            })

    return rows


def extract_invoice_footer(text: str) -> dict:
    clean    = re.sub(r"\n+", "\n", text.replace("\r", "").upper())
    clean    = re.sub(r"\(CID:\d+\)", "", clean)   # strip OCR noise tags
    clean_nc = clean.replace(",", "")
    lines_raw = clean.split("\n")

    def safe(pattern, src=None):
        m = re.search(pattern, src or clean_nc)
        return m.group(1).strip() if m else None

    # ── PAN ───────────────────────────────────────────────────────────────────
    pan = (
        safe(r"COMPANY[\'S\s]*PAN\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])")
        or safe(r"\bPAN\b\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])")
    )

    # ── Bank details — extract from single line each ───────────────────────
    def line_val(label_re, val_re=r"(.+)$"):
        """Find label in a line; return the value on the same line only."""
        for line in lines_raw:
            m = re.search(label_re + r"\s*[:\-]?\s*" + val_re, line, re.IGNORECASE)
            if m:
                val = m.group(1).strip().rstrip(".")
                return val if val else None
        return None

    account_holder = line_val(
        r"A[/\s]*C\s*HOLDER[\'S\s]*NAME",
        r"([A-Z][A-Z\s&\.]{4,}(?:PVT\.?\s*LTD|LLP|MOTORS|WORKS|GARAGE|ENTERPRISES|SOLUTIONS|MOBILE\s*CARE|AFFRICATE[A-Z\s]*))",
    ) or line_val(r"ACCOUNT\s*HOLDER[\'S\s]*NAME", r"([A-Z][A-Z\s&\.]{4,})")

    bank_name = line_val(
        r"BANK\s*NAME",
        r"([A-Z][A-Z\s&\.]{2,}(?:BANK|FINANCIAL|FINSERV|BANK[A-Z\s]*))",
    ) or line_val(r"\bBANK\b", r"([A-Z][A-Z\s]+(?:BANK|FINANCIAL))")

    account_no = (
        safe(r"A[/\s]*C\s*NO\.?\s*[:\-]?\s*(\d{9,18})")
        or safe(r"ACCOUNT\s*(?:NUMBER|NO)\.?\s*[:\-]?\s*(\d{9,18})")
    )

    # IFSC: standard format is 4 alpha + 0 + 6 alphanumeric  e.g. HDFC0000186
    ifsc_code = (
        safe(
            r"(?:BRANCH\s*(?:&|AND)?\s*)?IFS[C]?\s*CODE\s*[:\-]?\s*(?:[A-Z0-9\s\(\)&]+&\s*)?([A-Z]{4}0[A-Z0-9]{6})",
            clean_nc,
        )
        or safe(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", clean_nc)
    )

    branch = line_val(
        r"BRANCH\s*(?:&|AND)?\s*IFS[C]?\s*CODE",
        r"([A-Z0-9\s\(\)]+?)(?:\s*&\s*[A-Z]{4}0[A-Z0-9]{6}|$)",
    )

    # ── Remarks — collect ALL lines after label until a stop section ─────
    remarks = None
    for i, line in enumerate(lines_raw):
        # Label-only line: "Remarks:" with nothing after
        if re.match(r"^REMARKS?\s*[:\-]?\s*$", line.strip(), re.IGNORECASE):
            remark_lines = []
            for j in range(i + 1, len(lines_raw)):
                val = lines_raw[j].strip()
                if not val:
                    continue
                if re.search(r"COMPANY|PAN\b|BANK|DECLARATION|AUTHORIS", val, re.IGNORECASE):
                    break
                remark_lines.append(val)
            if remark_lines:
                remarks = " | ".join(remark_lines)
            break
        # Inline value: "Remarks: MWINKL..."
        m = re.match(r"^REMARKS?\s*[:\-]?\s*(.+)$", line.strip(), re.IGNORECASE)
        if m:
            remark_lines = [m.group(1).strip()]
            for j in range(i + 1, len(lines_raw)):
                val = lines_raw[j].strip()
                if not val:
                    continue
                if re.search(r"COMPANY|PAN\b|BANK|DECLARATION|AUTHORIS", val, re.IGNORECASE):
                    break
                remark_lines.append(val)
            remarks = " | ".join(remark_lines)
            break
            
    # ── Declaration — first sentence only (cap at 150 chars) ──────────────
    declaration = None
    for i, line in enumerate(lines_raw):
        if re.search(r"\bDECLARATION\b", line, re.IGNORECASE):
            m = re.search(r"DECLARATION\s*[:\-]?\s*(.{10,})", line, re.IGNORECASE)
            if m:
                declaration = m.group(1).strip()[:150]
            elif i + 1 < len(lines_raw):
                declaration = lines_raw[i + 1].strip()[:150]
            break

    return {
        "pan": pan,
        "bankDetails": {
            "accountHolder": account_holder,
            "bankName":      bank_name,
            "accountNo":     account_no,
            "ifscCode":      ifsc_code,
            "branch":        branch,
        },
        "remarks":     remarks,
        "declaration": declaration,
    }


# -----------------------
# MULTILINE ITEM FALLBACK
# ✅ NOS support — architecture unchanged
# -----------------------
def extract_items_multiline(text: str) -> list:
    items = []
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    sl_no = 0

    for i in range(len(lines)):
        line = lines[i]

        if re.match(r"^\d{6,8}$", line):
            hsn         = line
            description = lines[i - 1] if i > 0 else "UNKNOWN"
            qty         = 1
            rate        = None
            amount      = None

            for j in range(i, min(i + 6, len(lines))):
                l = lines[j]

                if re.search(rf"\b({UNIT_PATTERN})\b", l, re.IGNORECASE):
                    m = re.search(r"(\d+\.?\d*)", l)
                    if m:
                        qty = float(m.group(1))

                nums = re.findall(r"\d+\.\d{2}", l)
                if nums:
                    if not rate:
                        rate = float(nums[0])
                    elif not amount:
                        amount = float(nums[-1])

            if amount:
                sl_no += 1
                items.append({
                    "slNo":        sl_no,
                    "description": description,
                    "hsnSac":      hsn,
                    "quantity":    qty,
                    "unit":        "NOS",
                    "rate":        rate,
                    "amount":      amount,
                    "partCode":    None,
                    "imei":        None,
                })

    return items


# -----------------------
# QR CODE DECODER
# Decodes the GST e-Invoice QR (signed JWT / JSON payload)
# PDF path  → rendered at 300 DPI via pypdfium2 (recommended, works reliably)
# Image path → tried directly; requires min 300 DPI capture to succeed
# -----------------------
def _try_decode_qr_image(gray: np.ndarray, qr_det) -> str | None:
    """
    Try to decode a QR code from a grayscale numpy image.
    Attempts: raw gray, QR-region crop (top-right), Otsu binary on both.
    Returns raw string data if decoded, else None.
    """
    h, w = gray.shape

    candidates = [
        ("full_gray",   gray),
        # GST e-Invoice QR is always in the top-right corner
        ("qr_region",   gray[:int(h * 0.4), int(w * 0.5):]),
    ]
    # Add Otsu-binarised versions of each
    for name, region in list(candidates):
        _, th = cv2.threshold(region, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        candidates.append((name + "_thresh", th))

    for _, candidate in candidates:
        data, _, _ = qr_det.detectAndDecode(candidate)
        if data:
            return data

    return None


def _parse_qr_data(raw: str) -> dict:
    """
    Parse the raw QR string.
    GST e-Invoice QR = JWT (header.payload.signature).
    Payload is base64url-encoded JSON with invoice fields.
    If the decoded payload contains a nested 'data' key that is itself a
    JSON string, it is parsed and merged into the top-level dict.
    """
    import base64, json

    parts = raw.split(".")
    if len(parts) == 3:
        try:
            padded  = parts[1] + "=" * (4 - len(parts[1]) % 4)
            decoded = base64.urlsafe_b64decode(padded)
            result  = json.loads(decoded)

            # ── Unwrap nested "data" JSON string ─────────────────────────
            if isinstance(result.get("data"), str):
                try:
                    nested = json.loads(result["data"])
                    if isinstance(nested, dict):
                        result.pop("data")
                        result.update(nested)
                except (json.JSONDecodeError, ValueError):
                    pass

            return result
        except Exception:
            pass
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}

def decode_invoice_qr(file_path: str) -> dict | None:
    
    try:
        import pypdfium2 as pdfium

        qr_det = cv2.QRCodeDetector()

        if file_path.lower().endswith(".pdf"):
            # ── PDF path: render each page at 300 DPI ────────────────────
            doc = pdfium.PdfDocument(file_path)

            for page_idx in range(min(len(doc), 2)):
                page   = doc[page_idx]
                scale  = 300 / 72           # 300 DPI (PDF native unit = 72 pt)
                bitmap = page.render(scale=scale, rotation=0)
                pil_img = bitmap.to_pil()
                img_np  = np.array(pil_img)

                # Convert to BGR/gray for OpenCV
                if img_np.ndim == 3 and img_np.shape[2] == 4:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGBA2BGR)
                else:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)

                gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
                raw  = _try_decode_qr_image(gray, qr_det)
                if raw:
                    doc.close()
                    return _parse_qr_data(raw)

            doc.close()
            return None

        else:
            # ── Image path: use directly (must be high-res) ───────────────
            img = cv2.imread(file_path)
            if img is None:
                return None
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            raw  = _try_decode_qr_image(gray, qr_det)
            return _parse_qr_data(raw) if raw else None

    except Exception:
        return None


# -----------------------
# MAIN INVOICE PARSER
# ✅ Now includes footer (PAN, bank) and QR data in output
# -----------------------
def parse_invoice_dynamic(file_path: str):
    try:
        raw_text = extract_text(file_path)

        if not raw_text:
            return {"detected": False, "reason": "Empty OCR"}

        if "INVOICE" not in raw_text:
            return {"detected": False, "reason": "Not an invoice"}

        header = extract_invoice_header(raw_text)
        items = extract_invoice_items(raw_text)
        totals = extract_invoice_totals(raw_text)
        tax = extract_hsn_tax_table(raw_text)
        footer = extract_invoice_footer(raw_text)

        # ── IMEI from remarks → assign to first item without IMEI ────────────────

        remarks_text = footer.get("remarks") or ""
        imei_in_remarks = re.search(r"\b(\d{15})\b", remarks_text)

        if imei_in_remarks:
            imei_val = imei_in_remarks.group(1)
            for item in items:
                if not item.get("imei"):
                    item["imei"] = imei_val
                    break
            # Remove IMEI entry from remarks so it's not duplicated
            footer["remarks"] = re.sub(r"\s*\|?\s*IMEI\s*[:\-]?\s*\d{15}", "", remarks_text).strip(" |").strip()

        # ── IMEI from raw text → final fallback if still no IMEI on any item ─────
        if not any(item.get("imei") for item in items):
            imei_in_text = re.search(r"IMEI\s*[:\-]?\s*(\d{15})", raw_text, re.IGNORECASE)
            if imei_in_text:
                for item in items:
                    if not item.get("imei"):
                        item["imei"] = imei_in_text.group(1)
                        break
              # Remove IMEI entry from remarks so it's not duplicated
            footer["remarks"] = re.sub(r"\s*\|?\s*IMEI\s*[:\-]?\s*\d{15}", "", remarks_text).strip(" |").strip()       
        qr_data = decode_invoice_qr(file_path)

        # Fallback to multiline parser
        if not items:
            items = extract_items_multiline(raw_text)

        if not items:
            return {
                "detected": False,
                "reason": "No items detected",
                "rawPreview": raw_text[:500],
            }

        # Grand total fallback
        grand_total = totals.get("grandTotal")

        if not grand_total:
            item_sum = sum([i.get("amount", 0) or 0 for i in items])
            tax_amount = totals.get("taxAmount") or 0
            grand_total = round(item_sum + tax_amount, 2)

        return {
            "detected": True,

            # ── e-Invoice ─────────────────────────────────────────────────────
            "irn": header.get("irn"),
            "ackNo": header.get("ackNo"),
            "ackDate": header.get("ackDate"),

            # ── Invoice identity ──────────────────────────────────────────────
            "invoiceNumber": header.get("invoiceNumber"),
            "invoiceDate": header.get("invoiceDate"),

            # ── Delivery / dispatch ───────────────────────────────────────────
            "deliveryNote": header.get("deliveryNote"),
            "modeOfPayment": header.get("modeOfPayment"),
            "referenceNoAndDate": header.get("referenceNoAndDate"),
            "buyerOrderNo": header.get("buyerOrderNo"),
            "dispatchDocNo": header.get("dispatchDocNo"),
            "dispatchedThrough": header.get("dispatchedThrough"),
            "destination": header.get("destination"),
            "termsOfDelivery": header.get("termsOfDelivery"),

            # ── Supply ────────────────────────────────────────────────────────
            "placeOfSupply": header.get("placeOfSupply"),
            "reverseCharge": header.get("reverseCharge"),

            # ── Parties ───────────────────────────────────────────────────────
            "seller": header.get("seller"),
            "consignee": header.get("consignee"),
            "buyer": header.get("buyer"),

            # ── Line items ────────────────────────────────────────────────────
            "items": items,

            # ── Totals ────────────────────────────────────────────────────────
            "subTotal": totals.get("subTotal"),
            "taxAmount": totals.get("taxAmount"),
            "grandTotal": grand_total,
            "amountInWords": totals.get("amountInWords"),
            "taxAmountInWords": totals.get("taxAmountInWords"),

            # ── HSN tax table ─────────────────────────────────────────────────
            "taxTable": tax,

            # ── Footer ────────────────────────────────────────────────────────
            "pan": footer.get("pan"),
            "bankDetails": footer.get("bankDetails"),
            "remarks": footer.get("remarks"),
            "declaration": footer.get("declaration"),

            # ── QR code (e-Invoice signed payload) ────────────────────────────
            "qrData": qr_data,
        }

    except Exception as e:
        return {
            "detected": False,
            "error": str(e),
        }