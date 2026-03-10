from fastapi import FastAPI, HTTPException, UploadFile, File
import requests, uuid, os, traceback
import time
from typing import List
import os, uuid, traceback, shutil, requests, time
import shutil

from PIL import Image

from app.schemas import OcrRequest
from app.models import OcrRequest
from app.ocr_engine import extract_text
from app.cheque_parser import parse_cheque
from app.passbook_parser import parse_passbook
from app.barcode_reader import BarcodeReader
from app.pdf_utils import pdf_to_images, download_file, extract_pdf_text_lines
from app.samsung_invoice import parse_samsung_invoice
from app.paddle_ocr_engine import extract_text_paddle
from app.payment_proof_parser import parse_payment_proof
from app.image_preprocess import preprocess_image
from app.document_classifier import detect_document_type
from app.bank_id_parser import parse_bank_id
from app.hybrid_imei_reader import HybridImeiReader
from app.oppo_invoice import parse_oppo_invoice
from app.purchase_device_reader import PurchaseDeviceReader
from app.utils import download_file
from app.kyc_parser import parse_kyc
from app.vivo_invoice import parse_invoice_dynamic
from app.excel_image_mapper import process_excel_smart
from app.reliancepdf import extract_po
# from app.whisper_service import whisper_model


# ─────────────────────────────────────────────
#  APP INIT
# ─────────────────────────────────────────────

app = FastAPI()

reader          = HybridImeiReader()
barcode_reader  = BarcodeReader()
purchase_reader = PurchaseDeviceReader()

TEMP_DIR = "temp"
os.makedirs(TEMP_DIR, exist_ok=True)


# ─────────────────────────────────────────────
#  SHARED UTILITIES
# ─────────────────────────────────────────────

def download_file(url: str) -> str:
    url = str(url).strip().rstrip("/")
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
    r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
    if r.status_code != 200:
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

    filename = os.path.join(TEMP_DIR, f"temp_{uuid.uuid4().hex}.{ext}")
    with open(filename, "wb") as f:
        f.write(r.content)
    return filename


def to_dict_list(lines) -> list:
    """
    Universal normalizer — converts ANY OCR output format
    into list[dict] that all parsers expect.

    Handles:
      - plain str         → split by newline
      - list[str]         → wrap each in {"text": ...}
      - list[dict]        → return as-is
      - list[list]        → flatten nested lists
    """
    if not lines:
        return []

    # Plain string → split into lines
    if isinstance(lines, str):
        return [{"text": l.strip()} for l in lines.splitlines() if l.strip()]

    if isinstance(lines, list):
        first = lines[0]

        # Already list[dict]
        if isinstance(first, dict):
            return lines

        # list[str]
        if isinstance(first, str):
            return [{"text": l} for l in lines if l.strip()]

        # list[list] — nested (PaddleOCR raw format)
        if isinstance(first, list):
            flat = []
            for item in lines:
                if isinstance(item, list):
                    for sub in item:
                        if isinstance(sub, str):
                            flat.append({"text": sub})
                        elif isinstance(sub, dict):
                            flat.append(sub)
                elif isinstance(item, str):
                    flat.append({"text": item})
                elif isinstance(item, dict):
                    flat.append(item)
            return flat

    return []


