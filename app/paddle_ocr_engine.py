from paddleocr import PaddleOCR
import numpy as np
from PIL import Image

ocr = PaddleOCR(
    use_angle_cls=False,   # 🔥 disable angle model (big speed win)
    lang="en",
    rec_batch_num=8,       # faster batching
 
)


def extract_text_paddle(pil_img: Image.Image):

    # Limit image size for speed
    max_width = 1200
    if pil_img.width > max_width:
        ratio = max_width / pil_img.width
        pil_img = pil_img.resize(
            (max_width, int(pil_img.height * ratio)),
            Image.BILINEAR
        )

    img = np.array(pil_img.convert("RGB"))

    try:
        # ✅ No det flag (your version doesn't support it)
        result = ocr.ocr(img)
    except Exception as e:
        print("PaddleOCR failed:", e)
        return []

    outputs = []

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
