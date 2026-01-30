import pytesseract
from PIL import Image

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
def extract_text_tesseract_fast(image_path: str):
    img = Image.open(image_path).convert("L")

    # resize for speed
    max_width = 1400
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)))

    # Cheque-friendly config
    custom_config = r'--oem 3 --psm 6 -c preserve_interword_spaces=1'

    text = pytesseract.image_to_string(img, config=custom_config)

    lines = []
    for line in text.split("\n"):
        if line.strip():
            lines.append({"text": line.strip(), "confidence": 0.85})

    return lines