def run_ocr(filename: str) -> list:
    """
    Smart OCR:
    1. Try pdfplumber for PDFs (FAST) — reads ALL pages
    2. If no text → fallback to PaddleOCR on ALL pages
    Always returns list[str]

    Safe for all endpoints — passbook, cheque, samsung, oppo, vivo, etc.
    """
    if filename.lower().endswith(".pdf"):
        try:
            import pdfplumber
            lines = []
            with pdfplumber.open(filename) as pdf:
                for page in pdf.pages:              # ← ALL pages (was [:1])
                    text = page.extract_text()
                    if text:
                        for line in text.split("\n"):
                            if line.strip():
                                lines.append(line.strip())
            if lines:
                return lines
            print("⚠️ No text in PDF → fallback to OCR")
        except Exception as e:
            print("⚠️ pdfplumber failed:", str(e))

        # Fallback → render ALL pages → PaddleOCR
        import fitz, tempfile
        doc = fitz.open(filename)
        all_lines = []

        for page in doc:                            # ← ALL pages (was doc[0] only)
            pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
            tmp.close()
            pix.save(tmp.name)
            try:
                pil_img = Image.open(tmp.name).convert("RGB")
                result  = extract_text_paddle(pil_img)
                if isinstance(result, list):
                    all_lines.extend(result)
                elif isinstance(result, str):
                    all_lines.extend([l.strip() for l in result.splitlines() if l.strip()])
            finally:
                os.remove(tmp.name)

        doc.close()
        return all_lines

    # Image case — extract_text_paddle expects a PIL Image, not a path
    pil_img = Image.open(filename).convert("RGB")
    return extract_text_paddle(pil_img)

def run_passbook_ocr_fast(filename: str):
    if filename.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(filename)
        if pdf_lines:
            return parse_passbook(ocr_lines=to_dict_list(pdf_lines))
        print("⚠️ pdfplumber empty → using OCR")
        pages = pdf_to_images(filename, max_pages=1)
        lines = extract_text(pages[0], force_deskew=False)
    else:
        lines = extract_text(filename, force_deskew=False)

    return parse_passbook(ocr_lines=to_dict_list(lines))


def normalize_ocr_lines(ocr_result) -> list:
    """Normalize OCR output to list[str]. Used by bank-id and kyc routes."""
    if not ocr_result:
        return []
    first = ocr_result[0]
    if isinstance(first, dict):
        return [item.get("text", "").strip() for item in ocr_result
                if isinstance(item, dict) and item.get("text")]
    if isinstance(first, str):
        return [line.strip() for line in ocr_result if line.strip()]
    return []


# ─────────────────────────────────────────────
#  ENDPOINTS — BANK
# ─────────────────────────────────────────────

@app.post("/ocr/cheque", tags=["Bank"])
def cheque_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines    = run_ocr(filename)
        parsed   = parse_cheque(to_dict_list(lines))   # ← FIX: normalize before parse
        return {"documentname": "cheque", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


@app.post("/ocr/passbook", tags=["Bank"])
def passbook_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        parsed   = run_passbook_ocr_fast(filename)     # ← FIX: normalization inside
        return {"documentname": "passbook", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


@app.post("/ocr/bank-id", tags=["Bank"])
def bank_id_ocr(payload: OcrRequest):
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        raw_ocr   = extract_text(filename)
        ocr_lines = normalize_ocr_lines(raw_ocr)
        doc_type  = detect_document_type(" ".join(ocr_lines))
        parsed    = parse_bank_id(ocr_lines)
        return {
            "documentname":   "bank_id",
            "document_type":  doc_type,
            "extracted_data": parsed,
        }
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Bank ID OCR failed")
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — QR / BARCODE
# ─────────────────────────────────────────────

@app.post("/barcode/read", tags=["QR"])
def barcode_reader_api(payload: OcrRequest):
    documentname = getattr(payload, "documentname", None)
    if documentname and documentname != "barcode":
        raise HTTPException(400, "This endpoint only supports documentname = 'barcode'")

    try:
        filename   = download_file(payload.fileUrl)
        final_imei = set()
        final_sn   = set()

        if filename.lower().endswith(".pdf"):
            for img in pdf_to_images(filename):
                result = barcode_reader.read(img)
                final_imei.update(result["imei"])
                final_sn.update(result["serial_number"])
        else:
            result = barcode_reader.read(filename)
            final_imei.update(result["imei"])
            final_sn.update(result["serial_number"])

        return {"imei": list(final_imei), "serial_number": list(final_sn)}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─────────────────────────────────────────────
#  ENDPOINTS — PAYMENT
# ─────────────────────────────────────────────

@app.post("/ocr/payment-proof", tags=["Payment Screen shots"])
def payment_proof_ocr(payload: OcrRequest):
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        ocr_lines = extract_text(filename)
        parsed    = parse_payment_proof(to_dict_list(ocr_lines))  # ← FIX: normalize
        return {"documentname": "payment_proof", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, "Payment proof OCR failed")
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — IMEI / DEVICE
# ─────────────────────────────────────────────

@app.post("/ocr/imei", tags=["imei"])
def read_imei(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        result   = reader.read(filename)
        return {"documentname": "imei", "extracted_data": result}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="IMEI extraction failed")
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


@app.post("/ocr/purchase-device", tags=["mobile-box"])
def read_purchase_device(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        result   = purchase_reader.read(filename)
        return {"documentname": "purchase_device", "extracted_data": result}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Purchase device extraction failed")
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — INVOICES
# ─────────────────────────────────────────────

@app.post("/invoice/oppo", tags=["invoice"])
def read_oppo_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)

        # run_ocr() already handles both PDF and image files:
        #   PDF  → pdfplumber (fast) → fitz+PaddleOCR fallback
        #   Image → PaddleOCR
        lines = run_ocr(filename)

        if not lines:
            raise ValueError("OCR returned empty text")

        data = parse_oppo_invoice(lines)
        return {"documentname": "oppo_invoice", "extracted_data": data}

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"OPPO invoice parsing failed: {str(e)}"
        )
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)

