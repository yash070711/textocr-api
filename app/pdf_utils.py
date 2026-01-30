# app/pdf_utils.py

import os
import uuid
import requests
import fitz  # PyMuPDF


def download_file(url) -> str:
    # ✅ Convert HttpUrl → string
    url = str(url)

    # Extract extension safely
    ext = os.path.splitext(url.split("?")[0])[1].lower()
    if ext not in [".jpg", ".jpeg", ".png", ".pdf"]:
        ext = ".jpg"

    filename = f"temp_{uuid.uuid4().hex}{ext}"

    response = requests.get(url, timeout=30)
    response.raise_for_status()

    with open(filename, "wb") as f:
        f.write(response.content)

    return filename

def pdf_to_images(pdf_path: str, dpi: int = 250, max_pages: int = 1):
    """
    Convert PDF pages to images using PyMuPDF (no Poppler needed)
    """
    doc = fitz.open(pdf_path)

    image_paths = []
    zoom = dpi / 72
    mat = fitz.Matrix(zoom, zoom)

    total_pages = min(len(doc), max_pages)

    for page_num in range(total_pages):
        page = doc.load_page(page_num)
        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)

        img_path = f"temp_{uuid.uuid4().hex}.png"
        pix.save(img_path)
        image_paths.append(img_path)

    return image_paths
