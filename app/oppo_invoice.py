import pdfplumber
import re
from PIL import Image
from app.paddle_ocr_engine import extract_text_paddle


def parse_oppo_invoice(file_path):

    result = {
        "brand": "OPPO",
        "invoice_no": None,
        "date": None,
        "seller": None,
        "buyer": None,
        "imei": None,
        "model": None,
        "color": None,
        "items": [],
        "totals": {}
    }

    full_text = ""

    # -------- FILE TYPE DETECTION --------
    is_pdf = file_path.lower().endswith(".pdf")

    try:
        # ===== PDF FLOW =====
        if is_pdf:

            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:

                    text = page.extract_text() or ""
                    full_text += text + "\n"

                    tables = page.extract_tables()

                    for table in tables:
                        if not table:
                            continue

                        for row in table:

                            if not row or len(row) < 5:
                                continue

                            row_text = " ".join(
                                [str(x) for x in row if x]
                            ).lower()

                            if "display" in row_text or \
                               "service" in row_text:

                                try:
                                    result["items"].append({
                                        "description": row[1],
                                        "hsn": row[2],
                                        "qty": row[4],
                                        "rate": row[6],
                                        "taxable": row[9],
                                        "cgst": row[11],
                                        "sgst": row[13],
                                    })
                                except:
                                    pass

        # ===== IMAGE FLOW =====
        else:
            img = Image.open(file_path)

            ocr_data = extract_text_paddle(img)

            full_text = " ".join(
                [x["text"] for x in ocr_data]
            ).upper()

    except Exception as e:
        print("⚠️ Parsing fallback to OCR:", e)

        img = Image.open(file_path)
        ocr_data = extract_text_paddle(img)

        full_text = " ".join(
            [x["text"] for x in ocr_data]
        ).upper()

    # -------- REGEX EXTRACTION --------

    def find(pattern):
        m = re.search(pattern, full_text, re.I)
        return m.group(1).strip() if m else None

    result["invoice_no"] = find(r"INVOICE\s*NO[:\s]+([A-Z0-9-]+)")
    result["date"] = find(r"DATE[:\s]+([\d-]+)")
    result["seller"] = find(r"SELLER NAME[:\s]+(.+)")
    result["buyer"] = find(r"BUYER NAME[:\s]+(.+)")
    result["imei"] = find(r"IMEI[:\s]+(\d{15})")
    result["model"] = find(r"MODEL[:\s]+(.+)")
    result["color"] = find(r"COLOR[:\s]+(.+)")

    result["totals"]["grand_total"] = find(
        r"GRAND\s*TOTAL.*?([\d,]+\.\d+)"
    )

    result["totals"]["cgst"] = find(
        r"CGST\s*TAX\s*AMOUNT[:\s]+([\d.]+)"
    )

    result["totals"]["sgst"] = find(
        r"SGST\s*TAX\s*AMOUNT[:\s]+([\d.]+)"
    )

    return result