@app.post("/invoice/vivo", tags=["invoice"])
def read_vivo_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        data     = parse_invoice_dynamic(filename)
        return {"document": "vivo_invoice", "status": "success", "data": data}
    except Exception as e:
        traceback.print_exc()
        return {"document": "vivo_invoice", "status": "failed", "error": str(e)}
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


@app.post("/ocr/samsung-invoice", tags=["invoice"])
def read_samsung_invoice(payload: OcrRequest):
    """
    Samsung GSPN Tax Invoice extractor.
    PDF  → pdfplumber (fast) with PaddleOCR fallback
    Image → PaddleOCR directly
    """
    filename   = None
    temp_files = []

    try:
        filename = download_file(payload.fileUrl)
        ext      = os.path.splitext(filename)[1].lower()

        if ext == ".pdf":
            import pdfplumber
            pdf_lines = []
            with pdfplumber.open(filename) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        for line in text.split("\n"):
                            if line.strip():
                                pdf_lines.append(line.strip())

            if pdf_lines:
                result = parse_samsung_invoice(pdf_lines)
            else:
                print("⚠️ pdfplumber empty → falling back to PaddleOCR")
                images  = pdf_to_images(filename)
                all_ocr = []
                for img in images:
                    if isinstance(img, str):
                        temp_files.append(img)
                        pil_img = Image.open(img).convert("RGB")
                    else:
                        pil_img = img.convert("RGB")
                    page_ocr = extract_text_paddle(pil_img)
                    if page_ocr:
                        all_ocr.extend(page_ocr)
                result = parse_samsung_invoice(all_ocr)
        else:
            pil_img    = Image.open(filename).convert("RGB")
            ocr_result = extract_text_paddle(pil_img)
            result     = parse_samsung_invoice(ocr_result)

        return {"documentname": "samsung_invoice", "extracted_data": result}

    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Samsung invoice extraction failed")

    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)
        for f in temp_files:
            if os.path.exists(f):
                os.remove(f)


# ─────────────────────────────────────────────
#  ENDPOINTS — KYC
# ─────────────────────────────────────────────

@app.post("/ocr/kyc")
def read_kyc(payload: OcrRequest):
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        pil_img   = Image.open(filename).convert("RGB")
        raw_ocr   = extract_text_paddle(pil_img)
        ocr_lines = normalize_ocr_lines(raw_ocr)
        result    = parse_kyc(ocr_lines)
        return result
    except Exception:
        traceback.print_exc()
        raise HTTPException(500, "KYC extraction failed")
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — AUDIO
# ─────────────────────────────────────────────

