"""
Samsung Authorized Service Centre — Tax Invoice Parser
=======================================================
Layout-independent: all parsers work on joined full-text, not individual lines.
This means they work correctly regardless of how fitz/pdfplumber splits the PDF.

Verified against real PDF:
  https://doc.infyshield.com/Documents/HDFC_ERGO/2026/January/
  122025172925_RepairInvoice_ANOOP__1_.pdf

Entry points:
  parse_samsung_invoice(ocr_lines)   → called from main.py (list[str] or list[dict])
  extract_samsung_invoice(pdf_path)  → standalone CLI (uses fitz, falls back to pdfplumber)
"""

import re
import json
from pathlib import Path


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
#  INVOICE HEADER  — full-text regex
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
        "repair_complete_date":  rx(r"Repair complete DT\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})"),
    }


# ─────────────────────────────────────────────
#  SUPPLIER  — handles both merged and split lines
# ─────────────────────────────────────────────
#
# pdfplumber/fitz may produce either:
#   FORMAT A (merged): "Sofyx Technologies Invoice No 25SFX3041"
#   FORMAT B (split):  "Sofyx Technologies" / "Invoice No" / "25SFX3041"
#
# Both are handled by:
#   1. Strip right-col noise from end of merged lines  (_SUP_RIGHT)
#   2. Skip standalone noise lines                      (_SUP_SKIP)

_SUP_RIGHT = re.compile(r"\s+Invoice\s+(No|Date)\s+\S+.*$", re.IGNORECASE)
_SUP_SKIP  = re.compile(
    r"^(Invoice\s+(No|Date)"          # standalone "Invoice No" / "Invoice Date"
    r"|\d{2}[./]\d{2}[./]\d{4}$"     # standalone date  "15.01.2026"
    r"|[A-Z0-9]{5,12}$"               # standalone invoice no "25SFX3041"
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
            cleaned = _SUP_RIGHT.sub("", l).strip()   # strip right-col noise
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
#  BUYER  — skips Samsung ad lines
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
#  SERVICES  — full-text regex, layout-independent
# ─────────────────────────────────────────────

def parse_services(lines: list) -> list:
    """
    Works on the full joined text so it doesn't matter whether pdfplumber/fitz
    splits the table header into 25 fragment lines or 1 merged line.
    The data rows always contain: sl_no + LAB/OTH/FRT + description + SAC + numbers.
    """
    text = "\n".join(lines)
    sec_m = re.search(r"Details of Services(.+?)(?:Details of Spares|$)", text, re.DOTALL | re.IGNORECASE)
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
#  SPARES  — full-text regex, layout-independent
# ─────────────────────────────────────────────
#
# Real PDF structure per spare row (4 lines from fitz/pdfplumber):
#   "1 GH82-"                              ← anchor
#   "37548C"                               ← part suffix
#   "SVC ASSY SMTOCTA(SVC/E/ZK/PF)..."   ← description
#   "85249220 1.00 50,502.52 ..."          ← numbers
#
# Spare 2 merges description + HSN on one line:
#   "UB(COMM),SMF966,VN;S39199020 1.00 ..."
#
# Strategy: anchor on "N GH82-", chunk per spare, extract suffix + numbers.

_ANCHOR_RE = re.compile(r"(\d+)\s+GH82-\s*\n?", re.IGNORECASE)
_NUM_RE    = re.compile(
    r"(\d{5,8})\s+([\d.]+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
)


def parse_spares(lines: list) -> list:
    text  = "\n".join(lines)
    sec_m = re.search(
        r"Details of Spares(.+?)(?:Freight \(Rs\.\)|Total Amount to be received|$)",
        text, re.DOTALL | re.IGNORECASE
    )
    if not sec_m:
        return []

    section = sec_m.group(1)
    anchors = list(_ANCHOR_RE.finditer(section))
    spares  = []

    for idx, anchor in enumerate(anchors):
        sl_no       = anchor.group(1)
        chunk_start = anchor.start()
        chunk_end   = anchors[idx + 1].start() if idx + 1 < len(anchors) else len(section)
        chunk       = section[chunk_start:chunk_end]

        # Part suffix = first non-empty token after "GH82-"
        after        = chunk[anchor.end() - chunk_start:]
        chunk_lines  = [l.strip() for l in after.splitlines() if l.strip()]
        suffix       = chunk_lines[0] if chunk_lines else "?"
        part_code    = "GH82-" + suffix

        # Numbers block (HSN + qty + rate + value + discount + taxable)
        num_m = _NUM_RE.search(chunk)
        if not num_m:
            continue

        # Description = text between suffix end and numbers block start
        suffix_pos = chunk.find(suffix) + len(suffix)
        num_pos    = chunk.find(num_m.group(0))
        raw_desc   = chunk[suffix_pos:num_pos].strip()

        desc_parts = []
        for l in raw_desc.splitlines():
            l = l.strip()
            if not l or re.match(r"^\d+$", l):
                continue
            l = re.sub(r"\d{5,8}$", "", l).strip()  # strip HSN merged at line end
            if l:
                desc_parts.append(l)

        spares.append({
            "sl_no":         sl_no,
            "part_code":     part_code,
            "description":   " ".join(desc_parts).strip(),
            "hsn_code":      num_m.group(1),
            "qty":           num_m.group(2),
            "rate":          num_m.group(3),
            "value":         num_m.group(4),
            "discount":      num_m.group(5),
            "taxable_value": num_m.group(6),
        })

    return spares


# ─────────────────────────────────────────────
#  TOTALS  — full-text regex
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
#  PRIMARY ENTRY POINT  (called from main.py)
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
    }


def _empty(reason: str) -> dict:
    return {"invoice_header": {}, "supplier": {}, "buyer": {},
            "services": [], "spares": [], "totals": {}, "error": reason}


# ─────────────────────────────────────────────
#  SECONDARY ENTRY POINT  (standalone / CLI)
# ─────────────────────────────────────────────

def extract_samsung_invoice(pdf_path: str) -> dict:
    """Uses fitz (PyMuPDF) as primary — fast and layout-accurate."""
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
    import sys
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
