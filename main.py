#!/usr/bin/env python3
"""
Autonomous Job Application Agent for Jai Chandra Kumar Devarajan.
Scrapes Greenhouse / Lever / Ashby, scores, and applies — no browser needed.
Target: 100 applications per hour.
Run: python3 main.py
Cron: 0 6 * * * cd /Users/rachithak/Desktop/job_agent && python3 main.py >> /tmp/job_agent.log 2>&1
"""

import logging
import sys
import json
import os
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ROOT))

from job_scraper import scrape_all_jobs
from scorer import score_job, pick_resume_variant
from applier import apply_to_job
from tracker import log_application, print_summary, upload_csv_to_drive
from candidate_profile import MIN_SCORE_TO_APPLY, PORTAL_CREDENTIALS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("/tmp/job_agent.log"),
    ]
)
log = logging.getLogger(__name__)

# Track applied URLs to avoid duplicates across runs
APPLIED_DB = Path(__file__).parent / "applied_jobs.json"


def load_applied() -> set:
    if APPLIED_DB.exists():
        return set(json.loads(APPLIED_DB.read_text()))
    return set()


def save_applied(applied: set):
    APPLIED_DB.write_text(json.dumps(list(applied)))


def run():
    log.info("=" * 60)
    log.info(f"Job Agent starting — {datetime.now():%Y-%m-%d %H:%M:%S}")
    log.info("=" * 60)

    already_applied = load_applied()
    applied_count = skipped = failed = errors = 0

    # 1. Scrape all jobs
    log.info("Scraping jobs from Greenhouse, Lever, Ashby...")
    jobs = scrape_all_jobs()
    log.info(f"Found {len(jobs)} relevant job postings")

    # Deduplicate same job title+company across multiple cities
    seen_title_co = {}
    deduped = []
    for job in jobs:
        key = f"{job.get('company','')}::{job.get('title','')}"
        if key not in seen_title_co:
            seen_title_co[key] = True
            deduped.append(job)
    jobs = deduped
    log.info(f"After dedup: {len(jobs)} unique jobs")

    # Location filter: only Bangalore/Bengaluru or Remote
    ALLOWED_LOC = ["bangalore", "bengaluru", "remote", "work from home", "wfh"]
    location_filtered = []
    for job in jobs:
        loc = job.get("location", "").lower()
        if any(kw in loc for kw in ALLOWED_LOC) or loc.strip() == "":
            location_filtered.append(job)
        else:
            log.debug(f"Skip (wrong city: {job['location']}): {job['company']} – {job['title']}")
            skipped += 1
    jobs = location_filtered
    log.info(f"After location filter (Bangalore/Remote only): {len(jobs)} jobs")

    # 2. Score and apply
    for job in jobs:
        url = job.get("url", "")
        if url in already_applied:
            log.debug(f"Skip (already applied): {job['company']} – {job['title']}")
            skipped += 1
            continue

        score = score_job(job["title"], job.get("description", ""), job.get("location", ""))
        job["match_score"] = score

        if score < MIN_SCORE_TO_APPLY:
            log.debug(f"Skip (score {score}): {job['company']} – {job['title']}")
            skipped += 1
            log_application(job, score, "skipped_low_score")
            continue

        resume_path = pick_resume_variant(job["title"], job.get("description", ""))
        log.info(f"Applying → {job['company']} | {job['title']} | score={score} | {job['location']}")

        result = apply_to_job(job, resume_path)
        status = result.get("status", "unknown")

        if status == "applied":
            applied_count += 1
            already_applied.add(url)
            log_application(job, score, "applied")
            log.info(f"  ✅ Applied successfully")
        elif status in ("failed", "error"):
            if status == "failed":
                failed += 1
            else:
                errors += 1
            log_application(job, score, status)
            log.warning(f"  ❌ {status}: {result.get('detail', '')[:80]}")
        else:
            skipped += 1
            log_application(job, score, status)

    # ── 3. Naukri ────────────────────────────────────────────────────────────
    naukri_creds = PORTAL_CREDENTIALS.get("naukri", {})
    if naukri_creds.get("password"):
        log.info("Starting Naukri applications...")
        try:
            from naukri_applier import run_naukri
            resume_path = pick_resume_variant("python backend", "python django fastapi")
            _, n_applied = run_naukri(
                email=naukri_creds["email"],
                password=naukri_creds["password"],
                resume_path=resume_path,
                already_applied=already_applied,
                log_fn=lambda job, score, status: log_application(job, score, status),
            )
            applied_count += n_applied
            log.info(f"Naukri: {n_applied} applied")
        except Exception as e:
            log.error(f"Naukri run failed: {e}")
    else:
        log.info("Naukri: skipped (no password set — add in dashboard Settings → Credentials)")

    def _cred_run(name, runner, *args):
        nonlocal applied_count
        creds = PORTAL_CREDENTIALS.get(name, {})
        if not creds.get("password"):
            log.info(f"{name.title()}: skipped (no password — add in Settings → Credentials)")
            return
        log.info(f"Starting {name.title()} applications...")
        try:
            _, n = runner(*args, already_applied=already_applied,
                          log_fn=lambda j, s, st: log_application(j, s, st))
            applied_count += n
            log.info(f"{name.title()}: {n} applied")
        except Exception as e:
            log.error(f"{name.title()} run failed: {e}")

    base_resume = pick_resume_variant("python backend", "python django fastapi")

    # ── 4. Wellfound ────────────────────────────────────────────────────────
    from wellfound_applier import run_wellfound
    wf_creds = PORTAL_CREDENTIALS.get("wellfound", {})
    if wf_creds.get("password"):
        _cred_run("wellfound", run_wellfound,
                  wf_creds["email"], wf_creds["password"], base_resume)
    else:
        log.info("Wellfound: skipped (no password)")

    # ── 5. LinkedIn Easy Apply ───────────────────────────────────────────────
    from linkedin_applier import run_linkedin, COOKIES_FILE as LI_COOKIES
    li_creds = PORTAL_CREDENTIALS.get("linkedin", {})
    if li_creds.get("password") or LI_COOKIES.exists():
        log.info("Starting LinkedIn Easy Apply...")
        try:
            _, n = run_linkedin(
                email=li_creds.get("email",""),
                password=li_creds.get("password",""),
                already_applied=already_applied,
                log_fn=lambda j, s, st: log_application(j, s, st),
            )
            applied_count += n
            log.info(f"LinkedIn: {n} applied")
        except Exception as e:
            log.error(f"LinkedIn run failed: {e}")
    else:
        log.info("LinkedIn: skipped (no password)")

    # ── 6. Indeed India ─────────────────────────────────────────────────────
    from indeed_applier import run_indeed
    in_creds = PORTAL_CREDENTIALS.get("indeed", {"email": "", "password": ""})
    log.info("Starting Indeed India scrape...")
    try:
        _, n = run_indeed(
            email=in_creds.get("email",""),
            password=in_creds.get("password",""),
            resume_path=base_resume,
            already_applied=already_applied,
            log_fn=lambda j, s, st: log_application(j, s, st),
        )
        applied_count += n
        log.info(f"Indeed: {n} applied")
    except Exception as e:
        log.error(f"Indeed run failed: {e}")

    # ── 7. Internshala ──────────────────────────────────────────────────────
    from internshala_applier import run_internshala
    is_creds = PORTAL_CREDENTIALS.get("internshala", {})
    if is_creds.get("password"):
        _cred_run("internshala", run_internshala,
                  is_creds["email"], is_creds["password"], base_resume)
    else:
        log.info("Internshala: skipped (no password)")

    # ── 8. Cutshort ─────────────────────────────────────────────────────────
    from cutshort_applier import run_cutshort
    cs_creds = PORTAL_CREDENTIALS.get("cutshort", {"email": "", "password": ""})
    if cs_creds.get("password"):
        _cred_run("cutshort", run_cutshort,
                  cs_creds["email"], cs_creds["password"], base_resume)
    else:
        log.info("Cutshort: skipped (no password)")

    # ── 9. Instahyre ────────────────────────────────────────────────────────
    from instahyre_applier import run_instahyre
    ih_creds = PORTAL_CREDENTIALS.get("instahyre", {"email": "", "password": ""})
    if ih_creds.get("password"):
        _cred_run("instahyre", run_instahyre,
                  ih_creds["email"], ih_creds["password"], base_resume)
    else:
        log.info("Instahyre: skipped (no password)")

    # ── 10. RemoteOK (no login needed) ──────────────────────────────────────
    log.info("Starting RemoteOK scrape...")
    try:
        from remoteok_applier import run_remoteok
        _, _ = run_remoteok(already_applied=already_applied,
                            log_fn=lambda j, s, st: log_application(j, s, st))
    except Exception as e:
        log.error(f"RemoteOK run failed: {e}")

    # ── 11. Y Combinator Work at a Startup ──────────────────────────────────
    log.info("Starting YC Work at a Startup...")
    try:
        from ycombinator_applier import run_yc
        _, n = run_yc(resume_path=base_resume, already_applied=already_applied,
                      log_fn=lambda j, s, st: log_application(j, s, st))
        applied_count += n
        log.info(f"YC: {n} applied")
    except Exception as e:
        log.error(f"YC run failed: {e}")

    save_applied(already_applied)

    # 5. Upload tracker CSV to Google Drive
    upload_csv_to_drive()

    # 6. Summary
    print_summary(applied_count, skipped, failed, errors)


if __name__ == "__main__":
    run()
