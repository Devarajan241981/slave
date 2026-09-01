"""
LinkedIn Easy Apply — fixed with real selectors confirmed via live testing.
Scrapes public job listings (no login needed), then logs in and applies.
"""

import logging
import time
import json
import re
from pathlib import Path

log = logging.getLogger(__name__)

COOKIES_FILE = Path(__file__).parent / "linkedin_cookies.json"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_DEFAULT_SEARCH_QUERIES = [
    "python developer",
    "backend developer python",
    "django developer",
    "fastapi developer",
    "software engineer python",
    "backend engineer",
]
_DEFAULT_LOCATION = "Bangalore, Karnataka, India"


def _build_linkedin_queries(candidate: dict) -> tuple[list[str], str]:
    """Build search queries and location from candidate profile."""
    title = (candidate.get("current_title") or "").strip()
    target_roles = candidate.get("target_roles") or []
    skills = candidate.get("skills_list") or []
    location = (candidate.get("location") or _DEFAULT_LOCATION).split(",")[0].strip()
    if not location:
        location = _DEFAULT_LOCATION

    queries = []
    # Add target roles as explicit search terms
    for role in target_roles[:3]:
        if role.strip():
            queries.append(role.strip())
    # Add current title if not already covered
    if title and not any(title.lower() in q.lower() for q in queries):
        queries.append(title)
    # Add top skill + developer suffix
    for skill in skills[:2]:
        sk = skill.lower().strip()
        if sk and len(sk) > 2:
            queries.append(f"{skill} developer")
    # Fallback to defaults if nothing was built
    if not queries:
        queries = _DEFAULT_SEARCH_QUERIES[:]

    return queries[:6], location  # cap at 6 queries


# ── Browser helper ────────────────────────────────────────────────────────────

def _make_browser(pw, headless=False):
    # headless=False by default — LinkedIn's bot detection aggressively blocks headless
    # browsers. Running with a real window on macOS makes the session look human.
    browser = pw.chromium.launch(
        headless=headless,
        args=["--no-sandbox", "--disable-blink-features=AutomationControlled",
              "--disable-dev-shm-usage"],
    )
    ctx = browser.new_context(
        user_agent=USER_AGENT,
        viewport={"width": 1440, "height": 900},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
    )
    ctx.add_init_script(
        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        "window.chrome={runtime:{}};"
        "Object.defineProperty(navigator,'plugins',{get:()=>[{name:'PDF Viewer',filename:'mhjfbmdgcfjbbpaeojofohoefgiehjai'}]});"
    )
    return browser, ctx


def _save_cookies(ctx):
    try:
        COOKIES_FILE.write_text(json.dumps(ctx.cookies()))
    except Exception:
        pass


# ── Login ─────────────────────────────────────────────────────────────────────

