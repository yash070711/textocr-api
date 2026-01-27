from fastapi import FastAPI, HTTPException
import requests, uuid, os, traceback

from app.schemas import OcrRequest
from app.ocr_engine import extract_text
from app.cheque_parser import parse_cheque
from app.passbook_parser import parse_passbook
from app.barcode_reader import BarcodeReader
from app.pdf_utils import pdf_to_images
from app.pdf_utils import download_file
from app.schemas import OcrRequest

from app.pdf_utils import download_file, pdf_to_images
from fastapi import HTTPException
from fastapi import HTTPException
app = FastAPI()

barcode_reader = BarcodeReader()

def download_file(url: str) -> str:
    url = str(url).strip().rstrip("/")

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "*/*"
    }

    r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)

    if r.status_code != 200:
        print("Download failed:", r.status_code)
        raise HTTPException(400, f"Failed to download file: {r.status_code}")

    content_type = r.headers.get("Content-Type", "").lower()

    if "pdf" in content_type:
        ext = "pdf"
    elif "png" in content_type:
        ext = "png"
    elif "jpeg" in content_type or "jpg" in content_type:
        ext = "jpg"
    else:
        ext = url.split("?")[0].split(".")[-1].lower()
        if ext not in ["jpg", "jpeg", "png", "pdf"]:
            ext = "jpg"

    filename = f"temp_{uuid.uuid4().hex}.{ext}"
    with open(filename, "wb") as f:
        f.write(r.content)

    return filename

def run_ocr(filename: str):
    """Handles image or PDF automatically"""
    all_lines = []

    if filename.lower().endswith(".pdf"):
        pages = pdf_to_images(filename)
        for page in pages:
            all_lines.extend(extract_text(page))
    else:
        all_lines = extract_text(filename)

    return all_lines

def is_passbook_complete(data: dict) -> bool:
    required = ["account_number", "ifsc", "account_holder_name"]
    return all(data.get(k) for k in required)
def run_passbook_ocr_fast(filename: str):
    if filename.lower().endswith(".pdf"):
        pages = pdf_to_images(filename)

        # Only take first page (header is always here)
        first_page = next(pages)

        lines = extract_text(first_page)

        return parse_passbook(lines)

    else:
        lines = extract_text(filename)
        return parse_passbook(lines)

# ----------------------------
# CHEQUE OCR
# ----------------------------
@app.post("/ocr/cheque")
def cheque_ocr(payload: OcrRequest):
    filename = None

    try:
        filename = download_file(payload.fileUrl)

        lines = run_ocr(filename)
        print("OCR lines:", lines)

        parsed = parse_cheque(lines)

        return {
            
            "documentname": "cheque",
            "extracted_data": parsed
        }

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


# ----------------------------
# PASSBOOK OCR
# ----------------------------
@app.post("/ocr/passbook")
def passbook_ocr(payload: OcrRequest):
    filename = None

    try:
        filename = download_file(payload.fileUrl)

        parsed = run_passbook_ocr_fast(filename)

        return {
         
            "documentname": "passbook",
            "extracted_data": parsed
        }

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)



# ----------------------------
# BARCODE
# ----------------------------
@app.post("/barcode/read")
def barcode_reader_api(payload: OcrRequest):

    # Safely read documentname even if not present in schema
    documentname = getattr(payload, "documentname", None)

    if documentname and documentname != "barcode":
        raise HTTPException(
            status_code=400,
            detail="This endpoint only supports documentname = 'barcode'"
        )

    try:
        filename = download_file(payload.fileUrl)
        all_results = []

        if filename.lower().endswith(".pdf"):
            image_paths = pdf_to_images(filename)
            for img in image_paths:
                all_results.extend(barcode_reader.read(img))
        else:
            all_results = barcode_reader.read(filename)

        # Deduplicate
        seen = set()
        unique = []
        for r in all_results:
            if r["value"] not in seen:
                seen.add(r["value"])
                unique.append(r)

        return {
            "barcodes": unique
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
