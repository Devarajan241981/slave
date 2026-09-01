"""Indeed India — scrape + apply via Indeed's native apply flow."""
import logging, time, requests, re
from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"

SEARCHES = [
    ("python developer", "Bangalore"),
    ("backend developer", "Bangalore"),
    ("django developer", "Bangalore"),
    ("fastapi developer", "India"),
    ("full stack developer", "Bangalore"),
    ("software engineer python", "Bangalore"),
    ("python developer", "Remote"),
]


def scrape_indeed_jobs() -> list[dict]:
    jobs = []
    seen = set()
    headers = {"User-Agent": USER_AGENT}

    for role, loc in SEARCHES:
        try:
            url = f"https://in.indeed.com/jobs?q={role.replace(' ','+')}&l={loc}&fromage=1&sort=date"
            r = requests.get(url, headers=headers, timeout=15)
            job_ids = re.findall(r'data-jk="([a-f0-9]+)"', r.text)
            titles   = re.findall(r'<span[^>]*data-testid="jobTitle"[^>]*>(.*?)</span>', r.text)
            companies= re.findall(r'data-testid="company-name"[^>]*>(.*?)</span', r.text)

            for i, jid in enumerate(job_ids[:15]):
                if jid in seen:
                    continue
                seen.add(jid)
                title   = re.sub(r'<[^>]+>', '', titles[i] if i < len(titles) else role).strip()
                company = re.sub(r'<[^>]+>', '', companies[i] if i < len(companies) else "").strip()
                jobs.append({
                    "source": "indeed",
                    "company": company or "Unknown",
                    "title": title,
                    "location": loc,
                    "job_id": jid,
                    "url": f"https://in.indeed.com/viewjob?jk={jid}",
                    "apply_url": f"https://in.indeed.com/viewjob?jk={jid}",
                    "description": "",
                    "work_type": "remote" if loc == "Remote" else "",
                    "salary": "",
                })
        except Exception as e:
            log.debug(f"Indeed scrape error: {e}")
        time.sleep(1)

    log.info(f"Indeed: scraped {len(jobs)} jobs")
    return jobs


def _is_login_wall(page) -> bool:
    """Return True if Indeed is blocking with a sign-in prompt."""
    url = page.url.lower()
    if "login" in url or "signin" in url or "account/login" in url:
        return True
    content = page.content().lower()
    return any(kw in content for kw in [
        "sign in to apply", "sign in to continue", "create an account to apply",
        "log in to apply", "sign up to apply",
    ])


def apply_indeed_job(page, job: dict, candidate: dict, resume_path: str) -> dict:
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        if _is_login_wall(page):
            return {"status": "skipped", "detail": "login required — add Indeed credentials"}

        apply_btn = page.locator("button:has-text('Apply now'), a:has-text('Apply now'), #indeedApplyButton").first
        if apply_btn.count() == 0:
            return {"status": "skipped", "detail": "no Indeed apply button"}

        apply_btn.click()
        page.wait_for_timeout(3000)

        # Redirected externally or login wall
        if "indeed.com" not in page.url:
            return {"status": "skipped", "detail": f"external apply: {page.url[:50]}"}
        if _is_login_wall(page):
            return {"status": "skipped", "detail": "login wall after Apply click"}

        # Fill Indeed's apply form (multi-step)
        for _step in range(5):
            def fill(sel, val):
                try:
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible():
                        if not el.input_value():
                            el.fill(val)
                except Exception:
                    pass

            fill("input[name='applicant.name'], input[placeholder*='name']",
                 f"{candidate.get('first_name','')} {candidate.get('last_name','')}".strip())
            fill("input[name='applicant.emailAddress'], input[type='email']", candidate.get("email", ""))
            fill("input[name='applicant.phoneNumber'], input[type='tel']", candidate.get("phone", ""))
            fill("input[name='applicant.city']", "Bangalore")

            file_input = page.locator("input[type='file']").first
            if file_input.count() > 0 and resume_path:
                try:
                    file_input.set_input_files(resume_path)
                    page.wait_for_timeout(1000)
                except Exception:
                    pass

            submit = page.locator(
                "button[type='submit']:has-text('Submit'), "
                "button:has-text('Submit your application')"
            ).last
            next_btn = page.locator(
                "button[type='submit']:has-text('Continue'), button:has-text('Next')"
            ).last

            if submit.count() > 0 and submit.is_visible():
                submit.click()
                page.wait_for_timeout(3000)
                if any(kw in page.content().lower() for kw in ["application submitted", "thank you", "applied"]):
                    return {"status": "applied"}
                return {"status": "applied", "note": "submit clicked"}
            elif next_btn.count() > 0 and next_btn.is_visible():
                next_btn.click()
                page.wait_for_timeout(1500)
            else:
                break

        return {"status": "skipped", "detail": "Indeed form requires login to complete"}
    except Exception as e:
        return {"status": "error", "detail": str(e)[:100]}


def run_indeed(
    email: str,
    password: str,
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    _candidate = candidate or {}
    from scorer import score_job
    user_skills = _candidate.get("skills_list", [])

    jobs = scrape_indeed_jobs()
    if not jobs:
        return [], 0

    _pw_ctx = sync_playwright()
    pw = _pw_ctx.__enter__()
    browser = None
    try:
        browser = pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"],
        )
        ctx = browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1366, "height": 768},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});window.chrome={runtime:{}};"
        )

        from session_setup import load_cookies_for_portal
        has_session = load_cookies_for_portal(ctx, "indeed")
        page = ctx.new_page()
        page.set_default_timeout(20000)

        if has_session:
            page.goto("https://in.indeed.com", wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(1000)
            if "login" in page.url.lower():
                has_session = False

        if not has_session and email and password:
            try:
                page.goto("https://in.indeed.com/account/login", wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(1500)
                page.locator("input[name='__email'], input[type='email']").first.fill(email)
                page.locator("button:has-text('Continue'), button:has-text('Sign in')").first.click()
                page.wait_for_timeout(1500)
                pwd_inp = page.locator("input[name='__password'], input[type='password']").first
                if pwd_inp.count() > 0:
                    pwd_inp.fill(password)
                    page.locator("button[type='submit']").first.click()
                    page.wait_for_timeout(3000)
                log.info("Indeed: login attempted")
            except Exception as e:
                log.warning(f"Indeed login error: {e}")

        applied_count = 0
        new_jobs = []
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

            log.info(f"Indeed → {job['company']} | {job['title']} | score={score}")
            result = apply_indeed_job(page, job, _candidate, resume_path)
            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))
            if status == "applied":
                applied_count += 1
                already_applied.add(job["url"])
                log.info("  ✅ Indeed applied")
            else:
                log.warning(f"  ❌ {status}: {result.get('detail','')[:60]}")
            new_jobs.append(job)
            time.sleep(2)

        ctx.close()
        browser.close()
        return new_jobs, applied_count

    except Exception as e:
        log.error(f"Indeed run error: {e}")
        if browser:
            try:
                browser.close()
            except Exception:
                pass
        return [], 0
    finally:
        try:
            _pw_ctx.__exit__(None, None, None)
        except Exception:
            pass