def login_linkedin(page, email: str, password: str) -> bool:
    """
    Log in to LinkedIn. Returns True when session is verified active.
    Strategy: try cookies first, then email+password.
    """
    try:
        # Fast check: are we already logged in?
        page.goto("https://www.linkedin.com/feed/",
                  wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        # Must check path only — login redirect URL contains "feed" in query:
        # linkedin.com/login?session_redirect=%2Ffeed%2F  ← false positive trap
        clean = page.url.split("?")[0]
        if "linkedin.com/feed" in clean and "login" not in clean:
            log.info("LinkedIn: session valid via cookies")
            return True

        # Cookies expired or not set — do email/password login
        if not email or not password:
            log.warning("LinkedIn: cookies expired and no credentials provided")
            return False

        log.info("LinkedIn: cookies expired, logging in with email/password...")
        page.goto("https://www.linkedin.com/login",
                  wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2500)

        # Use Playwright's native fill + keyboard type for realistic input events.
        # LinkedIn's form: #username (type="text"), #password (type="password")
        email_loc = page.locator("#username, input[name='session_key']").first
        pass_loc  = page.locator("#password, input[name='session_password']").first

        if email_loc.count() == 0:
            log.warning("LinkedIn: login form not found — page may not have loaded")
            return False

        email_loc.click()
        page.wait_for_timeout(300)
        email_loc.fill("")          # clear first
        email_loc.type(email, delay=60)  # type char-by-char with 60ms delay

        page.wait_for_timeout(500)

        pass_loc.click()
        page.wait_for_timeout(300)
        pass_loc.fill("")
        pass_loc.type(password, delay=50)

        page.wait_for_timeout(600)
        page.locator("button[type='submit']").first.click()
        page.wait_for_timeout(9000)  # LinkedIn can take up to ~8s to redirect

        url = page.url
        log.info(f"LinkedIn: post-login URL = {url}")

        url_path = url.split("?")[0]

        if "checkpoint" in url or "challenge" in url:
            log.warning("LinkedIn: login hit security checkpoint (OTP / verify required)")
            return False

        # Still on login page = bad credentials
        if url_path.rstrip("/").endswith("/login") or url_path.rstrip("/").endswith("/uas/login"):
            log.warning("LinkedIn: login failed — wrong email/password in Portals tab")
            return False

        # Any other redirect (feed, mynetwork, jobs, home...) = success
        _save_cookies(page.context)
        log.info(f"LinkedIn: login successful (URL: {url_path})")
        return True

    except Exception as e:
        log.warning(f"LinkedIn login error: {e}")
        return False


# ── Scraping ─────────────────────────────────────────────────────────────────

def scrape_linkedin_jobs(page, candidate: dict | None = None) -> list[dict]:
    """
    Scrape Easy Apply jobs from public LinkedIn job search.
    Confirmed working selector: .jobs-search__results-list li
    """
    queries, location = _build_linkedin_queries(candidate or {})
    jobs = []
    seen_ids = set()

    for query in queries:
        try:
            encoded_q   = query.replace(" ", "%20")
            encoded_loc = location.replace(" ", "%20").replace(",", "%2C")
            # f_AL=true = Easy Apply only; sortBy=DD = most recent
            url = (
                f"https://www.linkedin.com/jobs/search/"
                f"?keywords={encoded_q}"
                f"&location={encoded_loc}"
                f"&f_AL=true&sortBy=DD"
            )
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(3500)

            # Scroll to trigger lazy loading
            for _ in range(5):
                page.evaluate("window.scrollBy(0, 800)")
                page.wait_for_timeout(600)
            page.wait_for_timeout(1000)

            # Authenticated view: scaffold-layout__list-item (primary)
            # Public view: jobs-search__results-list li (fallback)
            cards = page.locator("li.scaffold-layout__list-item").all()
            if not cards:
                cards = page.locator("li.jobs-search-results__list-item").all()
            if not cards:
                cards = page.locator(".jobs-search__results-list li").all()
            if not cards:
                # Last resort: any li with a job link inside
                cards = page.locator("li:has(a[href*='/jobs/view/'])").all()

            log.info(f"LinkedIn: '{query}' → {len(cards)} cards")

            scraped = 0
            for card in cards[:25]:
                try:
                    # Find any job link in the card
                    link = card.locator("a[href*='/jobs/view/']").first
                    if link.count() == 0:
                        continue

                    href = link.get_attribute("href") or ""
                    # LinkedIn uses slug URLs: /jobs/view/title-at-company-123456789
                    # Extract the numeric job ID (7+ digits) from the URL path
                    clean = href.split("?")[0]
                    m = re.search(r"(\d{7,})", clean)
                    if not m:
                        continue
                    job_id = m.group(1)
                    if job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)

                    # Title from link text
                    title = link.inner_text().strip()
                    if not title:
                        # Try h3 inside card
                        h3 = card.locator("h3, h4").first
                        title = h3.inner_text().strip() if h3.count() > 0 else "Unknown"

                    # Company
                    co_el = card.locator(
                        "h4.base-search-card__subtitle, "
                        ".job-result-card__subtitle, "
                        ".base-search-card__subtitle, "
                        ".artdeco-entity-lockup__subtitle, "
                        ".job-card-container__company-name"
                    ).first
                    company = co_el.inner_text().strip() if co_el.count() > 0 else "Unknown"

                    # Location
                    loc_el = card.locator(
                        ".job-search-card__location, "
                        ".base-search-card__metadata span, "
                        ".job-card-container__metadata-item"
                    ).first
                    card_location = loc_el.inner_text().strip() if loc_el.count() > 0 else location

                    jobs.append({
                        "source": "LINKEDIN",
                        "company": company.strip(),
                        "title": title.strip(),
                        "role": title.strip(),
                        "location": card_location.strip(),
                        "job_id": job_id,
                        "url": f"https://www.linkedin.com/jobs/view/{job_id}/",
                        "apply_url": f"https://www.linkedin.com/jobs/view/{job_id}/",
                        "description": "",
                        "work_type": "",
                        "salary": "",
                    })
                    scraped += 1
                except Exception:
                    continue

            log.info(f"LinkedIn: '{query}' → scraped {scraped} jobs")
            time.sleep(2)

        except Exception as e:
            log.warning(f"LinkedIn search error for '{query}': {e}")

    log.info(f"LinkedIn: total {len(jobs)} unique jobs")
    return jobs


