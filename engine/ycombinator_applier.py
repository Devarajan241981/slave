"""
Y Combinator Work at a Startup — public API, no login needed.
Top-tier YC startup jobs. Applies via the job's application URL.
"""
import logging, time, requests, re
from playwright_stealth import Stealth
from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0 JobAgent/1.0", "Accept": "application/json"}
API = "https://api.workatastartup.com/jobs?query={query}&hasEquity=false&remote=true&usRegionOnly=false"

QUERIES = ["python", "backend", "django", "fastapi", "full stack"]


def scrape_yc_jobs() -> list[dict]:
    jobs = []
    seen = set()

    for q in QUERIES:
        try:
            r = requests.get(
                f"https://api.workatastartup.com/jobs?query={q}&remote=true&usRegionOnly=false",
                headers=HEADERS, timeout=15
            )
            if r.status_code != 200:
                continue
            data = r.json()
            job_list = data if isinstance(data, list) else data.get("jobs", [])
            for item in job_list:
                job_url = item.get("url") or f"https://www.workatastartup.com/jobs/{item.get('id','')}"
                if job_url in seen:
                    continue
                seen.add(job_url)
                location = item.get("locationTag", "") or "Remote"
                jobs.append({
                    "source": "ycombinator",
                    "company": item.get("company", {}).get("name", "YC Startup") if isinstance(item.get("company"), dict) else str(item.get("company", "YC Startup")),
                    "title": item.get("title", ""),
                    "location": location,
                    "job_id": str(item.get("id", "")),
                    "url": job_url,
                    "apply_url": item.get("applicationUrl") or job_url,
                    "description": item.get("description", "")[:500],
                    "work_type": "remote",
                    "salary": item.get("compensation", ""),
                })
        except Exception as e:
            log.debug(f"YC API error for '{q}': {e}")
        time.sleep(0.3)

    log.info(f"YC Work at a Startup: scraped {len(jobs)} jobs")
    return jobs


def apply_yc_job(page, job: dict, candidate: dict, resume_path: str) -> dict:
    """Apply to a YC job — goes to their application URL."""
    try:
        apply_url = job.get("apply_url") or job["url"]
        page.goto(apply_url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        # YC's native apply form (workatastartup.com jobs)
        if "workatastartup.com" in page.url:
            apply_btn = page.locator("a:has-text('Apply'), button:has-text('Apply')").first
            if apply_btn.count() > 0:
                apply_btn.click()
                page.wait_for_timeout(2000)

            def fill(sel, val):
                try:
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible() and not el.input_value():
                        el.fill(val)
                except Exception:
                    pass

            fill("input[name*='name'], input[placeholder*='name']", f"{candidate['first_name']} {candidate['last_name']}")
            fill("input[type='email']", candidate["email"])
            fill("input[type='tel'], input[name*='phone']", candidate["phone"])
            fill("input[name*='linkedin']", candidate["linkedin"])
            fill("input[name*='github']", candidate["github"])
            # Build dynamic cover letter from candidate dict
            cname = f"{candidate.get('first_name','')} {candidate.get('last_name','')}".strip() or "I"
            ctitle = candidate.get("current_title", "Software Developer")
            cloc   = candidate.get("location", "Bangalore, India")
            cnote  = candidate.get("notice_period", "Immediate")
            _cover = (
                f"Hi, I'm {cname}, a {ctitle} based in {cloc}. "
                f"I'm excited to build at a YC startup and am a {cnote.lower()} joiner."
            )
            # Try LLM-generated cover if available
            try:
                from llm_tailor import get_cover_letter, is_configured
                if is_configured(candidate):
                    _llm_cover = get_cover_letter(candidate, job)
                    if _llm_cover:
                        _cover = _llm_cover
            except Exception:
                pass
            fill("textarea[name*='why'], textarea[name*='cover'], textarea[placeholder*='Why']", _cover)

            file_input = page.locator("input[type='file']").first
            if file_input.count() > 0:
                file_input.set_input_files(resume_path)
                page.wait_for_timeout(1000)

            submit = page.locator("button[type='submit'], button:has-text('Submit')").last
            if submit.count() > 0 and submit.is_visible():
                submit.click()
                page.wait_for_timeout(3000)
                if any(kw in page.content().lower() for kw in ["submitted", "thank you", "success", "applied"]):
                    return {"status": "applied"}
                return {"status": "applied", "note": "submit clicked"}

        # External company URL — log as queued
        return {"status": "queued_external", "detail": f"external: {page.url[:60]}"}

    except Exception as e:
        return {"status": "error", "detail": str(e)[:100]}


def run_yc(
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    _candidate = candidate or {}
    from scorer import score_job
    user_skills = _candidate.get("skills_list", [])

    jobs = scrape_yc_jobs()
    if not jobs:
        return [], 0

    with Stealth().use_sync(sync_playwright()) as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1366, "height": 768}, locale="en-IN", timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        applied_count = 0

        for job in jobs:
            if job["url"] in already_applied:
                continue
            score = score_job(job["title"], job.get("description", ""), job.get("location", ""),
                              user_skills=user_skills,
                              target_roles=_candidate.get("target_roles") or None,
                              experience_level=_candidate.get("experience_level", "junior"))
            job["match_score"] = score
            if score < min_score:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            log.info(f"YC → {job['company']} | {job['title']} | score={score}")
            result = apply_yc_job(page, job, _candidate, resume_path)
            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))
            if status == "applied":
                applied_count += 1
                already_applied.add(job["url"])
                log.info("  ✅ YC applied")
            elif "queued" in status:
                already_applied.add(job["url"])
            else:
                log.warning(f"  ❌ {status}: {result.get('detail','')[:60]}")
            time.sleep(2)

        ctx.close(); browser.close()
        return jobs, applied_count