@app.post("/audio/translate", tags=["Audio-text"])
def read_audio(file: UploadFile = File(...), lang: str = None):
    temp_path = None
    try:
        temp_path = f"temp_{uuid.uuid4()}.wav"
        with open(temp_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        segs_original, info = whisper_model.transcribe(
            temp_path,
            language=lang if lang else None,
            task="transcribe",
            beam_size=1, vad_filter=True,
            without_timestamps=True,
            condition_on_previous_text=False,
        )
        original_text = " ".join([s.text for s in segs_original]).strip()

        segs_english, _ = whisper_model.transcribe(
            temp_path,
            language=info.language,
            task="translate",
            beam_size=1, vad_filter=True,
            without_timestamps=True,
            condition_on_previous_text=False,
        )
        english_text = " ".join([s.text for s in segs_english]).strip()

        return {
            "document": "audio_translate",
            "status":   "success",
            "data": {
                "detected_language": info.language,
                "original_text":     original_text,
                "english_text":      english_text,
            },
        }
    except Exception as e:
        traceback.print_exc()
        return {"document": "audio_translate", "status": "failed", "error": str(e)}
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)


# ─────────────────────────────────────────────
#  ENDPOINTS — RELIANCE / EXCEL
# ─────────────────────────────────────────────

@app.post("/ocr/excel-only", tags=["Reliance"])
def excel_only(excel_file: UploadFile = File(...)):
    path = f"temp_{excel_file.filename}"
    with open(path, "wb") as f:
        shutil.copyfileobj(excel_file.file, f)
    result = process_excel_smart(path)
    return {"status": "success", "data": result}


@app.post("/ocr/purchase-order", tags=["Reliance"])
def purchase_order(pdf_file: UploadFile = File(...)):
    if not pdf_file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Invalid file type. Please upload a .pdf file.")

    path = f"temp_{pdf_file.filename}"
    try:
        with open(path, "wb") as f:
            shutil.copyfileobj(pdf_file.file, f)
        result = extract_po(path)
        return {"status": "success", "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")
    finally:
        if os.path.exists(path):
            os.remove(path)






# from fastapi import FastAPI, HTTPException
# import requests, uuid, os, traceback
# import time
# import time, os, traceback
# from app.schemas import OcrRequest
# from app.ocr_engine import extract_text
# from app.cheque_parser import parse_cheque
# from app.passbook_parser import parse_passbook
# from app.barcode_reader import BarcodeReader
# from PIL import Image
# from app.pdf_utils import pdf_to_images
# from app.pdf_utils import download_file
# from app.samsung_invoice import parse_samsung_invoice
# from app.paddle_ocr_engine import extract_text_paddle
# from app.schemas import OcrRequest
# from app.payment_proof_parser import parse_payment_proof
# from app.image_preprocess import preprocess_image
# from app.pdf_utils import download_file, pdf_to_images
# from app.document_classifier import detect_document_type
# from app.bank_id_parser import parse_bank_id
# from app.hybrid_imei_reader import HybridImeiReader
# from app.oppo_invoice import parse_oppo_invoice
# from app.purchase_device_reader import PurchaseDeviceReader
# from app.utils import download_file
# from app.models import OcrRequest
# from app.kyc_parser import parse_kyc
# from app.pdf_utils import extract_pdf_text_lines
# from app.vivo_invoice import parse_invoice_dynamic
# from fastapi import UploadFile, File
# from fastapi import FastAPI, HTTPException, UploadFile, File
# from typing import List
# import os, uuid, traceback, shutil, requests, time
# from PIL import Image
# import shutil
# # from app.whisper_service import whisper_model
# from app.excel_image_mapper import process_excel_smart
# from app.reliancepdf import extract_po
# reader = HybridImeiReader()

# app = FastAPI()

# barcode_reader = BarcodeReader()
# TEMP_DIR = "temp"
# os.makedirs(TEMP_DIR, exist_ok=True)
# def download_file(url: str) -> str:
#     url = str(url).strip().rstrip("/")