# ── Form filling ──────────────────────────────────────────────────────────────

def _fill_ea_fields(page, candidate: dict):
    """Fill all visible fields in the current Easy Apply step."""
    phone   = str(candidate.get("phone", "") or "")
    city    = (candidate.get("location", "Bangalore") or "Bangalore").split(",")[0].strip()
    exp_raw = str(candidate.get("years_experience", "1") or "1")
    try:
        exp_num = str(int(float(exp_raw.replace(" ", "").split("-")[0])))
    except Exception:
        exp_num = "1"
    first   = candidate.get("first_name", "") or ""
    last    = candidate.get("last_name", "") or ""
    email   = candidate.get("email", "") or ""
    linkedin_url = candidate.get("linkedin", "") or ""
    skills  = (
        candidate.get("skills_csv") or
        ", ".join((candidate.get("skills_list") or candidate.get("skills_primary") or [])[:5])
    )
    cover   = (
        candidate.get("bio") or
        f"I am a {candidate.get('current_title','Software Engineer')} with "
        f"{exp_num} year(s) of experience in {skills}. "
        f"I am a {candidate.get('notice_period','Immediate')} joiner based in {city}."
    )

    def safe_fill(sel, val):
        if not val:
            return
        try:
            el = page.locator(sel).first
            if el.count() > 0 and el.is_visible(timeout=500):
                cur = ""
                try:
                    cur = el.input_value() or ""
                except Exception:
                    pass
                if not cur.strip():
                    el.fill(str(val))
                    page.wait_for_timeout(150)
        except Exception:
            pass

    # Fixed known selectors
    safe_fill("input[id*='phoneNumber'], input[name*='phoneNumber'], input[type='tel']", phone)
    safe_fill("input[id*='firstName'], input[name*='firstName']", first)
    safe_fill("input[id*='lastName'],  input[name*='lastName']",  last)
    safe_fill("input[id*='email'],     input[type='email']",      email)
    safe_fill("input[id*='city'],      input[placeholder*='ity']", city)
    safe_fill("input[id*='linkedin'],  input[placeholder*='inkedIn']", linkedin_url)

    # Label-based fill: scan every form group
    for fg in page.locator(
        ".fb-dash-form-element, "
        ".jobs-easy-apply-form-section__grouping, "
        "[data-test-single-typeahead-entity-form-component], "
        "[class*='form-component']"
    ).all():
        try:
            lbl = ""
            for lbl_sel in ["label", "legend", "span[class*='label']", "h3"]:
                el = fg.locator(lbl_sel).first
                if el.count() > 0:
                    lbl = el.inner_text().lower()
                    break

            inp = fg.locator("input[type='text'], input[type='number']").first
            ta  = fg.locator("textarea").first
            sel = fg.locator("select").first

            if inp.count() > 0 and inp.is_visible(timeout=300):
                try:
                    cur = inp.input_value() or ""
                except Exception:
                    cur = ""
                if not cur.strip():
                    if any(k in lbl for k in ["year", "experience"]):
                        inp.fill(exp_num)
                    elif any(k in lbl for k in ["phone", "mobile"]):
                        inp.fill(phone)
                    elif any(k in lbl for k in ["city", "location", "where"]):
                        inp.fill(city)
                    elif any(k in lbl for k in ["first", "given"]):
                        inp.fill(first)
                    elif any(k in lbl for k in ["last", "surname"]):
                        inp.fill(last)
                    elif any(k in lbl for k in ["salary", "ctc", "expected"]):
                        ctc = str(candidate.get("expected_ctc", "") or "800000").replace(",", "")
                        inp.fill(ctc)
                    elif any(k in lbl for k in ["notice", "joining", "availability"]):
                        inp.fill(candidate.get("notice_period", "Immediate") or "Immediate")
                    elif any(k in lbl for k in ["linkedin", "profile"]):
                        inp.fill(linkedin_url)
                    page.wait_for_timeout(100)

            if ta.count() > 0 and ta.is_visible(timeout=300):
                try:
                    cur = ta.input_value() or ""
                except Exception:
                    cur = ""
                if not cur.strip():
                    ta.fill(cover)
                    page.wait_for_timeout(100)

            if sel.count() > 0 and sel.is_visible(timeout=300):
                if any(k in lbl for k in ["country"]):
                    for opt in ["India", "IN"]:
                        try:
                            sel.select_option(label=opt)
                            break
                        except Exception:
                            pass
                elif any(k in lbl for k in ["year", "experience"]):
                    for opt in [exp_num, f"{exp_num} year"]:
                        try:
                            sel.select_option(label=opt)
                            break
                        except Exception:
                            pass

        except Exception:
            continue

    # Radio / yes-no questions
    for fs in page.locator("fieldset").all():
        try:
            try:
                legend = fs.locator("legend").first.inner_text().lower()
            except Exception:
                legend = ""
            if any(k in legend for k in ["authorized", "eligible", "right to work", "permitted", "legally"]):
                fs.locator("label:has-text('Yes')").first.click()
            elif any(k in legend for k in ["sponsor", "visa", "require sponsorship"]):
                fs.locator("label:has-text('No')").first.click()
            elif any(k in legend for k in ["commute", "relocate", "remote", "hybrid"]):
                fs.locator("label:has-text('Yes')").first.click()
            # Unknown question — leave blank rather than risk a wrong Yes answer
        except Exception:
            continue


