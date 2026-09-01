"""
Internshala — scrape + apply.
Best for 0-2 year experience roles and internships in India.
Creates account if needed.
"""
import logging, time, requests, re
from playwright_stealth import Stealth
from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
_CURRENT_CANDIDATE_IS: dict = {}


def _dynamic_cover_internshala(job: dict) -> str:
    try:
        from llm_tailor import get_cover_letter, is_configured
        if _CURRENT_CANDIDATE_IS and is_configured(_CURRENT_CANDIDATE_IS):
            cl = get_cover_letter(_CURRENT_CANDIDATE_IS, job)
            if cl:
                return cl
    except Exception:
        pass
    name = f"{_CURRENT_CANDIDATE_IS.get('first_name', '')} {_CURRENT_CANDIDATE_IS.get('last_name', '')}".strip() or "I"
    title = _CURRENT_CANDIDATE_IS.get("current_title", "Software Engineer")
    skills = _CURRENT_CANDIDATE_IS.get("skills_csv", "Python, Django, FastAPI")
    loc = _CURRENT_CANDIDATE_IS.get("location", "Bangalore, India")
    notice = _CURRENT_CANDIDATE_IS.get("notice_period", "Immediate")
    co = job.get("company", "your company")
    return (
        f"I'm {name}, a {title} with experience in {skills}. "
        f"I am a {notice.lower()} joiner based in {loc}. "
        f"I'm excited to contribute to {co} and would love to discuss further."
    )

SEARCH_URLS = [
    "https://internshala.com/jobs/python-developer-jobs-in-bangalore/",
    "https://internshala.com/jobs/backend-developer-jobs-in-bangalore/",
    "https://internshala.com/jobs/full-stack-developer-jobs-in-bangalore/",
    "https://internshala.com/jobs/django-developer-jobs/",
    "https://internshala.com/jobs/software-engineer-jobs-in-bangalore/",
    "https://internshala.com/jobs/python-developer-jobs/work-from-home/",
    "https://internshala.com/internships/python-internship/",
    "https://internshala.com/internships/backend-development-internship-in-bangalore/",
    "https://internshala.com/internships/software-development-internship-in-bangalore/",
]


def scrape_internshala_jobs(page) -> list[dict]:
    jobs = []
    seen = set()

    for url in SEARCH_URLS:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(2000)

            cards = page.locator(".internship_meta, .individual_internship, #internship_list .internship_list_container_coding").all()
            if not cards:
                cards = page.locator("[class*='internship'], [id*='internship_']").all()

            for card in cards[:20]:
                try:
                    link = card.locator("a.job-title-href, a[class*='title'], h3 a").first
                    if link.count() == 0:
                        continue
                    title = link.inner_text().strip()
                    href = link.get_attribute("href") or ""
                    if not href or href in seen:
                        continue
                    seen.add(href)
                    full_url = f"https://internshala.com{href}" if href.startswith("/") else href

                    company_el = card.locator(".company_name a, [class*='company']").first
                    company = company_el.inner_text().strip() if company_el.count() > 0 else "Unknown"

                    loc_el = card.locator(".location_names, [class*='location']").first
                    location = loc_el.inner_text().strip() if loc_el.count() > 0 else "Bangalore"

                    jobs.append({
                        "source": "internshala",
                        "company": company,
                        "title": title,
                        "location": location,
                        "job_id": href.split("/")[-2] if "/" in href else href,
                        "url": full_url,
                        "apply_url": full_url,
                        "description": "",
                        "work_type": "remote" if "work-from-home" in url else "",
                        "salary": "",
                    })
                except Exception:
                    continue
            time.sleep(1.5)
        except Exception as e:
            log.debug(f"Internshala scrape error: {e}")

    log.info(f"Internshala: scraped {len(jobs)} jobs/internships")
    return jobs


def login_or_register(page, email: str, password: str, candidate: dict) -> bool:
    page.goto("https://internshala.com/student/login", wait_until="domcontentloaded", timeout=15000)
    page.wait_for_timeout(1500)

    # Try login first
    try:
        page.locator("#email").fill(email)
        page.locator("#password").fill(password)
        page.locator("#login_submit").click()
        page.wait_for_timeout(3000)
        if "dashboard" in page.url or "student" in page.url:
            log.info("Internshala: logged in")
            return True
    except Exception:
        pass

    # Try registration
    try:
        page.goto("https://internshala.com/student/register", wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(1500)
        page.locator("#full_name").fill(f"{candidate['first_name']} {candidate['last_name']}")
        page.locator("#email").fill(email)
        page.locator("#password").fill(password)
        page.locator("#register_submit, button[type='submit']").first.click()
        page.wait_for_timeout(3000)
        return "dashboard" in page.url or "student" in page.url
    except Exception as e:
        log.warning(f"Internshala register error: {e}")
        return False


def apply_internshala_job(page, job: dict, candidate: dict) -> dict:
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        apply_btn = page.locator("button:has-text('Apply Now'), a:has-text('Apply Now'), #apply_now_btn").first
        if apply_btn.count() == 0:
            return {"status": "skipped", "detail": "no apply button"}

        apply_btn.click()
        page.wait_for_timeout(2000)

        # Fill cover letter if asked
        cover = page.locator("textarea[placeholder*='cover'], textarea[placeholder*='Why should'], #cover_letter_text").first
        if cover.count() > 0:
            cover.fill(_dynamic_cover_internshala(job))

        # Fill availability
        avail = page.locator("input[name*='availability'], input[placeholder*='available']").first
        if avail.count() > 0:
            avail.fill("Immediate")

        submit = page.locator("button:has-text('Submit'), input[type='submit']").last
        if submit.count() > 0:
            submit.click()
            page.wait_for_timeout(3000)
            content = page.content().lower()
            if any(kw in content for kw in ["successfully applied", "application sent", "thank you"]):
                return {"status": "applied"}
            return {"status": "applied", "note": "submit clicked"}

        return {"status": "failed", "detail": "no submit button"}
    except Exception as e:
        return {"status": "error", "detail": str(e)[:100]}


def run_internshala(
    email: str,
    password: str,
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    global _CURRENT_CANDIDATE_IS
    _CURRENT_CANDIDATE_IS = candidate or {}

    if not email or not password:
        log.warning("Internshala: credentials not set")
        return [], 0

    from scorer import score_job
    user_skills = _CURRENT_CANDIDATE_IS.get("skills_list", [])

    with Stealth().use_sync(sync_playwright()) as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 768},
                                   locale="en-IN", timezone_id="Asia/Kolkata")
        page = ctx.new_page()

        if not login_or_register(page, email, password, _CURRENT_CANDIDATE_IS):
            log.warning("Internshala: login/register failed")
            ctx.close(); browser.close()
            return [], 0

        jobs = scrape_internshala_jobs(page)
        applied_count = 0

        for job in jobs:
            if job["url"] in already_applied:
                continue
            score = score_job(job["title"], job.get("description", ""), job.get("location", ""),
                              user_skills=user_skills)
            job["match_score"] = score
            if score < min_score:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            log.info(f"Internshala → {job['company']} | {job['title']} | score={score}")
            result = apply_internshala_job(page, job, _CURRENT_CANDIDATE_IS)
            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))
            if status == "applied":
                applied_count += 1
                already_applied.add(job["url"])
                log.info("  ✅ Internshala applied")
            else:
                log.warning(f"  ❌ {status}: {result.get('detail','')[:60]}")
            time.sleep(2)

        ctx.close(); browser.close()
        return jobs, applied_count
