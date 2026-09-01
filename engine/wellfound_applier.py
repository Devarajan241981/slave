"""
Wellfound (AngelList Talent) job scraper + applier.
Searches for Python/Backend startup jobs in India.
Wellfound uses simple application forms without heavy CAPTCHA.
"""

import logging
import time
import json
import requests

log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

SEARCH_QUERIES = [
    {"role": "python developer", "location": "India"},
    {"role": "backend developer", "location": "Bangalore"},
    {"role": "backend engineer", "location": "Bangalore"},
    {"role": "full stack developer", "location": "Bangalore"},
    {"role": "django developer", "location": "India"},
    {"role": "software engineer", "location": "Bangalore"},
]


def scrape_wellfound_jobs() -> list[dict]:
    """Scrape jobs from Wellfound's public job search API."""
    jobs = []
    seen_urls = set()

    for query in SEARCH_QUERIES:
        try:
            # Wellfound's job search endpoint
            params = {
                "query": query["role"],
                "locationNames": [query["location"]],
                "jobTypes": ["full-time"],
                "remoteOk": True,
            }
            # Try the public graphql endpoint
            r = requests.post(
                "https://wellfound.com/graphql",
                json={
                    "query": """
                    query JobSearchResults($query: String, $locationNames: [String], $jobTypes: [String]) {
                        talent {
                            jobListings(query: $query, locationNames: $locationNames, jobTypes: $jobTypes) {
                                startups {
                                    id name
                                    jobListings {
                                        id title slug
                                        locationNames
                                        compensation
                                        description
                                    }
                                }
                            }
                        }
                    }
                    """,
                    "variables": params,
                },
                headers=HEADERS,
                timeout=15,
            )
            if r.status_code == 200:
                data = r.json()
                startups = ((data.get("data") or {}).get("talent") or {}).get("jobListings", {}).get("startups") or []
                for startup in startups:
                    co_name = startup.get("name", "")
                    for listing in startup.get("jobListings") or []:
                        title = listing.get("title", "")
                        slug = listing.get("slug", "")
                        job_id = listing.get("id", "")
                        url = f"https://wellfound.com/jobs/{slug}" if slug else f"https://wellfound.com/l/{job_id}"
                        if url in seen_urls:
                            continue
                        seen_urls.add(url)
                        location = ", ".join(listing.get("locationNames") or ["India"])
                        jobs.append({
                            "source": "wellfound",
                            "company": co_name,
                            "title": title,
                            "location": location,
                            "job_id": str(job_id),
                            "url": url,
                            "apply_url": url,
                            "description": listing.get("description", ""),
                            "work_type": "",
                            "salary": listing.get("compensation", ""),
                        })
        except Exception as e:
            log.debug(f"Wellfound query error: {e}")
        time.sleep(0.5)

    log.info(f"Wellfound: scraped {len(jobs)} jobs")
    return jobs


def apply_wellfound_job(page, job: dict, resume_path: str, candidate) -> dict:
    """Apply to a Wellfound job using the browser session."""
    try:
        page.goto(job["apply_url"], wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        # Click "Apply" button
        apply_btn = page.locator("a:has-text('Apply'), button:has-text('Apply Now'), button:has-text('Apply')").first
        if apply_btn.count() == 0:
            return {"status": "failed", "detail": "no apply button"}
        apply_btn.click()
        page.wait_for_timeout(2000)

        # Fill form fields if visible
        def fill(sel, val):
            try:
                el = page.locator(sel).first
                if el.count() > 0 and el.is_visible():
                    el.fill(val)
            except Exception:
                pass

        fill("input[name*='name'], input[placeholder*='Name']", f"{candidate['first_name']} {candidate['last_name']}")
        fill("input[name*='email'], input[type='email']", candidate["email"])
        fill("input[name*='phone'], input[type='tel']", candidate["phone"])
        fill("input[name*='linkedin'], input[placeholder*='LinkedIn']", candidate["linkedin"])
        fill("input[name*='github'], input[placeholder*='GitHub']", candidate["github"])
        fill("textarea[name*='intro'], textarea[placeholder*='intro'], textarea[name*='cover']",
             "I am a Backend Python Developer with 9 months of experience in Django, FastAPI, PostgreSQL, "
             "Docker, and AI/LLM integrations. Immediate joiner based in Bangalore.")

        # Resume upload
        file_input = page.locator("input[type='file']").first
        if file_input.count() > 0:
            file_input.set_input_files(resume_path)
            page.wait_for_timeout(1000)

        # Submit
        submit = page.locator("button[type='submit'], button:has-text('Submit'), button:has-text('Apply')").last
        if submit.count() > 0:
            submit.click()
            page.wait_for_timeout(4000)
            content = page.content().lower()
            if any(kw in content for kw in ["thank", "applied", "submitted", "success", "received"]):
                return {"status": "applied"}
            return {"status": "applied", "note": "clicked apply, no confirmation text found"}

        return {"status": "failed", "detail": "no submit button"}
    except Exception as e:
        return {"status": "error", "detail": str(e)[:100]}


def run_wellfound(
    email: str,
    password: str,
    resume_path: str,
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    """Full Wellfound run."""
    _candidate = candidate or {}
    if not email or not password:
        log.warning("Wellfound: credentials not set, skipping")
        return [], 0

    from playwright_stealth import Stealth
    from playwright.sync_api import sync_playwright
    from scorer import score_job
    MIN_SCORE_TO_APPLY = min_score
    user_skills = _candidate.get("skills_list", [])

    jobs = scrape_wellfound_jobs()
    if not jobs:
        return [], 0

    with_stealth = Stealth().use_sync(sync_playwright())
    pw = with_stealth.__enter__()
    browser = None
    try:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1366, "height": 768},
            locale="en-IN", timezone_id="Asia/Kolkata",
        )

        # Try Google session cookies first
        from session_setup import load_cookies_for_portal
        has_session = load_cookies_for_portal(ctx, "wellfound")
        page = ctx.new_page()

        if not has_session and email and password:
            page.goto("https://wellfound.com/login", wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(1500)
            try:
                page.locator("input[name='email'], input[type='email']").first.fill(email)
                page.locator("input[name='password'], input[type='password']").first.fill(password)
                page.locator("button[type='submit'], button:has-text('Log in')").first.click()
                page.wait_for_timeout(3000)
            except Exception:
                pass
        elif has_session:
            page.goto("https://wellfound.com/jobs", wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(1000)
            if "login" in page.url.lower():
                log.warning("Wellfound: session expired, set up Google session in dashboard")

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
            if score < MIN_SCORE_TO_APPLY:
                log_fn(job, score, "skipped_low_score", f"Score {score} < {min_score}")
                continue

            log.info(f"Wellfound → {job['company']} | {job['title']} | score={score}")
            result = apply_wellfound_job(page, job, resume_path, _candidate)
            status = result.get("status", "unknown")
            log_fn(job, score, status, result.get("detail", ""))

            if status == "applied":
                applied_count += 1
                already_applied.add(job["url"])
                log.info("  ✅ Applied on Wellfound")
            else:
                log.warning(f"  ❌ {status}: {result.get('detail','')[:60]}")

            new_jobs.append(job)
            time.sleep(2)

        ctx.close()
        browser.close()
        return new_jobs, applied_count

    except Exception as e:
        log.error(f"Wellfound run error: {e}")
        if browser:
            browser.close()
        return [], 0
    finally:
        with_stealth.__exit__(None, None, None)