# ── Apply ─────────────────────────────────────────────────────────────────────

def apply_linkedin_job(page, job: dict, candidate: dict) -> dict:
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2500)

        # Already applied?
        if page.locator("button:has-text('Applied'), [class*='applied-state'], [aria-label*='Applied']").count() > 0:
            return {"status": "skipped", "detail": "already applied on LinkedIn"}

        # Auth check — if sign-in wall present, session dropped
        content_lower = page.content().lower()
        if "sign in" in content_lower and "linkedin.com/login" in page.url:
            return {"status": "skipped", "detail": "not logged in — session expired"}

        # Find Easy Apply button (only visible when authenticated + job has EA)
        ea_btn = page.locator(
            "button[aria-label*='Easy Apply'], "
            "button:has-text('Easy Apply'), "
            "button.jobs-apply-button"
        ).first

        if not ea_btn.is_visible(timeout=5000):
            content_lower = page.content().lower()
            if "sign in" in content_lower or "join linkedin" in content_lower:
                return {"status": "skipped", "detail": "not logged in on job page"}
            # Job may have external apply (not Easy Apply) — this is expected for some jobs
            ext_btn = page.locator("button:has-text('Apply'), a:has-text('Apply on company site')").first
            ext_hint = " (external apply link)" if ext_btn.count() > 0 else ""
            return {"status": "skipped", "detail": f"no Easy Apply button{ext_hint}"}

        ea_btn.click()
        page.wait_for_timeout(2500)

        # Confirm modal opened
        modal = page.locator(
            ".jobs-easy-apply-modal, "
            ".artdeco-modal, "
            "[aria-label*='Easy Apply']"
        ).first
        if not modal.is_visible(timeout=4000):
            return {"status": "skipped", "detail": "Easy Apply modal did not open"}

        # Upload resume on first screen
        resume_path = candidate.get("resume_pdf", "") or ""
        if resume_path and Path(resume_path).exists():
            fi = page.locator("input[type='file']").first
            if fi.count() > 0:
                try:
                    fi.set_input_files(resume_path)
                    page.wait_for_timeout(1200)
                    log.info("LinkedIn: resume uploaded")
                except Exception as ue:
                    log.warning(f"LinkedIn: resume upload failed: {ue}")

        # Multi-step form loop — max 10 steps
        for step in range(10):
            _fill_ea_fields(page, candidate)
            page.wait_for_timeout(700)

            # Check buttons in priority order
            submit_btn = page.locator(
                "button[aria-label='Submit application'], "
                "button:has-text('Submit application')"
            ).first
            review_btn = page.locator(
                "button[aria-label*='Review'], "
                "button:has-text('Review')"
            ).first
            next_btn = page.locator(
                "button[aria-label*='Continue to next step'], "
                "button[aria-label*='Next'], "
                "button:has-text('Next')"
            ).first

            if submit_btn.count() > 0 and submit_btn.is_visible(timeout=1000):
                submit_btn.click()
                page.wait_for_timeout(3000)
                # Dismiss confirmation
                for dismiss_sel in [
                    "button[aria-label='Dismiss']",
                    "button:has-text('Done')",
                    "button:has-text('Close')",
                ]:
                    try:
                        d = page.locator(dismiss_sel).first
                        if d.is_visible(timeout=1500):
                            d.click()
                            break
                    except Exception:
                        pass
                return {"status": "applied"}

            elif review_btn.count() > 0 and review_btn.is_visible(timeout=1000):
                review_btn.click()
                page.wait_for_timeout(1500)

            elif next_btn.count() > 0 and next_btn.is_visible(timeout=1000):
                next_btn.click()
                page.wait_for_timeout(1500)

            else:
                break

        # Discard if form loop ended without submitting
        try:
            page.locator("button[aria-label='Dismiss']").first.click()
            page.wait_for_timeout(500)
            page.locator("button:has-text('Discard')").first.click()
        except Exception:
            pass

        return {"status": "failed", "detail": "form loop ended without submit"}

    except Exception as e:
        return {"status": "error", "detail": str(e)[:120]}


