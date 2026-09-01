#!/usr/bin/env python3
"""
JobBR CLI
Usage:
  jobbr login --key jbr_xxxxx [--host http://localhost:8080]
  jobbr run
  jobbr status
  jobbr applications [--limit 20]
  jobbr resume upload path/to/cv.pdf [--label "AI-focused"]
"""

import argparse
import json
import os
import sys
from pathlib import Path

CONFIG_FILE = Path.home() / ".jobbr" / "config.json"


# ── Config helpers ────────────────────────────────────────────────────────────

def load_config() -> dict:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {}


def save_config(cfg: dict):
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))


def get_host(cfg: dict) -> str:
    return cfg.get("host", "http://localhost:8080")


def get_headers(cfg: dict) -> dict:
    key = cfg.get("api_key", "")
    if not key:
        print("❌ Not logged in. Run: jobbr login --key jbr_...")
        sys.exit(1)
    return {"X-API-Key": key}


# ── Commands ──────────────────────────────────────────────────────────────────

def cmd_login(args):
    import urllib.request
    cfg = load_config()
    cfg["api_key"] = args.key
    cfg["host"] = args.host or cfg.get("host", "http://localhost:8080")
    # Verify the key works
    req = urllib.request.Request(
        f"{cfg['host']}/api/auth/me",
        headers={"Authorization": f"Bearer {args.key}"},
    )
    try:
        with urllib.request.urlopen(req) as r:
            me = json.loads(r.read())
        save_config(cfg)
        print(f"✅ Logged in as {me['email']} → config saved at {CONFIG_FILE}")
    except Exception as e:
        print(f"❌ Login failed: {e}")
        sys.exit(1)


def cmd_run(args):
    import urllib.request
    cfg = load_config()
    host = get_host(cfg)
    key = cfg.get("api_key", "")
    if not key:
        print("❌ Not logged in. Run: jobbr login --key jbr_..."); sys.exit(1)
    req = urllib.request.Request(
        f"{host}/api/agent/run",
        data=b"",
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Length": "0"},
    )
    try:
        with urllib.request.urlopen(req) as r:
            data = json.loads(r.read())
        if data.get("status") == "already_running":
            print("⚠️  Agent is already running.")
        else:
            print(f"🚀 Agent started! Run ID: {data.get('run_id')} — check status with: jobbr status")
    except Exception as e:
        print(f"❌ Failed to start: {e}"); sys.exit(1)


def cmd_status(args):
    import urllib.request
    cfg = load_config()
    host = get_host(cfg)
    key = cfg.get("api_key", "")
    if not key:
        print("❌ Not logged in."); sys.exit(1)
    req = urllib.request.Request(
        f"{host}/api/agent/status",
        headers={"Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req) as r:
        data = json.loads(r.read())
    print("🟢 Running" if data.get("running") else "⚪ Idle")

    # Show last run
    req2 = urllib.request.Request(
        f"{host}/api/agent/runs",
        headers={"Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req2) as r:
        runs = json.loads(r.read())
    if runs:
        latest = runs[0]
        print(f"\nLast run #{latest['id']} — {latest['status']}")
        print(f"  Applied : {latest['applied']}")
        print(f"  Skipped : {latest['skipped']}")
        print(f"  Failed  : {latest['failed']}")
        print(f"  Started : {latest['started_at']}")


def cmd_applications(args):
    import urllib.request
    cfg = load_config()
    host = get_host(cfg)
    key = cfg.get("api_key", "")
    if not key:
        print("❌ Not logged in."); sys.exit(1)
    limit = args.limit or 20
    req = urllib.request.Request(
        f"{host}/api/applications?limit={limit}&status=applied",
        headers={"Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req) as r:
        apps = json.loads(r.read())
    if not apps:
        print("No applications yet."); return
    print(f"\n{'Company':<25} {'Role':<30} {'Score':>5}  {'Status':<10}  Applied")
    print("─" * 85)
    for a in apps:
        print(f"{a['company'][:24]:<25} {a['role'][:29]:<30} {a['score']:>5.0f}  {a['status']:<10}  {a['applied_at'][:16]}")


def cmd_resume_upload(args):
    import urllib.request
    import mimetypes
    cfg = load_config()
    host = get_host(cfg)
    key = cfg.get("api_key", "")
    if not key:
        print("❌ Not logged in."); sys.exit(1)
    path = Path(args.file)
    if not path.exists():
        print(f"❌ File not found: {path}"); sys.exit(1)

    boundary = "----JobBRBoundary"
    label = args.label or "Default"

    def field(name, value):
        return (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n").encode()

    body = field("label", label) + field("set_default", "false")
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
             f"Content-Type: application/pdf\r\n\r\n").encode()
    body += path.read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        f"{host}/api/resumes",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    try:
        with urllib.request.urlopen(req) as r:
            data = json.loads(r.read())
        print(f"✅ Resume uploaded: {data.get('filename')} (ID: {data.get('id')})")
    except Exception as e:
        print(f"❌ Upload failed: {e}"); sys.exit(1)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(prog="jobbr", description="JobBR — Autonomous Job Agent CLI")
    sub = parser.add_subparsers(dest="command")

    # login
    p_login = sub.add_parser("login", help="Authenticate with your API key")
    p_login.add_argument("--key", required=True, help="API key from the dashboard")
    p_login.add_argument("--host", default=None, help="Server URL (default: http://localhost:8080)")

    # run
    sub.add_parser("run", help="Trigger an agent run")

    # status
    sub.add_parser("status", help="Show agent + last run status")

    # applications
    p_apps = sub.add_parser("applications", help="List recent applications")
    p_apps.add_argument("--limit", type=int, default=20, help="Number of records")

    # resume
    p_resume = sub.add_parser("resume", help="Manage resumes")
    res_sub = p_resume.add_subparsers(dest="resume_cmd")
    p_upload = res_sub.add_parser("upload", help="Upload a resume PDF")
    p_upload.add_argument("file", help="Path to PDF file")
    p_upload.add_argument("--label", default="Default", help="Label for this resume")

    args = parser.parse_args()

    if args.command == "login":         cmd_login(args)
    elif args.command == "run":         cmd_run(args)
    elif args.command == "status":      cmd_status(args)
    elif args.command == "applications": cmd_applications(args)
    elif args.command == "resume":
        if args.resume_cmd == "upload": cmd_resume_upload(args)
        else: p_resume.print_help()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
