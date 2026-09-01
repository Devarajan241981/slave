"""
One-time Google OAuth session setup per portal.
Opens a real visible browser, user clicks "Sign in with Google",
completes the flow manually, cookies are saved for all future runs.

Run from dashboard: Settings → Sessions → "Setup [Portal]"
Or CLI: python3 session_setup.py naukri
"""

import json
import sys
import time
import logging
from pathlib import Path
from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)
BASE = Path(__file__).parent

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

PORTALS = {
    "naukri": {
        "name": "Naukri",
        "login_url": "https://www.naukri.com/nlogin/login",
        "google_btn": "button:has-text('Google'), a:has-text('Google'), [class*='google'], img[alt*='Google']",
        "success_check": lambda url: "naukri.com" in url and "nlogin/login" not in url and url != "about:blank",
        "cookies_file": BASE / "naukri_cookies.json",
    },
    "linkedin": {
        "name": "LinkedIn",
        "login_url": "https://www.linkedin.com/login",
        "google_btn": "a:has-text('Sign in with Google'), button:has-text('Sign in with Google'), [data-tracking-control-name*='google']",
        "success_check": lambda url: "linkedin.com" in url and "/login" not in url and "accounts.google" not in url and url != "about:blank",
        "cookies_file": BASE / "linkedin_cookies.json",
    },
    "internshala": {
        "name": "Internshala",
        "login_url": "https://internshala.com/student/login",
        "google_btn": "a:has-text('Google'), button:has-text('Google'), .google-login, [href*='google']",
        "success_check": lambda url: any(k in url for k in ["dashboard", "student/home", "internshala.com/student"]),
        "cookies_file": BASE / "internshala_cookies.json",
    },
    # Wellfound blocked — Cloudflare rejects Playwright browsers on login page
    "cutshort": {
        "name": "Cutshort",
        "login_url": "https://cutshort.io/login",
        "google_btn": "button:has-text('Google'), a:has-text('Google'), [class*='google']",
        "success_check": lambda url: any(k in url for k in ["cutshort.io/app", "cutshort.io/dashboard", "cutshort.io/jobs"]),
        "cookies_file": BASE / "cutshort_cookies.json",
    },
    "instahyre": {
        "name": "Instahyre",
        "login_url": "https://www.instahyre.com/login/",
        "google_btn": "a:has-text('Google'), button:has-text('Google'), [class*='google']",
        "success_check": lambda url: "instahyre.com" in url and "/login" not in url and url != "about:blank",
        "cookies_file": BASE / "instahyre_cookies.json",
    },
    "indeed": {
        "name": "Indeed India",
        "login_url": "https://in.indeed.com/account/login",
        "google_btn": "a:has-text('Google'), button:has-text('Continue with Google'), [data-tn-element*='google']",
        "success_check": lambda url: any(k in url for k in ["indeed.com/myjobs", "indeed.com/profile", "indeed.com/?", "in.indeed.com/"]) and "login" not in url,
        "cookies_file": BASE / "indeed_cookies.json",
    },
}


