import json
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor as _TPE
from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from saas.core.database import get_db, SessionLocal
from saas.core.security import decrypt
from saas.models.tables import User, AgentRun, Application, PortalCredential, Resume
from saas.routers.auth import get_current_user

router = APIRouter(prefix="/api/agent", tags=["agent"])

# user_id → running Thread
_running: dict[int, threading.Thread] = {}
# user_id → stop event
_stop_flags: dict[int, threading.Event] = {}


@router.post("/run")
def trigger_run(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.id in _running and _running[user.id].is_alive():
        return {"status": "already_running"}

    run = AgentRun(user_id=user.id)
    db.add(run)
    db.commit()
    db.refresh(run)

    stop_event = threading.Event()
    _stop_flags[user.id] = stop_event
    t = threading.Thread(target=_run_agent, args=(user.id, run.id, stop_event), daemon=True)
    _running[user.id] = t
    t.start()
    return {"status": "started", "run_id": run.id}


@router.post("/stop")
def stop_run(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    flag = _stop_flags.get(user.id)
    if flag:
        flag.set()
    # Mark any running runs as stopped
    db.query(AgentRun).filter(
        AgentRun.user_id == user.id,
        AgentRun.status == "running",
    ).update({"status": "stopped", "finished_at": datetime.utcnow()})
    db.commit()
    return {"status": "stop_requested"}


@router.get("/status")
def agent_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    running = user.id in _running and _running[user.id].is_alive()
    if not running:
        # Fix stale "running" rows left from a crashed/restarted process
        db.query(AgentRun).filter(
            AgentRun.user_id == user.id,
            AgentRun.status == "running",
        ).update({"status": "interrupted", "finished_at": datetime.utcnow()})
        db.commit()
    return {"running": running}


@router.get("/runs")
def get_runs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.user_id == user.id)
        .order_by(AgentRun.started_at.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": r.id,
            "status": r.status,
            "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "applied": r.applied_count,
            "skipped": r.skipped_count,
            "failed": r.failed_count,
        }
        for r in runs
    ]


