from fastapi import FastAPI, HTTPException
import requests, uuid, os, traceback
import time
import time, os, traceback
from app.schemas import OcrRequest
from app.ocr_engine import extract_text
from app.cheque_parser import parse_cheque
from app.passbook_parser import parse_passbook
from app.barcode_reader import BarcodeReader
from PIL import Image
from app.pdf_utils import pdf_to_images
from app.pdf_utils import download_file
from app.samsung_invoice import parse_samsung_invoice
from app.paddle_ocr_engine import extract_text_paddle
from app.schemas import OcrRequest
from app.payment_proof_parser import parse_payment_proof
from app.image_preprocess import preprocess_image
from app.pdf_utils import download_file, pdf_to_images
from app.document_classifier import detect_document_type
from app.bank_id_parser import parse_bank_id
from app.hybrid_imei_reader import HybridImeiReader
from app.oppo_invoice import parse_oppo_invoice
from app.purchase_device_reader import PurchaseDeviceReader
from app.utils import download_file
from app.models import OcrRequest
from app.kyc_parser import parse_kyc
from app.pdf_utils import extract_pdf_text_lines

reader = HybridImeiReader()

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
      #  print("Download failed:", r.status_code)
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
# def run_passbook_ocr_fast(filename: str):
#     if filename.lower().endswith(".pdf"):
#         pages = pdf_to_images(filename)

#         # Only take first page (header is always here)
#         first_page = next(pages)

#         lines = extract_text(first_page)

#         return parse_passbook(lines)

#     else:
#         lines = extract_text(filename)
#         return parse_passbook(lines)
def run_passbook_ocr_fast(filename: str):

    # ==============================
    # PDF
    # ==============================
    if filename.lower().endswith(".pdf"):

        # 1️⃣ Try pdfplumber
        pdf_lines = extract_pdf_text_lines(filename)

        if pdf_lines:
            return parse_passbook(ocr_lines=pdf_lines)

        # 2️⃣ Fallback to OCR
        print("⚠️ pdfplumber empty → using OCR")

        pages = pdf_to_images(filename, max_pages=1)

        lines = extract_text(pages[0], force_deskew=False)

        return parse_passbook(ocr_lines=lines)

    # ==============================
    # IMAGE
    # ==============================
    else:
        lines = extract_text(filename, force_deskew=False)
        return parse_passbook(ocr_lines=lines)

def normalize_ocr_lines(ocr_result):
    """
    Normalize OCR output to list[str]
    Supports PaddleOCR (list[dict]) and Tesseract (list[str])
    """
    if not ocr_result:
        return []

    first = ocr_result[0]

    # PaddleOCR output → list[dict]
    if isinstance(first, dict):
        return [
            item.get("text", "").strip()
            for item in ocr_result
            if isinstance(item, dict) and item.get("text")
        ]

    # Already list[str]
    if isinstance(first, str):
        return [line.strip() for line in ocr_result if line.strip()]

    return []

# ----------------------------
# CHEQUE OCR
# ----------------------------
@app.post("/ocr/cheque")
def cheque_ocr(payload: OcrRequest):
    filename = None

    try:
        filename = download_file(payload.fileUrl)

        lines = run_ocr(filename)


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

    documentname = getattr(payload, "documentname", None)

    if documentname and documentname != "barcode":
        raise HTTPException(
            status_code=400,
            detail="This endpoint only supports documentname = 'barcode'"
        )

    try:
        filename = download_file(payload.fileUrl)

        final_imei = set()
        final_sn = set()

        if filename.lower().endswith(".pdf"):
            image_paths = pdf_to_images(filename)

            for img in image_paths:
                result = barcode_reader.read(img)
                final_imei.update(result["imei"])
                final_sn.update(result["serial_number"])

        else:
            result = barcode_reader.read(filename)
            final_imei.update(result["imei"])
            final_sn.update(result["serial_number"])

        return {
            "imei": list(final_imei),
            "serial_number": list(final_sn)
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ----------------------------
# PAYMENT PROOF OCR 
# ----------------------------
@app.post("/ocr/payment-proof")
def payment_proof_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)


        ocr_lines = extract_text(filename)


        parsed = parse_payment_proof(ocr_lines)



        return {
            "documentname": "payment_proof",
            "extracted_data": parsed
        }

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, "Payment proof OCR failed")

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)
 
# ----------------------------
# BANK ID OCR   

@app.post("/ocr/bank-id")
def bank_id_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        start = time.time()

        raw_ocr = extract_text(filename)
        ocr_lines = normalize_ocr_lines(raw_ocr)

      #  print("OCR lines:", len(ocr_lines))

        document_type = detect_document_type(" ".join(ocr_lines))
        parsed = parse_bank_id(ocr_lines)

      #  print("⏱ BANK ID OCR Time:", round(time.time() - start, 2), "seconds")

        return {
            "documentname": "bank_id",
            "document_type": document_type,
            "extracted_data": parsed,
        }

    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Bank ID OCR failed")

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)

# ----------------------------
# IMEI READER   

@app.post("/ocr/imei")
def read_imei(payload: OcrRequest):

    filename = None

    try:
        filename = download_file(payload.fileUrl)

 

        result = reader.read(filename)

     

        return {
            "documentname": "imei",
            "extracted_data": result
        }

    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="IMEI extraction failed")

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)
            from fastapi import HTTPException


reader = PurchaseDeviceReader()

# ----------------------------
# PURCHASE DEVICE READER   
# ----------------------------

@app.post("/ocr/purchase-device")
def read_purchase_device(payload: OcrRequest):

    filename = None

    try:
        filename = download_file(payload.fileUrl)



        result = reader.read(filename)

      

        return {
            "documentname": "purchase_device",
            "extracted_data": result
        }

    except Exception:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail="Purchase device extraction failed"
        )

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)

# ----------------------------
# OPPO INVOICE PARSER

@app.post("/invoice/oppo")
def read_oppo_invoice(payload: OcrRequest):
    filename = None

    try:
        filename = download_file(payload.fileUrl)
        data = parse_oppo_invoice(filename)

        return {
            "documentname": "oppo_invoice",
            "extracted_data": data
        }

    except Exception:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail="OPPO invoice parsing failed"
        )

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)

@app.post("/ocr/samsung-invoice")
def read_samsung_invoice(payload: OcrRequest):

    filename = None

    try:
        filename = download_file(payload.fileUrl)

        # ✅ Convert to PIL Image
        img = Image.open(filename).convert("RGB")

        # OCR
        ocr_result = extract_text_paddle(img)

        # Parse
        result = parse_samsung_invoice(ocr_result)

        return {
            "documentname": "samsung_invoice",
            "extracted_data": result
        }

    except Exception:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail="Samsung invoice extraction failed"
        )

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)

@app.post("/ocr/kyc")
def read_kyc(payload: OcrRequest):

    filename = None

    try:
        filename = download_file(payload.fileUrl)

        img = Image.open(filename).convert("RGB")

        raw_ocr = extract_text_paddle(img)
        ocr_lines = normalize_ocr_lines(raw_ocr)

        result = parse_kyc(ocr_lines)

        return result

    except Exception:
        traceback.print_exc()
        raise HTTPException(500, "KYC extraction failed")

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)
   