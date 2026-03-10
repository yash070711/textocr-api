"""
Samsung Authorized Service Centre — Tax Invoice Parser
=======================================================
Layout-independent: all parsers work on joined full-text, not individual lines.

Entry points:
  parse_samsung_invoice(ocr_lines)   → called from main.py (list[str] or list[dict])
  extract_samsung_invoice(pdf_path)  → standalone CLI (uses fitz, falls back to pdfplumber)
"""

import re
import json
from pathlib import Path
import sys

# ─────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────

def clean(v) -> str:
    return str(v).strip() if v else ""


def to_lines(ocr_input) -> list:
    """Normalise list[str] or list[dict] → clean list[str]."""
    if not ocr_input:
        return []
    first = ocr_input[0]
    if isinstance(first, dict):
        return [
            item.get("text", "").strip()
            for item in ocr_input
            if isinstance(item, dict) and item.get("text", "").strip()
        ]
    return [str(l).strip() for l in ocr_input if str(l).strip()]


# ─────────────────────────────────────────────
#  INVOICE HEADER
# ─────────────────────────────────────────────

def parse_header(lines: list) -> dict:
    text = "\n".join(lines)

    def rx(pattern):
        m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        return clean(m.group(1)) if m else ""

    return {
        "invoice_no":            rx(r"Invoice No\s+([A-Z0-9]+)"),
        "invoice_date":          rx(r"Invoice Date\s+(\d{2}[./]\d{2}[./]\d{4})"),
        "nature_of_transaction": "Supply of Goods and Services" if re.search(
                                     r"Nature of Transaction", text, re.IGNORECASE) else "",
        "state_code_name":       rx(r"State Code\s*[&]?\s*Name\s+(\S+)"),
        "place_of_supply":       rx(r"Place of Supply\s+(\S+)"),
        "bp_no":                 rx(r"BP No\s+(\d+)"),
        "so_no":                 rx(r"SO No\s+(\d+)"),
        "model":                 rx(r"Model\s+(SM-[A-Z0-9]+)"),
        "serial_no":             rx(r"Serial No\s+([A-Z0-9]+)"),
        # Accept both . and / as date separators
        "repair_complete_date":  rx(r"Repair complete DT\s*[:\-]?\s*(\d{2}[./]\d{2}[./]\d{4})"),
    }


# ─────────────────────────────────────────────
#  SUPPLIER
# ─────────────────────────────────────────────

_SUP_RIGHT = re.compile(r"\s+Invoice\s+(No|Date)\s+\S+.*$", re.IGNORECASE)
_SUP_SKIP  = re.compile(
    r"^(Invoice\s+(No|Date)"
    r"|\d{2}[./]\d{2}[./]\d{4}$"
    r"|[A-Z0-9]{5,12}$"
    r"|Supply of|^Services$)",
    re.IGNORECASE
)


def parse_supplier(lines: list) -> dict:
    start = -1
    for i, l in enumerate(lines):
        if "Name & Address of the Supplier" in l:
            start = i + 1
            break

    addr = []
    if start != -1:
        for l in lines[start:]:
            if re.match(r"^(GSTIN|PAN|Contact No)", l, re.IGNORECASE):
                break
            cleaned = _SUP_RIGHT.sub("", l).strip()
            if cleaned and not _SUP_SKIP.match(cleaned):
                addr.append(cleaned)
            if len(addr) == 3:
                break

    text      = "\n".join(lines)
    contact_m = re.search(r"(Tel[:\s][\d\-/\s]+?)(?=\s*(?:Fax|Nature|$))", text, re.IGNORECASE)
    gstin_all = re.findall(r"GSTIN\s+([A-Z0-9]{15})", text)
    pan_all   = re.findall(r"PAN\s+([A-Z]{5}\d{4}[A-Z])\b", text)

    return {
        "name":          addr[0] if len(addr) > 0 else "",
        "address_line1": addr[1] if len(addr) > 1 else "",
        "address_line2": addr[2] if len(addr) > 2 else "",
        "contact_no":    clean(contact_m.group(1)) if contact_m else "",
        "gstin":         gstin_all[0] if gstin_all else "",
        "pan":           pan_all[0]   if pan_all   else "",
    }


# ─────────────────────────────────────────────
#  BUYER
# ─────────────────────────────────────────────

