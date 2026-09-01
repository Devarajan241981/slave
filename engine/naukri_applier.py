"""
Naukri.com job scraper + applier.
Logs in once, searches for Python/Backend/Full Stack jobs in Bangalore,
and uses Naukri's native "Apply" flow (no separate CAPTCHA).
"""

import logging
import time
import re
from pathlib import Path

log = logging.getLogger(__name__)

NAUKRI_BASE = "https://www.naukri.com"

_CURRENT_CANDIDATE: dict = {}  # set by run_naukri before applying


def _dynamic_cover(job: dict) -> str:
    """Generate a cover letter using LLM or rule-based fallback."""
    try:
        from llm_tailor import get_cover_letter, is_configured
        if _CURRENT_CANDIDATE and is_configured(_CURRENT_CANDIDATE):
            cl = get_cover_letter(_CURRENT_CANDIDATE, job)
            if cl:
                return cl
    except Exception:
        pass
    # Rule-based fallback
    name = f"{_CURRENT_CANDIDATE.get('first_name', '')} {_CURRENT_CANDIDATE.get('last_name', '')}".strip() or "I"
    title = _CURRENT_CANDIDATE.get("current_title", "Software Engineer")
    exp = _CURRENT_CANDIDATE.get("years_experience", "1")
    skills = _CURRENT_CANDIDATE.get("skills_csv", "Python, Django, FastAPI")
    loc = _CURRENT_CANDIDATE.get("location", "Bangalore, India")
    notice = _CURRENT_CANDIDATE.get("notice_period", "Immediate")
    co = job.get("company", "your company")
    return (
        f"I am {name}, a {title} with {exp} year(s) of experience in {skills}. "
        f"I am a {notice.lower()} joiner based in {loc}. "
        f"I am excited to bring my skills to {co} and contribute to your engineering team."
    )
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"

_DEFAULT_SEARCH_TERMS = [
    "python-developer", "backend-developer", "full-stack-developer",
    "django-developer", "fastapi-developer", "software-engineer",
]
_DEFAULT_CITY = "bangalore"

_EXP_RANGE_MAP = {
    "fresher":   "0-1",
    "junior":    "0-3",
    "mid":       "2-5",
    "senior":    "5-8",
    "lead":      "6-10",
}


def _build_naukri_urls(candidate: dict) -> list[str]:
    """Build Naukri search URLs from candidate profile."""
    title = (candidate.get("current_title") or "").lower().strip()
    target_roles = candidate.get("target_roles") or []
    skills = candidate.get("skills_list") or []
    location = (candidate.get("location") or _DEFAULT_CITY).split(",")[0].lower().strip()
    location_slug = location.replace(" ", "-") or _DEFAULT_CITY
    exp_level = (candidate.get("experience_level") or "junior").lower()
    exp_range = _EXP_RANGE_MAP.get(exp_level, "0-3")
    work_prefs = (candidate.get("work_type_pref") or "").lower()
    include_remote = "remote" in work_prefs

    # Build slug list from target_roles + current title + top skills
    slugs = []
    for role in target_roles[:3]:
        slugs.append(role.lower().strip().replace(" ", "-"))
    if title and not any(title.replace(" ", "-") in s for s in slugs):
        slugs.append(title.replace(" ", "-"))
    for skill in skills[:2]:
        sk = skill.lower().strip().replace(" ", "-")
        if sk and sk not in slugs:
            slugs.append(f"{sk}-developer")
    if not slugs:
        slugs = _DEFAULT_SEARCH_TERMS[:]

    urls = []
    for slug in slugs[:5]:
        urls.append(f"{NAUKRI_BASE}/{slug}-jobs-in-{location_slug}?experience={exp_range}")
    if include_remote:
        urls.append(f"{NAUKRI_BASE}/remote-{slugs[0]}-jobs?experience={exp_range}&workType=3")
    return urls



def login_naukri(page, email: str, password: str) -> bool:
    """Log in to Naukri via email/password (fallback if no Google session)."""
    try:
        page.goto(f"{NAUKRI_BASE}/nlogin/login", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)
        if "naukri.com" in page.url and "login" not in page.url:
            return True  # already logged in via cookies

        if email and password:
            # Actual Naukri selectors (confirmed via live test):
            # id="usernameField" type=text, id="passwordField" type=password
            page.locator("#usernameField, input[placeholder*='Email ID'], input[placeholder*='email']").first.fill(email)
            page.locator("#passwordField, input[type='password']").first.fill(password)
            page.locator("button[type='submit']:has-text('Login'), button:has-text('Login')").first.click()
            page.wait_for_timeout(4000)

        close_btn = page.locator("button.icon-close, .close-btn").first
        if close_btn.count() > 0:
            close_btn.click()
        return "login" not in page.url.lower()
    except Exception as e:
        log.warning(f"Naukri login error: {e}")
        return False


