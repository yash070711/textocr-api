import os
import json
import platform
import shutil
import socket
import tempfile          # ← FIX 1: was missing, caused NameError
import time
import traceback
import urllib.request
import urllib.error
import uuid
import uuid as _uuid
from datetime import datetime
from typing import List

import psutil
import requests
from requests.exceptions import ConnectionError, Timeout, RequestException
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image

from app.schemas import OcrRequest
from app.models import OcrRequest
from app.ocr_engine import extract_text
from app.cheque_parser import parse_cheque
from app.passbook_parser import parse_passbook
from app.barcode_reader import BarcodeReader
from app.pdf_utils import pdf_to_images, extract_pdf_text_lines
from app.samsung_invoice import parse_samsung_invoice
from app.paddle_ocr_engine import extract_text_paddle
from app.payment_proof_parser import parse_payment_proof
from app.image_preprocess import preprocess_image
from app.document_classifier import detect_document_type
from app.bank_id_parser import parse_bank_id
from app.hybrid_imei_reader import HybridImeiReader
from app.oppo_invoice import parse_oppo_invoice
from app.purchase_device_reader import PurchaseDeviceReader
from app.kyc_parser import parse_kyc
from app.vivo_invoice import parse_invoice_dynamic
from app.excel_image_mapper import process_excel_smart
from app.reliancepdf import extract_po
from app.motorola_invoice import MotorolaInvoiceReader
import fitz  # PyMuPDF — pip install pymupdf
import pdfplumber  # pip install pdfplumber
# from app.whisper_service import whisper_model
from pydantic import BaseModel
from app.name_detector import detect_account_holder_name
class RawTextInput(BaseModel):
    raw_text: list[str]

def parse_motorola_invoice(ocr_data):
    reader = MotorolaInvoiceReader()
    return reader.read_from_ocr(ocr_data)


# ─────────────────────────────────────────────
#  APP INIT
# ─────────────────────────────────────────────

