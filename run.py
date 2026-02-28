import os
import sys

# -----------------------------------------------
# Must be set BEFORE any paddle/paddleocr import
# -----------------------------------------------
os.environ["FLAGS_use_mkldnn"]        = "0"
os.environ["FLAGS_call_stack_level"]  = "2"   # cleaner paddle error traces
os.environ["PYTHONIOENCODING"]        = "utf-8"

# -----------------------------------------------
# Ensure project root is always on the path
# -----------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# -----------------------------------------------
# App import (after env vars are set)
# -----------------------------------------------
import uvicorn
from app.main import app

# -----------------------------------------------
# Entry point
# -----------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",       # string form works better with uvicorn internals
        host="0.0.0.0",  
        port=5084,
        reload=False,         # keep False — reload breaks PaddleOCR singleton
        workers=1,            # keep 1 — PaddleOCR is not multiprocess-safe
        log_level="info",
    )