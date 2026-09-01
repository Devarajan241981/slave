"""
Job Agent Dashboard — FastAPI backend.
Run: venv/bin/python3 dashboard.py
Then open: http://localhost:8080
"""

import csv
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, BackgroundTasks, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

BASE = Path(__file__).parent
CSV_PATH = BASE / "applications.csv"
APPLIED_DB = BASE / "applied_jobs.json"
LOG_PATH = Path("/tmp/job_agent.log")
VENV_PYTHON = BASE / "venv/bin/python3"
MAIN_PY = BASE / "main.py"

app = FastAPI(title="Job Agent Dashboard")

_agent_pid: int | None = None


# ── API ──────────────────────────────────────────────────────────────────────

@app.get("/api/stats")
def get_stats():
    jobs = _read_csv()
    applied = [j for j in jobs if j.get("Status") == "applied"]
    failed  = [j for j in jobs if j.get("Status") == "failed"]
    errors  = [j for j in jobs if j.get("Status") == "error"]
    skipped = [j for j in jobs if "skipped" in j.get("Status", "")]

    already_applied = 0
    if APPLIED_DB.exists():
        try:
            already_applied = len(json.loads(APPLIED_DB.read_text()))
        except Exception:
            pass

    return {
        "total_applications": len(applied),
        "failed": len(failed),
        "errors": len(errors),
        "skipped": len(skipped),
        "unique_companies": len({j.get("Company", "") for j in applied}),
        "urls_in_db": already_applied,
        "last_run": _last_run_time(),
    }


@app.get("/api/jobs")
def get_jobs(status: str = "", company: str = "", limit: int = 200):
    jobs = _read_csv()
    if status:
        jobs = [j for j in jobs if j.get("Status", "") == status]
    if company:
        jobs = [j for j in jobs if company.lower() in j.get("Company", "").lower()]
    return jobs[-limit:][::-1]  # newest first


@app.get("/api/companies")
def get_companies():
    sys.path.insert(0, str(BASE))
    from job_scraper import GREENHOUSE_COMPANIES, LEVER_COMPANIES, ASHBY_COMPANIES
    return {
        "greenhouse": GREENHOUSE_COMPANIES,
        "lever": LEVER_COMPANIES,
        "ashby": ASHBY_COMPANIES,
        "total": len(GREENHOUSE_COMPANIES) + len(LEVER_COMPANIES) + len(ASHBY_COMPANIES),
    }


@app.get("/api/cron")
def get_cron():
    result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    lines = [l for l in result.stdout.splitlines() if "job_agent" in l or "main.py" in l]
    return {
        "schedule": lines[0] if lines else None,
        "active": bool(lines),
    }


@app.post("/api/cron")
def set_cron(hour: int = 6, minute: int = 0):
    cmd = (
        f"{minute} {hour} * * * "
        f"cd {BASE} && {VENV_PYTHON} {MAIN_PY} >> /tmp/job_agent.log 2>&1"
    )
    # Remove old job_agent cron lines, add new one
    existing = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    lines = [l for l in existing.splitlines() if "job_agent" not in l and "main.py" not in l]
    lines.append(cmd)
    new_cron = "\n".join(lines) + "\n"
    subprocess.run(["crontab", "-"], input=new_cron, text=True)
    return {"schedule": cmd, "active": True}


@app.post("/api/run")
def run_agent(background_tasks: BackgroundTasks):
    global _agent_pid
    if _agent_running():
        return {"status": "already_running", "pid": _agent_pid}
    background_tasks.add_task(_launch_agent)
    return {"status": "started"}


@app.get("/api/status")
def agent_status():
    running = _agent_running()
    return {
        "running": running,
        "pid": _agent_pid if running else None,
    }


@app.get("/api/sessions")
def get_sessions():
    sys.path.insert(0, str(BASE))
    from session_setup import get_session_status
    return get_session_status()


@app.post("/api/sessions/setup/{portal}")
def setup_session(portal: str, background_tasks: BackgroundTasks):
    """Launch visible browser for one-time Google login."""
    background_tasks.add_task(_run_session_setup, portal)
    return {"status": "opening_browser", "portal": portal}


def _run_session_setup(portal: str):
    sys.path.insert(0, str(BASE))
    from session_setup import setup_portal_session
    setup_portal_session(portal)


@app.delete("/api/sessions/{portal}")
def clear_session(portal: str):
    sys.path.insert(0, str(BASE))
    from session_setup import PORTALS
    if portal in PORTALS:
        f = PORTALS[portal]["cookies_file"]
        if f.exists():
            f.unlink()
    return {"status": "cleared"}


@app.get("/api/credentials")
def get_credentials():
    sys.path.insert(0, str(BASE))
    from candidate_profile import PORTAL_CREDENTIALS
    # Return with passwords masked
    return {
        portal: {"email": creds.get("email", ""), "has_password": bool(creds.get("password", ""))}
        for portal, creds in PORTAL_CREDENTIALS.items()
    }


@app.post("/api/credentials")
async def save_credentials(request: Request):
    body = await request.json()
    creds_file = BASE / "candidate_profile.py"
    content = creds_file.read_text()

    for portal, data in body.items():
        if data.get("password"):
            old = f'"password": ""'
            new = f'"password": "{data["password"]}"'
            # Replace only for this portal section
            import re
            pattern = rf'("{portal}":\s*\{{[^}}]*)"password":\s*"[^"]*"'
            content = re.sub(
                rf'("{portal}"[^}}]*?"password":\s*")[^"]*(")',
                rf'\g<1>{data["password"]}\g<2>',
                content, flags=re.DOTALL
            )
    creds_file.write_text(content)
    return {"status": "saved"}


@app.get("/api/log")
def get_log(lines: int = 100):
    if not LOG_PATH.exists():
        return {"lines": []}
    text = LOG_PATH.read_text(errors="replace")
    tail = text.strip().splitlines()[-lines:]
    return {"lines": tail}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _read_csv() -> list[dict]:
    if not CSV_PATH.exists():
        return []
    try:
        with open(CSV_PATH, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def _last_run_time() -> str | None:
    if not LOG_PATH.exists():
        return None
    try:
        for line in reversed(LOG_PATH.read_text().splitlines()):
            if "Job Agent starting" in line:
                return line.split("INFO")[0].strip()
    except Exception:
        pass
    return None


def _agent_running() -> bool:
    global _agent_pid
    # Check the PID we launched
    if _agent_pid is not None:
        try:
            os.kill(_agent_pid, 0)
            return True
        except ProcessLookupError:
            _agent_pid = None

    # Also detect any main.py process started from outside the dashboard
    result = subprocess.run(
        ["pgrep", "-f", "main.py"],
        capture_output=True, text=True
    )
    if result.stdout.strip():
        try:
            _agent_pid = int(result.stdout.strip().splitlines()[0])
            return True
        except ValueError:
            pass
    return False


def _launch_agent():
    global _agent_pid
    LOG_PATH.write_text("")  # clear log
    proc = subprocess.Popen(
        [str(VENV_PYTHON), str(MAIN_PY)],
        stdout=open(LOG_PATH, "a"),
        stderr=subprocess.STDOUT,
        cwd=str(BASE),
    )
    _agent_pid = proc.pid
    proc.wait()


# ── Frontend ─────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index():
    return (BASE / "templates/index.html").read_text()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080, log_level="warning")