#     headers = {
#         "User-Agent": "Mozilla/5.0",
#         "Accept": "*/*"
#     }

#     r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)

#     if r.status_code != 200:
#       #  print("Download failed:", r.status_code)
#         raise HTTPException(400, f"Failed to download file: {r.status_code}")

#     content_type = r.headers.get("Content-Type", "").lower()

#     if "pdf" in content_type:
#         ext = "pdf"
#     elif "png" in content_type:
#         ext = "png"
#     elif "jpeg" in content_type or "jpg" in content_type:
#         ext = "jpg"
#     else:
#         ext = url.split("?")[0].split(".")[-1].lower()
#         if ext not in ["jpg", "jpeg", "png", "pdf"]:
#             ext = "jpg"

#     filename = os.path.join(TEMP_DIR, f"temp_{uuid.uuid4().hex}.{ext}")
#     with open(filename, "wb") as f:
#         f.write(r.content)

#     return filename

# def run_ocr(filename: str) -> list[str]:
#     """
#     Smart OCR:
#     1. Try pdfplumber (FAST)
#     2. If no text → fallback to PaddleOCR
#     """

#     # =========================
#     # 📄 PDF CASE
#     # =========================
#     if filename.lower().endswith(".pdf"):
#         try:
#             import pdfplumber

#             lines = []

#             with pdfplumber.open(filename) as pdf:
#                 for page in pdf.pages[:1]:  # only first page (fast)
#                     text = page.extract_text()

#                     if text:
#                         for line in text.split("\n"):
#                             if line.strip():
#                                 lines.append(line.strip())

#             # ✅ If pdf text found → return directly
#             if lines:
#                 return lines

#             print("⚠️ No text in PDF → fallback to OCR")

#         except Exception as e:
#             print("⚠️ pdfplumber failed:", str(e))

#         # =========================
#         # 🔄 FALLBACK → OCR
#         # =========================
#         import fitz

#         doc  = fitz.open(filename)
#         page = doc[0]
#         mat  = fitz.Matrix(2.0, 2.0)
#         pix  = page.get_pixmap(matrix=mat)
#         doc.close()

#         tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
#         tmp.close()
#         pix.save(tmp.name)

#         try:
#             result = _ocr_engine.ocr(tmp.name)
#         finally:
#             os.remove(tmp.name)

#         return _parse_paddle_result(result)

#     # =========================
#     # 🖼 IMAGE CASE
#     # =========================
#     result = _ocr_engine.ocr(filename)
#     return _parse_paddle_result(result)
# def is_passbook_complete(data: dict) -> bool:
#     required = ["account_number", "ifsc", "account_holder_name"]
#     return all(data.get(k) for k in required)
# # def run_passbook_ocr_fast(filename: str):
# #     if filename.lower().endswith(".pdf"):
# #         pages = pdf_to_images(filename)

# #         # Only take first page (header is always here)
# #         first_page = next(pages)

# #         lines = extract_text(first_page)

# #         return parse_passbook(lines)

# #     else:
# #         lines = extract_text(filename)
# #         return parse_passbook(lines)
# def run_passbook_ocr_fast(filename: str):

#     # ==============================
#     # PDF
#     # ==============================
#     if filename.lower().endswith(".pdf"):

#         # 1️⃣ Try pdfplumber
#         pdf_lines = extract_pdf_text_lines(filename)

#         if pdf_lines:
#             # normalize
#             if pdf_lines and isinstance(pdf_lines[0], str):
#                 pdf_lines = [{"text": line} for line in pdf_lines if line.strip()]
#             return parse_passbook(ocr_lines=pdf_lines)

#         # 2️⃣ Fallback to OCR
#         print("⚠️ pdfplumber empty → using OCR")
#         pages = pdf_to_images(filename, max_pages=1)
#         lines = extract_text(pages[0], force_deskew=False)

#     # ==============================
#     # IMAGE
#     # ==============================
#     else:
#         lines = extract_text(filename, force_deskew=False)

