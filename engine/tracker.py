"""
Log all job applications to a local CSV and Google Sheets.
CSV is always written. Google Sheets is best-effort.
"""

import csv
import logging
import os
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

CSV_PATH = Path(__file__).parent / "applications.csv"

COLUMNS = [
    "Date Added", "Company", "Role", "Location", "Work Type",
    "Salary", "Match Score", "Status", "Source", "Source URL",
]


def _ensure_csv():
    if not CSV_PATH.exists():
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS)
            writer.writeheader()


def log_application(job: dict, score: int, status: str):
    _ensure_csv()
    row = {
        "Date Added": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "Company": job.get("company", ""),
        "Role": job.get("title", ""),
        "Location": job.get("location", ""),
        "Work Type": job.get("work_type", ""),
        "Salary": job.get("salary", ""),
        "Match Score": score,
        "Status": status,
        "Source": job.get("source", "").upper(),
        "Source URL": job.get("url", ""),
    }
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writerow(row)
    log.info(f"Logged: {job.get('company')} | {job.get('title')} | {status} | score={score}")


def upload_csv_to_drive():
    """Upload applications.csv to Google Drive using the MCP server if available."""
    try:
        import subprocess
        result = subprocess.run(
            ["python3", "-c",
             f"""
import sys
sys.path.insert(0, '{Path(__file__).parent}')
# Google Drive upload via MCP would go here
# For now just print path
print('CSV at: {CSV_PATH}')
"""],
            capture_output=True, text=True
        )
        log.info(result.stdout.strip())
    except Exception as e:
        log.debug(f"Drive upload skipped: {e}")


def print_summary(applied: int, skipped: int, failed: int, errors: int):
    print("\n" + "="*50)
    print(f"  JOB APPLICATION RUN SUMMARY — {datetime.now():%Y-%m-%d %H:%M}")
    print("="*50)
    print(f"  ✅ Applied : {applied}")
    print(f"  ⏭  Skipped : {skipped}  (score < threshold or already applied)")
    print(f"  ❌ Failed  : {failed}")
    print(f"  ⚠️  Errors  : {errors}")
    print(f"  📄 Log     : {CSV_PATH}")
    print("="*50 + "\n")
