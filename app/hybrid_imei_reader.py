from app.barcode_reader import BarcodeReader
from app.paddle_ocr_engine import extract_text_paddle
from PIL import Image
import re

class HybridImeiReader:

    def __init__(self):
        self.barcode_reader = BarcodeReader()

    def read(self, image_path):

        # 1️⃣ Barcode first
        barcode_result = self.barcode_reader.read(image_path)

        imei = set(barcode_result.get("imei", []))
        sn = set(barcode_result.get("serial_number", []))

        # 2️⃣ OCR fallback
        if not imei:
            pil_img = Image.open(image_path)

            ocr_data = extract_text_paddle(pil_img)

            text = " ".join([x["text"] for x in ocr_data]).upper()

            imei.update(self._extract_imei(text))
            sn.update(self._extract_sn(text))

        return {
            "imei": list(imei),
            "serial_number": list(sn)
        }

    # -------------------------
    # IMEI + SVN extractor
    # -------------------------
    def _extract_imei(self, text):

        results = []

        matches = re.findall(r"(\d{15})(?:\s*/\s*(\d{1,2}))?", text)

        for imei, svn in matches:
            if self._valid_imei(imei):
                results.append(f"{imei}/{svn}" if svn else imei)

        return results

    # -------------------------
    # Smart SN filter
    # -------------------------
    def _extract_sn(self, text):

        candidates = re.findall(r"\b[A-Z0-9]{10,16}\b", text)

        filtered = []

        for c in candidates:

            if c.isdigit():
                continue

            if c.isalpha():
                continue

            if self._valid_imei(c):
                continue

            if any(x.isalpha() for x in c) and any(x.isdigit() for x in c):
                filtered.append(c)

        return filtered

    # -------------------------
    # Luhn validation
    # -------------------------
    def _valid_imei(self, value):

        if len(value) != 15 or not value.isdigit():
            return False

        digits = [int(d) for d in value]

        checksum = 0
        for i in range(14):
            d = digits[i]
            if i % 2 == 1:
                d *= 2
                if d > 9:
                    d -= 9
            checksum += d

        return (10 - checksum % 10) % 10 == digits[-1]