#     # ── Normalize whatever extract_text() returned ──
#     if isinstance(lines, str):
#         lines = [{"text": l.strip()} for l in lines.splitlines() if l.strip()]
#     elif isinstance(lines, list) and lines and isinstance(lines[0], str):
#         lines = [{"text": l} for l in lines if l.strip()]

#     return parse_passbook(ocr_lines=lines)
# def normalize_ocr_lines(ocr_result):
#     """
#     Normalize OCR output to list[str]
#     Supports PaddleOCR (list[dict]) and Tesseract (list[str])
#     """
#     if not ocr_result:
#         return []

#     first = ocr_result[0]

#     # PaddleOCR output → list[dict]
#     if isinstance(first, dict):
#         return [
#             item.get("text", "").strip()
#             for item in ocr_result
#             if isinstance(item, dict) and item.get("text")
#         ]

#     # Already list[str]
#     if isinstance(first, str):
#         return [line.strip() for line in ocr_result if line.strip()]

#     return []

# # ----------------------------
# # CHEQUE OCR
# # ----------------------------
# @app.post("/ocr/cheque", tags=["Bank"])
# def cheque_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)

#         lines = run_ocr(filename)

#         # Normalize: run_ocr returns list[str], parser expects list[dict]
#         if lines and isinstance(lines[0], str):
#             lines = [{"text": line} for line in lines if line.strip()]

#         parsed = parse_cheque(lines)

#         return {
#             "documentname": "cheque",
#             "extracted_data": parsed
#         }

#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(500, str(e))

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
# # ----------------------------
# # PASSBOOK OCR
# # ----------------------------
# @app.post("/ocr/passbook",tags=["Bank"])
# def passbook_ocr(payload: OcrRequest):
#     filename = None

#     try:
#         filename = download_file(payload.fileUrl)

#         parsed = run_passbook_ocr_fast(filename)

#         return {
         
#             "documentname": "passbook",
#             "extracted_data": parsed
#         }

#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(500, str(e))

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)



# # ----------------------------
# # BARCODE
# # ----------------------------
# @app.post("/barcode/read",tags=["QR"])
# def barcode_reader_api(payload: OcrRequest):

#     documentname = getattr(payload, "documentname", None)

#     if documentname and documentname != "barcode":
#         raise HTTPException(
#             status_code=400,
#             detail="This endpoint only supports documentname = 'barcode'"
#         )

#     try:
#         filename = download_file(payload.fileUrl)

#         final_imei = set()
#         final_sn = set()

#         if filename.lower().endswith(".pdf"):
#             image_paths = pdf_to_images(filename)

#             for img in image_paths:
#                 result = barcode_reader.read(img)
#                 final_imei.update(result["imei"])
#                 final_sn.update(result["serial_number"])

#         else:
#             result = barcode_reader.read(filename)
#             final_imei.update(result["imei"])
#             final_sn.update(result["serial_number"])

#         return {
#             "imei": list(final_imei),
#             "serial_number": list(final_sn)
#         }

#     except Exception as e:
#         raise HTTPException(status_code=500, detail=str(e))

# # ----------------------------
# # PAYMENT PROOF OCR 
# # ----------------------------
# @app.post("/ocr/payment-proof", tags=["Payment Screen shots"])
# def payment_proof_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)

#         ocr_lines = extract_text(filename)

#         # ROOT FIX: extract_text() is returning a plain string
#         # Convert it to the list-of-dicts format the parser expects
#         if isinstance(ocr_lines, str):
#             ocr_lines = [{"text": line.strip()} for line in ocr_lines.splitlines() if line.strip()]
#         elif isinstance(ocr_lines, list):
#             if ocr_lines and isinstance(ocr_lines[0], str):
#                 ocr_lines = [{"text": line} for line in ocr_lines if line.strip()]

#         parsed = parse_payment_proof(ocr_lines)

#         return {
#             "documentname": "payment_proof",
#             "extracted_data": parsed
#         }

