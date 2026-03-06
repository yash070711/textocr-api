"""
name_extractor.py
─────────────────
Smart name extractor for Indian bank documents (cheque, passbook, etc.)

Strategy (in priority order):
  1. spaCy NER  → detects PERSON and ORG entities
  2. Regex anchors → lines after "Name:", "A/C Holder:", "Pay:", etc.
  3. ALL-CAPS heuristic → 2–4 word uppercase names (fallback)

Install once:
    pip install spacy
    python -m spacy download en_core_web_sm
"""

import re
from typing import Optional, List

# ── spaCy lazy-load (only loads once) ──────────────────────────────────────
_nlp = None

def _get_nlp():
    global _nlp
    if _nlp is None:
        try:
            import spacy
            _nlp = spacy.load("en_core_web_sm")
        except OSError:
            # Model not downloaded yet
            import subprocess, sys
            subprocess.run([sys.executable, "-m", "spacy", "download", "en_core_web_sm"],
                           check=True)
            import spacy
            _nlp = spacy.load("en_core_web_sm")
        except ImportError:
            _nlp = None  # spaCy not installed — will use regex fallback
    return _nlp


# ── Junk words that should never be a name ─────────────────────────────────
JUNK_WORDS = {
    "BRANCH", "BANK", "IFSC", "MICR", "ACCOUNT", "RUPEES", "PAYABLE",
    "BEARER", "SIGN", "ABOVE", "VALID", "MONTHS", "ONLY", "FLOOR",
    "ROAD", "STREET", "NAGAR", "SECTOR", "WARD", "INDIA", "LIMITED",
    "PRIVATE", "PUBLIC", "STATE", "CENTRAL", "NATIONAL", "PUNJAB",
    "DATE", "PAY", "OR", "AND", "THE", "FOR", "TRANSFER", "CLEARING",
    "SAVINGS", "CURRENT", "AMOUNT", "DEBIT", "CREDIT", "BALANCE",
    "TRANSACTION", "REFERENCE", "PASSBOOK", "CHEQUE", "DEPOSIT",
    "WITHDRAWAL", "OPENING", "CLOSING", "NOMINATION", "REGISTERED",
    "JOINT", "MINOR", "GUARDIAN", "OPERATED", "JOINTLY", "EITHER",
    "POWERED", "GOOGLE", "PHONEPE", "PAYTM", "BHIM", "UPI", "SUCCESS",
    "DOWNLOAD", "SHARE", "RECEIPT", "PAYMENT", "COMPLETED",
}

# ── Anchor patterns (label → name on same or next line) ───────────────────
ANCHOR_PATTERNS = [
    # Passbook / bank statement
    r'(?:ACCOUNT\s*HOLDER|A/?C\s*(?:HOLDER|NAME)|CUSTOMER\s*NAME|NAME)\s*[:\-]\s*([A-Z][A-Za-z\s\.]{3,40})',
    r'(?:MR|MRS|MS|DR|SHRI|SMT|KU)\.?\s+([A-Z][A-Za-z\s\.]{3,35})',
    # Cheque
    r'(?:PAY\s+TO\s+(?:THE\s+ORDER\s+OF)?|PAY)\s*[:\-]?\s*([A-Z][A-Za-z\s\.]{3,40})',
    r'FOR\s+([A-Z][A-Za-z\s&\.]{5,50})',
    # Generic label
    r'(?:BENEFICIARY|PAYEE|REMITTER)\s*[:\-]\s*([A-Z][A-Za-z\s\.]{3,40})',
]


def _is_valid_name(name: str) -> bool:
    """Return True if the string looks like a real name."""
    name = name.strip()
    words = name.split()

    if len(words) < 2:
        return False
    if len(name) < 5 or len(name) > 60:
        return False
    if re.search(r'\d', name):          # contains digits
        return False
    if re.search(r'[@#$%&*()_+=<>]', name):
        return False

    # Reject if any word is a known junk word
    for w in words:
        if w.upper() in JUNK_WORDS:
            return False

    return True


def extract_name_spacy(text: str) -> Optional[str]:
    """Use spaCy NER to find PERSON or ORG entities."""
    nlp = _get_nlp()
    if nlp is None:
        return None

    doc = nlp(text)

    # Prefer PERSON over ORG
    for ent in doc.ents:
        if ent.label_ == "PERSON" and _is_valid_name(ent.text):
            return ent.text.title()

    for ent in doc.ents:
        if ent.label_ == "ORG" and _is_valid_name(ent.text):
            return ent.text.title()

    return None


def extract_name_anchors(lines: List[str]) -> Optional[str]:
    """Use anchor-based regex patterns to find names."""
    full_text = "\n".join(lines)

    for pattern in ANCHOR_PATTERNS:
        m = re.search(pattern, full_text, re.IGNORECASE)
        if m:
            name = m.group(1).strip()
            if _is_valid_name(name):
                return name.title()

    # Multi-line anchor: label on one line, name on next
    label_re = re.compile(
        r'^(ACCOUNT\s*HOLDER|A/?C\s*(?:HOLDER|NAME)|CUSTOMER\s*NAME|'
        r'NAME|BENEFICIARY|PAYEE|REMITTER)$',
        re.IGNORECASE
    )
    for i, line in enumerate(lines):
        if label_re.match(line.strip()) and i + 1 < len(lines):
            candidate = lines[i + 1].strip()
            if _is_valid_name(candidate):
                return candidate.title()

    return None


def extract_name_heuristic(lines: List[str]) -> Optional[str]:
    """
    Fallback: look for 2–4 ALL-CAPS words that look like a person name.
    Skips header/footer lines and junk keywords.
    """
    skip_re = re.compile(
        r'BANK|BRANCH|IFSC|MICR|ACCOUNT|RUPEES|PAYABLE|SIGN|VALID|'
        r'FLOOR|ROAD|SECTOR|INDIA|LIMITED|PRIVATE|SAVINGS|CURRENT|'
        r'TRANSACTION|REFERENCE|PASSBOOK|CHEQUE|BALANCE|POWERED|'
        r'RECEIPT|PAYMENT|SUCCESS|DOWNLOAD|SHARE|UPI|BHIM|PAYTM',
        re.IGNORECASE
    )

    name_re = re.compile(r'^([A-Z]{2,}(?:\s+[A-Z]{2,}){1,3})$')

    for i, line in enumerate(lines):
        line = line.strip()

        # Skip first 2 and last 2 lines
        if i < 2 or i > len(lines) - 3:
            continue

        if skip_re.search(line):
            continue

        m = name_re.match(line)
        if m:
            candidate = m.group(1)
            if _is_valid_name(candidate):
                return candidate.title()

    return None


# ── Main public function ────────────────────────────────────────────────────

def extract_customer_name(
    lines: List[str],
    raw_text: str = None
) -> Optional[str]:
    """
    Extract customer / account holder name from OCR lines.

    Args:
        lines:    List of OCR text lines (plain strings)
        raw_text: Optional joined raw text (if already available)

    Returns:
        Name as Title Case string, or None if not found.

    Usage:
        from app.name_extractor import extract_customer_name

        name = extract_customer_name(ocr_lines, raw_text)
    """
    if raw_text is None:
        raw_text = "\n".join(lines)

    # 1. Anchor regex (fastest, most reliable for structured docs)
    name = extract_name_anchors(lines)
    if name:
        return name

    # 2. spaCy NER (handles unstructured text well)
    name = extract_name_spacy(raw_text)
    if name:
        return name

    # 3. ALL-CAPS heuristic (last resort)
    name = extract_name_heuristic(lines)
    if name:
        return name

    return None