def setup_portal_session(portal_key: str, on_status=None) -> bool:
    """
    Open a visible browser for the portal, wait for user to complete Google login,
    save cookies. Returns True on success.
    """
    if portal_key not in PORTALS:
        if on_status:
            on_status(f"Unknown portal: {portal_key}")
        return False

    cfg = PORTALS[portal_key]

    def status(msg):
        print(msg)
        if on_status:
            on_status(msg)

    status(f"Opening {cfg['name']} login page...")

    # Extract the portal's own domain for fallback checks
    from urllib.parse import urlparse
    portal_domain = urlparse(cfg["login_url"]).hostname  # e.g. "www.instahyre.com"
    portal_domain_base = ".".join(portal_domain.split(".")[-2:])  # e.g. "instahyre.com"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        ctx = browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1280, "height": 800},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        page = ctx.new_page()

        # Remove automation signals
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => false });
        """)

        page.goto(cfg["login_url"], wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        # Check if already logged in
        if cfg["success_check"](page.url):
            status(f"✅ Already logged in to {cfg['name']}! Saving session...")
            cfg["cookies_file"].write_text(json.dumps(ctx.cookies()))
            ctx.close(); browser.close()
            return True

        # Try to find and click "Sign in with Google"
        google_btn = page.locator(cfg["google_btn"]).first
        if google_btn.count() > 0:
            status(f"Found 'Sign in with Google' button — clicking it...")
            try:
                google_btn.click()
                page.wait_for_timeout(2000)
            except Exception:
                pass
        else:
            status(f"No Google button found automatically. Please click 'Sign in with Google' manually.")

        status(f"\n{'='*50}")
        status(f"👆 Please complete Google sign-in in the browser window.")
        status(f"   The window will close automatically when done.")
        status(f"{'='*50}\n")

        # Wait up to 3 minutes for successful login
        timeout = 180
        initial_url = cfg["login_url"]
        last_url = initial_url
        stable_count = 0

        for i in range(timeout):
            time.sleep(1)
            try:
                current_url = page.url

                # Primary check: portal says we're in
                if cfg["success_check"](current_url):
                    status(f"\n✅ Successfully logged in to {cfg['name']}!")
                    cookies = ctx.cookies()
                    cfg["cookies_file"].write_text(json.dumps(cookies))
                    status(f"   Session saved ({len(cookies)} cookies)")
                    time.sleep(1)
                    ctx.close(); browser.close()
                    return True

                # Fallback: URL changed away from login page, back on portal domain, stabilised 3s
                if current_url != last_url:
                    last_url = current_url
                    stable_count = 0
                elif (current_url != initial_url
                      and portal_domain_base in current_url          # must be on the portal's own domain
                      and "accounts.google" not in current_url):
                    stable_count += 1
                    if stable_count >= 3:
                        # Verify we have real auth cookies from the portal domain (not just analytics)
                        all_cookies = ctx.cookies()
                        portal_cookies = [c for c in all_cookies if portal_domain_base in c.get("domain", "")]
                        auth_names = {"sessionid", "session", "auth", "token", "jwt", "sid", "user_id",
                                      "csrftoken", "access", "refresh", "_session", "candidate"}
                        has_auth = any(any(a in c["name"].lower() for a in auth_names) for c in portal_cookies)
                        if has_auth or len(portal_cookies) >= 3:
                            status(f"\n✅ Detected login (URL stabilised) — saving {len(all_cookies)} cookies")
                            cfg["cookies_file"].write_text(json.dumps(all_cookies))
                            time.sleep(1)
                            ctx.close(); browser.close()
                            return True

            except Exception:
                # Browser closed by user — save whatever cookies we have
                try:
                    cookies = ctx.cookies()
                    if len(cookies) > 5:
                        cfg["cookies_file"].write_text(json.dumps(cookies))
                        status(f"✅ Browser closed — saved {len(cookies)} cookies")
                        return True
                except Exception:
                    pass
                break

            if i % 15 == 0 and i > 0:
                status(f"   Still waiting... ({timeout - i}s remaining)")

        # Last attempt: only save if we're currently on the portal's domain
        try:
            current_url = page.url
            cookies = ctx.cookies()
            if portal_domain_base in current_url and len(cookies) > 5:
                cfg["cookies_file"].write_text(json.dumps(cookies))
                status(f"✅ Saved session ({len(cookies)} cookies)")
                ctx.close(); browser.close()
                return True
        except Exception:
            pass

        status(f"❌ Timed out. Please try again.")
        try:
            ctx.close(); browser.close()
        except Exception:
            pass
        return False


def get_session_status() -> dict:
    """Return which portals have saved sessions."""
    result = {}
    for key, cfg in PORTALS.items():
        cookies_file = cfg["cookies_file"]
        if cookies_file.exists():
            try:
                cookies = json.loads(cookies_file.read_text())
                # Check if any session cookies exist
                session_cookies = [c for c in cookies if c.get("name") in
                                   ["JSESSIONID", "li_at", "auth_token", "session", "sid",
                                    "_session", "user_id", "access_token", "naukri_token",
                                    "JWT", "token", "authToken"]]
                result[key] = {
                    "has_session": len(cookies) > 0,
                    "cookie_count": len(cookies),
                    "name": cfg["name"],
                }
            except Exception:
                result[key] = {"has_session": False, "cookie_count": 0, "name": cfg["name"]}
        else:
            result[key] = {"has_session": False, "cookie_count": 0, "name": cfg["name"]}
    return result


def load_cookies_for_portal(ctx, portal_key: str) -> bool:
    """Load saved cookies into a browser context. Returns True if cookies were loaded."""
    if portal_key not in PORTALS:
        return False
    cookies_file = PORTALS[portal_key]["cookies_file"]
    if not cookies_file.exists():
        return False
    try:
        cookies = json.loads(cookies_file.read_text())
        ctx.add_cookies(cookies)
        return True
    except Exception:
        return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) < 2:
        print("Usage: python3 session_setup.py <portal>")
        print(f"Available portals: {', '.join(PORTALS.keys())}")
        sys.exit(1)
    portal = sys.argv[1].lower()
    success = setup_portal_session(portal)
    sys.exit(0 if success else 1)