#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(500, "Payment proof OCR failed")

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
 
# # ----------------------------
# # BANK ID OCR   

# @app.post("/ocr/bank-id",tags=["Bank"])
# def bank_id_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         start = time.time()

#         raw_ocr = extract_text(filename)
#         ocr_lines = normalize_ocr_lines(raw_ocr)

#       #  print("OCR lines:", len(ocr_lines))

#         document_type = detect_document_type(" ".join(ocr_lines))
#         parsed = parse_bank_id(ocr_lines)

#       #  print("⏱ BANK ID OCR Time:", round(time.time() - start, 2), "seconds")

#         return {
#             "documentname": "bank_id",
#             "document_type": document_type,
#             "extracted_data": parsed,
#         }

#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="Bank ID OCR failed")

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)

# # ----------------------------
# # IMEI READER   

# @app.post("/ocr/imei",tags=["imei"])
# def read_imei(payload: OcrRequest):

#     filename = None

#     try:
#         filename = download_file(payload.fileUrl)

 

#         result = reader.read(filename)

     

#         return {
#             "documentname": "imei",
#             "extracted_data": result
#         }

#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="IMEI extraction failed")

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
#             from fastapi import HTTPException


# reader = PurchaseDeviceReader()

# # ----------------------------
# # PURCHASE DEVICE READER   
# # ----------------------------

# @app.post("/ocr/purchase-device",tags=["mobile-box"])
# def read_purchase_device(payload: OcrRequest):

#     filename = None

#     try:
#         filename = download_file(payload.fileUrl)



#         result = reader.read(filename)

      

#         return {
#             "documentname": "purchase_device",
#             "extracted_data": result
#         }

#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(
#             status_code=500,
#             detail="Purchase device extraction failed"
#         )

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)

# # ----------------------------
# # OPPO INVOICE PARSER



# @app.post("/invoice/oppo",tags=["invoice"])
# def read_oppo_invoice(payload: OcrRequest):
#     filename = None

#     try:
#         filename = download_file(payload.fileUrl)

#         # ✅ OCR now always returns string
#         text = extract_text(filename)

#         if not text or not text.strip():
#             raise ValueError("OCR returned empty text")

#         # ✅ Parse
#         data = parse_oppo_invoice(text)

#         return {
#             "documentname": "oppo_invoice",
#             "extracted_data": data
#         }

#     except Exception as e:
#         import traceback
#         traceback.print_exc()
#         raise HTTPException(
#             status_code=500,
#             detail=f"OPPO invoice parsing failed: {str(e)}"
#         )

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
#       # ----------------------------
# # SAMSUNG INVOICE PARSER      



# @app.post("/ocr/samsung-invoice", tags=["invoice"])
# def read_samsung_invoice(payload: OcrRequest):
#     """
#     Samsung GSPN Tax Invoice extractor.
#     Uses PyMuPDF (fitz) for fast, layout-accurate text extraction.
#     Falls back to PaddleOCR for image files.
#     """
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         ext = os.path.splitext(filename)[1].lower()

#         if ext == ".pdf":
#             # ── PyMuPDF — 10x faster than pdfplumber, correct line merging ──
#             import fitz
#             lines = []
#             doc = fitz.open(filename)
#             for page in doc:
#                 # flags=1 preserves whitespace / column layout
#                 text = page.get_text("text", flags=1)
#                 for line in text.splitlines():
#                     s = line.strip()
#                     if s:
#                         lines.append(s)
#             doc.close()

#         else:
#             # ── Image (JPG / PNG / WEBP) → PaddleOCR ──
#             pil_img = Image.open(filename).convert("RGB")
#             lines   = extract_text_paddle(pil_img)

#         from app.samsung_invoice import parse_samsung_invoice
#         result = parse_samsung_invoice(lines)
#         return {"documentname": "samsung_invoice", "extracted_data": result}

#     except Exception:
#         import traceback
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="Samsung invoice extraction failed")

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)

