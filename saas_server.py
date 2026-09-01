#!/usr/bin/env python3
"""
JobBR SaaS server.
Usage: venv/bin/python3 saas_server.py
       Open: http://localhost:8080
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("saas.app:app", host="0.0.0.0", port=8765, reload=True, log_level="info")