# ── Main runner ───────────────────────────────────────────────────────────────

def run_linkedin(
    email: str,
    password: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    _candidate = candidate or {}
    _pw_mgr = browser = ctx = page = None

    try:
        from playwright.sync_api import sync_playwright
        _pw_mgr = sync_playwright().__enter__()
        browser, ctx = _make_browser(_pw_mgr)

        # Load saved cookies
        if COOKIES_FILE.exists():
            try:
                ctx.add_cookies(json.loads(COOKIES_FILE.read_text()))
            except Exception:
                pass

        page = ctx.new_page()
        page.set_default_timeout(15000)

        # ── Step 1: Login first (authenticated view needed for Easy Apply button) ──
        if not login_linkedin(page, email, password):
            log.warning("LinkedIn: cannot apply — login failed")
            return [], 0

        # ── Step 2: Scrape authenticated Easy Apply listings ──────────────────────
        log.info("LinkedIn: scraping Easy Apply listings (authenticated)...")
        jobs = scrape_linkedin_jobs(page, candidate=_candidate)
        log.info(f"LinkedIn: {len(jobs)} jobs scraped")

        if not jobs:
            log.warning("LinkedIn: 0 jobs scraped — selectors may need update")
            return [], 0

        # ── Step 3: Score + apply ─────────────────────────────────────────
        from scorer import score_job
        user_skills = _candidate.get("skills_list", [])

        applied_count = 0
        new_jobs = []

        for job in jobs:
            url = job.get("url", "")
            if url in already_applied:
                continue

            score = score_job(
                job["title"], job.get("description", ""), job.get("location", ""),
                user_skills=user_skills,
                target_roles=_candidate.get("target_roles") or None,
                experience_level=_candidate.get("experience_level", "junior"),
            )
            job["match_score"] = score

            if score < min_score:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            log.info(f"LinkedIn → {job['company']} | {job['title']} | score={score}")
            try:
                result = apply_linkedin_job(page, job, _candidate)
            except Exception as e:
                log.warning(f"  apply crashed: {e}")
                result = {"status": "error", "detail": str(e)[:80]}

            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))

            if status == "applied":
                applied_count += 1
                already_applied.add(url)
                log.info(f"  ✅ Applied: {job['company']} — {job['title']}")
            else:
                log.warning(f"  ❌ {status}: {result.get('detail', '')[:80]}")

            new_jobs.append(job)
            time.sleep(2)

        _save_cookies(ctx)
        log.info(f"LinkedIn: {applied_count} applied out of {len(new_jobs)} attempted")
        return new_jobs, applied_count

    except Exception as e:
        log.error(f"LinkedIn run error: {e}")
        return [], 0
    finally:
        for obj in [ctx, browser]:
            try:
                if obj:
                    obj.close()
            except Exception:
                pass
        if _pw_mgr:
            try:
                _pw_mgr.__exit__(None, None, None)
            except Exception:
                pass
