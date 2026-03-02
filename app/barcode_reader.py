

import cv2
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
import os
import io

# ── pyzbar ──────────────────────────────────────────────────────────────────
try:
    from pyzbar.pyzbar import decode as _pyzbar_decode, ZBarSymbol
    PYZBAR_OK = True
except Exception as e:
    _pyzbar_decode = None
    PYZBAR_OK = False
    print(f"[WARN] pyzbar not available: {e}")

# ── pylibdmtx (Data Matrix) ──────────────────────────────────────────────────
try:
    from pylibdmtx.pylibdmtx import decode as _dmtx_decode
    DMTX_OK = True
except Exception:
    _dmtx_decode = None
    DMTX_OK = False

# ── pdf2image ────────────────────────────────────────────────────────────────
try:
    from pdf2image import convert_from_path, convert_from_bytes
    PDF_OK = True
except Exception:
    PDF_OK = False
    print("[WARN] pdf2image not available; PDF support disabled.")


# ─────────────────────────────────────────────────────────────────────────────
# ALL pyzbar symbol types (cover every standard)
# ─────────────────────────────────────────────────────────────────────────────
ALL_SYMBOLS = None  # None = let pyzbar decide (auto-detect everything)

# Scales and angles for multi-pass
SCALES  = [0.75, 1.0, 1.5, 2.0, 3.0]
ANGLES  = [0, 90, 180, 270]