_BUYER_SKIP = re.compile(
    r"Samsung Axis|10% Extra|Products & services|Scan to apply|\*T&C|^Rs \d+|Repair complete",
    re.IGNORECASE
)
_BUYER_STOP = re.compile(r"^(Contact No[\s:]+\d|GSTIN\s+[A-Z0-9]{15})", re.IGNORECASE)
_BUYER_TRIM = re.compile(r"\s+(10% Extra|Products & services).*$", re.IGNORECASE)


def parse_buyer(lines: list) -> dict:
    start = -1
    for i, l in enumerate(lines):
        if "Name & Address of the Buyer" in l:
            start = i + 1
            break

    addr = []
    if start != -1:
        for l in lines[start:]:
            if _BUYER_STOP.match(l):
                break
            if _BUYER_SKIP.search(l):
                continue
            cleaned = _BUYER_TRIM.sub("", l).strip()
            if cleaned:
                addr.append(cleaned)

    text      = "\n".join(lines)
    gstin_all = re.findall(r"GSTIN\s+([A-Z0-9]{15})", text)
    pan_all   = re.findall(r"PAN\s+([A-Z]{5}\d{4}[A-Z])\b", text)
    m_contact = re.search(r"Contact No[\s:]+(\d{10})", text)

    return {
        "name":          addr[0] if len(addr) > 0 else "",
        "address_line1": addr[1] if len(addr) > 1 else "",
        "address_line2": addr[2] if len(addr) > 2 else "",
        "city_pin":      addr[3] if len(addr) > 3 else "",
        "gstin":         gstin_all[1] if len(gstin_all) > 1 else "",
        "pan":           pan_all[1]   if len(pan_all)   > 1 else "",
        "contact_no":    m_contact.group(1) if m_contact else "",
    }


# ─────────────────────────────────────────────
#  SERVICES
# ─────────────────────────────────────────────

def parse_services(lines: list) -> list:
    text = "\n".join(lines)
    sec_m = re.search(
        r"Details of Services(.+?)(?:Details of Spares|$)", text, re.DOTALL | re.IGNORECASE)
    if not sec_m:
        return []

    section = sec_m.group(1)
    row_re  = re.compile(
        r"(\d+)\s+(LAB|OTH|FRT)\s+([A-Za-z][A-Za-z\s]+?)\s+(\d{6})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
    )

    return [
        {
            "sl_no":         m.group(1),
            "service_code":  m.group(2),
            "description":   clean(m.group(3)),
            "sac_code":      m.group(4),
            "rate":          m.group(5),
            "value":         m.group(6),
            "discount":      m.group(7),
            "taxable_value": m.group(8),
        }
        for m in row_re.finditer(section)
    ]


# ─────────────────────────────────────────────
#  SPARES
# ─────────────────────────────────────────────
#
# Actual OCR chunk layout (confirmed from raw_text):
#
#   GH82-                          ← prefix line  (ANCHOR)
#   1 OCTA(SVC/E/LV),SM-...nums   ← sl_no + desc part B + HSN + numbers
#   36841D                         ← suffix on its OWN LINE after numbers
#   A366;SM-A                      ← desc part A of THIS spare
#   A/S-TAPE BG WP;SM-             ← desc part A of NEXT spare
#
# KEY INSIGHT: suffix always appears on a STANDALONE line that contains
# ONLY the alphanumeric part-code suffix — no spaces, no other words.
# HSN codes are 8 pure digits; suffixes are digits+letters e.g. 36841D.
# So we search for a line that is ONLY /^\d{4,6}[A-Z]{1,3}$/ (no spaces).

_PRE_STOP = re.compile(
    r"^(Total Amount|Details of|SI\.?No|Part\s+code|HSN)",
    re.IGNORECASE
)

# Suffix line: standalone line = only digits+uppercase letters, no spaces
_SUFFIX_LINE_RE = re.compile(r"(?:^|\n)\s*(\d{4,6}[A-Z]{1,3}(?:/[A-Z]{1,3})?)\s*(?:\n|$)")

# HSN codes are 8 pure digits — explicitly exclude them from suffix match
_HSN_RE = re.compile(r"^\d{8}$")


