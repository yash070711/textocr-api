import re
import cv2
import numpy as np
from pdf2image import convert_from_path
from paddleocr import PaddleOCR


# ══════════════════════════════════════════════════════════════
# INIT OCR
# ══════════════════════════════════════════════════════════════

ocr = PaddleOCR(use_angle_cls=True, lang='en')


# ══════════════════════════════════════════════════════════════
# STEP 1 — PDF → IMAGE
# ══════════════════════════════════════════════════════════════

def pdf_to_images(pdf_path):
    return convert_from_path(pdf_path, dpi=300)  # HIGH DPI


# ══════════════════════════════════════════════════════════════
# STEP 2 — PREPROCESS IMAGE (VERY IMPORTANT)
# ══════════════════════════════════════════════════════════════

def preprocess(img):
    img = np.array(img)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Improve contrast
    gray = cv2.equalizeHist(gray)

    # Blur
    blur = cv2.GaussianBlur(gray, (5, 5), 0)

    # Threshold
    _, thresh = cv2.threshold(
        blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )

    return thresh


# ══════════════════════════════════════════════════════════════
# STEP 3 — OCR EXTRACTION
# ══════════════════════════════════════════════════════════════

def extract_ocr(pdf_path):
    images = pdf_to_images(pdf_path)
    results = []

    for img in images:
        processed = preprocess(img)
        res = ocr.ocr(processed)
        results.extend(res)

    return results


# ══════════════════════════════════════════════════════════════
# STEP 4 — FLATTEN OCR (FIXED VERSION)
# ══════════════════════════════════════════════════════════════

def flatten_ocr(ocr_result):
    lines = []

    def walk(item):
        if isinstance(item, str):
            lines.append(item.strip())
            return

        if isinstance(item, (list, tuple)):
            # PaddleOCR line: [bbox, [text, score]]
            if len(item) == 2 and isinstance(item[1], (list, tuple)):
                if isinstance(item[1][0], str):
                    lines.append(item[1][0].strip())
                    return

            for sub in item:
                walk(sub)

    walk(ocr_result)

    text = "\n".join([l for l in lines if l])
    return text


# ══════════════════════════════════════════════════════════════
# STEP 5 — HELPERS
# ══════════════════════════════════════════════════════════════

def find(pattern, text):
    m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
    return m.group(1).strip() if m else None


def to_float(val):
    if not val:
        return None
    try:
        return float(re.sub(r"[^\d.]", "", val))
    except:
        return None


# ══════════════════════════════════════════════════════════════
# STEP 6 — MAIN PARSER
# ══════════════════════════════════════════════════════════════

def parse_invoice(text):
    print("\n===== OCR TEXT PREVIEW =====\n", text[:1000])

    data = {}

    # ── Invoice ─────────────────────────────
    data["invoice_no"] = find(r"Invoice\s*No\s*[:\-]?\s*([\w\d]+)", text)
    data["invoice_date"] = find(r"Invoice\s*Date\s*[:\-]?\s*([\d./]+)", text)

    # ── Supplier ───────────────────────────
    data["supplier_name"] = find(
        r"Name\s*&\s*Address\s*of\s*the\s*Supplier\s*\n([^\n]+)", text
    )

    data["supplier_gstin"] = find(r"GSTIN\s+([A-Z0-9]{15})", text)

    # ── Buyer ──────────────────────────────
    buyer_block = find(
        r"Name\s*&\s*Address\s*of\s*the\s*Buyer\s*\n(.*?)(?:GSTIN|Contact)",
        text
    )

    if buyer_block:
        lines = [l.strip() for l in buyer_block.split("\n") if l.strip()]
        data["buyer_name"] = lines[0] if lines else None
        data["buyer_address"] = " ".join(lines[1:])

    data["buyer_gstin"] = find(r"GSTIN\s+(07[A-Z0-9]{13})", text)

    # ── Device ─────────────────────────────
    data["model"] = find(r"Model\s+([A-Z0-9]+)", text)
    data["serial_no"] = find(r"Serial\s*No\s+([A-Z0-9]+)", text)

    # ── Amount ─────────────────────────────
    data["total_amount"] = to_float(
        find(r"Total\s*Amount.*?([\d,]+\.\d{2})", text)
    )

    # ── Repair Date ────────────────────────
    data["repair_date"] = find(
        r"Repair\s*complete\s*DT\s*[:\-]?\s*([\d./]+)", text
    )

    return data


# ══════════════════════════════════════════════════════════════
# STEP 7 — RUN
# ══════════════════════════════════════════════════════════════

def process_invoice(pdf_path):
    ocr_result = extract_ocr(pdf_path)

    text = flatten_ocr(ocr_result)

    if not text.strip():
        print("❌ OCR FAILED — No text extracted")
        return None

    parsed = parse_invoice(text)

    return parsed


# ══════════════════════════════════════════════════════════════
# ENTRY
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    pdf_path = "invoice.pdf"  # ← CHANGE THIS

    result = process_invoice(pdf_path)

    print("\n===== FINAL OUTPUT =====")
    print(result)
    # ══════════════════════════════════════════════════════════════
# PUBLIC FUNCTION (FIX FOR FASTAPI IMPORT)
# ══════════════════════════════════════════════════════════════

def parse_samsung_invoice(ocr_result):
    """
    This is the function FastAPI imports.
    It converts OCR → text → structured JSON
    """

    text = flatten_ocr(ocr_result)

    if not text.strip():
        return {
            "error": "OCR failed - no text extracted"
        }

    return parse_invoice(text)