class BarcodeReader:
    """
    Universal barcode & QR code reader.

    Usage:
        reader = BarcodeReader()
        result = reader.read("photo.jpg")
        result = reader.read("document.pdf")
        result = reader.read(pil_image)
        result = reader.read(numpy_array)

    Returns:
        {
          "imei":   [...],
          "qr":     [...],
          "serial": [...],
          "other":  [...],   # all other barcodes
          "raw":    [{"type": "CODE128", "value": "...", "source": "page1"}, ...]
        }
    """

    # ── Public API ────────────────────────────────────────────────────────────
    def read(self, image_input, source_label: str = ""):
        raw = self._read_input(image_input, source_label)
        return self._classify(raw)

    # ── Input router ─────────────────────────────────────────────────────────
    def _read_input(self, image_input, source_label: str):
        # PDF
        if isinstance(image_input, str) and image_input.lower().endswith(".pdf"):
            return self._read_pdf(image_input)

        # Bytes (PDF or image)
        if isinstance(image_input, (bytes, bytearray)):
            if image_input[:4] == b"%PDF":
                return self._read_pdf_bytes(image_input)
            pil = Image.open(io.BytesIO(image_input))
            return self._read_pil(pil, source_label or "bytes")

        # PIL Image
        if isinstance(image_input, Image.Image):
            return self._read_pil(image_input, source_label or "pil")

        # numpy / cv2 array
        if isinstance(image_input, np.ndarray):
            return self._read_cv2(image_input, source_label or "array")

        # File path
        if isinstance(image_input, str):
            img = cv2.imread(image_input, cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"Cannot read image: {image_input}")
            label = source_label or os.path.basename(image_input)
            return self._read_cv2(img, label)

        raise TypeError(f"Unsupported input type: {type(image_input)}")

    # ── PDF ───────────────────────────────────────────────────────────────────
    def _read_pdf(self, path: str):
        if not PDF_OK:
            raise RuntimeError("pdf2image not installed. Run: pip install pdf2image")
        pages = convert_from_path(path, dpi=300)
        results = []
        for i, page in enumerate(pages):
            results += self._read_pil(page, f"page{i+1}")
        return results

    def _read_pdf_bytes(self, data: bytes):
        if not PDF_OK:
            raise RuntimeError("pdf2image not installed. Run: pip install pdf2image")
        pages = convert_from_bytes(data, dpi=300)
        results = []
        for i, page in enumerate(pages):
            results += self._read_pil(page, f"page{i+1}")
        return results

    # ── PIL → cv2 ─────────────────────────────────────────────────────────────
    def _read_pil(self, pil_img: Image.Image, label: str):
        img = cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)
        return self._read_cv2(img, label)

    # ── Core processor ────────────────────────────────────────────────────────
    def _read_cv2(self, img: np.ndarray, label: str):
        results = []

        # 1) Try on original
        results += self._full_scan(img, label)
        if results:
            return self._deduplicate_raw(results)

        # 2) Try upscaled versions
        for scale in [1.5, 2.0, 3.0]:
            scaled = self._upscale(img, scale)
            results += self._full_scan(scaled, label)

        # 3) Region proposals on enhanced gray
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        enhanced = self._enhance_gray(gray)
        boxes = self._detect_regions(enhanced)

        for (x, y, w, h) in boxes:
            roi = img[y:y+h, x:x+w]
            results += self._multi_pass(roi, label)

        # 4) If still nothing, do full multi-pass on the whole image
        if not results:
            results += self._multi_pass(img, label)

        return self._deduplicate_raw(results)

    # ── Scan a single frame with all engines ─────────────────────────────────
    def _full_scan(self, img: np.ndarray, label: str):
        results = []
        variants = self._make_variants(img)
        for variant in variants:
            results += self._decode_all_engines(variant, label)
        return results

    # ── Multi-pass: scale × rotation ─────────────────────────────────────────
    def _multi_pass(self, roi: np.ndarray, label: str):
        results = []
        for scale in SCALES:
            scaled = self._upscale(roi, scale)
            for angle in ANGLES:
                rotated = self._rotate(scaled, angle)
                results += self._full_scan(rotated, label)
                if results:
                    return results   # stop early when found
        return results

    # ── All image variants (contrast, threshold, invert…) ────────────────────
    def _make_variants(self, img: np.ndarray):
        variants = [img]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        # CLAHE enhanced
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
        variants.append(cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR))

        # Sharpened
        kernel = np.array([[0,-1,0],[-1,5,-1],[0,-1,0]])
        sharp = cv2.filter2D(enhanced, -1, kernel)
        variants.append(cv2.cvtColor(sharp, cv2.COLOR_GRAY2BGR))

        # Adaptive threshold (good for dark/low-contrast barcodes)
        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 11, 2)
        variants.append(cv2.cvtColor(thresh, cv2.COLOR_GRAY2BGR))

        # Inverted (white-on-black barcodes)
        inverted = cv2.bitwise_not(gray)
        variants.append(cv2.cvtColor(inverted, cv2.COLOR_GRAY2BGR))

        # Otsu threshold
        _, otsu = cv2.threshold(gray, 0, 255,
                                cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        variants.append(cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR))

        return variants

    # ── Decode with all available engines ────────────────────────────────────
    def _decode_all_engines(self, img: np.ndarray, label: str):
        results = []

        # Engine 1: pyzbar (CODE128, CODE39, EAN, UPC, QR, PDF417, Aztec, etc.)
        if PYZBAR_OK:
            results += self._pyzbar(img, label)

        # Engine 2: pylibdmtx (Data Matrix)
        if DMTX_OK:
            results += self._dmtx(img, label)

        return results

    # ── pyzbar wrapper ───────────────────────────────────────────────────────
    def _pyzbar(self, img: np.ndarray, label: str):
        try:
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
            # Decode all symbol types (pass symbols=None or list ALL)
            decoded = _pyzbar_decode(pil)
        except Exception:
            return []

        results = []
        for obj in decoded:
            try:
                value = obj.data.decode("utf-8", errors="replace").strip()
            except Exception:
                continue
            if value:
                results.append({
                    "type": obj.type,
                    "value": value,
                    "source": label
                })
        return results

    # ── pylibdmtx wrapper (Data Matrix) ──────────────────────────────────────
    def _dmtx(self, img: np.ndarray, label: str):
        try:
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
            decoded = _dmtx_decode(pil)
        except Exception:
            return []

        results = []
        for obj in decoded:
            try:
                value = obj.data.decode("utf-8", errors="replace").strip()
            except Exception:
                continue
            if value:
                results.append({
                    "type": "DATAMATRIX",
                    "value": value,
                    "source": label
                })
        return results

    # ── Region proposal (gradient-based) ─────────────────────────────────────
    def _detect_regions(self, gray: np.ndarray):
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
        gradient = cv2.convertScaleAbs(gx - gy)

        blurred = cv2.GaussianBlur(gradient, (9, 9), 0)
        _, thresh = cv2.threshold(blurred, 150, 255, cv2.THRESH_BINARY)

        # Try to close gaps in barcodes (horizontal bars)
        for ksize in [(21, 7), (15, 5), (7, 7)]:
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, ksize)
            closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
            closed = cv2.dilate(closed, None, iterations=2)
            closed = cv2.erode(closed, None, iterations=2)

            contours, _ = cv2.findContours(
                closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            boxes = []
            for c in contours:
                x, y, w, h = cv2.boundingRect(c)
                if w > 80 and h > 30:
                    # Add padding
                    pad = 10
                    x = max(0, x - pad)
                    y = max(0, y - pad)
                    w = min(gray.shape[1] - x, w + pad * 2)
                    h = min(gray.shape[0] - y, h + pad * 2)
                    boxes.append((x, y, w, h))

            if boxes:
                return boxes

        return []

    # ── Classify raw results ─────────────────────────────────────────────────
    def _classify(self, raw):
        imei, qr, serial, other = [], [], [], []

        for r in raw:
            val = r["value"]
            btype = r["type"]

            if self._is_valid_imei(val):
                imei.append(val)
            elif btype == "QRCODE":
                qr.append(val)
            elif self._looks_like_serial(val):
                serial.append(val)
            else:
                other.append({"type": btype, "value": val})

        return {
            "imei":          list(dict.fromkeys(imei)),
            "qr":            list(dict.fromkeys(qr)),
            "serial_number": list(dict.fromkeys(serial)),
            "other":         self._dedup_dicts(other),
            "raw":           raw
        }

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _upscale(self, img, factor):
        if factor == 1.0:
            return img
        return cv2.resize(img, None, fx=factor, fy=factor,
                          interpolation=cv2.INTER_CUBIC)

    def _rotate(self, img, angle):
        if angle == 90:
            return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        if angle == 180:
            return cv2.rotate(img, cv2.ROTATE_180)
        if angle == 270:
            return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return img

    def _enhance_gray(self, gray):
        clahe = cv2.createCLAHE(clipLimit=3.0)
        contrast = clahe.apply(gray)
        kernel = np.array([[0,-1,0],[-1,5,-1],[0,-1,0]])
        return cv2.filter2D(contrast, -1, kernel)

    def _deduplicate_raw(self, results):
        seen = set()
        out = []
        for r in results:
            key = (r["type"], r["value"])
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def _dedup_dicts(self, lst):
        seen = set()
        out = []
        for d in lst:
            key = (d["type"], d["value"])
            if key not in seen:
                seen.add(key)
                out.append(d)
        return out

    def _looks_like_serial(self, val):
        """Heuristic: alphanumeric, 6–30 chars, not all digits (that'd be IMEI or EAN)."""
        stripped = val.strip()
        return (6 <= len(stripped) <= 30
                and stripped.isalnum()
                and not stripped.isdigit())

    def _is_valid_imei(self, value):
        """Luhn checksum validation for 15-digit IMEI."""
        if not value.isdigit() or len(value) != 15:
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
        return (10 - (checksum % 10)) % 10 == digits[-1]


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys, json

    if len(sys.argv) < 2:
        print("Usage: python barcode_reader.py <image_or_pdf> [image2 ...]")
        sys.exit(1)

    reader = BarcodeReader()

    for path in sys.argv[1:]:
        print(f"\n{'='*60}")
        print(f"File: {path}")
        print('='*60)
        try:
            result = reader.read(path)
            if result["imei"]:
                print(f"  IMEI:          {result['imei']}")
            if result["qr"]:
                print(f"  QR Codes:      {result['qr']}")
            if result["serial_number"]:
                print(f"  Serial #s:     {result['serial_number']}")
            if result["other"]:
                print(f"  Other codes:   {result['other']}")
            if not any([result["imei"], result["qr"],
                        result["serial_number"], result["other"]]):
                print("  No barcodes found.")
            print(f"\n  Raw ({len(result['raw'])} unique):")
            for r in result["raw"]:
                print(f"    [{r['type']}] {r['value']}  (src: {r['source']})")
        except Exception as e:
            print(f"  ERROR: {e}")
