import os
import sys
import uvicorn

# Fix Paddle crash
os.environ["FLAGS_use_mkldnn"] = "0"

# Ensure app imports always work
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from app.main import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=6060, reload=False)
