import re
import pdfplumber
import requests
import tempfile
from PIL import Image
from app.paddle_ocr_engine import extract_text_paddle


def parse_oppo_invoice(file_path):

    # ================= DOWNLOAD IF URL =================
    if file_path.startswith("http"):

        headers = {"User-Agent": "Mozilla/5.0"}

        r = requests.get(file_path, headers=headers)

        if r.status_code != 200:
            print("Download failed:", r.status_code)
            return {}

        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
        tmp.write(r.content)
        tmp.close()

        file_path = tmp.name

    # ================= RESULT TEMPLATE =================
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
        "totals": {},
        "raw_text": None
    }

    # ================= OCR =================
    is_pdf = file_path.lower().endswith(".pdf")

    if is_pdf:
        with pdfplumber.open(file_path) as pdf:
            raw = "\n".join([p.extract_text() or "" for p in pdf.pages])
            lines = [l.strip().upper() for l in raw.split("\n") if l.strip()]
    else:
        img = Image.open(file_path).rotate(90, expand=True)
        ocr = extract_text_paddle(img)
        lines = [x["text"].upper().strip() for x in ocr if x.get("text")]

    raw_text = "\n".join(lines)
    result["raw_text"] = raw_text

    if not raw_text:
        return result

    single = re.sub(r"\s+", " ", raw_text)

    # ================= HELPERS =================
    def find(p):
        m = re.search(p, single, re.I)
        return m.group(1).strip() if m else None

    def is_money(x):
        return re.match(r"^\d+\.\d{2}$", x)

    def is_code(x):
        return re.match(r"^\d{6,9}$", x)

    # ================= HEADER =================
    result["invoice_no"] = find(r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z0-9]+)")
    result["date"] = find(r"DATE\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})")
    result["seller"] = find(r"SELLER[_ ]?NAME\s*[:\-]?\s*(.*?)\s*BILL TO")
    result["buyer"] = find(r"BUYER NAME\s*[:\-]?\s*(.*?)\s*(CONTACT|ADDRESS|CITY)")
    result["imei"] = find(r"IME[I1]/?SN\s*(\d{15})")
    result["model"] = find(r"MODEL\s*[:\-]?\s*(OPPO\s*[A-Z0-9()+ ]+)")
    result["color"] = find(r"COLOR\s*[:\-]?\s*([A-Z ]+?)\s*COLOR")

    # ================= TOTALS =================
    result["totals"]["grand_total"] = find(
        r"GRAND TOTAL IN FIGURES\s*[:\-]?\s*([\d,]+\.\d{2})"
    )

    result["totals"]["igst"] = find(
        r"IGST TAX AMOUNT\s*[:\-]?\s*([\d.]+)"
    )

    # ================= ITEM PARSER =================
    items = []
    current = {"description_parts": []}

    for i, line in enumerate(lines):

        # New item
        if re.match(r"^\d{1,2}$", line):
            if "rate" in current:
                current["description"] = " ".join(current["description_parts"])
                current.pop("description_parts", None)
                items.append(current)

            current = {"description_parts": []}
            continue

        # Description parts
        if any(k in line for k in ["DISPLAY","ASSEMB","COVER","MAINBOARD","SERVICE"]):
            current["description_parts"].append(line)
            continue

        # Codes
        if is_code(line):
            if "material_code" not in current:
                current["material_code"] = line
            else:
                current["hsn"] = line
            continue

        # Rate detection
        if line == "UOM":
            for j in range(i+1, i+6):
                if j < len(lines) and is_money(lines[j]):
                    current["rate"] = lines[j]
                    break

    # Last item
    if "rate" in current:
        current["description"] = " ".join(current["description_parts"])
        current.pop("description_parts", None)
        items.append(current)

    result["items"] = items

    return result