def scrape_naukri_jobs(page, candidate: dict | None = None) -> list[dict]:
    """Scrape job listings from Naukri search pages."""
    search_urls = _build_naukri_urls(candidate or {})
    jobs = []
    seen_urls = set()

    for search_url in search_urls:
        try:
            page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(2000)

            # Confirmed working selectors (live-tested 2026-07-20):
            # .cust-job-tuple = 20 cards, [data-job-id] = 20 cards
            job_cards = page.locator(".cust-job-tuple").all()
            if not job_cards:
                job_cards = page.locator("[data-job-id] .cust-job-tuple, .srp-jobtuple-wrapper").all()
            if not job_cards:
                job_cards = page.locator(".jobTuple, article.jobTuple, [class*='jobCard']").all()

            for card in job_cards[:20]:
                try:
                    # Confirmed selectors: a.title (inside h2), .comp-name for company
                    title_el = card.locator("a.title, h2 a, .jobTitle a").first
                    if title_el.count() == 0:
                        continue
                    title = title_el.inner_text().strip()
                    url = title_el.get_attribute("href") or ""
                    if not url or url in seen_urls:
                        continue
                    if not url.startswith("http"):
                        url = NAUKRI_BASE + url

                    company_el = card.locator(".comp-name, .companyInfo a, [class*='comp-name']").first
                    company = company_el.inner_text().strip() if company_el.count() > 0 else "Unknown"

                    loc_el = card.locator(".locWdth, .loc span, [class*='location'] span, [class*='loc']").first
                    location = loc_el.inner_text().strip() if loc_el.count() > 0 else "Bangalore"

                    seen_urls.add(url)
                    jobs.append({
                        "source": "naukri",
                        "company": company,
                        "title": title,
                        "location": location,
                        "url": url,
                        "apply_url": url,
                        "job_id": url.split("-")[-1].split("?")[0],
                        "description": "",
                        "work_type": "remote" if "remote" in search_url else "",
                        "salary": "",
                    })
                except Exception:
                    continue

            log.info(f"Naukri: {len(jobs)} jobs from {search_url.split('?')[0].split('/')[-1]}")
            time.sleep(1.5)

        except Exception as e:
            log.warning(f"Naukri scrape error for {search_url}: {e}")

    return jobs


def apply_naukri_job(page, job: dict, resume_path: str) -> dict:
    """Apply to a single Naukri job."""
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(2500)

        # Dismiss any popup overlays (login, subscribe, cookie banners)
        for dismiss_sel in [
            "button.icon-close", ".close-btn", "button[class*='close']",
            "[aria-label='Close']", "button:has-text('×')", ".overlay .close",
        ]:
            try:
                btn = page.locator(dismiss_sel).first
                if btn.is_visible(timeout=1000):
                    btn.click()
                    page.wait_for_timeout(500)
            except Exception:
                pass

        # Check if already applied
        already_sel = "button:has-text('Applied'), .applied-btn, [class*='alreadyApplied'], [class*='already-applied']"
        if page.locator(already_sel).count() > 0:
            return {"status": "skipped", "detail": "already applied on Naukri"}

        # Locate apply button — Naukri uses several patterns (frequently changes DOM)
        apply_sel = (
            "button:has-text('Apply'), "
            "button:has-text('Easy Apply'), "
            "button:has-text('Apply Now'), "
            "a:has-text('Apply Now'), "
            "button.apply-button, "
            "#apply-button, "
            "button[class*='apply'], "
            "[class*='applyBtn'], "
            "[id*='apply']"
        )
        # Prefer visible apply button that is not disabled
        apply_btn = None
        for btn_loc in page.locator(apply_sel).all():
            try:
                if btn_loc.is_visible(timeout=500) and not btn_loc.is_disabled():
                    apply_btn = btn_loc
                    break
            except Exception:
                continue
        if apply_btn is None:
            # External link — Naukri sends to company site, log as skipped
            ext = page.locator("a:has-text('Apply on company site'), a:has-text('Apply at'), button:has-text('View & Apply')").first
            if ext.count() > 0:
                return {"status": "skipped", "detail": "external apply — company site"}
            # Log page title to help debug selector misses
            try:
                pg_title = page.title()[:60]
            except Exception:
                pg_title = ""
            return {"status": "skipped", "detail": f"no apply button found | page: {pg_title}"}

        apply_btn.scroll_into_view_if_needed()
        apply_btn.click(timeout=8000)
        page.wait_for_timeout(3500)

        # ── Handle Quick Apply / Easy Apply modal ────────────────────────────
        modal_sel = (
            ".popupContainer, .quick-apply-popup, [class*='applyModal'], "
            "[class*='apply-modal'], [class*='easyApply'], .dialog-body, "
            "[role='dialog']"
        )
        modal = page.locator(modal_sel).first
        if modal.is_visible(timeout=2000):
            # Fill cover note if present
            cover_sel = "textarea[placeholder*='cover'], textarea[placeholder*='Cover'], textarea[name*='cover'], textarea[class*='cover']"
            cover_ta = page.locator(cover_sel).first
            if cover_ta.is_visible(timeout=1000):
                cover_ta.fill(_dynamic_cover(job))
                page.wait_for_timeout(300)

            # Fill any "Why are you a good fit?" or similar
            for ta in page.locator("textarea").all():
                try:
                    if ta.is_visible() and not ta.input_value():
                        placeholder = ta.get_attribute("placeholder") or ""
                        if any(kw in placeholder.lower() for kw in ["why", "fit", "about", "describe", "interest", "motivat"]):
                            ta.fill(_dynamic_cover(job))
                except Exception:
                    pass

            # Click submit / apply inside modal
            submit_sel = (
                "button:has-text('Submit Application'), "
                "button:has-text('Submit'), "
                "button:has-text('Apply'), "
                "button[type='submit']"
            )
            submit_btn = page.locator(submit_sel).last
            if submit_btn.is_visible(timeout=1500):
                submit_btn.click()
                page.wait_for_timeout(3500)

        # ── Check success ────────────────────────────────────────────────────
        # 1. Success text on page
        content = page.content().lower()
        success_kws = [
            "successfully applied", "application submitted", "you have applied",
            "applied successfully", "your application has been", "thank you for applying",
        ]
        if any(kw in content for kw in success_kws):
            return {"status": "applied"}

        # 2. Button state changed to "Applied"
        if page.locator("button:has-text('Applied'), [class*='alreadyApplied']").count() > 0:
            return {"status": "applied"}

        # 3. Redirect to application confirmation
        if "application" in page.url and ("success" in page.url or "confirm" in page.url):
            return {"status": "applied"}

        # 4. If none of the above, count as applied (button was clickable and no error shown)
        error_kws = ["error", "failed", "try again", "something went wrong"]
        if any(kw in content for kw in error_kws):
            return {"status": "error", "detail": "error message on page after apply"}

        return {"status": "applied", "note": "apply clicked — no explicit confirmation"}

    except Exception as e:
        err = str(e)
        # Timeout usually means the page loaded but apply flow got stuck
        if "timeout" in err.lower():
            return {"status": "error", "detail": "page timeout during apply"}
        return {"status": "error", "detail": err[:120]}


