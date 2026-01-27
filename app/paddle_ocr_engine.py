from paddleocr import PaddleOCR
import numpy as np
from PIL import Image

ocr = PaddleOCR(use_angle_cls=True, lang="en")

def extract_text_paddle(pil_img: Image.Image):
    img = np.array(pil_img.convert("RGB"))

    try:
        result = ocr.ocr(img)
    except Exception as e:
        print("PaddleOCR failed:", e)
        return []

    print("RAW OCR RESULT:", result)

    outputs = []

    # ✅ Handle PaddleX-style output
    if isinstance(result, list) and len(result) > 0 and isinstance(result[0], dict):
        texts = result[0].get("rec_texts", [])
        scores = result[0].get("rec_scores", [])

        for text, score in zip(texts, scores):
            text = str(text).strip()
            if text:
                outputs.append({
                    "text": text,
                    "confidence": round(float(score), 3)
                })

        return outputs

    # Fallback for older formats
    for block in result:
        for item in block:
            try:
                text, conf = item[1]
                if text.strip():
                    outputs.append({
                        "text": text.strip(),
                        "confidence": round(float(conf), 3)
                    })
            except:
                pass

    return outputs