def parse_spares(lines: list) -> list:

    text = "\n".join(lines)

    sec_m = re.search(
        r"Details\s+of\s+Spares(.+?)(?:Total Amount|Freight|Insurance)",
        text,
        re.DOTALL | re.IGNORECASE
    )
    if not sec_m:
        return []

    section = sec_m.group(1)

    print("\n----- SPARES OCR TEXT -----\n")
    print(section)
    print("\n---------------------------\n")

    matches = list(re.finditer(r"GH\d{2}-", section))
    if not matches:
        return []

    chunks = []
    for i, m in enumerate(matches):
        start = m.start()
        end   = matches[i + 1].start() if i + 1 < len(matches) else len(section)
        chunks.append(section[start:end])

    # ──────────────────────────────────────────────────────────────────────
    def analyse_chunk(chunk):
        clines    = chunk.splitlines()
        blob_line = ""
        blob_idx  = -1

        for idx, line in enumerate(clines):
            if re.search(r"\d{8}", line.strip()) and blob_idx == -1:
                blob_line = line.strip()
                blob_idx  = idx

        # ── Suffix detection ──────────────────────────────────────────────
        #
        # Samsung part-code suffix always = \d{4,6}[A-Z]{1,2}(opt /[A-Z]{1,2})
        # Lines to examine: only AFTER blob_idx, must start with a digit.
        #
        # Three surface forms in OCR:
        #   A. "25485A"                    → standalone, nothing after
        #   B. "33418D FRONT(ZY)..."       → space then description
        #   C. "33293AB/C(COMM)..."        → slash-variant jammed to desc
        #   D. "33286AOLED(SVC/COM)..."    → JAMMED: no separator at all
        #
        # For D the letter run after digits is long (≥3 uppercase letters),
        # meaning it overflows into a description word.
        # Fix: if letter run after digits is ≥3, take only the FIRST letter
        # as the suffix letter, treat the rest as description continuation.

        suffix_val  = ""
        suffix_idx  = -1
        suffix_rest = ""

        for idx, line in enumerate(clines):
            if blob_idx != -1 and idx <= blob_idx:
                continue
            s = line.strip()
            if not s or not s[0].isdigit():
                continue

            # Extract the digit run at start
            dig_m = re.match(r"^(\d{4,6})", s)
            if not dig_m:
                continue
            digits    = dig_m.group(1)
            after_dig = s[dig_m.end():]   # everything after the digit run

            # What follows the digits?
            letter_m = re.match(r"^([A-Z]+)", after_dig)
            if not letter_m:
                continue   # no letters after digits → not a suffix line

            letters   = letter_m.group(1)
            after_let = after_dig[len(letters):]   # everything after letters

            # Check for slash variant: /[A-Z]{1,2}
            slash = ""
            slash_m = re.match(r"^(/[A-Z]{1,2})", after_let)
            if slash_m:
                slash     = slash_m.group(1)
                after_let = after_let[len(slash):]

            # ── Determine how many letters belong to the suffix ───────────
            # Rule: Samsung suffix codes use at most 2 letters (e.g. AB, D, A)
            # If the OCR letter run is longer (≥3) with NO non-alpha separator,
            # only the first 1 letter is the suffix; rest starts the description.
            if len(letters) <= 2:
                # All letters are part of the suffix (e.g. "AB", "D", "A")
                suffix_letters = letters
                desc_prefix    = after_let
            else:
                # Letter run is too long → only take first letter as suffix
                # e.g. "AOLED" → suffix_letter="A", desc_prefix="OLED..."
                suffix_letters = letters[0]
                desc_prefix    = letters[1:] + after_let

            candidate = digits + suffix_letters + slash
            raw_rest  = desc_prefix.strip()

            # Reject if raw_rest starts with digit (HSN/number fragment)
            if raw_rest and raw_rest[0].isdigit():
                continue

            suffix_val  = candidate
            suffix_rest = raw_rest
            suffix_idx  = idx
            break

        # ── Post-suffix lines ─────────────────────────────────────────────
        post_suffix = []
        if suffix_rest:
            post_suffix.append(suffix_rest)
        if suffix_idx != -1:
            for line in clines[suffix_idx + 1:]:
                t = line.strip()
                if t:
                    post_suffix.append(t)

        # ── Prefix-line inline desc ───────────────────────────────────────
        prefix_inline = ""
        if clines:
            after = re.sub(r"GH\d{2}-\s*", "", clines[0]).strip()
            prefix_inline = re.sub(r"[-_\s]+$", "", after).strip()

        # ── Before-HSN text on blob line ──────────────────────────────────
        before_hsn_raw = ""
        if blob_line:
            no_sl          = re.sub(r"^\d+\s+", "", blob_line)
            before_hsn_raw = re.sub(r"\d{8}.*$", "", no_sl).strip()

        return {
            "clines":         clines,
            "blob_line":      blob_line,
            "blob_idx":       blob_idx,
            "suffix_val":     suffix_val,
            "suffix_idx":     suffix_idx,
            "suffix_rest":    suffix_rest,
            "post_suffix":    post_suffix,
            "prefix_inline":  prefix_inline,
            "before_hsn_raw": before_hsn_raw,
        }

    analysed = [analyse_chunk(c) for c in chunks]

    # ──────────────────────────────────────────────────────────────────────
    def extract_qty_and_amounts(after_hsn: str):
        """
        Parse qty + amounts from the jammed number string after the HSN.

        OCR jams numbers:
          "1.00 258.84 258.84 0.00 ..."     spaced
          "1.008,593.138,593.13 0.00 ..."   jammed (qty=1.00, rate=8,593.13)
          "1.002,547.642,547.64 0.00 ..."   jammed (qty=1.00, rate=2,547.64)

        qty is always \d{1,4}\.\d{2} with NO comma (never a thousands number).
        """
        s = after_hsn.lstrip()

        # qty: plain digits.dd — stop at 2 decimal places exactly
        qty_m = re.match(r"(\d{1,4}\.\d{2})", s)
        qty   = qty_m.group(1) if qty_m else ""
        rest  = s[qty_m.end():] if qty_m else s

        # Scan amounts left-to-right
        amounts = []
        pos     = 0
        while pos < len(rest) and len(amounts) < 15:
            if not rest[pos].isdigit():
                pos += 1
                continue
            m_n = re.match(r"(\d{1,3}(?:,\d{3})*\.\d{2}|\d+\.\d{2})", rest[pos:])
            if m_n:
                amounts.append(m_n.group(1))
                pos += m_n.end()
            else:
                pos += 1

        return qty, amounts

    # ──────────────────────────────────────────────────────────────────────
    spares = []

    for i, (chunk, info) in enumerate(zip(chunks, analysed)):

        prefix = matches[i].group()
        suffix = info["suffix_val"]

        if not suffix:
            print(f"[WARN] No suffix: {chunk[:80]!r}")
            continue

        part_code = prefix + suffix

        sl_m  = re.search(r"(?:^|\n)\s*(\d+)\s+\S", chunk)
        sl_no = sl_m.group(1) if sl_m else str(len(spares) + 1)

        # ── Numeric fields ─────────────────────────────────────────────────
        hsn_code = qty = rate = value = discount = taxable_value = ""
        blob_line = info["blob_line"]

        if blob_line:
            hsn_m = re.search(r"(\d{8})", blob_line)
            if hsn_m:
                hsn_code  = hsn_m.group(1)
                after_hsn = blob_line[hsn_m.end():]
                qty, amounts = extract_qty_and_amounts(after_hsn)
                if len(amounts) >= 4:
                    rate          = amounts[0]
                    value         = amounts[1]
                    discount      = amounts[2]
                    taxable_value = amounts[3]

        # ── Description ───────────────────────────────────────────────────
        #
        # desc = desc_start + prefix_inline + before_hsn_raw + post_tail
        #
        # desc_start: prev chunk's post_suffix[1:] lines
        #   post_suffix[0] = tail of PREV spare's description (skip it)
        #   post_suffix[1+] = start of THIS spare's description
        #
        # post_tail: current chunk's post_suffix[0]
        #   = tail of THIS spare's description

        desc_start = ""
        if i > 0:
            prev_post = analysed[i - 1]["post_suffix"]
            if len(prev_post) > 1:
                desc_start = " ".join(prev_post[1:])

        post_tail = info["post_suffix"][0] if info["post_suffix"] else ""

        desc_parts = [p for p in [
            desc_start,
            info["prefix_inline"],
            info["before_hsn_raw"],
            post_tail,
        ] if p]

        description = " ".join(desc_parts)
        description = re.sub(r"\s{2,}", " ", description).strip()
        description = re.sub(r"-\s+", "-", description)

        spares.append({
            "sl_no":         sl_no,
            "part_code":     part_code,
            "description":   description,
            "hsn_code":      hsn_code,
            "qty":           qty,
            "rate":          rate,
            "value":         value,
            "discount":      discount,
            "taxable_value": taxable_value,
            "raw_text":      chunk.strip(),
        })

    return spares