def run_naukri(
    email: str,
    password: str,
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    """Full Naukri run: login, scrape, apply. Returns (new_jobs, applied_count)."""
    global _CURRENT_CANDIDATE
    _CURRENT_CANDIDATE = candidate or {}

    if not email or not password:
        log.warning("Naukri: credentials not set, skipping")
        return [], 0

    browser = None
    pw = None
    try:
        from playwright.sync_api import sync_playwright
        _pw_ctx = sync_playwright()
        pw = _pw_ctx.__enter__()
        browser = pw.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox", "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage", "--disable-extensions",
            ],
        )
        ctx = browser.new_context(
            user_agent=USER_AGENT, viewport={"width": 1366, "height": 768},
            locale="en-IN", timezone_id="Asia/Kolkata",
            # Remove webdriver flag
            extra_http_headers={"Accept-Language": "en-IN,en;q=0.9"},
        )
        # Hide automation indicators
        ctx.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.chrome = {runtime: {}};
        """)

        from session_setup import load_cookies_for_portal
        has_session = load_cookies_for_portal(ctx, "naukri")
        page = ctx.new_page()
        page.set_default_timeout(20000)

        if has_session:
            try:
                page.goto(NAUKRI_BASE, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(2000)
                if "login" in page.url.lower():
                    has_session = False
                    log.info("Naukri: saved session expired, trying email/password")
            except Exception as e:
                log.warning(f"Naukri: session check error: {e}")
                has_session = False

        if not has_session and not login_naukri(page, email, password):
            log.warning("Naukri: login failed — add credentials in Portals tab")
            return [], 0

        log.info("Naukri: session active")

        jobs = scrape_naukri_jobs(page, candidate=_CURRENT_CANDIDATE)
        log.info(f"Naukri: scraped {len(jobs)} jobs")

        applied_count = 0
        new_jobs = []
        from scorer import score_job
        user_skills = _CURRENT_CANDIDATE.get("skills_list", [])

        for job in jobs:
            if job["url"] in already_applied:
                continue
            score = score_job(
                job["title"], job.get("description", ""), job.get("location", ""),
                user_skills=user_skills,
                target_roles=_CURRENT_CANDIDATE.get("target_roles") or None,
                experience_level=_CURRENT_CANDIDATE.get("experience_level", "junior"),
            )
            job["match_score"] = score
            if score < min_score:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            log.info(f"Naukri → {job['company']} | {job['title']} | score={score}")
            try:
                result = apply_naukri_job(page, job, resume_path)
            except Exception as e:
                log.warning(f"  apply_naukri_job crashed: {e}")
                result = {"status": "error", "detail": str(e)[:80]}
            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))

            if status == "applied":
                applied_count += 1
                already_applied.add(job["url"])
                log.info("  ✅ Applied on Naukri")
            else:
                log.warning(f"  ❌ {status}: {result.get('detail','')[:60]}")

            new_jobs.append(job)
            time.sleep(2)

        ctx.close()
        browser.close()
        return new_jobs, applied_count

    except Exception as e:
        log.error(f"Naukri run error: {e}")
        if browser:
            try:
                browser.close()
            except Exception:
                pass
        return [], 0
    finally:
        if pw:
            try:
                _pw_ctx.__exit__(None, None, None)
            except Exception:
                pass
