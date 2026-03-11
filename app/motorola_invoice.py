from app.paddle_ocr_engine import extract_text_paddle
from PIL import Image
import re


class MotorolaInvoiceReader:

    # =========================================================
    # PUBLIC ENTRY POINTS
    # =========================================================

    def read(self, image_path):
        pil_img  = Image.open(image_path)
        ocr_data = extract_text_paddle(pil_img)
        return self.read_from_ocr(ocr_data)

    def read_from_ocr(self, ocr_data):
        text = " ".join([
            x["text"] if isinstance(x, dict) else x
            for x in ocr_data
        ]).upper()
        text = self._normalize_text(text)
        return self._extract(text)

    # =========================================================
    # CORE EXTRACTION
    # =========================================================

    def _extract(self, text):
        return {
            "invoice_number":           self._get_invoice_number(text),
            "so_number":                self._get_so_number(text),
            "invoice_date":             self._get_invoice_date(text),
            "so_finish_date":           self._get_so_finish_date(text),
            "invoice_type":             self._get_invoice_type(text),
            "service_center_name":      self._get_service_center_name(text),
            "service_center_address":   self._get_service_center_address(text),
            "service_center_phone":     self._get_service_center_phone(text),
            "service_center_email":     self._get_service_center_email(text),
            "service_center_gstin":     self._get_service_center_gstin(text),
            "customer_name":            self._get_customer_name(text),
            "customer_address":         self._get_customer_address(text),
            "customer_phone":           self._get_customer_phone(text),
            "customer_email":           self._get_customer_email(text),
            "customer_gst_number":      self._get_customer_gst(text),
            "model_number":             self._get_model_number(text),
            "market_name":              self._get_market_name(text),
            "imei1":                    self._get_imei1(text),
            "imei2":                    self._get_imei2(text),
            "imei":                     self._get_imei(text),
            "serial_number":            self._get_serial_number(text),
            "service_note":             self._get_service_note(text),
            "repair_type":              self._get_repair_type(text),
            "parts":                    self._get_parts(text),
            "parts_total":              self._get_parts_total(text),
            "repair_charge":            self._get_repair_charge(text),
            "repair_discount_percent":  self._get_repair_discount_pct(text),
            "labor_gst_rate":           self._get_labor_gst_rate(text),
            "labor_gst_amount":         self._get_labor_gst_amount(text),
            "labor_amount":             self._get_labor_amount(text),
            "total_service_fee":        self._get_total_service_fee(text),
            "total_amount_in_words":    self._get_amount_in_words(text),
            "raw_text":                 text,
        }

    # =========================================================
    # NORMALIZATION
    # =========================================================
    def _normalize_text(self, text):
        fixes = {
            "INVIOCE":             "INVOICE",
            "CUSTMER":             "CUSTOMER",
            "CUSTOME R":           "CUSTOMER",
            "SERVIC E":            "SERVICE",
            "INTERGRATED":         "INTEGRATED",
            "INTEGARTED":          "INTEGRATED",
            "MOTOROLLA":           "MOTOROLA",
            "MOTAROLA":            "MOTOROLA",
            "GSTIN/UIN:":          "GSTIN:",
            "GSTIN /UIN:":         "GSTIN:",
            "O.OO%":               "0.00%",
            "O.00%":               "0.00%",
            "HARDWARE WITH PART ": "HARDWARE WITH PARTS ",
        }
        for wrong, right in fixes.items():
            text = text.replace(wrong, right)
        return text

    # =========================================================
    # INVOICE HEADER
    # =========================================================
    def _get_invoice_number(self, text):
        # Standard Motorola prefix: IVIN...
        m = re.search(r"\b(IVIN[A-Z0-9]{10,20})\b", text)
        if m:
            return m.group(1)
        # Non-standard format e.g. GIHPL/25-26/076
        m = re.search(r"INVOICE\s+NO[.\s:]*([A-Z0-9][A-Z0-9/\-]{4,25})", text)
        return m.group(1).strip() if m else None

    def _get_so_number(self, text):
        # Handles both SDIN and SOIN (OCR variant)
        m = re.search(r"\b(S[DO]IN[A-Z0-9]{10,20})\b", text)
        if m:
            return m.group(1)
        m = re.search(r"SO\s*NO[.\s]*[:\s]*([A-Z0-9]{10,25})", text)
        return m.group(1) if m else None

    def _get_invoice_date(self, text):
        m = re.search(r"INVOICE\s*DATE[:\s]*(\d{4}[-/]\d{2}[-/]\d{2})", text)
        return m.group(1) if m else None

    def _get_so_finish_date(self, text):
        # Some invoices: "SO FINISH DATE SOIN... 2026-01-28" (SO number between label and date)
        m = re.search(r"SO\s*(?:FINISH|SUBMISSION)\s*DATE\s+(?:[A-Z0-9]+\s+)?(\d{4}[-/]\d{2}[-/]\d{2})", text)
        return m.group(1) if m else None

    def _get_invoice_type(self, text):
        m = re.search(r"INVOICE[-\s]+(CUSTOMER\s+COPY|ORIGINAL|DUPLICATE)", text)
        return m.group(1).title() if m else None

    # =========================================================
    # SERVICE CENTER
    # =========================================================
    def _get_service_center_name(self, text):
        # Stop at CUSTOMER NAME/DETAIL or ADDRESS — but capture full name including LIMITED/LTD
        m = re.search(
            r"SERVICE\s+CENTER\s+NAME[:\s]*(.+?)\s*(?=CUSTOMER\s+(?:NAME|DETAIL)|(?<!\w)ADDRESS\s*:)",
            text
        )
        if m:
            val = m.group(1).strip()
            # Normalise common truncations
            val = re.sub(r"\bPRIVATE\s*$", "Private Limited", val, flags=re.IGNORECASE)
            return val.title() or None
        return None

    def _get_service_center_address(self, text):
        # SC address: after first ADDRESS: up to TELEPHONE
        m = re.search(
            r"SERVICE\s+CENTER\s+NAME:.+?ADDRESS[:\s]*(.+?)(?=TELEPHONE)",
            text, re.DOTALL
        )
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()[:300]
        return None

    def _sc_section(self, text):
        """Text belonging to Service Center column only."""
        m = re.search(
            r"SERVICE\s+CENTER\s+(?:NAME|DETAIL)[:\s]*.+?(?=CUSTOMER\s+(?:NAME|DETAIL)|PRODUCT\s+&\s+SERVICE)",
            text, re.DOTALL
        )
        return m.group(0) if m else text

    def _cust_section(self, text):
        """Text belonging to Customer column only."""
        m = re.search(
            r"CUSTOMER\s+(?:NAME|DETAIL)[:\s]*.+?(?=PRODUCT\s+&\s+SERVICE|GSTIN\s*:|$)",
            text, re.DOTALL
        )
        return m.group(0) if m else text

    def _get_service_center_phone(self, text):
        sc = self._sc_section(text)
        m = re.search(r"TELEPHONE[:\s]*(\d{10})", sc)
        if m:
            return m.group(1)
        # Fallback: first TELEPHONE in full text
        m = re.search(r"TELEPHONE[:\s]*(\d{10})", text)
        return m.group(1) if m else None

    def _get_service_center_email(self, text):
        sc = self._sc_section(text)
        emails = re.findall(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", sc)
        if emails:
            return emails[0].lower()
        # Fallback: first email in full text
        emails = re.findall(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", text)
        return emails[0].lower() if emails else None

    def _get_service_center_gstin(self, text):
        # "GSTIN: 20HOIPM88 24R1Z6" — OCR splits across two tokens
        m = re.search(r"GSTIN[:\s]+([A-Z0-9]{15})\b", text)
        if m:
            return m.group(1)
        # Concatenate two OCR fragments
        m = re.search(r"GSTIN[:\s]+([A-Z0-9]{5,10})\s+([A-Z0-9]{4,10})", text)
        if m:
            combined = m.group(1) + m.group(2)
            if len(combined) == 15:
                return combined
        return None

    # =========================================================
    # CUSTOMER DETAIL
    # =========================================================
    def _get_customer_name(self, text):
        m = re.search(
            r"CUSTOMER\s+NAME[:\s]*(?:M/S\s+)?(.+?)\s+(?=C/O|ADDRESS\s*:|TELEPHONE|EMAIL|(?:CUSTOMER\s+)?GST\s+(?:NUMBER|NO))",
            text
        )
        if m:
            val = m.group(1).strip()
            # Strip trailing OCR digit noise e.g. "LIMITED-PMN 4"
            val = re.sub(r'\s+\d+\s*$', '', val).strip()
            val = re.sub(r"\bPVT\.?\s+L$", "Pvt. Ltd.", val, flags=re.IGNORECASE)
            val = re.sub(r"\bPVT\.?\s+LTD?\.?$", "Pvt. Ltd.", val, flags=re.IGNORECASE)
            return val.title() or None
        return None

    def _get_customer_address(self, text):
        # Customer address: after C/O block → ADDRESS → up to TELEPHONE/EMAIL/GST
        m = re.search(
            r"C/O\s+[A-Z ]+\s+ADDRESS[:\s]*(.+?)(?=TELEPHONE|EMAIL|CUSTOMER\s+GST|PRODUCT)",
            text, re.DOTALL
        )
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()[:300]
        return None

    def _get_customer_phone(self, text):
        cust = self._cust_section(text)
        m = re.search(r"TELEPHONE[:\s]*(\d{10})", cust)
        if m:
            return m.group(1)
        # Fallback: second TELEPHONE in full text
        tels = re.findall(r"TELEPHONE[:\s]*([\d/\s]{10,25})", text)
        if len(tels) >= 2:
            return tels[1].strip().split("/")[0].strip().replace(" ", "")
        return None

    def _get_customer_email(self, text):
        cust = self._cust_section(text)
        emails = re.findall(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", cust)
        if emails:
            return emails[0].lower()
        # Fallback: second email in full text
        emails = re.findall(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", text)
        return emails[1].lower() if len(emails) >= 2 else None

    def _get_customer_gst(self, text):
        # Handles both "CUSTOMER GST NUMBER:" and "GST NUMBER:" labels
        m = re.search(r"(?:CUSTOMER\s+)?GST\s+NUMBER[:\s]*([A-Z0-9]{15})", text)
        return m.group(1) if m else None

    # =========================================================
    # PRODUCT & ORDER DETAIL
    # =========================================================
    def _get_model_number(self, text):
        m = re.search(r"\b(XT\d{4,5}-?\d?)\b", text)
        if m:
            return m.group(1)
        m = re.search(r"MODEL\s*(?:NO\.?)?[:\s]+([A-Z0-9\-]{4,20})", text)
        return m.group(1).strip() if m else None

    def _get_market_name(self, text):
        # "MARKET NAME" label — on this invoice the value cell is blank (IMEI is next column)
        # Return None if the next word is IMEI (column bleed)
        m = re.search(r"MARKET\s+NAME[:\s]*([A-Z][A-Z0-9\s\-]+?)(?=\s+(?:IMEI|SERVICE\s+NOTE|SN|REPAIR))", text)
        if m:
            val = m.group(1).strip()
            # If captured value IS "IMEI" — it's a column header bleed, not a real name
            if val.upper() in {"IMEI", "IMEI1", "IMEI2"}:
                return None
            return val.title() if len(val) > 1 else None
        return None

    def _get_imei1(self, text):
        m = re.search(r"IMEI\s*1[:\s]*(\d{15})", text)
        if m and self._valid_imei(m.group(1)):
            return m.group(1)
        return self._get_imei(text)[0] if self._get_imei(text) else None

    def _get_imei2(self, text):
        m = re.search(r"IMEI\s*2[:\s]*(\d{15})", text)
        if m and self._valid_imei(m.group(1)):
            return m.group(1)
        all_imeis = self._get_imei(text)
        return all_imeis[1] if len(all_imeis) >= 2 else None

    def _get_imei(self, text):
        seen = []
        for i in re.findall(r"\b(\d{15})\b", text):
            if self._valid_imei(i) and i not in seen:
                seen.append(i)
        return seen

    def _get_serial_number(self, text):
        m = re.search(r"\bSN[:\s\-]*([A-Z0-9]{6,20})\b", text)
        if m:
            return re.sub(r"[\[\]]", "", m.group(1))
        return None

    def _get_service_note(self, text):
        m = re.search(r"SERVICE\s+NOTE[:\s]*(.+?)(?=REPAIR\s+TYPE)", text, re.DOTALL)
        if m:
            raw = re.sub(r"\s+", " ", m.group(1)).strip()
            # Strip embedded IMEI2 / SN noise from OCR column bleed
            raw = re.sub(r"IMEI\s*2[:\s]*\d{15}", "", raw)
            raw = re.sub(r"\bSN\s+[A-Z0-9\[\]]{6,20}", "", raw)
            return re.sub(r"\s{2,}", " ", raw).strip()[:200] or None
        return None

    # Known valid words that can appear in a repair type description
    _REPAIR_TYPE_WORDS = {
        "HARDWARE", "WITH", "PARTS", "SOFTWARE", "UPDATE", "WATER",
        "DAMAGE", "PHYSICAL", "SCREEN", "BATTERY", "REPLACEMENT",
        "LABOUR", "LABOR", "DISPLAY", "CAMERA", "CHARGING", "PORT",
        "BACK", "COVER", "FRAME", "BOARD", "MOTHER",
    }

    def _get_repair_type(self, text):
        # Handle both "REPAIR TYPE:" and "REPAIR TYPE." (OCR reads colon as period)
        m = re.search(r"REPAIR\s+TYPE[.:\s]*([A-Z][A-Z ]+)", text)
        if m:
            val = m.group(1).strip()
            # Hard stops first
            for stop in ["SERVICE FEE", "PARTS FEE", "LABOR", "TOTAL", "TERMS", "FEE DETAIL"]:
                if stop in val:
                    val = val.split(stop)[0].strip()
            # Whitelist filter: keep only leading tokens that are known repair words
            tokens = val.split()
            clean = []
            for t in tokens:
                if t.upper() in self._REPAIR_TYPE_WORDS:
                    clean.append(t)
                else:
                    break  # first unknown token = OCR noise, stop
            val = " ".join(clean).strip() if clean else val.split()[0]
            return val.title() or None
        return None

    # =========================================================
    # PARTS FEE
    # Root cause of TP LCM ASS'Y missing:
    #   OCR merges table header "TOTAL AMOUNT AMOUNT" into the part name capture.
    #   Old fix (skip rows containing header words) dropped the whole row.
    #   New fix: keep the row but strip leading header tokens from the name.
    # =========================================================
    _PART_HEADER_WORDS = {
        "PART", "CATEGORY", "QTY", "HSN", "SAC", "CURRENCY",
        "PRICE", "DISCOUNT", "RATE", "TOTAL", "AMOUNT", "INTEGRATED", "TAX", "%"
    }

    def _clean_part_name(self, name):
        """Strip leading OCR-header tokens that bleed into the part name."""
        tokens = name.strip().split()
        while tokens and tokens[0].upper().rstrip("%") in self._PART_HEADER_WORDS:
            tokens.pop(0)
        return " ".join(tokens).strip()

    def _fix_total(self, raw_total, price, gst_rate):
        """
        Correct ₹-prefix digit corruption.
        OCR reads ₹ symbol as a stray digit prepended to the amount.
        e.g. ₹6583.96 → OCR reads as '26583.96' (₹ → '2')
        Heuristic: if raw_total ≠ expected, try stripping the first digit.
        """
        expected = round(price * (1 + gst_rate / 100), 2)
        if abs(raw_total - expected) < 0.10:
            return raw_total  # already correct
        s = str(raw_total)
        if len(s) > 4:
            try:
                stripped = float(s[1:])
                if abs(stripped - expected) < 0.10:
                    return stripped
            except ValueError:
                pass
        return expected  # compute as fallback

    def _get_parts(self, text):
        # Isolate the parts section only
        m = re.search(r"PARTS\s+FEE[:\s]*(.+?)LABOR\s+FEE", text, re.DOTALL)
        if not m:
            return None
        section = m.group(1)

        # Pattern A — standard: NAME QTY HSN INR price disc% gst% gstAmt total
        patA = re.compile(
            r"([A-Z][A-Z0-9 '\/\-\.]+?)\s+"
            r"(\d{1,3})\s+"
            r"(\d{6,8})\s+"
            r"(INR|USD)\s+"
            r"(\d{1,6}\.\d{2})\s+"
            r"(\d{1,3}\.\d{2})%\s+"
            r"(\d{1,2}\.\d{2})\s+"
            r"(\d{1,6}\.\d{2})\s+"
            r"[₹$]?(\d{1,6}\.\d{2})"   # ₹ or $ OCR variants
        )

        # Pattern B — HSN-first reversed: HSN INR price disc% gst% gstAmt total NAME QTY
        patB = re.compile(
            r"(\d{6,8})\s+"
            r"(INR|USD)\s+"
            r"(\d{1,6}\.\d{2})\s+"
            r"(\d{1,3}\.\d{2})%\s+"
            r"(\d{1,2}\.\d{2})\s+"
            r"(\d{1,6}\.\d{2})\s+"
            r"[₹$]?(\d{1,6}\.\d{2})\s+"
            r"([A-Z][A-Z0-9 '\/\-\.]+?)\s+"
            r"(\d{1,3})(?=\s|$)"
        )

        # Pattern C — QTY-first reversed: QTY HSN INR price disc% gst% gstAmt total NAME
        patC = re.compile(
            r"(\d{1,3})\s+"
            r"(\d{6,8})\s+"
            r"(INR|USD)\s+"
            r"(\d{1,6}\.\d{2})\s+"
            r"(\d{1,3}\.\d{2})%\s+"
            r"(\d{1,2}\.\d{2})\s+"
            r"(\d{1,6}\.\d{2})\s+"
            r"[₹$]?(\d{1,6}\.\d{2})\s+"
            r"([A-Z][A-Z0-9 '\/\-\.]+?)(?=\s+\d|\s*(?:LABOR|$))"
        )

        all_parts = []

        for pm in patA.finditer(section):
            name = self._clean_part_name(pm.group(1))
            if name:
                price = float(pm.group(5))
                gst_r = float(pm.group(7))
                raw_t = float(pm.group(9))
                all_parts.append((pm.start(), {
                    "category":     name.title(),
                    "qty":          int(pm.group(2)),
                    "hsn_sac":      pm.group(3),
                    "currency":     pm.group(4),
                    "price":        price,
                    "discount_pct": float(pm.group(6)),
                    "gst_rate":     gst_r,
                    "gst_amount":   float(pm.group(8)),
                    "total_amount": self._fix_total(raw_t, price, gst_r),
                }))

        for pm in patB.finditer(section):
            name = self._clean_part_name(pm.group(8))
            if name:
                price = float(pm.group(3))
                gst_r = float(pm.group(5))
                raw_t = float(pm.group(7))
                all_parts.append((pm.start(), {
                    "category":     name.title(),
                    "qty":          int(pm.group(9)),
                    "hsn_sac":      pm.group(1),
                    "currency":     pm.group(2),
                    "price":        price,
                    "discount_pct": float(pm.group(4)),
                    "gst_rate":     gst_r,
                    "gst_amount":   float(pm.group(6)),
                    "total_amount": self._fix_total(raw_t, price, gst_r),
                }))

        for pm in patC.finditer(section):
            name = self._clean_part_name(pm.group(9))
            if name:
                price = float(pm.group(4))
                gst_r = float(pm.group(6))
                raw_t = float(pm.group(8))
                all_parts.append((pm.start(), {
                    "category":     name.title(),
                    "qty":          int(pm.group(1)),
                    "hsn_sac":      pm.group(2),
                    "currency":     pm.group(3),
                    "price":        price,
                    "discount_pct": float(pm.group(5)),
                    "gst_rate":     gst_r,
                    "gst_amount":   float(pm.group(7)),
                    "total_amount": self._fix_total(raw_t, price, gst_r),
                }))

        # Sort by position, deduplicate by (hsn_sac, price)
        all_parts.sort(key=lambda x: x[0])
        seen, parts = set(), []
        for _, p in all_parts:
            key = (p["hsn_sac"], p["price"])
            if key not in seen:
                seen.add(key)
                parts.append(p)

        return parts if parts else None

    def _get_parts_total(self, text):
        parts = self._get_parts(text)
        return round(sum(p["total_amount"] for p in parts), 2) if parts else None

    # =========================================================
    # LABOUR FEE
    # Invoice structure:
    #   MAJOR COMPONENT  0.00%  INR  500.00  0.00%  18.00  90.00  ₹590.00
    #   columns:         disc%  cur  price   disc%  gst%   gstAmt  laborAmt
    # After normalisation ₹590.00 → 590.00 (₹ digit '7' removed)
    # =========================================================
    def _get_labor_section(self, text):
        """Return just the LABOR FEE section text."""
        m = re.search(r"LABOR\s+FEE[:\s]*(.+?)(?=TOTAL\s+SERVICE\s+FEE|$)", text, re.DOTALL)
        return m.group(1) if m else ""

    def _get_repair_charge(self, text):
        labor = self._get_labor_section(text)
        # Layout A: "MAJOR COMPONENT ... INR 500.00" (label first)
        m = re.search(r"MAJOR\s+COMPONENT.{0,30}?INR\s+(\d{1,6}\.\d{2})", labor)
        if m:
            return float(m.group(1))
        # Layout B: "500.00 0.00% 0.00% ... MAJOR COMPONENT INR" (values first)
        m = re.search(r"(\d{1,6}\.\d{2})\s+\d+\.\d+%\s+\d+\.\d+%\s+\d+\.\d+\s+\d+\.\d+\s+\d{1,6}\.\d{2}\s+MAJOR", labor)
        return float(m.group(1)) if m else None

    def _get_repair_discount_pct(self, text):
        labor = self._get_labor_section(text)
        pcts = re.findall(r"(\d{1,3}\.\d{2})%", labor)
        # First two are discount%, take the second (price discount)
        return float(pcts[1]) if len(pcts) >= 2 else (float(pcts[0]) if pcts else None)

    def _get_labor_gst_rate(self, text):
        labor = self._get_labor_section(text)
        # Layout A: after disc% INR price disc% → gst_rate
        m = re.search(
            r"MAJOR\s+COMPONENT\s+\d+\.\d+%\s+INR\s+\d+\.\d+\s+\d+\.\d+%\s+(\d{1,2}\.\d{2})",
            labor
        )
        if m:
            return float(m.group(1))
        # Layout B: "500.00 0.00% 0.00% 18.00 90.00 590.00 MAJOR COMPONENT"
        # decimals: [500.00, 0.00, 0.00, 18.00, 90.00, 590.00] → index 3 = gst_rate
        decimals = re.findall(r"(\d{1,6}\.\d{2})", labor)
        return float(decimals[3]) if len(decimals) >= 4 else None

    def _get_labor_gst_amount(self, text):
        labor = self._get_labor_section(text)
        # Layout A
        m = re.search(
            r"MAJOR\s+COMPONENT\s+\d+\.\d+%\s+INR\s+\d+\.\d+\s+\d+\.\d+%\s+\d+\.\d+\s+(\d{1,6}\.\d{2})",
            labor
        )
        if m:
            return float(m.group(1))
        # Layout B: decimals index 4 = gst_amount
        decimals = re.findall(r"(\d{1,6}\.\d{2})", labor)
        return float(decimals[4]) if len(decimals) >= 5 else None

    def _get_labor_amount(self, text):
        labor  = self._get_labor_section(text)
        repair = self._get_repair_charge(text)
        gst_r  = self._get_labor_gst_rate(text) or 18.0
        # Layout A: ₹ symbol before labor amount
        m = re.search(r"MAJOR\s+COMPONENT.+?[₹](\d{1,6}\.\d{2})", labor, re.DOTALL)
        if m:
            raw = float(m.group(1))
            return self._fix_total(raw, repair, gst_r) if repair else raw
        # Layout B: last decimal in section = labor amount
        decimals = re.findall(r"(\d{1,6}\.\d{2})", labor)
        if decimals:
            raw = float(decimals[-1])
            return self._fix_total(raw, repair, gst_r) if repair else raw
        return None

    # =========================================================
    # TOTALS
    # =========================================================
    def _get_total_service_fee(self, text):
        m = re.search(r"TOTAL\s+SERVICE\s+FEE[:\s]*[₹$]?(\d+\.?\d*)", text)
        if not m:
            return None
        val = float(m.group(1))
        # ₹ or $ OCR prefix digit corruption: e.g. ₹30156.73 → 730156.73
        # A real service fee is unlikely to exceed 1,00,000 (100k INR)
        if val > 100000:
            s = str(val)
            try:
                stripped = float(s[1:])
                if stripped < 100000:
                    return stripped
            except ValueError:
                pass
        return val

    def _get_amount_in_words(self, text):
        # Layout A: "TOTAL AMOUNT IN WORDS: SEVEN THOUSAND..."
        m = re.search(
            r"TOTAL\s+AMOUNT\s+IN\s+WORDS[:\s]*(.+?)(?=TERMS|CONDITIONS|REMARKS|DECLARATION|CUSTOMER\s+SIGNATURE|$)",
            text, re.DOTALL
        )
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip()
            if len(val) > 5:
                return val[:200]
        # Layout B: "TOTAL <words> AMOUNT IN WORDS" (words sandwiched between labels)
        m = re.search(
            r"TOTAL\s+SERVICE\s+FEE.{0,30}?\d+\.\d+\s+TOTAL\s+(.+?)\s+AMOUNT\s+IN\s+WORDS",
            text, re.DOTALL
        )
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()[:200]
        return None

    # =========================================================
    # Luhn IMEI validation
    # =========================================================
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