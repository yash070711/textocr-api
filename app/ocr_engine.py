# # app/ocr_engine.py

# import os
# import cv2
# from PIL import Image

# from app.paddle_ocr_engine import extract_text_paddle
# from app.image_orientation import auto_rotate_and_deskew


# def extract_text(input_data):
#     """
#     Unified OCR entry:
#     - Accepts file path or PIL image
#     - Deskews image
#     - Resizes if too large
#     - Runs PaddleOCR exactly once
#     """

#     # -------------------------
#     # 1. Load image safely
#     # -------------------------
#     if isinstance(input_data, Image.Image):
#         pil_img = input_data

#     elif isinstance(input_data, str) and os.path.exists(input_data):
#         rotated_cv = auto_rotate_and_deskew(input_data)
#         pil_img = Image.fromarray(
#             cv2.cvtColor(rotated_cv, cv2.COLOR_BGR2RGB)
#         )

#     else:
#         raise ValueError("extract_text expects image path or PIL.Image")


#     # -------------------------
#     # 2. Resize very large images (huge speed boost)
#     # -------------------------
#     max_width = 1800
#     if pil_img.width > max_width:
#         ratio = max_width / pil_img.width
#         new_size = (max_width, int(pil_img.height * ratio))
#         pil_img = pil_img.resize(new_size, Image.LANCZOS)


#     # -------------------------
#     # 3. OCR (single call only)
#     # -------------------------
#     results = extract_text_paddle(pil_img)

#     return results
# app/ocr_engine.py

import os
import cv2
from PIL import Image

from app.paddle_ocr_engine import extract_text_paddle
from app.image_orientation import auto_rotate_and_deskew


def extract_text(input_data, force_deskew: bool = False):
    """
    Unified OCR entry:
    - Accepts file path or PIL image
    - Deskews image (always for cheque, optional for others)
    - Resizes if too large
    - Runs PaddleOCR exactly once
    """

    # -------------------------
    # 1. Load image safely
    # -------------------------
    if isinstance(input_data, Image.Image):
        pil_img = input_data

    elif isinstance(input_data, str) and os.path.exists(input_data):

        img_cv = cv2.imread(input_data)
        if img_cv is None:
            raise ValueError(f"Unable to read image: {input_data}")

        # Apply deskew logic
        if force_deskew:
            img_cv = auto_rotate_and_deskew(input_data)
        else:
            # Only deskew large images (heuristic for speed)
            h, w = img_cv.shape[:2]
            if w > 1400:
                img_cv = auto_rotate_and_deskew(input_data)

        pil_img = Image.fromarray(cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB))

    else:
        raise ValueError("extract_text expects image path or PIL.Image")

    # -------------------------
    # 2. Resize very large images (huge speed boost)
    # -------------------------
    max_width = 1800
    if pil_img.width > max_width:
        ratio = max_width / pil_img.width
        new_size = (max_width, int(pil_img.height * ratio))

        # Faster resize (good enough for OCR)
        pil_img = pil_img.resize(new_size, Image.BILINEAR)

    # -------------------------
    # 3. OCR (single call only)
    # -------------------------
    results = extract_text_paddle(pil_img)

    return results
