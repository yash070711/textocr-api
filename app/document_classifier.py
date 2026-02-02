# app/document_classifier.py

def detect_document_type(text: str) -> str:
    """
    Detects document / bank type from OCR text
    """
    text = text.upper()

    if "STATE BANK OF INDIA" in text or "SBI" in text:
        return "SBI"
    if "CENTRAL BANK OF INDIA" in text:
        return "CBI"
    if "BANK" in text:
        return "BANK"

    return "UNKNOWN"
