# app/barcode_reader.py

import cv2
import numpy as np
from PIL import Image

# 🔥 SAFE IMPORT (CRITICAL FIX)
try:
    from pyzbar.pyzbar import decode
except Exception as e:
    decode = None
    _BARCODE_ERROR = str(e)


class BarcodeReader:
    def __init__(self):
        self.scales = [1.0, 1.5, 2.0]
        self.angles = [0, 90, 180, 270]

    # -----------------------------
    # Public API
    # -----------------------------
    def read(self, image_input) -> list[dict]:
        """
        Accepts file path or PIL.Image object
        Returns a list of barcodes as dicts: {"type": TYPE, "value": VALUE}
        """

        # 🚨 Barcode engine not available
        if decode is None:
            return []

        # Load image
        if isinstance(image_input, str):
            image = cv2.imread(image_input)
            if image is None:
                return []
        elif isinstance(image_input, Image.Image):
            image = cv2.cvtColor(np.array(image_input), cv2.COLOR_RGB2BGR)
        else:
            raise ValueError("image_input must be file path or PIL.Image object")

        # Preprocessing
        image = self._upscale(image, 2.0)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        enhanced = self._enhance(gray)

        results = []

        # 1️⃣ Full image decode
        results += self._decode(image)
        results += self._decode(enhanced)

        # 2️⃣ ROI-based decode
        boxes = self._detect_regions(enhanced)
        for x, y, w, h in boxes:
            roi = image[y:y+h, x:x+w]
            results += self._multi_pass_decode(roi)

        return self._deduplicate(results)

    # -----------------------------
    # pyzbar decode
    # -----------------------------
    def _decode(self, img) -> list[dict]:
        if decode is None:
            return []

        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        found = []

        try:
            decoded_objs = decode(pil_img)
        except Exception:
            return []

        for obj in decoded_objs:
            found.append({
                "type": obj.type,
                "value": obj.data.decode("utf-8", errors="ignore")
            })
        return found

    # -----------------------------
    # Multi-scale + rotation
    # -----------------------------
    def _multi_pass_decode(self, roi):
        results = []
        for scale in self.scales:
            scaled = self._upscale(roi, scale)
            for angle in self.angles:
                rotated = self._rotate(scaled, angle)
                results += self._decode(rotated)
        return results

    # -----------------------------
    # Helpers
    # -----------------------------
    def _upscale(self, img, factor):
        return cv2.resize(img, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)

    def _rotate(self, img, angle):
        if angle == 90:
            return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        if angle == 180:
            return cv2.rotate(img, cv2.ROTATE_180)
        if angle == 270:
            return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return img

    def _enhance(self, gray):
        clahe = cv2.createCLAHE(clipLimit=3.0)
        contrast = clahe.apply(gray)

        kernel = np.array([[0, -1, 0],
                           [-1, 5, -1],
                           [0, -1, 0]])
        sharp = cv2.filter2D(contrast, -1, kernel)

        return sharp

    # -----------------------------
    # Region proposal
    # -----------------------------
    def _detect_regions(self, gray):
        gradX = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
        gradY = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
        gradient = cv2.convertScaleAbs(gradX - gradY)

        blurred = cv2.GaussianBlur(gradient, (9, 9), 0)
        _, thresh = cv2.threshold(blurred, 200, 255, cv2.THRESH_BINARY)

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (21, 7))
        closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
        closed = cv2.dilate(closed, None, 2)
        closed = cv2.erode(closed, None, 2)

        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        boxes = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            if w > 120 and h > 40:
                boxes.append((x, y, w, h))

        return boxes

    # -----------------------------
    # Deduplication
    # -----------------------------
    def _deduplicate(self, results):
        seen = set()
        unique = []
        for r in results:
            if r["value"] not in seen:
                seen.add(r["value"])
                unique.append(r)
        return unique