# #----------------------KYC
# @app.post("/ocr/kyc")
# def read_kyc(payload: OcrRequest):

#     filename = None

#     try:
#         filename = download_file(payload.fileUrl)

#         img = Image.open(filename).convert("RGB")

#         raw_ocr = extract_text_paddle(img)
#         ocr_lines = normalize_ocr_lines(raw_ocr)

#         result = parse_kyc(ocr_lines)

#         return result

#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(500, "KYC extraction failed")

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
#    # ----------------------------
# # VIVO INVOICE PARSER

# @app.post("/invoice/vivo",tags=["invoice"])
# def read_vivo_invoice(payload: OcrRequest):
#     filename = None

#     try:
#         # 1️⃣ Download
#         filename = download_file(payload.fileUrl)

#         # 2️⃣ Parse
#         data = parse_invoice_dynamic(filename)

#         return {
#             "document": "vivo_invoice",
#             "status": "success",
#             "data": data
#         }

#     except Exception as e:
#         traceback.print_exc()

#         return {
#             "document": "vivo_invoice",
#             "status": "failed",
#             "error": str(e)
#         }

#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)

# @app.post("/audio/translate",tags=["Audio-text"])
# def read_audio(
#     file: UploadFile = File(...),
#     lang: str = None
# ):
#     temp_path = None

#     try:
#         temp_path = f"temp_{uuid.uuid4()}.wav"

#         with open(temp_path, "wb") as buffer:
#             shutil.copyfileobj(file.file, buffer)

#         # 🔥 Task 1: Transcribe in original language (Telugu)
#         segs_original, info = whisper_model.transcribe(
#             temp_path,
#             language=lang if lang else None,
#             task="transcribe",        # 🔥 keeps original script
#             beam_size=1,
#             vad_filter=True,
#             without_timestamps=True,
#             condition_on_previous_text=False,
#         )
#         original_text = " ".join([s.text for s in segs_original]).strip()

#         # 🔥 Task 2: Translate to English
#         segs_english, _ = whisper_model.transcribe(
#             temp_path,
#             language=info.language,   # 🔥 use detected language for accuracy
#             task="translate",
#             beam_size=1,
#             vad_filter=True,
#             without_timestamps=True,
#             condition_on_previous_text=False,
#         )
#         english_text = " ".join([s.text for s in segs_english]).strip()

#         return {
#             "document": "audio_translate",
#             "status": "success",
#             "data": {
#                 "detected_language": info.language,   # "te" = Telugu
#                 "original_text": original_text,       # తెలుగు లో టెక్స్ట్
#                 "english_text": english_text          # English translation
#             }
#         }

#     except Exception as e:
#         traceback.print_exc()
#         return {
#             "document": "audio_translate",
#             "status": "failed",
#             "error": str(e)
#         }

#     finally:
#         if temp_path and os.path.exists(temp_path):
#             os.remove(temp_path)

# @app.post("/ocr/excel-only", tags=["Reliance"])
# def excel_only(excel_file: UploadFile = File(...)):

#     import shutil

#     path = f"temp_{excel_file.filename}"

#     with open(path, "wb") as f:
#         shutil.copyfileobj(excel_file.file, f)

#     result = process_excel_smart(path)

#     return {
#         "status": "success",
#         "data": result
#     }
# @app.post("/ocr/purchase-order", tags=["Reliance"])
# def purchase_order(pdf_file: UploadFile = File(...)):
   

#     if not pdf_file.filename.lower().endswith(".pdf"):
#         raise HTTPException(
#             status_code=400,
#             detail="Invalid file type. Please upload a .pdf file."
#         )

#     path = f"temp_{pdf_file.filename}"

#     try:
#         with open(path, "wb") as f:
#             shutil.copyfileobj(pdf_file.file, f)

#         result = extract_po(path)

#         return {
#             "status": "success",
#             "data": result
#         }

#     except Exception as e:
#         raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")

#     finally:
#         if os.path.exists(path):
#             os.remove(path)
