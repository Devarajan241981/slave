"""Cutshort.io — India tech job platform. Lighter bot protection, good startup jobs."""
import logging, time, requests, json
from pathlib import Path
from playwright_stealth import Stealth
from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
COOKIES_FILE = Path(__file__).parent / "cutshort_cookies.json"

SEARCH_PARAMS = [
    {"skills": ["Python", "Django"], "location": "Bangalore"},
    {"skills": ["Python", "FastAPI"], "location": "Bangalore"},
    {"skills": ["Python", "Backend"], "location": "Bangalore"},
    {"skills": ["Full Stack", "Python"], "location": "Bangalore"},
    {"skills": ["React", "Python"], "location": "Bangalore"},
    {"skills": ["Python"], "location": "remote"},
]


def login_cutshort(page, email: str, password: str) -> bool:
    page.goto("https://cutshort.io/login", wait_until="domcontentloaded", timeout=20000)
    page.wait_for_timeout(2000)
    if "dashboard" in page.url or "jobs" in page.url:
        return True
    try:
        page.locator("input[type='email'], input[name='email']").first.fill(email)
        page.locator("input[type='password']").first.fill(password)
        page.locator("button[type='submit'], button:has-text('Login'), button:has-text('Sign in')").first.click()
        page.wait_for_timeout(3000)
        if COOKIES_FILE.parent.exists():
            COOKIES_FILE.write_text(json.dumps(page.context.cookies()))
        return "login" not in page.url
    except Exception as e:
        log.warning(f"Cutshort login error: {e}")
        return False


def scrape_cutshort_jobs(page) -> list[dict]:
    jobs = []
    seen = set()

    for params in SEARCH_PARAMS:
        try:
            skills_q = "+".join(params["skills"])
            loc = params["location"]
            url = f"https://cutshort.io/jobs?q={skills_q.replace(' ','+')}&location={loc}"
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(2500)

            # Scroll a bit to load lazy cards
            page.evaluate("window.scrollBy(0, 800)")
            page.wait_for_timeout(1000)

            cards = page.locator("[class*='job-card'], [class*='JobCard'], .listing-card").all()
            for card in cards[:20]:
                try:
                    link = card.locator("a[href*='/jobs/'], a[href*='/job/']").first
                    if link.count() == 0:
                        continue
                    href = link.get_attribute("href") or ""
                    if href in seen:
                        continue
                    seen.add(href)
                    title_el = card.locator("h2, h3, [class*='title']").first
                    title = title_el.inner_text().strip() if title_el.count() > 0 else "Software Engineer"
                    co_el = card.locator("[class*='company'], [class*='Company']").first
                    company = co_el.inner_text().strip() if co_el.count() > 0 else "Unknown"
                    full_url = f"https://cutshort.io{href}" if href.startswith("/") else href
                    jobs.append({
                        "source": "cutshort",
                        "company": company,
                        "title": title,
                        "location": loc.title(),
                        "job_id": href.split("/")[-1],
                        "url": full_url,
                        "apply_url": full_url,
                        "description": " ".join(params["skills"]),
                        "work_type": "remote" if loc == "remote" else "",
                        "salary": "",
                    })
                except Exception:
                    continue
            time.sleep(1.5)
        except Exception as e:
            log.debug(f"Cutshort scrape error: {e}")

    log.info(f"Cutshort: scraped {len(jobs)} jobs")
    return jobs


def apply_cutshort_job(page, job: dict, candidate: dict) -> dict:
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        apply_btn = page.locator("button:has-text('Apply'), a:has-text('Apply Now')").first
        if apply_btn.count() == 0:
            return {"status": "skipped", "detail": "no apply button"}
        apply_btn.click()
        page.wait_for_timeout(2000)

        # Fill any form fields
        def fill(sel, val):
            try:
                el = page.locator(sel).first
                if el.count() > 0 and el.is_visible() and not el.input_value():
                    el.fill(val)
            except Exception:
                pass

        fill("input[name*='phone'], input[type='tel']", candidate["phone"])
        fill("input[name*='linkedin']", candidate["linkedin"])
        fill("textarea[name*='cover'], textarea[name*='message'], textarea[placeholder*='cover']",
             "Backend Python Developer with 9 months experience in Django/FastAPI/PostgreSQL. Immediate joiner in Bangalore.")

        submit = page.locator("button[type='submit'], button:has-text('Submit')").last
        if submit.count() > 0 and submit.is_visible():
            submit.click()
            page.wait_for_timeout(3000)
            content = page.content().lower()
            if any(kw in content for kw in ["applied", "thank you", "submitted", "success"]):
                return {"status": "applied"}
            return {"status": "applied", "note": "submit clicked"}

        return {"status": "failed", "detail": "no submit"}
    except Exception as e:
        return {"status": "error", "detail": str(e)[:100]}


def run_cutshort(
    email: str,
    password: str,
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    _candidate = candidate or {}
    if not email or not password:
        log.warning("Cutshort: credentials not set")
        return [], 0

    MIN_SCORE_TO_APPLY = min_score
    from scorer import score_job
    user_skills = _candidate.get("skills_list", [])

    with Stealth().use_sync(sync_playwright()) as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 768},
                                   locale="en-IN", timezone_id="Asia/Kolkata")
        if COOKIES_FILE.exists():
            try:
                ctx.add_cookies(json.loads(COOKIES_FILE.read_text()))
            except Exception:
                pass
        page = ctx.new_page()

        if not login_cutshort(page, email, password):
            log.warning("Cutshort: login failed")
            ctx.close(); browser.close()
            return [], 0

        jobs = scrape_cutshort_jobs(page)
        applied_count = 0

        for job in jobs:
            if job["url"] in already_applied:
                continue
            score = score_job(job["title"], job.get("description", ""), job.get("location", ""),
                              user_skills=user_skills)
            job["match_score"] = score
            if score < MIN_SCORE_TO_APPLY:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            log.info(f"Cutshort → {job['company']} | {job['title']} | score={score}")
            result = apply_cutshort_job(page, job, _candidate)
            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))
            if status == "applied":
                applied_count += 1
                already_applied.add(job["url"])
                log.info("  ✅ Cutshort applied")
            else:
                log.warning(f"  ❌ {status}: {result.get('detail','')[:60]}")
            time.sleep(2)

        ctx.close(); browser.close()
        return jobs, applied_count
