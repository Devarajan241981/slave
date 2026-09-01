"""Instahyre — AI-matched India jobs. Uses curated opportunities feed."""
import logging, time, json
from pathlib import Path
from playwright_stealth import Stealth
from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
BASE = Path(__file__).parent

OPPS_URL = "https://www.instahyre.com/candidate/opportunities/?matching=true"
LOGIN_URL = "https://www.instahyre.com/login/"


def login_instahyre(page, email: str, password: str) -> bool:
    """Login with email/password, save session cookies."""
    from session_setup import PORTALS
    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=20000)
    page.wait_for_timeout(2000)
    if "login" not in page.url:
        return True
    try:
        page.locator("input[name='email'], input[type='text']").first.fill(email)
        page.locator("input[type='password']").first.fill(password)
        page.locator("button[type='submit'], input[type='submit']").first.click()
        page.wait_for_timeout(4000)
        if "login" not in page.url and "instahyre.com" in page.url:
            PORTALS["instahyre"]["cookies_file"].write_text(json.dumps(page.context.cookies()))
            log.info("Instahyre: logged in, session saved")
            return True
        return False
    except Exception as e:
        log.warning(f"Instahyre login error: {e}")
        return False


def scrape_and_apply_instahyre(page, already_applied: set, log_fn, min_score: int,
                               candidate: dict | None = None) -> tuple[list, int]:
    """Scrape curated opportunities and express interest on matching ones."""
    from scorer import score_job
    _candidate = candidate or {}
    user_skills = _candidate.get("skills_list", [])

    page.goto(OPPS_URL, wait_until="networkidle", timeout=25000)
    page.wait_for_timeout(4000)

    if "login" in page.url:
        log.warning("Instahyre: session expired")
        return [], 0

    # Scroll down to load more opportunities (infinite scroll)
    for _ in range(3):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(2000)

    cards = page.locator("[ng-repeat*='opp']").all()
    log.info(f"Instahyre: {len(cards)} opportunities found")
    if not cards:
        return [], 0

    applied_count = 0
    new_jobs = []

    for idx, card in enumerate(cards):
        try:
            # company-name div contains "CompanyName - Job Title (Type)"
            raw = card.locator(".company-name, [class*='company-name']").first.inner_text(timeout=3000).strip()
            if " - " in raw:
                parts = raw.split(" - ", 1)
                company = parts[0].strip()
                title = parts[1].split("(")[0].strip()  # remove "(Internship)" suffix
            else:
                company = raw
                title = "Software Engineer"

            loc_el = card.locator("[class*='location'], [class*='city']").first
            location = loc_el.inner_text(timeout=2000).strip() if loc_el.count() > 0 else "Bangalore"

            job_url = f"{OPPS_URL}#opp{idx}_{company[:8]}"
            if job_url in already_applied:
                continue

            score = score_job(title, "", location,
                              user_skills=user_skills,
                              target_roles=_candidate.get("target_roles") or None,
                              experience_level=_candidate.get("experience_level", "junior"))
            job = {
                "source": "instahyre", "company": company, "title": title,
                "location": location, "url": job_url, "apply_url": job_url,
                "job_id": f"ih_{idx}", "description": "", "work_type": "", "salary": "",
                "match_score": score,
            }

            if score < min_score:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            # Click job card to open modal
            job_link = card.locator("a#employer-profile-opportunity").first
            if job_link.count() == 0:
                continue
            job_link.click()
            page.wait_for_timeout(2500)

            # The real apply button inside the modal uses ng-click="submitChoice(opp, true)"
            apply_div = page.locator("div.apply, [ng-click*='submitChoice'][ng-click*='true']").first
            if apply_div.count() > 0 and apply_div.is_visible():
                apply_div.click()
                page.wait_for_timeout(2000)
                log.info(f"  ✅ Instahyre expressed interest: {company} | {title} | score={score}")
                log_fn(job, score, "applied", "")
                applied_count += 1
                already_applied.add(job_url)
                new_jobs.append(job)
            else:
                # Already interested or no apply option
                log_fn(job, score, "skipped_already_applied", "URL already in applied set")

            # Close modal
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(800)
            except Exception:
                pass

            time.sleep(1)

        except Exception as e:
            log.debug(f"Instahyre card {idx} error: {str(e)[:80]}")
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(500)
            except Exception:
                pass
            continue

    return new_jobs, applied_count


def run_instahyre(
    email: str,
    password: str,
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    if not email or not password:
        log.warning("Instahyre: credentials not set")
        return [], 0

    from session_setup import load_cookies_for_portal

    with Stealth().use_sync(sync_playwright()) as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 768},
                                   locale="en-IN", timezone_id="Asia/Kolkata")
        has_session = load_cookies_for_portal(ctx, "instahyre")
        page = ctx.new_page()

        if has_session:
            page.goto(OPPS_URL, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(2000)
            if "login" in page.url:
                has_session = False

        if not has_session:
            if not login_instahyre(page, email, password):
                log.warning("Instahyre: login failed")
                ctx.close(); browser.close()
                return [], 0

        jobs, applied_count = scrape_and_apply_instahyre(page, already_applied, log_fn, min_score,
                                                        candidate=candidate)
        log.info(f"Instahyre: applied to {applied_count} jobs")
        ctx.close(); browser.close()
        return jobs, applied_count
