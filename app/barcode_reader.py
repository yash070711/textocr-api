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
    PDF2IMAGE_OK = True
except Exception:
    PDF2IMAGE_OK = False
    print("[WARN] pdf2image not available; falling back to pypdfium2 for PDFs.")

# ── pypdfium2 (fallback PDF renderer) ───────────────────────────────────────
try:
    import pypdfium2 as pdfium
    PDFIUM_OK = True
except Exception:
    PDFIUM_OK = False

if not PDF2IMAGE_OK and not PDFIUM_OK:
    print("[WARN] Neither pdf2image nor pypdfium2 available; PDF support disabled.")


# ─────────────────────────────────────────────────────────────────────────────
# Scales and angles for multi-pass
# ─────────────────────────────────────────────────────────────────────────────
SCALES = [0.75, 1.0, 1.5, 2.0, 3.0]
ANGLES = [0, 90, 180, 270]


# ─────────────────────────────────────────────────────────────────────────────
# OpenCV QR helpers  (ported from decode_invoice_qr)
# ─────────────────────────────────────────────────────────────────────────────

def _try_decode_qr_image(gray: np.ndarray, detector: cv2.QRCodeDetector) -> str | None:
    """
    Attempt OpenCV QR detection on a grayscale image using several
    contrast / threshold pre-processing variants.  Returns the first
    decoded string or None.
    """
    variants: list[np.ndarray] = [gray]

    # CLAHE contrast enhancement
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    variants.append(enhanced)

    # Sharpened
    kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
    variants.append(cv2.filter2D(enhanced, -1, kernel))

    # Adaptive threshold
    variants.append(
        cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 11, 2,
        )
    )

    # Otsu threshold
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    variants.append(otsu)

    # Inverted
    variants.append(cv2.bitwise_not(gray))

    for v in variants:
        try:
            data, _, _ = detector.detectAndDecode(v)
            if data:
                return data.strip()
        except Exception:
            pass

        # Also try at 2× upscale for small QR codes
        big = cv2.resize(v, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        try:
            data, _, _ = detector.detectAndDecode(big)
            if data:
                return data.strip()
        except Exception:
            pass

    return None


def _parse_qr_data(raw: str) -> dict:
    """
    Parse a raw QR string into a structured dict.
    Handles common key=value / key:value formats; otherwise returns {"raw": raw}.
    """
    result: dict = {"raw": raw}
    # Try "KEY:VALUE" or "KEY=VALUE" line-by-line format
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parsed = {}
    for line in lines:
        for sep in ("=", ":"):
            if sep in line:
                k, _, v = line.partition(sep)
                k = k.strip()
                v = v.strip()
                if k:
                    parsed[k] = v
                break
    if parsed:
        result.update(parsed)
    return result


# ─────────────────────────────────────────────────────────────────────────────
class BarcodeReader:
    """
    Universal barcode & QR code reader.

    Engines used (in order, all combined):
      1. pyzbar      – CODE128, CODE39, EAN-8/13, UPC-A/E, ITF, QR, PDF417, Aztec, …
      2. pylibdmtx   – Data Matrix
      3. OpenCV       – QR codes (robust fallback, especially for invoice / dense QRs)

    Usage:
        reader = BarcodeReader()
        result = reader.read("photo.jpg")
        result = reader.read("document.pdf")
        result = reader.read(pil_image)
        result = reader.read(numpy_array)

    Returns:
        {
          "imei":          [...],
          "qr":            [...],
          "serial_number": [...],
          "other":         [...],   # all other barcodes
          "raw":           [{"type": "CODE128", "value": "...", "source": "page1"}, ...]
        }
    """

    def __init__(self):
        # Shared OpenCV QR detector instance (thread-safe for detection)
        self._cv_qr = cv2.QRCodeDetector()

    # ── Public API ────────────────────────────────────────────────────────────
    def read(self, image_input, source_label: str = "") -> dict:
        raw = self._read_input(image_input, source_label)
        return self._classify(raw)

    def decode_invoice_qr(self, file_path: str) -> dict | None:
        """
        Convenience wrapper: decode the first QR code found in a file
        (PDF or image) and return a parsed key-value dict.
        Returns None if no QR found.
        """
        try:
            if file_path.lower().endswith(".pdf"):
                pages = self._pdf_to_pil_pages(file_path)
                for pil_img in pages[:2]:          # check first 2 pages
                    gray = cv2.cvtColor(
                        np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2GRAY
                    )
                    raw = _try_decode_qr_image(gray, self._cv_qr)
                    if raw:
                        return _parse_qr_data(raw)
                return None
            else:
                img = cv2.imread(file_path)
                if img is None:
                    return None
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                raw = _try_decode_qr_image(gray, self._cv_qr)
                return _parse_qr_data(raw) if raw else None
        except Exception:
            return None

    # ── Input router ─────────────────────────────────────────────────────────
    def _read_input(self, image_input, source_label: str):
        if isinstance(image_input, str) and image_input.lower().endswith(".pdf"):
            return self._read_pdf(image_input)

        if isinstance(image_input, (bytes, bytearray)):
            if image_input[:4] == b"%PDF":
                return self._read_pdf_bytes(image_input)
            pil = Image.open(io.BytesIO(image_input))
            return self._read_pil(pil, source_label or "bytes")

        if isinstance(image_input, Image.Image):
            return self._read_pil(image_input, source_label or "pil")

        if isinstance(image_input, np.ndarray):
            return self._read_cv2(image_input, source_label or "array")

        if isinstance(image_input, str):
            img = cv2.imread(image_input, cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"Cannot read image: {image_input}")
            label = source_label or os.path.basename(image_input)
            return self._read_cv2(img, label)

        raise TypeError(f"Unsupported input type: {type(image_input)}")

    # ── PDF ───────────────────────────────────────────────────────────────────
    def _pdf_to_pil_pages(self, path_or_bytes) -> list[Image.Image]:
        """Render PDF pages to PIL images at 300 DPI using best available library."""
        if PDF2IMAGE_OK:
            if isinstance(path_or_bytes, (bytes, bytearray)):
                return convert_from_bytes(path_or_bytes, dpi=300)
            return convert_from_path(path_or_bytes, dpi=300)

        if PDFIUM_OK:
            if isinstance(path_or_bytes, (bytes, bytearray)):
                doc = pdfium.PdfDocument(path_or_bytes)
            else:
                doc = pdfium.PdfDocument(path_or_bytes)
            pages = []
            scale = 300 / 72          # 300 DPI
            for i in range(len(doc)):
                bitmap = doc[i].render(scale=scale, rotation=0)
                pages.append(bitmap.to_pil())
            doc.close()
            return pages

        raise RuntimeError(
            "No PDF renderer available. Install pdf2image or pypdfium2."
        )

    def _read_pdf(self, path: str):
        pages = self._pdf_to_pil_pages(path)
        results = []
        for i, page in enumerate(pages):
            results += self._read_pil(page, f"page{i+1}")
        return results

    def _read_pdf_bytes(self, data: bytes):
        pages = self._pdf_to_pil_pages(data)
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
                    return results
        return results

    # ── All image variants ────────────────────────────────────────────────────
    def _make_variants(self, img: np.ndarray):
        variants = [img]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
        variants.append(cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR))

        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
        sharp = cv2.filter2D(enhanced, -1, kernel)
        variants.append(cv2.cvtColor(sharp, cv2.COLOR_GRAY2BGR))

        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 11, 2)
        variants.append(cv2.cvtColor(thresh, cv2.COLOR_GRAY2BGR))

        inverted = cv2.bitwise_not(gray)
        variants.append(cv2.cvtColor(inverted, cv2.COLOR_GRAY2BGR))

        _, otsu = cv2.threshold(gray, 0, 255,
                                cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        variants.append(cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR))

        return variants

    # ── Decode with ALL engines ───────────────────────────────────────────────
    def _decode_all_engines(self, img: np.ndarray, label: str):
        results = []

        # Engine 1: pyzbar
        if PYZBAR_OK:
            results += self._pyzbar(img, label)

        # Engine 2: pylibdmtx (Data Matrix)
        if DMTX_OK:
            results += self._dmtx(img, label)

        # Engine 3: OpenCV QR detector (new — handles dense/invoice QRs well)
        results += self._opencv_qr(img, label)

        return results

    # ── pyzbar wrapper ───────────────────────────────────────────────────────
    def _pyzbar(self, img: np.ndarray, label: str):
        try:
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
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
                    "source": label,
                })
        return results

    # ── pylibdmtx wrapper ────────────────────────────────────────────────────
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
                    "source": label,
                })
        return results

    # ── OpenCV QR wrapper (Engine 3 — new) ───────────────────────────────────
    def _opencv_qr(self, img: np.ndarray, label: str) -> list[dict]:
        """
        Use OpenCV's built-in QRCodeDetector.  Works well on high-DPI
        invoice / document QR codes where pyzbar sometimes fails.
        Runs all pre-processing variants internally via _try_decode_qr_image.
        """
        try:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        except Exception:
            return []

        value = _try_decode_qr_image(gray, self._cv_qr)
        if value:
            return [{"type": "QRCODE", "value": value, "source": label}]
        return []

    # ── Region proposal (gradient-based) ─────────────────────────────────────
    def _detect_regions(self, gray: np.ndarray):
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
        gradient = cv2.convertScaleAbs(gx - gy)

        blurred = cv2.GaussianBlur(gradient, (9, 9), 0)
        _, thresh = cv2.threshold(blurred, 150, 255, cv2.THRESH_BINARY)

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
            "raw":           raw,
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
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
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
        stripped = val.strip()
        return (6 <= len(stripped) <= 30
                and stripped.isalnum()
                and not stripped.isdigit())

    def _is_valid_imei(self, value):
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