app = FastAPI(title="OCR + System Config API", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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

    try:
        r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
    except ConnectionError as e:
        raise HTTPException(status_code=502, detail=f"Cannot reach file host: {e}")
    except Timeout:
        raise HTTPException(status_code=504, detail="File download timed out after 30 seconds")
    except RequestException as e:
        raise HTTPException(status_code=500, detail=f"Unexpected request error: {e}")

    if r.status_code != 200:
        raise HTTPException(status_code=400, detail=f"Failed to download file: HTTP {r.status_code}")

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

    if not r.content:
        raise HTTPException(status_code=502, detail="Downloaded file is empty")

    filename = os.path.join(TEMP_DIR, f"temp_{uuid.uuid4().hex}.{ext}")
    with open(filename, "wb") as f:
        f.write(r.content)
    return filename


def safe_remove(path: str) -> None:
    """
    FIX 2: Windows-safe file deletion.
    On Windows, files locked by another process raise PermissionError.
    We retry once after a short sleep before giving up silently.
    """
    if not path or not os.path.exists(path):
        return
    try:
        os.remove(path)
    except PermissionError:
        time.sleep(0.3)
        try:
            os.remove(path)
        except Exception:
            pass  # Will be cleaned up on next server restart
    except Exception:
        pass


def to_dict_list(lines) -> list:
    if not lines:
        return []
    if isinstance(lines, str):
        return [{"text": l.strip()} for l in lines.splitlines() if l.strip()]
    if isinstance(lines, list):
        if not lines:
            return []
        first = lines[0]
        if isinstance(first, dict):
            return lines
        if isinstance(first, str):
            return [{"text": l} for l in lines if l.strip()]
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
    Smart OCR pipeline — PDF and image support.

    PDF flow:
      1. pdfplumber  → fast text extraction for digital PDFs
      2. fitz+Paddle → fallback for scanned / image-based PDFs

    Image flow:
      → PaddleOCR directly

    FIX 1: tempfile now imported at top of file
    FIX 2: Windows-safe temp file handling — fd closed before write,
            pil_img closed before deletion to release file lock
    """
    if filename.lower().endswith(".pdf"):

        # ── Step 1: pdfplumber (fast, no OCR for digital PDFs) ───────────────
        try:
            lines = []
            with pdfplumber.open(filename) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        for line in text.split("\n"):
                            if line.strip():
                                lines.append(line.strip())
            if lines:
                return lines
            print("⚠️  pdfplumber found no text → falling back to OCR")
        except Exception as e:
            print(f"⚠️  pdfplumber failed: {e} → falling back to OCR")

        # ── Step 2: fitz render + PaddleOCR (scanned PDFs) ───────────────────
        all_lines = []
        try:
            doc = fitz.open(filename)
            for page in doc:
                pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))

                # mkstemp gives us an fd + path; close fd immediately
                # so Windows releases the lock before we write to it
                tmp_fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
                pil_img = None
                try:
                    os.close(tmp_fd)          # release fd lock on Windows
                    pix.save(tmp_path)

                    pil_img = Image.open(tmp_path).convert("RGB")
                    result  = extract_text_paddle(pil_img)

                    if isinstance(result, list):
                        all_lines.extend(result)
                    elif isinstance(result, str):
                        all_lines.extend(
                            [l.strip() for l in result.splitlines() if l.strip()]
                        )
                finally:
                    # Close PIL image BEFORE deleting file (Windows requires this)
                    if pil_img is not None:
                        try:
                            pil_img.close()
                        except Exception:
                            pass
                    safe_remove(tmp_path)

            doc.close()
        except Exception as e:
            print(f"⚠️  PDF OCR error: {e}")

        return all_lines

    # ── Image file ────────────────────────────────────────────────────────────
    try:
        pil_img = Image.open(filename).convert("RGB")
        return extract_text_paddle(pil_img)
    except Exception as e:
        print(f"⚠️  Image OCR failed: {e}")
        return []


def run_passbook_ocr_fast(filename: str):
    if filename.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(filename)
        if pdf_lines:
            return parse_passbook(ocr_lines=to_dict_list(pdf_lines))
        print("⚠️  pdfplumber empty → using OCR")
        pages = pdf_to_images(filename, max_pages=1)
        lines = extract_text(pages[0], force_deskew=False)
    else:
        lines = extract_text(filename, force_deskew=False)
    return parse_passbook(ocr_lines=to_dict_list(lines))


def normalize_ocr_lines(ocr_result) -> list:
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
        parsed   = parse_cheque(to_dict_list(lines))
        return {"documentname": "cheque", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))
    finally:
        safe_remove(filename)


@app.post("/ocr/passbook", tags=["Bank"])
def passbook_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        parsed   = run_passbook_ocr_fast(filename)
        return {"documentname": "passbook", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))
    finally:
        safe_remove(filename)


@app.post("/ocr/bank-id", tags=["Bank"])
def bank_id_ocr(payload: OcrRequest):
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        raw_ocr   = extract_text(filename)
        ocr_lines = normalize_ocr_lines(raw_ocr)
        doc_type  = detect_document_type(" ".join(ocr_lines))
        parsed    = parse_bank_id(ocr_lines)
        return {"documentname": "bank_id", "document_type": doc_type, "extracted_data": parsed}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Bank ID OCR failed")
    finally:
        safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — QR / BARCODE
# ─────────────────────────────────────────────

@app.post("/barcode/read", tags=["QR"])
def barcode_reader_api(payload: OcrRequest):
    documentname = getattr(payload, "documentname", None)
    if documentname and documentname != "barcode":
        raise HTTPException(400, "This endpoint only supports documentname = 'barcode'")
    filename = None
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
    finally:
        safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — PAYMENT
# ─────────────────────────────────────────────

@app.post("/ocr/payment-proof", tags=["Payment Screen shots"])
def payment_proof_ocr(payload: OcrRequest):
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        ocr_lines = extract_text(filename)
        parsed    = parse_payment_proof(to_dict_list(ocr_lines))
        return {"documentname": "payment_proof", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, "Payment proof OCR failed")
    finally:
        safe_remove(filename)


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
        safe_remove(filename)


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
        safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — INVOICES
# ─────────────────────────────────────────────

@app.post("/invoice/oppo", tags=["invoice"])
def read_oppo_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines    = run_ocr(filename)
        if not lines:
            raise ValueError("OCR returned empty text")
        data = parse_oppo_invoice(lines)
        return {"documentname": "oppo_invoice", "extracted_data": data}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"OPPO invoice parsing failed: {str(e)}")
    finally:
        safe_remove(filename)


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
        safe_remove(filename)


@app.post("/ocr/samsung-invoice", tags=["invoice"])
def read_samsung_invoice(payload: OcrRequest):
    filename   = None
    temp_files = []
    try:
        filename = download_file(payload.fileUrl)
        ext      = os.path.splitext(filename)[1].lower()
        if ext == ".pdf":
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
                print("⚠️  pdfplumber empty → falling back to PaddleOCR")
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
        safe_remove(filename)
        for f in temp_files:
            safe_remove(f)


@app.post("/ocr/motorola-invoice", tags=["invoice"])
def read_motorola_invoice(payload: OcrRequest):
    filename   = None
    temp_files = []
    try:
        filename = download_file(payload.fileUrl)
        ext      = os.path.splitext(filename)[1].lower()
        if ext == ".pdf":
            pdf_lines = []
            with pdfplumber.open(filename) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        for line in text.split("\n"):
                            if line.strip():
                                pdf_lines.append(line.strip())
            if pdf_lines:
                result = parse_motorola_invoice(pdf_lines)
            else:
                print("⚠️  pdfplumber empty → falling back to PaddleOCR")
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
                result = parse_motorola_invoice(all_ocr)
        else:
            pil_img    = Image.open(filename).convert("RGB")
            ocr_result = extract_text_paddle(pil_img)
            result     = parse_motorola_invoice(ocr_result)
        return {"documentname": "motorola_invoice", "extracted_data": result}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Motorola invoice extraction failed")
    finally:
        safe_remove(filename)
        for f in temp_files:
            safe_remove(f)


@app.post("/invoice/apple", tags=["invoice"])
def read_apple_invoice(payload: OcrRequest):
    """
    Apple invoice — digital PDF via pdfplumber, scanned PDF/image via PaddleOCR.
    FIX: removed duplicate endpoint definition that was causing the second
    definition to silently override the first.
    """
    filename    = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines    = []

        if filename.lower().endswith(".pdf"):
            # Try digital text extraction first
            lines = extract_pdf_text_lines(filename)

            # Fallback to OCR for scanned PDFs
            if not lines or len(lines) < 5:
                print("⚠️  pdfplumber empty → falling back to OCR")
                lines       = []
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        from app.apple import parse_apple_invoice
        data = parse_apple_invoice(lines)
        return {"documentname": "apple_invoice", "status": "success", "extracted_data": data}

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Apple invoice parsing failed: {str(e)}")
    finally:
        safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)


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
        safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — AUDIO
# ─────────────────────────────────────────────

@app.post("/audio/translate", tags=["Audio-text"])
def read_audio(file: UploadFile = File(...), lang: str = None):
    temp_path = None
    try:
        temp_path = os.path.join(TEMP_DIR, f"temp_{uuid.uuid4()}.wav")
        with open(temp_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        segs_original, info = whisper_model.transcribe(
            temp_path, language=lang if lang else None, task="transcribe",
            beam_size=1, vad_filter=True, without_timestamps=True,
            condition_on_previous_text=False,
        )
        original_text = " ".join([s.text for s in segs_original]).strip()
        segs_english, _ = whisper_model.transcribe(
            temp_path, language=info.language, task="translate",
            beam_size=1, vad_filter=True, without_timestamps=True,
            condition_on_previous_text=False,
        )
        english_text = " ".join([s.text for s in segs_english]).strip()
        return {
            "document": "audio_translate", "status": "success",
            "data": {"detected_language": info.language,
                     "original_text": original_text, "english_text": english_text},
        }
    except Exception as e:
        traceback.print_exc()
        return {"document": "audio_translate", "status": "failed", "error": str(e)}
    finally:
        safe_remove(temp_path)


# ─────────────────────────────────────────────
#  ENDPOINTS — RELIANCE / EXCEL
# ─────────────────────────────────────────────

@app.post("/ocr/excel-only", tags=["Reliance"])
def excel_only(excel_file: UploadFile = File(...)):
    path = os.path.join(TEMP_DIR, f"temp_{excel_file.filename}")
    try:
        with open(path, "wb") as f:
            shutil.copyfileobj(excel_file.file, f)
        result = process_excel_smart(path)
        return {"status": "success", "data": result}
    finally:
        safe_remove(path)


@app.post("/ocr/purchase-order", tags=["Reliance"])
def purchase_order(pdf_file: UploadFile = File(...)):
    if not pdf_file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Invalid file type. Please upload a .pdf file.")
    path = os.path.join(TEMP_DIR, f"temp_{pdf_file.filename}")
    try:
        with open(path, "wb") as f:
            shutil.copyfileobj(pdf_file.file, f)
        result = extract_po(path)
        return {"status": "success", "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")
    finally:
        safe_remove(path)


# ═══════════════════════════════════════════════════════════════════
#  SYSTEM CONFIGURATION
# ═══════════════════════════════════════════════════════════════════

def get_size(bytes_val: int, suffix: str = "B") -> str:
    factor = 1024
    for unit in ["", "K", "M", "G", "T", "P"]:
        if bytes_val < factor:
            return f"{bytes_val:.2f} {unit}{suffix}"
        bytes_val /= factor
    return str(bytes_val)


def get_os_info() -> dict:
    uname = platform.uname()
    return {
        "os":             uname.system,
        "os_version":     uname.version,
        "os_release":     uname.release,
        "node_name":      uname.node,
        "python_version": platform.python_version(),
        "boot_time":      datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M:%S"),
    }


def get_cpu_info() -> dict:
    cpu_freq = psutil.cpu_freq()
    per_core = psutil.cpu_percent(percpu=True, interval=1)
    return {
        "processor":             platform.processor(),
        "architecture":          platform.machine(),
        "physical_cores":        psutil.cpu_count(logical=False),
        "logical_cores":         psutil.cpu_count(logical=True),
        "max_frequency_mhz":     round(cpu_freq.max, 2)      if cpu_freq else None,
        "min_frequency_mhz":     round(cpu_freq.min, 2)      if cpu_freq else None,
        "current_frequency_mhz": round(cpu_freq.current, 2)  if cpu_freq else None,
        "cpu_usage_percent":     psutil.cpu_percent(interval=1),
        "per_core_usage":        {f"core_{i+1}": pct for i, pct in enumerate(per_core)},
    }


def get_memory_info() -> dict:
    vm   = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "ram":  {"total": get_size(vm.total),    "available": get_size(vm.available),
                 "used":  get_size(vm.used),     "percent":   vm.percent},
        "swap": {"total": get_size(swap.total),  "used":      get_size(swap.used),
                 "free":  get_size(swap.free),   "percent":   swap.percent},
    }


def get_disk_info() -> dict:
    partitions = []
    for p in psutil.disk_partitions():
        info = {"device": p.device, "mount_point": p.mountpoint, "file_system": p.fstype}
        try:
            usage = psutil.disk_usage(p.mountpoint)
            info.update({"total": get_size(usage.total), "used": get_size(usage.used),
                         "free":  get_size(usage.free),  "usage_percent": usage.percent})
        except PermissionError:
            info["error"] = "Permission denied"
        partitions.append(info)
    disk_io = psutil.disk_io_counters()
    return {
        "partitions": partitions,
        "io": {"total_read":  get_size(disk_io.read_bytes)  if disk_io else None,
               "total_write": get_size(disk_io.write_bytes) if disk_io else None},
    }


def get_network_info() -> dict:
    try:
        ip = socket.gethostbyname(socket.gethostname())
    except Exception:
        ip = "Unavailable"
    mac = ":".join(["{:02x}".format((_uuid.getnode() >> i) & 0xFF)
                    for i in range(0, 8 * 6, 8)][::-1])
    net_io     = psutil.net_io_counters()
    interfaces = {}
    for iface, addrs in psutil.net_if_addrs().items():
        iface_info = {"ipv4": [], "ipv6": []}
        for addr in addrs:
            if addr.family == socket.AF_INET:
                iface_info["ipv4"].append({"address": addr.address, "netmask": addr.netmask})
            elif addr.family == socket.AF_INET6:
                iface_info["ipv6"].append({"address": addr.address})
        interfaces[iface] = iface_info
    return {
        "hostname":       socket.gethostname(),
        "ip_address":     ip,
        "mac_address":    mac,
        "bytes_sent":     get_size(net_io.bytes_sent),
        "bytes_received": get_size(net_io.bytes_recv),
        "interfaces":     interfaces,
    }


def get_battery_info() -> dict | None:
    battery = psutil.sensors_battery()
    if not battery:
        return None
    info = {"percent": round(battery.percent, 1), "power_plugged": battery.power_plugged,
            "time_remaining": None}
    if battery.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) \
            and not battery.power_plugged:
        mins, _ = divmod(battery.secsleft, 60)
        hrs, mins = divmod(mins, 60)
        info["time_remaining"] = f"{hrs}h {mins}m"
    return info


def get_temperature_info() -> dict | None:
    try:
        temps = psutil.sensors_temperatures()
        if not temps:
            return None
        return {name: [{"label": e.label or "N/A", "current_celsius": e.current}
                       for e in entries]
                for name, entries in temps.items()}
    except AttributeError:
        return None


def get_internet_speed() -> dict:
    def rate_speed(mbps):
        if mbps is None: return "No Internet / Unreachable"
        if mbps >= 100:  return "Excellent"
        if mbps >= 50:   return "Good"
        if mbps >= 20:   return "Average"
        if mbps >= 5:    return "Poor"
        return "Very Poor"

    def rate_latency(ms):
        if ms is None: return "Unavailable"
        if ms < 10:    return "Excellent"
        if ms < 30:    return "Good"
        if ms < 60:    return "Average"
        if ms < 100:   return "Poor"
        return "Very Poor"

    def speed_tip(mbps):
        if mbps is None: return "No connection detected."
        if mbps >= 100:  return "Ultra-fast — perfect for 4K/8K streaming, gaming & large uploads."
        if mbps >= 50:   return "Very fast — great for HD streaming, video calls & remote work."
        if mbps >= 20:   return "Good — handles HD streaming and most daily tasks."
        if mbps >= 5:    return "Average — suitable for SD streaming; may lag on HD/video calls."
        if mbps >= 1:    return "Slow — basic browsing works but expect delays."
        return "Very slow — check your router or contact your ISP."

    try:
        import speedtest as st_lib
    except ImportError:
        return {
            "error": "speedtest-cli not installed. Run: pip install speedtest-cli",
            "download_mbps": None, "upload_mbps": None,
            "ping_ms": None, "jitter_ms": None, "overall_rating": "Unavailable",
        }

    try:
        print("⏳ Running Speedtest.net test — this may take 15–30 seconds...")
        st = st_lib.Speedtest(secure=True)
        st.get_best_server()
        st.download(threads=4)
        st.upload(threads=4, pre_allocate=False)
        st.results.share()
        r             = st.results.dict()
        download_mbps = round(r["download"] / 1_000_000, 2)
        upload_mbps   = round(r["upload"]   / 1_000_000, 2)
        ping_ms       = round(r["ping"], 2)
        server        = r.get("server", {})
        jitter_ms     = round(server.get("latency", 0), 2) if server else None
        client        = r.get("client", {})
        overall       = rate_speed(download_mbps)
        return {
            "download_mbps":   download_mbps,
            "upload_mbps":     upload_mbps,
            "ping_ms":         ping_ms,
            "jitter_ms":       jitter_ms,
            "download_rating": rate_speed(download_mbps),
            "upload_rating":   rate_speed(upload_mbps),
            "latency_rating":  rate_latency(ping_ms),
            "overall_rating":  overall,
            "test_server": {
                "name":        server.get("name"),
                "sponsor":     server.get("sponsor"),
                "country":     server.get("country"),
                "host":        server.get("host"),
                "latency":     server.get("latency"),
                "distance_km": round(server.get("d", 0), 1),
            },
            "client": {
                "ip":      client.get("ip"),
                "isp":     client.get("isp"),
                "country": client.get("country"),
                "lat":     client.get("lat"),
                "lon":     client.get("lon"),
            },
            "summary": (
                f"Your internet is {overall.upper()}. "
                f"↓ {download_mbps} Mbps  ↑ {upload_mbps} Mbps  "
                f"Ping: {ping_ms} ms  |  ISP: {client.get('isp', 'Unknown')}"
            ),
            "tip":       speed_tip(download_mbps),
            "share_url": r.get("share"),
            "timestamp": r.get("timestamp"),
            "error":     None,
        }
    except Exception as e:
        traceback.print_exc()
        return {
            "download_mbps": None, "upload_mbps": None,
            "ping_ms": None, "jitter_ms": None,
            "overall_rating": "Error", "summary": "Speed test failed.", "error": str(e),
        }


def run_system_config() -> dict:
    return {
        "generated_at":   datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "os":             get_os_info(),
        "cpu":            get_cpu_info(),
        "memory":         get_memory_info(),
        "disk":           get_disk_info(),
        "network":        get_network_info(),
        "internet_speed": get_internet_speed(),
        "battery":        get_battery_info(),
        "temperature":    get_temperature_info(),
    }


@app.get("/system/config", tags=["System"])
def system_config():
    try:
        parsed = run_system_config()
        return {"document_name": "system_config", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
@app.post("/detect-name")
def detect_name(data: RawTextInput):

    name = detect_account_holder_name(data.raw_text)

    return {
        "detected_name": name
    }
# ═══════════════════════════════════════════════════════════════════
#  main.py  —  OCR API  +  System Configuration
# ═══════════════════════════════════════════════════════════════════

# ─────────────────────────────────────────────
#  ALL IMPORTS — fixed, deduplicated, ordered
# ─────────────────────────────────────────────
# import os
# import json
# import platform
# import socket
# import time
# import traceback
# import urllib.request
# import urllib.error
# import uuid
# import uuid as _uuid
# from datetime import datetime
# from typing import List
# import requests
# from requests.exceptions import ConnectionError, Timeout, RequestException
# import os, uuid
# import psutil
# import requests
# from fastapi import FastAPI, HTTPException, UploadFile, File
# from fastapi.responses import JSONResponse
# from PIL import Image

# from app.schemas import OcrRequest
# from app.models import OcrRequest
# from app.ocr_engine import extract_text
# from app.cheque_parser import parse_cheque
# from app.passbook_parser import parse_passbook
# from app.barcode_reader import BarcodeReader
# from app.pdf_utils import pdf_to_images, download_file, extract_pdf_text_lines
# from app.samsung_invoice import parse_samsung_invoice
# from app.paddle_ocr_engine import extract_text_paddle
# from app.payment_proof_parser import parse_payment_proof
# from app.image_preprocess import preprocess_image
# from app.document_classifier import detect_document_type
# from app.bank_id_parser import parse_bank_id
# from app.hybrid_imei_reader import HybridImeiReader
# from app.oppo_invoice import parse_oppo_invoice
# from app.purchase_device_reader import PurchaseDeviceReader
# from app.utils import download_file
# from app.kyc_parser import parse_kyc
# from app.vivo_invoice import parse_invoice_dynamic
# from app.excel_image_mapper import process_excel_smart
# from app.reliancepdf import extract_po
# from fastapi.middleware.cors import CORSMiddleware
# # from app.whisper_service import whisper_model

# from app.motorola_invoice import MotorolaInvoiceReader   # ← import
# from fastapi.middleware.cors import CORSMiddleware
# def parse_motorola_invoice(ocr_data):                    # ← helper
#     reader = MotorolaInvoiceReader()
#     return reader.read_from_ocr(ocr_data)
# # ─────────────────────────────────────────────
# #  APP INIT  (single instance)
# # ─────────────────────────────────────────────

# app = FastAPI(title="OCR + System Config API", version="2.0.0")
# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["*"],  # later change to your domain
#     allow_credentials=True,
#     allow_methods=["*"],
#     allow_headers=["*"],
# )
# reader          = HybridImeiReader()
# barcode_reader  = BarcodeReader()
# purchase_reader = PurchaseDeviceReader()

# TEMP_DIR = "temp"
# os.makedirs(TEMP_DIR, exist_ok=True)


# # ─────────────────────────────────────────────
# #  SHARED OCR UTILITIES
# # ─────────────────────────────────────────────



# def download_file(url: str) -> str:
#     url = str(url).strip().rstrip("/")
#     headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}

#     try:
#         r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
#     except ConnectionError as e:
#         raise HTTPException(status_code=502, detail=f"Cannot reach file host. Check network/DNS: {e}")
#     except Timeout:
#         raise HTTPException(status_code=504, detail="File download timed out after 30 seconds")
#     except RequestException as e:
#         raise HTTPException(status_code=500, detail=f"Unexpected request error: {e}")

#     if r.status_code != 200:
#         raise HTTPException(status_code=400, detail=f"Failed to download file: HTTP {r.status_code}")

#     # --- Content-Type detection (your existing logic, unchanged) ---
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

#     # --- Guard against empty response ---
#     if not r.content:
#         raise HTTPException(status_code=502, detail="Downloaded file is empty")

#     filename = os.path.join(TEMP_DIR, f"temp_{uuid.uuid4().hex}.{ext}")
#     with open(filename, "wb") as f:
#         f.write(r.content)

#     return filename

# def to_dict_list(lines) -> list:
#     if not lines:
#         return []
#     if isinstance(lines, str):
#         return [{"text": l.strip()} for l in lines.splitlines() if l.strip()]
#     if isinstance(lines, list):
#         first = lines[0]
#         if isinstance(first, dict):
#             return lines
#         if isinstance(first, str):
#             return [{"text": l} for l in lines if l.strip()]
#         if isinstance(first, list):
#             flat = []
#             for item in lines:
#                 if isinstance(item, list):
#                     for sub in item:
#                         if isinstance(sub, str):
#                             flat.append({"text": sub})
#                         elif isinstance(sub, dict):
#                             flat.append(sub)
#                 elif isinstance(item, str):
#                     flat.append({"text": item})
#                 elif isinstance(item, dict):
#                     flat.append(item)
#             return flat
#     return []


# def run_ocr(filename: str) -> list:
#     if filename.lower().endswith(".pdf"):
#         try:
#             import pdfplumber
#             lines = []
#             with pdfplumber.open(filename) as pdf:
#                 for page in pdf.pages:
#                     text = page.extract_text()
#                     if text:
#                         for line in text.split("\n"):
#                             if line.strip():
#                                 lines.append(line.strip())
#             if lines:
#                 return lines
#             print("⚠️ No text in PDF → fallback to OCR")
#         except Exception as e:
#             print("⚠️ pdfplumber failed:", str(e))

#         import fitz
#         doc = fitz.open(filename)
#         all_lines = []
#         for page in doc:
#             pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
#             tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
#             tmp.close()
#             pix.save(tmp.name)
#             try:
#                 pil_img = Image.open(tmp.name).convert("RGB")
#                 result  = extract_text_paddle(pil_img)
#                 if isinstance(result, list):
#                     all_lines.extend(result)
#                 elif isinstance(result, str):
#                     all_lines.extend([l.strip() for l in result.splitlines() if l.strip()])
#             finally:
#                 os.remove(tmp.name)
#         doc.close()
#         return all_lines

#     pil_img = Image.open(filename).convert("RGB")
#     return extract_text_paddle(pil_img)


# def run_passbook_ocr_fast(filename: str):
#     if filename.lower().endswith(".pdf"):
#         pdf_lines = extract_pdf_text_lines(filename)
#         if pdf_lines:
#             return parse_passbook(ocr_lines=to_dict_list(pdf_lines))
#         print("⚠️ pdfplumber empty → using OCR")
#         pages = pdf_to_images(filename, max_pages=1)
#         lines = extract_text(pages[0], force_deskew=False)
#     else:
#         lines = extract_text(filename, force_deskew=False)
#     return parse_passbook(ocr_lines=to_dict_list(lines))


# def normalize_ocr_lines(ocr_result) -> list:
#     if not ocr_result:
#         return []
#     first = ocr_result[0]
#     if isinstance(first, dict):
#         return [item.get("text", "").strip() for item in ocr_result
#                 if isinstance(item, dict) and item.get("text")]
#     if isinstance(first, str):
#         return [line.strip() for line in ocr_result if line.strip()]
#     return []


# # ─────────────────────────────────────────────
# #  ENDPOINTS — BANK
# # ─────────────────────────────────────────────

# @app.post("/ocr/cheque", tags=["Bank"])
# def cheque_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         lines    = run_ocr(filename)
#         parsed   = parse_cheque(to_dict_list(lines))
#         return {"documentname": "cheque", "extracted_data": parsed}
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(500, str(e))
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# @app.post("/ocr/passbook", tags=["Bank"])
# def passbook_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         parsed   = run_passbook_ocr_fast(filename)
#         return {"documentname": "passbook", "extracted_data": parsed}
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(500, str(e))
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# @app.post("/ocr/bank-id", tags=["Bank"])
# def bank_id_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename  = download_file(payload.fileUrl)
#         raw_ocr   = extract_text(filename)
#         ocr_lines = normalize_ocr_lines(raw_ocr)
#         doc_type  = detect_document_type(" ".join(ocr_lines))
#         parsed    = parse_bank_id(ocr_lines)
#         return {"documentname": "bank_id", "document_type": doc_type, "extracted_data": parsed}
#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="Bank ID OCR failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# # ─────────────────────────────────────────────
# #  ENDPOINTS — QR / BARCODE
# # ─────────────────────────────────────────────

# @app.post("/barcode/read", tags=["QR"])
# def barcode_reader_api(payload: OcrRequest):
#     documentname = getattr(payload, "documentname", None)
#     if documentname and documentname != "barcode":
#         raise HTTPException(400, "This endpoint only supports documentname = 'barcode'")
#     try:
#         filename   = download_file(payload.fileUrl)
#         final_imei = set()
#         final_sn   = set()
#         if filename.lower().endswith(".pdf"):
#             for img in pdf_to_images(filename):
#                 result = barcode_reader.read(img)
#                 final_imei.update(result["imei"])
#                 final_sn.update(result["serial_number"])
#         else:
#             result = barcode_reader.read(filename)
#             final_imei.update(result["imei"])
#             final_sn.update(result["serial_number"])
#         return {"imei": list(final_imei), "serial_number": list(final_sn)}
#     except Exception as e:
#         raise HTTPException(status_code=500, detail=str(e))


# # ─────────────────────────────────────────────
# #  ENDPOINTS — PAYMENT
# # ─────────────────────────────────────────────

# @app.post("/ocr/payment-proof", tags=["Payment Screen shots"])
# def payment_proof_ocr(payload: OcrRequest):
#     filename = None
#     try:
#         filename  = download_file(payload.fileUrl)
#         ocr_lines = extract_text(filename)
#         parsed    = parse_payment_proof(to_dict_list(ocr_lines))
#         return {"documentname": "payment_proof", "extracted_data": parsed}
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(500, "Payment proof OCR failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# # ─────────────────────────────────────────────
# #  ENDPOINTS — IMEI / DEVICE
# # ─────────────────────────────────────────────

# @app.post("/ocr/imei", tags=["imei"])
# def read_imei(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         result   = reader.read(filename)
#         return {"documentname": "imei", "extracted_data": result}
#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="IMEI extraction failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# @app.post("/ocr/purchase-device", tags=["mobile-box"])
# def read_purchase_device(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         result   = purchase_reader.read(filename)
#         return {"documentname": "purchase_device", "extracted_data": result}
#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="Purchase device extraction failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# # ─────────────────────────────────────────────
# #  ENDPOINTS — INVOICES
# # ─────────────────────────────────────────────

# @app.post("/invoice/oppo", tags=["invoice"])
# def read_oppo_invoice(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         lines    = run_ocr(filename)
#         if not lines:
#             raise ValueError("OCR returned empty text")
#         data = parse_oppo_invoice(lines)
#         return {"documentname": "oppo_invoice", "extracted_data": data}
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail=f"OPPO invoice parsing failed: {str(e)}")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# @app.post("/invoice/vivo", tags=["invoice"])
# def read_vivo_invoice(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
#         data     = parse_invoice_dynamic(filename)
#         return {"document": "vivo_invoice", "status": "success", "data": data}
#     except Exception as e:
#         traceback.print_exc()
#         return {"document": "vivo_invoice", "status": "failed", "error": str(e)}
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# @app.post("/ocr/samsung-invoice", tags=["invoice"])
# def read_samsung_invoice(payload: OcrRequest):
#     filename   = None
#     temp_files = []
#     try:
#         filename = download_file(payload.fileUrl)
#         ext      = os.path.splitext(filename)[1].lower()
#         if ext == ".pdf":
#             import pdfplumber
#             pdf_lines = []
#             with pdfplumber.open(filename) as pdf:
#                 for page in pdf.pages:
#                     text = page.extract_text()
#                     if text:
#                         for line in text.split("\n"):
#                             if line.strip():
#                                 pdf_lines.append(line.strip())
#             if pdf_lines:
#                 result = parse_samsung_invoice(pdf_lines)
#             else:
#                 print("⚠️ pdfplumber empty → falling back to PaddleOCR")
#                 images  = pdf_to_images(filename)
#                 all_ocr = []
#                 for img in images:
#                     if isinstance(img, str):
#                         temp_files.append(img)
#                         pil_img = Image.open(img).convert("RGB")
#                     else:
#                         pil_img = img.convert("RGB")
#                     page_ocr = extract_text_paddle(pil_img)
#                     if page_ocr:
#                         all_ocr.extend(page_ocr)
#                 result = parse_samsung_invoice(all_ocr)
#         else:
#             pil_img    = Image.open(filename).convert("RGB")
#             ocr_result = extract_text_paddle(pil_img)
#             result     = parse_samsung_invoice(ocr_result)
#         return {"documentname": "samsung_invoice", "extracted_data": result}
#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="Samsung invoice extraction failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
#         for f in temp_files:
#             if os.path.exists(f):
#                 os.remove(f)
# @app.post("/ocr/motorola-invoice", tags=["invoice"])
# def read_motorola_invoice(payload: OcrRequest):
#     filename   = None
#     temp_files = []
#     try:
#         filename = download_file(payload.fileUrl)
#         ext      = os.path.splitext(filename)[1].lower()
#         if ext == ".pdf":
#             import pdfplumber
#             pdf_lines = []
#             with pdfplumber.open(filename) as pdf:
#                 for page in pdf.pages:
#                     text = page.extract_text()
#                     if text:
#                         for line in text.split("\n"):
#                             if line.strip():
#                                 pdf_lines.append(line.strip())
#             if pdf_lines:
#                 result = parse_motorola_invoice(pdf_lines)
#             else:
#                 print("⚠️ pdfplumber empty → falling back to PaddleOCR")
#                 images  = pdf_to_images(filename)
#                 all_ocr = []
#                 for img in images:
#                     if isinstance(img, str):
#                         temp_files.append(img)
#                         pil_img = Image.open(img).convert("RGB")
#                     else:
#                         pil_img = img.convert("RGB")
#                     page_ocr = extract_text_paddle(pil_img)
#                     if page_ocr:
#                         all_ocr.extend(page_ocr)
#                 result = parse_motorola_invoice(all_ocr)
#         else:
#             pil_img    = Image.open(filename).convert("RGB")
#             ocr_result = extract_text_paddle(pil_img)
#             result     = parse_motorola_invoice(ocr_result)
#         return {"documentname": "motorola_invoice", "extracted_data": result}
#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail="Motorola invoice extraction failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)
#         for f in temp_files:
#             if os.path.exists(f):
#                 os.remove(f)

# # ─────────────────────────────────────────────
# #  ENDPOINTS — KYC
# # ─────────────────────────────────────────────

# @app.post("/ocr/kyc")
# def read_kyc(payload: OcrRequest):
#     filename = None
#     try:
#         filename  = download_file(payload.fileUrl)
#         pil_img   = Image.open(filename).convert("RGB")
#         raw_ocr   = extract_text_paddle(pil_img)
#         ocr_lines = normalize_ocr_lines(raw_ocr)
#         result    = parse_kyc(ocr_lines)
#         return result
#     except Exception:
#         traceback.print_exc()
#         raise HTTPException(500, "KYC extraction failed")
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)


# # ─────────────────────────────────────────────
# #  ENDPOINTS — AUDIO
# # ─────────────────────────────────────────────

# @app.post("/audio/translate", tags=["Audio-text"])
# def read_audio(file: UploadFile = File(...), lang: str = None):
#     temp_path = None
#     try:
#         temp_path = f"temp_{uuid.uuid4()}.wav"
#         with open(temp_path, "wb") as buffer:
#             shutil.copyfileobj(file.file, buffer)
#         segs_original, info = whisper_model.transcribe(
#             temp_path, language=lang if lang else None, task="transcribe",
#             beam_size=1, vad_filter=True, without_timestamps=True,
#             condition_on_previous_text=False,
#         )
#         original_text = " ".join([s.text for s in segs_original]).strip()
#         segs_english, _ = whisper_model.transcribe(
#             temp_path, language=info.language, task="translate",
#             beam_size=1, vad_filter=True, without_timestamps=True,
#             condition_on_previous_text=False,
#         )
#         english_text = " ".join([s.text for s in segs_english]).strip()
#         return {
#             "document": "audio_translate", "status": "success",
#             "data": {"detected_language": info.language,
#                      "original_text": original_text, "english_text": english_text},
#         }
#     except Exception as e:
#         traceback.print_exc()
#         return {"document": "audio_translate", "status": "failed", "error": str(e)}
#     finally:
#         if temp_path and os.path.exists(temp_path):
#             os.remove(temp_path)


# # ─────────────────────────────────────────────
# #  ENDPOINTS — RELIANCE / EXCEL
# # ─────────────────────────────────────────────

# @app.post("/ocr/excel-only", tags=["Reliance"])
# def excel_only(excel_file: UploadFile = File(...)):
#     path = f"temp_{excel_file.filename}"
#     with open(path, "wb") as f:
#         shutil.copyfileobj(excel_file.file, f)
#     result = process_excel_smart(path)
#     return {"status": "success", "data": result}


# @app.post("/ocr/purchase-order", tags=["Reliance"])
# def purchase_order(pdf_file: UploadFile = File(...)):
#     if not pdf_file.filename.lower().endswith(".pdf"):
#         raise HTTPException(400, "Invalid file type. Please upload a .pdf file.")
#     path = f"temp_{pdf_file.filename}"
#     try:
#         with open(path, "wb") as f:
#             shutil.copyfileobj(pdf_file.file, f)
#         result = extract_po(path)
#         return {"status": "success", "data": result}
#     except Exception as e:
#         raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")
#     finally:
#         if os.path.exists(path):
#             os.remove(path)


# # ═══════════════════════════════════════════════════════════════════
# #  SYSTEM CONFIGURATION HELPERS
# # ═══════════════════════════════════════════════════════════════════

# def get_size(bytes_val: int, suffix: str = "B") -> str:
#     factor = 1024
#     for unit in ["", "K", "M", "G", "T", "P"]:
#         if bytes_val < factor:
#             return f"{bytes_val:.2f} {unit}{suffix}"
#         bytes_val /= factor
#     return str(bytes_val)


# def get_os_info() -> dict:
#     uname = platform.uname()
#     return {
#         "os":             uname.system,
#         "os_version":     uname.version,
#         "os_release":     uname.release,
#         "node_name":      uname.node,
#         "python_version": platform.python_version(),
#         "boot_time":      datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M:%S"),
#     }


# def get_cpu_info() -> dict:
#     cpu_freq = psutil.cpu_freq()
#     per_core = psutil.cpu_percent(percpu=True, interval=1)
#     return {
#         "processor":             platform.processor(),
#         "architecture":          platform.machine(),
#         "physical_cores":        psutil.cpu_count(logical=False),
#         "logical_cores":         psutil.cpu_count(logical=True),
#         "max_frequency_mhz":     round(cpu_freq.max, 2)     if cpu_freq else None,
#         "min_frequency_mhz":     round(cpu_freq.min, 2)     if cpu_freq else None,
#         "current_frequency_mhz": round(cpu_freq.current, 2) if cpu_freq else None,
#         "cpu_usage_percent":     psutil.cpu_percent(interval=1),
#         "per_core_usage":        {f"core_{i+1}": pct for i, pct in enumerate(per_core)},
#     }


# def get_memory_info() -> dict:
#     vm   = psutil.virtual_memory()
#     swap = psutil.swap_memory()
#     return {
#         "ram":  {"total": get_size(vm.total),   "available": get_size(vm.available),
#                  "used":  get_size(vm.used),    "percent":   vm.percent},
#         "swap": {"total": get_size(swap.total), "used":      get_size(swap.used),
#                  "free":  get_size(swap.free),  "percent":   swap.percent},
#     }


# def get_disk_info() -> dict:
#     partitions = []
#     for p in psutil.disk_partitions():
#         info = {"device": p.device, "mount_point": p.mountpoint, "file_system": p.fstype}
#         try:
#             usage = psutil.disk_usage(p.mountpoint)
#             info.update({"total": get_size(usage.total), "used": get_size(usage.used),
#                          "free":  get_size(usage.free),  "usage_percent": usage.percent})
#         except PermissionError:
#             info["error"] = "Permission denied"
#         partitions.append(info)
#     disk_io = psutil.disk_io_counters()
#     return {
#         "partitions": partitions,
#         "io": {"total_read":  get_size(disk_io.read_bytes)  if disk_io else None,
#                "total_write": get_size(disk_io.write_bytes) if disk_io else None},
#     }


# def get_network_info() -> dict:
#     try:
#         ip = socket.gethostbyname(socket.gethostname())
#     except Exception:
#         ip = "Unavailable"
#     mac = ":".join(["{:02x}".format((_uuid.getnode() >> i) & 0xFF)
#                     for i in range(0, 8 * 6, 8)][::-1])
#     net_io = psutil.net_io_counters()
#     interfaces = {}
#     for iface, addrs in psutil.net_if_addrs().items():
#         iface_info = {"ipv4": [], "ipv6": []}
#         for addr in addrs:
#             if addr.family == socket.AF_INET:
#                 iface_info["ipv4"].append({"address": addr.address, "netmask": addr.netmask})
#             elif addr.family == socket.AF_INET6:
#                 iface_info["ipv6"].append({"address": addr.address})
#         interfaces[iface] = iface_info
#     return {
#         "hostname":       socket.gethostname(),
#         "ip_address":     ip,
#         "mac_address":    mac,
#         "bytes_sent":     get_size(net_io.bytes_sent),
#         "bytes_received": get_size(net_io.bytes_recv),
#         "interfaces":     interfaces,
#     }


# def get_battery_info() -> dict | None:
#     battery = psutil.sensors_battery()
#     if not battery:
#         return None
#     info = {"percent": round(battery.percent, 1), "power_plugged": battery.power_plugged,
#             "time_remaining": None}
#     if battery.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) \
#             and not battery.power_plugged:
#         mins, _ = divmod(battery.secsleft, 60)
#         hrs, mins = divmod(mins, 60)
#         info["time_remaining"] = f"{hrs}h {mins}m"
#     return info


# def get_temperature_info() -> dict | None:
#     try:
#         temps = psutil.sensors_temperatures()
#         if not temps:
#             return None
#         return {name: [{"label": e.label or "N/A", "current_celsius": e.current}
#                        for e in entries]
#                 for name, entries in temps.items()}
#     except AttributeError:
#         return None


# def get_internet_speed() -> dict:
#     """
#     Uses the official speedtest-cli library (Speedtest.net infrastructure)
#     for accurate download speed, upload speed, ping, jitter, and ISP info.

#     Install once:  pip install speedtest-cli
#     """

#     # ── Rating helpers ────────────────────────────────────────────
#     def rate_speed(mbps):
#         if mbps is None: return "No Internet / Unreachable"
#         if mbps >= 100:  return "Excellent"
#         if mbps >= 50:   return "Good"
#         if mbps >= 20:   return "Average"
#         if mbps >= 5:    return "Poor"
#         return "Very Poor"

#     def rate_latency(ms):
#         if ms is None: return "Unavailable"
#         if ms < 10:    return "Excellent"
#         if ms < 30:    return "Good"
#         if ms < 60:    return "Average"
#         if ms < 100:   return "Poor"
#         return "Very Poor"

#     def speed_tip(mbps):
#         if mbps is None:   return "No connection detected."
#         if mbps >= 100:    return "Ultra-fast — perfect for 4K/8K streaming, gaming & large uploads."
#         if mbps >= 50:     return "Very fast — great for HD streaming, video calls & remote work."
#         if mbps >= 20:     return "Good — handles HD streaming and most daily tasks."
#         if mbps >= 5:      return "Average — suitable for SD streaming; may lag on HD/video calls."
#         if mbps >= 1:      return "Slow — basic browsing works but expect delays."
#         return "Very slow — check your router or contact your ISP."

#     try:
#         import speedtest as st_lib
#     except ImportError:
#         return {
#             "error": "speedtest-cli not installed. Run: pip install speedtest-cli",
#             "download_mbps": None, "upload_mbps": None,
#             "ping_ms": None, "jitter_ms": None,
#             "overall_rating": "Unavailable",
#         }

#     try:
#         print("⏳ Running Speedtest.net test — this may take 15–30 seconds...")

#         st = st_lib.Speedtest(secure=True)
#         st.get_best_server()          # picks closest/fastest Speedtest.net server

#         # ── Run tests ────────────────────────────────────────────
#         st.download(threads=4)
#         st.upload(threads=4, pre_allocate=False)
#         st.results.share()            # generates shareable result image URL

#         r = st.results.dict()

#         download_mbps = round(r["download"] / 1_000_000, 2)
#         upload_mbps   = round(r["upload"]   / 1_000_000, 2)
#         ping_ms       = round(r["ping"], 2)

#         # Jitter = difference between server latency measurements
#         server        = r.get("server", {})
#         jitter_ms     = round(server.get("latency", 0), 2) if server else None

#         client        = r.get("client", {})
#         overall       = rate_speed(download_mbps)

#         return {
#             # ── Core metrics ──────────────────────────────────
#             "download_mbps":    download_mbps,
#             "upload_mbps":      upload_mbps,
#             "ping_ms":          ping_ms,
#             "jitter_ms":        jitter_ms,

#             # ── Ratings ───────────────────────────────────────
#             "download_rating":  rate_speed(download_mbps),
#             "upload_rating":    rate_speed(upload_mbps),
#             "latency_rating":   rate_latency(ping_ms),
#             "overall_rating":   overall,

#             # ── Server info ───────────────────────────────────
#             "test_server": {
#                 "name":    server.get("name"),
#                 "sponsor": server.get("sponsor"),
#                 "country": server.get("country"),
#                 "host":    server.get("host"),
#                 "latency": server.get("latency"),
#                 "distance_km": round(server.get("d", 0), 1),
#             },

#             # ── Client / ISP info ─────────────────────────────
#             "client": {
#                 "ip":       client.get("ip"),
#                 "isp":      client.get("isp"),
#                 "country":  client.get("country"),
#                 "lat":      client.get("lat"),
#                 "lon":      client.get("lon"),
#             },

#             # ── Human summary ─────────────────────────────────
#             "summary": (
#                 f"Your internet is {overall.upper()}. "
#                 f"↓ {download_mbps} Mbps  ↑ {upload_mbps} Mbps  "
#                 f"Ping: {ping_ms} ms  |  ISP: {client.get('isp', 'Unknown')}"
#             ),
#             "tip":            speed_tip(download_mbps),
#             "share_url":      r.get("share"),
#             "timestamp":      r.get("timestamp"),
#             "error":          None,
#         }

#     except Exception as e:
#         traceback.print_exc()
#         return {
#             "download_mbps":  None,
#             "upload_mbps":    None,
#             "ping_ms":        None,
#             "jitter_ms":      None,
#             "overall_rating": "Error",
#             "summary":        "Speed test failed.",
#             "error":          str(e),
#         }



# # ═══════════════════════════════════════════════════════════════════
# #  SYSTEM CONFIG — collector + endpoint
# # ═══════════════════════════════════════════════════════════════════

# def run_system_config() -> dict:
#     return {
#         "generated_at":   datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#         "os":             get_os_info(),
#         "cpu":            get_cpu_info(),
#         "memory":         get_memory_info(),
#         "disk":           get_disk_info(),
#         "network":        get_network_info(),
#         "internet_speed": get_internet_speed(),
#         "battery":        get_battery_info(),
#         "temperature":    get_temperature_info(),
#     }


# @app.get("/system/config", tags=["System"])
# def system_config():
#     """
#     Full system report: OS, CPU, Memory, Disk, Network,
#     Internet Speed (Excellent/Good/Average/Poor), Battery, Temperature.
#     """
#     try:
#         parsed = run_system_config()
#         return {"document_name": "system_config", "extracted_data": parsed}
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(status_code=500, detail=str(e))




# # ─────────────────────────────────────────────
# #  NEW ENDPOINT — APPLE INVOICE (APPENDED)
# # ─────────────────────────────────────────────
# import fitz  # PyMuPDF
# from PIL import Image

# def extract_text_from_apple_pdf(pdf_path):
#     """
#     Custom PDF reader for Apple Invoices (as requested).
#     Converts PDF pages to images and runs PaddleOCR.
#     """
#     from app.paddle_ocr_engine import extract_text_paddle
#     lines = []
#     try:
#         doc = fitz.open(pdf_path)
#         for page in doc:
#             # Render page to image (high DPI = better OCR)
#             pix = page.get_pixmap(dpi=300)
#             img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            
#             # OCR
#             ocr_data = extract_text_paddle(img)
            
#             # Extract Text cleanly
#             if isinstance(ocr_data, list):
#                 for x in ocr_data:
#                     if isinstance(x, dict) and x.get("text"):
#                         lines.append(x["text"].strip())
#                     elif isinstance(x, str):
#                         lines.append(x.strip())
#             elif isinstance(ocr_data, str):
#                 lines.extend([l.strip() for l in ocr_data.split('\n') if l.strip()])
                
#         doc.close()
#     except Exception as e:
#         print("Apple PDF OCR Error:", e)
        
#     return lines

# @app.post("/invoice/apple", tags=["invoice"])
# def read_apple_invoice(payload: OcrRequest):
#     filename = None
#     try:
#         filename = download_file(payload.fileUrl)
        
#         # 1. Use the custom Fitz PDF reader if it's a PDF
#         if filename.lower().endswith(".pdf"):
#             lines = extract_text_from_apple_pdf(filename)
#         else:
#             # Fallback to the default run_ocr for images
#             lines = run_ocr(filename)
            
#         if not lines:
#             raise ValueError("OCR returned empty text")
            
#         # 2. Parse the extracted lines using the new logic
#         from app.apple import parse_apple_invoice
#         data = parse_apple_invoice(lines)
        
#         return {
#             "documentname": "apple_invoice", 
#             "status": "success", 
#             "extracted_data": data
#         }
        
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(
#             status_code=500, 
#             detail=f"Apple invoice parsing failed: {str(e)}"
#         )
#     finally:
#         if filename and os.path.exists(filename):
#             os.remove(filename)

# # ─────────────────────────────────────────────
# #  NEW ENDPOINT — APPLE INVOICE (APPENDED)
# # ─────────────────────────────────────────────
# import os
# import traceback
# from fastapi import HTTPException
# from app.pdf_utils import download_file, extract_pdf_text_lines, pdf_to_images

# @app.post("/invoice/apple", tags=["invoice"])
# def read_apple_invoice(payload: OcrRequest):
#     filename = None
#     temp_images = []
#     try:
#         # 1. Download file using pdf_utils
#         filename = download_file(payload.fileUrl)
#         lines = []
        
#         # 2. Smart Check: PDF ya Image?
#         if filename.lower().endswith(".pdf"):
#             # A. Digital PDF Extraction
#             lines = extract_pdf_text_lines(filename)
            
#             # B. Smart Fallback for Scanned PDFs
#             if not lines or len(lines) < 5:
#                 print("PDFPlumber returned empty. Falling back to OCR...")
#                 lines = []
#                 temp_images = pdf_to_images(filename, dpi=300)
#                 for img_path in temp_images:
#                     ocr_data = run_ocr(img_path)
#                     if isinstance(ocr_data, list):
#                         lines.extend(ocr_data)
#         else:
#             # C. Direct Image (.jpg / .png) Extraction
#             print("Processing direct image via OCR...")
#             ocr_data = run_ocr(filename)
#             if isinstance(ocr_data, list):
#                 lines.extend(ocr_data)
                
#         if not lines:
#             raise ValueError("Extraction returned empty text")
            
#         # 3. Parse Data using updated logic
#         from app.apple import parse_apple_invoice
#         data = parse_apple_invoice(lines)
        
#         return {
#             "documentname": "apple_invoice", 
#             "status": "success", 
#             "extracted_data": data
#         }
        
#     except Exception as e:
#         traceback.print_exc()
#         raise HTTPException(
#             status_code=500, 
#             detail=f"Apple invoice parsing failed: {str(e)}"
#         )
#     finally:
#         # Cleanup temp files
#         if filename and os.path.exists(filename):
#             os.remove(filename)
#         for img_path in temp_images:
#             if os.path.exists(img_path):
#                 os.remove(img_path)