# ─────────────────────────────────────────────
#  TOTALS
# ─────────────────────────────────────────────

_TOTAL_ROW = re.compile(
    r"Total Amount \(Rs\.\)\s+"
    r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
    r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
)


def parse_totals(lines: list) -> dict:
    text = "\n".join(lines)

    def rx(pattern):
        m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        return clean(m.group(1)) if m else ""

    all_totals = _TOTAL_ROW.findall(text)
    svc_row    = all_totals[0]  if len(all_totals) > 0 else None
    last_row   = all_totals[-1] if len(all_totals) > 0 else None
    has_two    = (len(all_totals) >= 2)

    return {
        "services_taxable_value": svc_row[0]  if has_two else "",
        "spares_taxable_value":   last_row[0] if last_row else "",
        "total_cgst":             last_row[2] if last_row else "",
        "total_igst":             last_row[3] if last_row else "",
        "total_cess":             last_row[4] if last_row else "",
        "freight":                rx(r"Freight \(Rs\.\) \(E\)\s*(\d[\d,]*)"),
        "insurance":              rx(r"Insurance \(Rs\.\) \(F\)\s*(\d[\d,]*)"),
        "packing_material":       rx(r"Packing and Material Expenses \(Rs\.\) \(G\)\s*(\d[\d,]*)"),
        "total_amount_received":  rx(r"Total Amount to be received[^\n]*?(\d[\d,]+)\s*(?:\n|$)"),
        "total_in_words":         rx(r"(Rupees [A-Za-z ,]+only[^\n]*)"),
    }