@router.get("/log/{run_id}")
def get_log(
    run_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    run = db.query(AgentRun).filter(AgentRun.id == run_id, AgentRun.user_id == user.id).first()
    if not run:
        return {"lines": []}
    return {"lines": (run.log_text or "").splitlines()[-300:]}


# ── Background runner ─────────────────────────────────────────────────────────

def _in_thread(fn, *args, **kwargs):
    """Run fn in a dedicated thread so each Playwright sync call gets a clean event loop.
    Playwright sync API errors when it detects a running asyncio loop in the calling thread;
    previous playwright instances can leave the loop in a dirty state. A fresh thread avoids this."""
    with _TPE(max_workers=1, thread_name_prefix="pw") as ex:
        return ex.submit(fn, *args, **kwargs).result(timeout=600)


def _run_agent(user_id: int, run_id: int, stop_event: threading.Event = None):
    db = SessionLocal()
    log_lines: list[str] = []

    def log(msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        log_lines.append(f"[{ts}] {msg}")
        _flush_log(db, run_id, log_lines)  # flush every line so UI sees live progress

    def log_app(job: dict, score: int, status: str, detail: str = ""):
        app = Application(
            user_id=user_id,
            run_id=run_id,
            company=job.get("company", ""),
            role=job.get("title", ""),
            location=job.get("location", ""),
            work_type=job.get("work_type", ""),
            salary=job.get("salary", ""),
            match_score=score,
            status=status,
            source=job.get("source", "").upper(),
            source_url=job.get("url", ""),
        )
        try:
            app.detail = detail[:300] if detail else ""
        except Exception:
            pass
        db.add(app)
        db.commit()

    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return

        # ── Resolve user's default resume ──────────────────────────────────
        resumes = db.query(Resume).filter(Resume.user_id == user_id).all()
        default_resume = next((r for r in resumes if r.is_default), resumes[0] if resumes else None)
        resume_path = default_resume.file_path if default_resume else ""
        from pathlib import Path as _Path
        if not resume_path:
            log("⚠️  No resume on file — upload one in Profile tab for best results")
        elif not _Path(resume_path).exists():
            log(f"⚠️  Resume file missing on disk: {resume_path} — re-upload in Profile tab")
            resume_path = ""
        else:
            log(f"Resume: {_Path(resume_path).name}")

        min_score = user.min_score or 20
        target_locs = json.loads(user.target_locations or "[]")
        allowed_loc = [l.lower() for l in target_locs] if target_locs else [
            "bangalore", "bengaluru", "remote", "work from home", "india",
        ]
        target_roles      = json.loads(user.target_roles or "[]")
        exclude_keywords  = [k.lower() for k in json.loads(user.exclude_keywords or "[]")]
        blacklist_cos     = {c.lower() for c in json.loads(user.blacklist_companies or "[]")}
        work_type_prefs   = json.loads(user.work_type_pref or "[]")  # ["remote","hybrid","onsite"]
        experience_level  = getattr(user, "experience_level", "junior") or "junior"

        # ── LLM config ────────────────────────────────────────────────────
        llm_key = ""
        if getattr(user, "llm_key_enc", ""):
            try:
                llm_key = decrypt(user.llm_key_enc)
            except Exception:
                pass

        # ── Portal credentials from DB ─────────────────────────────────────
        creds_list = db.query(PortalCredential).filter(PortalCredential.user_id == user_id).all()
        portal_creds = {
            c.portal: {
                "email": c.email,
                "password": decrypt(c.password_enc) if c.password_enc else "",
            }
            for c in creds_list
        }

        # ── Make sure engine modules are on path ───────────────────────────
        root = Path(__file__).parent.parent.parent
        engine = str(root / "engine")
        if engine not in sys.path:
            sys.path.insert(0, engine)
        root_str = str(root)
        if root_str not in sys.path:
            sys.path.insert(0, root_str)

        # ── Build candidate profile dict from DB user ──────────────────────
        import json as _json
        skills_primary = _json.loads(getattr(user, "skills_primary", "[]") or "[]")
        # years_experience like "2-4" → extract first number for numeric fields
        yoe_str = getattr(user, "years_experience", "1") or "1"
        yoe_raw = yoe_str.split("-")[0].replace("+", "").strip() or "1"

        candidate_profile = {
            "first_name":     user.first_name or "",
            "last_name":      user.last_name or "",
            "email":          user.email or "",
            "phone":          user.phone or "",
            "linkedin":       user.linkedin or "",
            "github":         user.github or "",
            "portfolio":      user.portfolio or "",
            "location":       user.location or "Bangalore, India",
            "notice_period":  user.notice_period or "Immediate",
            "current_title":  getattr(user, "current_title", "") or "",
            "years_experience": yoe_str,
            "years_raw":      yoe_raw,
            "current_ctc":    getattr(user, "current_ctc", "") or "",
            "expected_ctc":   getattr(user, "expected_ctc", "") or "",
            "bio":            getattr(user, "bio", "") or "",
            "degree":         getattr(user, "degree", "") or "",
            "major":          getattr(user, "major", "") or "",
            "college":        getattr(user, "college", "") or "",
            "graduation_year":getattr(user, "graduation_year", "") or "",
            "skills_csv":     ", ".join(skills_primary) if skills_primary else "",
            "skills_list":    skills_primary,  # list form for dynamic scorer
            "skills_primary": skills_primary,  # alias used by linkedin/naukri cover letter
            "current_company":"",
            "target_roles":   target_roles,
            "work_type_pref": ", ".join(work_type_prefs) if work_type_prefs else "Open to remote or hybrid",
            "experience_level": experience_level,
            # LLM tailoring config
            "llm_provider":   getattr(user, "llm_provider", "") or "",
            "llm_key":        llm_key,
            "ollama_url":     getattr(user, "ollama_url", "http://localhost:11434") or "http://localhost:11434",
            "ollama_model":   getattr(user, "ollama_model", "llama3") or "llama3",
            "resume_pdf":     resume_path,
        }

        import time as _time, random as _random

        # ── Already applied (this user's history) ─────────────────────────
        applied_urls: set[str] = set(
            a.source_url
            for a in db.query(Application)
            .filter(Application.user_id == user_id, Application.status == "applied")
            .all()
        )

        applied_count = skipped = failed = errors = 0
        daily_limit = getattr(user, "daily_limit", 100) or 100

        # ── 1. Greenhouse / Lever / Ashby — NO LOGIN, apply directly ─────────
        # Runs FIRST so applications are made even if user stops the run early.
        log("Scraping jobs from Greenhouse, Lever, Ashby company boards...")
        from job_scraper import scrape_all_jobs
        from scorer import score_job, pick_resume_variant
        from applier import apply_to_job, set_candidate
        set_candidate(candidate_profile)

        gla_raw = scrape_all_jobs()
        log(f"Found {len(gla_raw)} job postings")

        seen_gla: dict[str, bool] = {}
        gla_deduped = []
        for job in gla_raw:
            key = f"{job.get('company','')}::{job.get('title','')}"
            if key not in seen_gla:
                seen_gla[key] = True
                gla_deduped.append(job)
        gla_jobs = [
            j for j in gla_deduped
            if any(kw in j.get("location", "").lower() for kw in allowed_loc)
            or j.get("location", "").strip() == ""
        ]
        log(f"After dedup + location filter: {len(gla_jobs)} jobs")

        company_captcha_hits: dict = {}
        CAPTCHA_COMPANY_LIMIT = 2

        for job in gla_jobs:
            if stop_event and stop_event.is_set():
                log("Agent stopped by user request")
                break
            if applied_count >= daily_limit:
                log(f"Daily limit of {daily_limit} reached — stopping")
                break

            url = job.get("url", "")
            if url in applied_urls:
                skipped += 1
                continue

            company = job.get("company", "")
            if company_captcha_hits.get(company, 0) >= CAPTCHA_COMPANY_LIMIT:
                skipped += 1
                continue

            # Blacklist check (case-insensitive)
            if blacklist_cos and company.lower() in blacklist_cos:
                skipped += 1
                log_app(job, 0, "skipped", "blacklisted company")
                continue

            # Exclude-keyword check (title or description)
            if exclude_keywords:
                job_text = (job.get("title", "") + " " + job.get("description", "")).lower()
                if any(kw in job_text for kw in exclude_keywords):
                    skipped += 1
                    log_app(job, 0, "skipped", "excluded keyword match")
                    continue

            score = score_job(
                job["title"], job.get("description", ""), job.get("location", ""),
                user_skills=candidate_profile.get("skills_list", []),
                target_roles=target_roles or None,
                experience_level=experience_level,
            )
            job["match_score"] = score

            if score < min_score:
                skipped += 1
                log_app(job, score, "skipped_low_score", f"Score {score} < threshold {min_score}")
                continue

            resumes_list = [{"label": r.label, "file_path": r.file_path, "is_default": r.is_default} for r in resumes]
            r_path = resume_path or pick_resume_variant(job["title"], job.get("description", ""), resumes_list) or ""

            # Tailor resume PDF to JD when match is weak and LLM is configured
            if r_path:
                try:
                    from resume_tailor import tailor_resume_for_job
                    tailored = tailor_resume_for_job(
                        candidate_profile, job, r_path,
                        user_skills=candidate_profile.get("skills_list", []),
                        cache_dir=str(Path(resume_path).parent / "tailored_cache") if resume_path else None,
                    )
                    if tailored != r_path:
                        log(f"  📝 Tailored resume for {job['title']} @ {job['company']}")
                        r_path = tailored
                except Exception as _te:
                    log(f"  ⚠️  Resume tailor error: {str(_te)[:80]}")

            log(f"Applying → {job['company']} | {job['title']} | score={score}")

            result = _in_thread(apply_to_job, job, r_path, candidate=candidate_profile)
            status = result.get("status", "unknown")
            elapsed = result.get("elapsed_sec", 0)
            detail  = result.get("detail", "")
            note    = result.get("note", "")

            if status == "applied":
                applied_count += 1
                applied_urls.add(url)
                log_app(job, score, "applied", note or "")
                log(f"  ✅ Applied ({elapsed}s){' — '+note if note else ''}")
                company_captcha_hits[company] = 0
                _time.sleep(_random.uniform(3, 6))
            elif status == "skipped":
                skipped += 1
                log_app(job, score, "skipped", detail)
                log(f"  ⏭  Skipped ({elapsed}s): {detail[:120]}")
                if "captcha" in detail.lower() or "bot" in detail.lower():
                    company_captcha_hits[company] = company_captcha_hits.get(company, 0) + 1
                    if company_captcha_hits[company] >= CAPTCHA_COMPANY_LIMIT:
                        log(f"  🚫 {company}: captcha limit hit — skipping remaining")
                _time.sleep(_random.uniform(2, 4))
            elif status in ("failed", "error"):
                failed += 1 if status == "failed" else 0
                errors += 1 if status == "error" else 0
                log_app(job, score, status, detail)
                log(f"  ❌ {status} ({elapsed}s): {detail[:120]}")
                _time.sleep(_random.uniform(2, 4))
            else:
                skipped += 1
                log_app(job, score, status, detail)

        # ── 2. Login-based portals (run after Greenhouse to not delay apply loop) ──
        li = portal_creds.get("linkedin", {})
        li_email    = li.get("email", "")
        li_password = li.get("password", "")
        if li_email and li_password:
            log(f"Running LinkedIn Easy Apply (email: {li_email})...")
            try:
                from linkedin_applier import run_linkedin
                _, n = _in_thread(run_linkedin,
                    email=li_email, password=li_password,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"LinkedIn: {n} applied")
            except Exception as e:
                log(f"LinkedIn error: {e}")
        else:
            log("LinkedIn: no credentials in Portals tab — skipping (add email+password to enable)")

        nk = portal_creds.get("naukri", {})
        if nk.get("password"):
            log("Running Naukri...")
            try:
                from naukri_applier import run_naukri
                _, n = _in_thread(run_naukri,
                    email=nk["email"], password=nk["password"],
                    resume_path=resume_path,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"Naukri: {n} applied")
            except Exception as e:
                log(f"Naukri error: {e}")
        else:
            log("Naukri: no credentials — add them in Portals to enable")

        ind = portal_creds.get("indeed", {})
        _indeed_cookies = Path(engine) / "indeed_cookies.json"
        # cookies older than 3 days are treated as expired (don't trigger a login-wall run)
        _indeed_fresh = _indeed_cookies.exists() and (time.time() - _indeed_cookies.stat().st_mtime) < 3 * 86400
        if ind.get("password") or _indeed_fresh:
            log("Running Indeed...")
            try:
                from indeed_applier import run_indeed
                _, n = _in_thread(run_indeed,
                    email=ind.get("email", ""), password=ind.get("password", ""),
                    resume_path=resume_path,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"Indeed: {n} applied")
            except Exception as e:
                log(f"Indeed error: {e}")
        else:
            log("Indeed: credentials/session expired — add email+password in Portals tab to enable")

        ins = portal_creds.get("internshala", {})
        if ins.get("password"):
            log("Running Internshala...")
            try:
                from internshala_applier import run_internshala
                _, n = _in_thread(run_internshala,
                    email=ins["email"], password=ins["password"],
                    resume_path=resume_path,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"Internshala: {n} applied")
            except Exception as e:
                log(f"Internshala error: {e}")

        cs = portal_creds.get("cutshort", {})
        if cs.get("password"):
            log("Running CutShort...")
            try:
                from cutshort_applier import run_cutshort
                _, n = run_cutshort(
                    email=cs["email"], password=cs["password"],
                    resume_path=resume_path,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"CutShort: {n} applied")
            except Exception as e:
                log(f"CutShort error: {e}")

        ih = portal_creds.get("instahyre", {})
        if ih.get("password"):
            log("Running Instahyre...")
            try:
                from instahyre_applier import run_instahyre
                _, n = _in_thread(run_instahyre,
                    email=ih["email"], password=ih["password"],
                    resume_path=resume_path,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"Instahyre: {n} applied")
            except Exception as e:
                log(f"Instahyre error: {e}")

        wf = portal_creds.get("wellfound", {})
        if wf.get("password"):
            log("Running Wellfound...")
            try:
                from wellfound_applier import run_wellfound
                _, n = _in_thread(run_wellfound,
                    email=wf["email"], password=wf["password"],
                    resume_path=resume_path,
                    already_applied=applied_urls, log_fn=log_app,
                    candidate=candidate_profile, min_score=min_score,
                )
                applied_count += n
                log(f"Wellfound: {n} applied")
            except Exception as e:
                log(f"Wellfound error: {e}")

        # RemoteOK and YC don't need credentials
        try:
            from remoteok_applier import run_remoteok
            log("Running RemoteOK...")
            rok_candidates, _ = _in_thread(run_remoteok,
                already_applied=applied_urls, log_fn=log_app,
                candidate=candidate_profile, min_score=min_score,
            )
            rok_applied = 0
            for rok_job in rok_candidates:
                if stop_event and stop_event.is_set():
                    break
                if applied_count >= daily_limit:
                    break
                apply_url = rok_job.get("apply_url", "") or rok_job.get("url", "")
                score = rok_job.get("match_score", 0)
                # Route to the right ATS applier if we recognise the platform
                if "greenhouse.io" in apply_url:
                    rok_job["url"] = apply_url
                    rok_job["source"] = "greenhouse"
                elif "lever.co" in apply_url:
                    rok_job["url"] = apply_url
                    rok_job["source"] = "lever"
                elif "ashbyhq.com" in apply_url or "ashby.com" in apply_url:
                    rok_job["url"] = apply_url
                    rok_job["source"] = "ashby"
                else:
                    # External link we can't fill programmatically
                    log_app(rok_job, score, "queued_remoteok", "External apply link — manual action needed")
                    continue
                log(f"RemoteOK → {rok_job['company']} | {rok_job['title']} | score={score}")
                result = _in_thread(apply_to_job, rok_job, resume_path or "", candidate=candidate_profile)
                status = result.get("status", "unknown")
                detail = result.get("detail", "")
                log_app(rok_job, score, status, detail)
                if status == "applied":
                    rok_applied += 1
                    applied_count += 1
                    applied_urls.add(apply_url)
                    log(f"  ✅ Applied: {rok_job['company']} — {rok_job['title']}")
                else:
                    log(f"  ❌ {status}: {detail[:80]}")
                _time.sleep(_random.uniform(2, 4))
            log(f"RemoteOK: {rok_applied} applied from {len(rok_candidates)} matched")
        except Exception as e:
            log(f"RemoteOK error: {e}")

        try:
            from ycombinator_applier import run_yc
            log("Running Y Combinator jobs...")
            _, n = _in_thread(run_yc,
                resume_path=resume_path, already_applied=applied_urls, log_fn=log_app,
                candidate=candidate_profile, min_score=min_score,
            )
            applied_count += n
            log(f"YC: {n} applied")
        except Exception as e:
            log(f"YC error: {e}")

        log(f"Run complete — Applied: {applied_count} | Skipped: {skipped} | Failed: {failed+errors}")

        # ── Finalise run record ────────────────────────────────────────────
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
        if run:
            run.applied_count = applied_count
            run.skipped_count = skipped
            run.failed_count = failed
            run.error_count = errors
            run.status = "done"
            run.finished_at = datetime.utcnow()
            run.log_text = "\n".join(log_lines)
            db.commit()

    except Exception as exc:
        log(f"Fatal error: {exc}")
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
        if run:
            run.status = "failed"
            run.finished_at = datetime.utcnow()
            run.log_text = "\n".join(log_lines)
            db.commit()
    finally:
        db.close()


def _flush_log(db, run_id: int, lines: list[str]):
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if run:
        run.log_text = "\n".join(lines)
        db.commit()
