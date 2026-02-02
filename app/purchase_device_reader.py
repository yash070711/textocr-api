from app.paddle_ocr_engine import extract_text_paddle
from PIL import Image
import re


class PurchaseDeviceReader:

    def read(self, image_path):

        pil_img = Image.open(image_path)

        ocr_data = extract_text_paddle(pil_img)

        text = " ".join([x["text"] for x in ocr_data]).upper()

        text = self._normalize_text(text)

        return {
            "brand": self._get_brand(text),
            "model": self._get_model(text),
            "color": self._get_color(text),
            "memory": self._get_memory(text),
            "imei": self._get_imei(text),
            "serial_number": self._get_sn(text),
            "price": self._get_price(text),
            "raw_text": text
        }

    # -------------------------
    # SMART NORMALIZATION
    # -------------------------
    def _normalize_text(self, text):

        fixes = {
             "REALIME": "REALME",
        "MOBIE": "MOBILE",
        "PIONE": "PHONE",
        "COTOR": "COLOR",
        "C0L0R": "COLOR",
        "JEWELRED": "JEWEL RED",
        "6G8": "6GB",
        "8G8": "8GB",
        "128G8": "128GB",
        "G8": "GB",
        "MEI": "IMEI",
        "|": "/"
        }

        for wrong, right in fixes.items():
            text = text.replace(wrong, right)

        return text

    # -------------------------
    # BRAND
    # -------------------------
    def _get_brand(self, text):

     brands = [
        "OPPO","VIVO","SAMSUNG","XIAOMI",
        "REALME","APPLE","MOTOROLA","NOKIA"
    ]

     for b in brands:
        if b in text:
            return b

    # infer Samsung from model
     if "SM-" in text:
        return "SAMSUNG"

     return None

    # -------------------------
    # MODEL (FIXED INDENT)
    # -------------------------
    def _get_model(self, text):

    # OPPO
     m = re.search(r"(CPH\d{4,5})", text)
     if m:
        return m.group(1)

    # Motorola
     m = re.search(r"(XT\d{4,5}-?\d?)", text)
     if m:
        return m.group(1)

    # Vivo
     m = re.search(r"MODEL[:\s]*(V\d{4})", text)
     if m:
        return m.group(1)

    # Samsung (SM-A566E/DS etc.)
     m = re.search(r"MODEL[:\s]*(SM-[A-Z0-9/]+)", text)
     if m:
        return m.group(1)

    # fallback Samsung without MODEL label
     m = re.search(r"\b(SM-[A-Z0-9/]+)\b", text)
     if m:
        return m.group(1)

     return None


    # -------------------------
    # COLOR
    # -------------------------
    def _get_color(self, text):

        m = re.search(r"COLOR[:\s]*([A-Z ]+)", text)
        if m:
            color = m.group(1).strip()

            for stop in ["IMEI","RAM","ROM","MODEL","SN","IS"]:
                if stop in color:
                    color = color.split(stop)[0].strip()

            return color

        return None

    # -------------------------
    # MEMORY (NOW SUPPORTS RAM+ROM)
    # -------------------------
    def _get_memory(self, text):

        # 8GB/256GB
        m = re.search(r"(\d+GB\s*/\s*\d+GB)", text)
        if m:
            return m.group(1).replace(" ", "")

        # 4+128GB
        m = re.search(r"(\d+)\+(\d+)GB", text)
        if m:
            return f"{m.group(1)}GB/{m.group(2)}GB"

        # Vivo RAM + ROM
        ram = re.search(r"RAM[:\s]*(\d+)GB", text)
        rom = re.search(r"ROM[:\s]*(\d+)GB", text)

        if ram and rom:
            return f"{ram.group(1)}GB/{rom.group(1)}GB"

        return None

    # -------------------------
    # IMEI
    # -------------------------
    def _get_imei(self, text):

        imeis = re.findall(r"\b\d{15}\b", text)

        return list({
            i for i in imeis if self._valid_imei(i)
        })

    # -------------------------
    # SERIAL NUMBER
    # -------------------------
    def _get_sn(self, text):

        match = re.search(r"S/?N[:\s\-]*([A-Z0-9]{10,17})", text)
        return match.group(1) if match else None

    # -------------------------
    # PRICE
    # -------------------------
    def _get_price(self, text):

        match = re.search(r"(?:RS\.?|₹)\s?(\d{4,7})", text)
        return match.group(1) if match else None

    # -------------------------
    # Luhn IMEI check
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