# ─────────────────────────────────────────────
#  PRIMARY ENTRY POINT
# ─────────────────────────────────────────────

def parse_samsung_invoice(ocr_lines) -> dict:
    lines = to_lines(ocr_lines)
    if not lines:
        return _empty("No usable lines")
    return {
        "invoice_header": parse_header(lines),
        "supplier":       parse_supplier(lines),
        "buyer":          parse_buyer(lines),
        "services":       parse_services(lines),
        "spares":         parse_spares(lines),
        "totals":         parse_totals(lines),
        "raw_text":       "\n".join(lines)   # ✅ Added
    }


def _empty(reason: str) -> dict:
    return {"invoice_header": {}, "supplier": {}, "buyer": {},
            "services": [], "spares": [], "totals": {}, "error": reason}


# ─────────────────────────────────────────────
#  SECONDARY ENTRY POINT  (standalone / CLI)
# ─────────────────────────────────────────────

def extract_samsung_invoice(pdf_path: str) -> dict:
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"PDF not found: {p}")

    try:
        import fitz
        lines = []
        doc = fitz.open(str(p))
        for page in doc:
            for line in page.get_text("text", flags=1).splitlines():
                s = line.strip()
                if s:
                    lines.append(s)
        doc.close()
    except ImportError:
        import pdfplumber
        lines = []
        with pdfplumber.open(str(p)) as pdf:
            for page in pdf.pages:
                for line in (page.extract_text() or "").splitlines():
                    s = line.strip()
                    if s:
                        lines.append(s)

    result = parse_samsung_invoice(lines)
    result["raw_text"] = "\n".join(lines)
    return result


# ─────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────

if __name__ == "__main__":
    PDF_FILE = sys.argv[1] if len(sys.argv) > 1 else "samsung_invoice.pdf"
    print(f"\n📂 Loading: {PDF_FILE}\n")
    data = extract_samsung_invoice(PDF_FILE)
    SEP = "=" * 65
    print(SEP)
    for section, content in data.items():
        if section == "raw_text":
            continue
        print(f"\n▶ {section.upper()}")
        if isinstance(content, dict):
            for k, v in content.items():
                print(f"   {k:<30}: {v}")
        elif isinstance(content, list):
            for row in content:
                print("  ", row)
            if not content:
                print("   (empty)")
    print(f"\n{SEP}\n")
    out = "samsung_invoice_output.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in data.items() if k != "raw_text"}, f, indent=2, ensure_ascii=False)
    print(f"✅  JSON saved → {out}")
