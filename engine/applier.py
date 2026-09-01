"""
Playwright-based job application engine.
Handles Greenhouse, Lever, Ashby with robust form filling.
"""

import logging
import time
from pathlib import Path

log = logging.getLogger(__name__)

import random

_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36",
]
USER_AGENT = _USER_AGENTS[0]

# ── Default CANDIDATE (overridden at runtime by SaaS user profile) ────────────
try:
    from candidate_profile import CANDIDATE as _DEFAULT_CANDIDATE
except ImportError:
    _DEFAULT_CANDIDATE = {}

_CANDIDATE: dict = {}  # set by set_candidate() before each run
_JOB: dict = {}       # set by set_job() before each application
_COVER_LETTER_CACHE: str = ""  # cached LLM cover letter for current job


def set_candidate(profile: dict):
    """Called by agent.py to inject the current user's profile."""
    global _CANDIDATE
    _CANDIDATE = profile


def set_job(job: dict):
    """Set the current job context so LLM can generate tailored answers."""
    global _JOB, _COVER_LETTER_CACHE
    _JOB = job
    _COVER_LETTER_CACHE = ""  # reset cache when job changes


def _c(key: str, fallback: str = "") -> str:
    return _CANDIDATE.get(key) or _DEFAULT_CANDIDATE.get(key) or fallback


# ── Cover letter / generic answers ───────────────────────────────────────────

def _cover_letter() -> str:
    global _COVER_LETTER_CACHE
    # Try LLM-generated cover letter first (cached per job)
    if not _COVER_LETTER_CACHE and _JOB:
        try:
            from llm_tailor import get_cover_letter, is_configured
            if is_configured(_CANDIDATE):
                _COVER_LETTER_CACHE = get_cover_letter(_CANDIDATE, _JOB)
        except Exception:
            pass

    if _COVER_LETTER_CACHE:
        return _COVER_LETTER_CACHE

    # Rule-based fallback
    name = f"{_c('first_name')} {_c('last_name')}".strip() or "I"
    title = _c("current_title", "Software Engineer")
    exp = _c("years_experience", "1")
    skills = ", ".join((_c("skills_csv", "Python, Django, FastAPI, PostgreSQL")).split(",")[:4])
    loc = _c("location", "Bangalore, India")
    notice = _c("notice_period", "Immediate")
    co = _JOB.get("company", "your company") if _JOB else "your company"
    return (
        f"I am {name}, a {title} with {exp} year(s) of experience in {skills}. "
        f"I am {notice.lower()} joiner based in {loc}, excited about contributing to {co}. "
        f"My background includes building scalable REST APIs, working with cloud infrastructure, "
        f"and collaborating cross-functionally to ship production features."
    )


def _answer(label: str, field_type: str = "text") -> str:
    lbl = label.lower().strip()

    # Personal
    if any(k in lbl for k in ["first name", "first_name", "given name"]):
        return _c("first_name")
    if any(k in lbl for k in ["last name", "last_name", "family name", "surname"]):
        return _c("last_name")
    if "full name" in lbl or "your name" in lbl or lbl.strip() == "name":
        return f"{_c('first_name')} {_c('last_name')}"
    if "email" in lbl:
        return _c("email")
    if "phone" in lbl or "mobile" in lbl or "contact number" in lbl:
        return _c("phone")

    # Links
    if "linkedin" in lbl:
        return _c("linkedin")
    if "github" in lbl:
        return _c("github")
    if "portfolio" in lbl or "website" in lbl or "personal url" in lbl:
        return _c("portfolio") or _c("linkedin")

    # Location
    if any(k in lbl for k in ["city", "location", "where are you", "current location", "based"]):
        return _c("location", "Bangalore, India")
    if "country" in lbl and "sponsor" not in lbl:
        return "India"
    if "state" in lbl or "province" in lbl:
        return "Karnataka"
    if "zip" in lbl or "postal" in lbl or "pin" in lbl:
        return "560001"

    # Compensation
    if any(k in lbl for k in ["salary", "ctc", "compensation", "expected", "desired pay", "rate"]):
        ectc = _c("expected_ctc", "")
        # Reject single-digit placeholder values (e.g. "4" from an unfilled profile field)
        if ectc and len(str(ectc).strip()) == 1 and str(ectc).strip().isdigit():
            ectc = ""
        return ectc if ectc else "As per company standards"
    if "current ctc" in lbl or "current salary" in lbl:
        return _c("current_ctc", "As per company standards")

    # Experience threshold gates: "Do you have 5+ years?" → No if user is below threshold
    import re as _re_yr
    _yr_gate = _re_yr.search(r'(\d+)\s*\+?\s*(?:plus\s*)?year', lbl)
    if _yr_gate and any(k in lbl for k in ["do you have", "have you", "are you", "minimum", "at least"]):
        required = int(_yr_gate.group(1))
        try:
            actual = int(float(_c("years_raw", "0") or "0"))
        except Exception:
            actual = 0
        if actual < required:
            return "No"

    # "How many years" → return exact years count
    if "how many years" in lbl and any(k in lbl for k in ["experience", "exp", "worked"]):
        return _c("years_raw", "1")

    # Standalone "Years of Experience" fields (not "Do you have X+ years?")
    if "years" in lbl and any(k in lbl for k in ["experience", "exp", "worked"]) \
            and not any(k in lbl for k in ["do you have", "have you", "are you", "5+", "6+", "7+", "8+", "10+"]):
        return _c("years_raw", "1")
    if "notice" in lbl or "joining" in lbl or "availability" in lbl:
        return _c("notice_period", "Immediate")
    if "current company" in lbl or "current employer" in lbl or "present company" in lbl:
        return _c("current_company", "Currently looking for opportunities")
    if any(k in lbl for k in ["school", "college", "university", "institution"]):
        return _c("college", "")
    if "degree" in lbl:
        return _c("degree", "Bachelor of Engineering")
    if any(k in lbl for k in ["major", "field of study", "discipline", "branch", "specialization"]):
        return _c("major", "Computer Science")
    if "graduation" in lbl or "passed out" in lbl or "batch" in lbl:
        return _c("graduation_year", "2024")

    # Hard NO patterns — must come before any YES logic
    # Sponsorship: check BEFORE generic "visa" check
    if "sponsor" in lbl:
        return "No"
    # Questions we must never falsely affirm
    NO_HARD = [
        "terminated", "fired", "dismissed", "criminal", "conviction", "felony",
        "background check failed", "driving licen", "driver's licen", "dui",
        "security clearance", "secret clearance", "top secret",
        "non-compete", "conflict of interest",
    ]
    if any(k in lbl for k in NO_HARD):
        return "No"

    # Work authorization (separate from sponsorship)
    if "authorize" in lbl or "authorised" in lbl or "work permit" in lbl:
        return "Yes"
    # "visa" alone (not "visa sponsorship") → authorized to work
    if "visa" in lbl and "sponsor" not in lbl:
        return "Yes"

    # Relocation / flexibility
    if any(k in lbl for k in ["relocat", "willing to move", "open to travel"]):
        return "Yes"
    if "remote" in lbl and "prefer" in lbl:
        return _c("work_type_pref", "Open to remote or hybrid")
    if "how did you hear" in lbl or "referred by" in lbl:
        return "Online job board"

    # Tech stack NO — word-boundary-safe: check for word surrounded by non-alpha
    import re as _re
    TECH_NO_WORDS = ["java", "c\\+\\+", "c#", "\\.net", "ruby", "php", "swift",
                     "android", "ios", "salesforce", "sap", "cobol", "mainframe"]
    for pat in TECH_NO_WORDS:
        if _re.search(r'(?<![a-z])' + pat + r'(?![a-z])', lbl):
            # Only return No if the user doesn't have this skill
            skill_lower = {s.lower() for s in (_CANDIDATE.get("skills_list") or [])}
            # Map pattern back to skill name
            base = pat.replace("\\+\\+", "++").replace("\\.", ".").replace("\\#", "#")
            if base not in skill_lower:
                return "No"

    # YES for known-good candidate skills explicitly mentioned
    user_skills_lower = [s.lower() for s in (_CANDIDATE.get("skills_list") or [])]
    for skill in user_skills_lower:
        if skill and len(skill) > 2 and skill in lbl:
            return "Yes"

    # Generic YES heuristics — only for clearly safe patterns
    SAFE_YES = ["experience with", "familiar with", "worked with", "knowledge of",
                "proficient", "skilled in", "comfortable working", "authorized to work",
                "eligible to work", "legally permitted", "right to work"]
    if any(t in lbl for t in SAFE_YES):
        return "Yes"

    # "are you", "can you", "do you", "have you" are too broad on their own
    # Only fire if combined with a known-good context
    POSITIVE_CONTEXT = ["python", "django", "fastapi", "backend", "full stack", "fullstack",
                        "rest api", "postgresql", "react", "docker", "aws", "git", "agile",
                        "relocat", "work from home", "remote", "hybrid", "immediate",
                        "authorize", "authoris", "eligible", "legally"]
    if any(q in lbl for q in ["are you", "can you", "do you have", "have you"]):
        if any(ctx in lbl for ctx in POSITIVE_CONTEXT):
            return "Yes"

    # Cover letter / open ended — only fire for clearly open-ended prompts
    is_open_ended = any(k in lbl for k in ["cover letter", "why do you", "why are you", "motivat",
                                             "tell us about yourself", "describe yourself",
                                             "about yourself", "introduction", "essay",
                                             "background", "passion", "goal", "objective",
                                             "tell us why", "why this role", "why this company"])
    if is_open_ended or (field_type == "textarea" and len(lbl) > 15):
        try:
            from llm_tailor import get_question_answer, is_configured
            if is_configured(_CANDIDATE) and _JOB and len(lbl) > 5:
                ans = get_question_answer(label, _CANDIDATE, _JOB)
                if ans:
                    return ans
        except Exception:
            pass
        return _cover_letter()

    # Unknown field — return empty rather than risk submitting a wrong answer
    return ""


# ── Browser factory ────────────────────────────────────────────────────────────

def _browser():
    from playwright.sync_api import sync_playwright
    try:
        from playwright_stealth import stealth_sync
    except ImportError:
        stealth_sync = None

    ua = random.choice(_USER_AGENTS)
    # Slightly vary viewport so fingerprint differs each session
    w = random.randint(1280, 1440)
    h = random.randint(740, 820)

    pw = sync_playwright().start()
    browser = pw.chromium.launch(
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--disable-plugins-discovery",
            "--no-first-run",
            "--no-default-browser-check",
        ]
    )
    ctx = browser.new_context(
        user_agent=ua,
        viewport={"width": w, "height": h},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
        java_script_enabled=True,
        accept_downloads=False,
        extra_http_headers={"Accept-Language": "en-IN,en;q=0.9"},
    )
    page = ctx.new_page()
    page.add_init_script("""
        Object.defineProperty(navigator,'webdriver',{get:()=>undefined});
        Object.defineProperty(navigator,'plugins',{get:()=>[1,2,3,4,5]});
        Object.defineProperty(navigator,'languages',{get:()=>['en-IN','en']});
        window.chrome={runtime:{}};
    """)
    if stealth_sync:
        stealth_sync(page)
    return pw, browser, ctx, page


def _close(pw, browser, ctx):
    try:
        ctx.close(); browser.close(); pw.stop()
    except Exception:
        pass


# ── Generic helpers ────────────────────────────────────────────────────────────

def _fill(page, selector: str, value: str):
    """Fill a text/tel/email input — tries each comma-split selector."""
    if not value:
        return
    for sel in [s.strip() for s in selector.split(",")]:
        try:
            el = page.locator(sel).first
            if el.count() and el.is_visible():
                el.fill(value)
                return
        except Exception:
            pass


def _select_option(page, selector: str, value_hints: list[str]):
    """
    Try to pick the best matching <select> option from a list of hint strings.
    Tries each hint in order, case-insensitive partial match.
    """
    try:
        el = page.locator(selector).first
        if not el.count():
            return
        options = el.evaluate(
            "el => Array.from(el.options).map(o=>({value:o.value,text:o.text.trim()}))"
        )
        for hint in value_hints:
            h = hint.lower()
            for opt in options:
                if h in opt["text"].lower() or h in opt["value"].lower():
                    el.select_option(value=opt["value"])
                    return
        # fallback: pick first non-empty option
        non_empty = [o for o in options if o["value"] not in ("", "0", "null")]
        if non_empty:
            el.select_option(value=non_empty[0]["value"])
    except Exception:
        pass


def _page_blocked(page) -> bool:
    """
    Detect actual bot-blocking / CAPTCHA challenge pages.
    Must be a real challenge, not just a page that includes reCAPTCHA scripts.
    """
    try:
        url = page.url.lower()
        # Cloudflare challenge URL patterns
        if "challenge.cloudflare.com" in url or "cf_chl_" in url:
            return True

        title = (page.title() or "").lower()
        # Cloudflare "Just a moment..." / "Attention Required"
        if any(t in title for t in ["just a moment", "attention required", "ddos-guard", "security check"]):
            return True

        content = page.content().lower()
        # Hard block pages — 403/access denied with no form content
        if ("403 forbidden" in content or "access denied" in content) and "application" not in content:
            return True

        # Cloudflare browser verification challenge (actual challenge, not scripts)
        if "cf-browser-verification" in content and "challenge-form" in content:
            return True

        # Visible CAPTCHA challenge iframe (not just a script tag with recaptcha)
        # A real challenge has a visible iframe from recaptcha challenge domain
        if "accounts.google.com/recaptcha/api2/bframe" in content:
            return True

        return False
    except Exception:
        return False


def _is_success(page) -> bool:
    """Return True if page looks like an application confirmation."""
    try:
        content = page.content().lower()
        url = page.url.lower()
        success_kw = [
            "thank you", "application received", "successfully submitted",
            "we'll be in touch", "we will review", "application complete",
            "you have applied", "your application has been", "submitted successfully",
            "application submitted", "got your application", "hear from us",
            "thanks for applying", "thanks for your application", "we received",
            "application is under review", "review your application", "we've received",
            "application is being reviewed", "shortlisted", "keep you posted",
            "keep an eye on", "check your email", "confirmation email",
        ]
        url_kw = ["thank", "confirm", "success", "submitted", "applied", "complete",
                  "received", "review", "acknowledged"]
        return (
            any(k in content for k in success_kw)
            or any(k in url for k in url_kw)
        )
    except Exception:
        return False


def _has_form_errors(page) -> list[str]:
    """Return list of visible form error texts (max 5). Uses specific selectors only."""
    try:
        errors = page.evaluate("""
        () => {
            // Use SPECIFIC selectors only — avoid [class*="error"] which matches
            // analytics wrappers, error-boundary divs, etc. and creates false positives
            const sels = [
                '.error-message',
                '.field_error',
                '.validation-error',
                '.invalid-feedback',
                '.help-block.error',
                'span.error',
                'p.error',
                '[data-field-error]',
                '.field--error',
                '.form-field-error',
            ];
            const seen = new Set(), out = [];
            for (const sel of sels) {
                for (const el of document.querySelectorAll(sel)) {
                    // Only count elements that are visible and have meaningful text
                    const r = el.getBoundingClientRect();
                    if (r.width === 0 || r.height === 0) continue;
                    const t = el.innerText?.trim();
                    if (t && t.length > 2 && t.length < 300 && !seen.has(t)) {
                        seen.add(t); out.push(t);
                        if (out.length >= 5) return out;
                    }
                }
            }
            return out;
        }
        """)
        return errors or []
    except Exception:
        return []


# ── EEO / compliance question handler ─────────────────────────────────────────

def _fill_eeo(page) -> None:
    """
    Handle EEO (Equal Employment Opportunity) select fields.
    These are required on nearly every US company's Greenhouse form and are
    the #1 reason forms silently fail.
    Picks 'Decline to self identify' / 'Prefer not to say' / first option.
    """
    EEO_TRIGGERS = [
        "gender", "race", "ethnicity", "veteran", "disability",
        "hispanic", "latino", "aboriginal", "indigenous", "identify",
        "orientation", "religion", "pronouns",
    ]
    DECLINE_PHRASES = [
        "decline", "prefer not", "don't wish", "do not wish",
        "choose not", "not disclose", "no answer", "prefer not to say",
        "i don't wish", "not to disclose", "rather not say",
    ]
    try:
        selects = page.evaluate("""
        () => Array.from(document.querySelectorAll('select')).map(s => ({
            id: s.id, name: s.name,
            label: (document.querySelector('label[for="'+s.id+'"]')?.innerText ||
                    s.closest('[class*="question"],[class*="field"]')
                      ?.querySelector('label,legend')?.innerText || '').toLowerCase(),
            options: Array.from(s.options).map(o => ({value:o.value, text:o.text.trim()})),
            value: s.value,
        }))
        """)
        for s in selects:
            if s["value"]:
                continue  # already filled
            lbl = s["label"]
            if not any(t in lbl for t in EEO_TRIGGERS):
                continue
            opts = s["options"]
            # Try to pick "decline"
            chosen = None
            for o in opts:
                ot = o["text"].lower()
                if any(p in ot for p in DECLINE_PHRASES):
                    chosen = o["value"]; break
            # Fallback: first non-empty
            if not chosen:
                non_empty = [o for o in opts if o["value"] not in ("", "0")]
                if non_empty:
                    chosen = non_empty[0]["value"]
            if chosen:
                sel = f"#{s['id']}" if s["id"] else f"[name='{s['name']}']"
                try:
                    page.locator(sel).first.select_option(value=chosen)
                except Exception:
                    pass
    except Exception:
        pass


# ── Generic select filler (non-EEO) ──────────────────────────────────────────

def _fill_all_selects(page) -> None:
    """
    Fill any unfilled <select> using the label heuristic.
    Handles country, degree, location, etc.
    """
    try:
        selects = page.evaluate("""
        () => Array.from(document.querySelectorAll('select')).map(s => ({
            id: s.id, name: s.name,
            label: (document.querySelector('label[for="'+s.id+'"]')?.innerText ||
                    s.closest('[class*="question"],[class*="field"],[class*="group"]')
                      ?.querySelector('label,legend')?.innerText || '').toLowerCase().trim(),
            options: Array.from(s.options).map(o=>({value:o.value,text:o.text.trim()})),
            currentValue: s.value,
        }))
        """)
        for s in selects:
            if s["currentValue"]:
                continue
            lbl = s["label"]
            opts = s["options"]
            if not opts:
                continue

            chosen = None
            sel_str = f"#{s['id']}" if s["id"] else f"[name='{s['name']}']" if s["name"] else None
            if not sel_str:
                continue

            if "country" in lbl or s["id"] in ("country", "country_id"):
                import re as _re_cs
                for o in opts:
                    ot = o["text"].lower()
                    ov = o["value"].lower()
                    # Exact value match OR word-boundary text match; avoids "British Indian Ocean Territory"
                    if ov in ("in", "ind", "india") or _re_cs.search(r'\bindia\b', ot):
                        chosen = o["value"]; break

            elif any(k in lbl for k in ["degree", "education level", "highest"]):
                hints = ["bachelor", "be", "b.tech", "b.e", "undergraduate"]
                for h in hints:
                    for o in opts:
                        if h in o["text"].lower():
                            chosen = o["value"]; break
                    if chosen:
                        break

            elif any(k in lbl for k in ["discipline", "major", "field of study", "branch"]):
                hints = ["computer", "cs", "it", "information", "software", "engineering"]
                for h in hints:
                    for o in opts:
                        if h in o["text"].lower():
                            chosen = o["value"]; break
                    if chosen:
                        break

            elif any(k in lbl for k in ["state", "province"]):
                hints = ["karnataka"]
                for h in hints:
                    for o in opts:
                        if h in o["text"].lower():
                            chosen = o["value"]; break
                    if chosen:
                        break

            elif any(k in lbl for k in ["notice", "joining", "availability"]):
                hints = ["immediate", "0", "15 days", "joining immediately"]
                for h in hints:
                    for o in opts:
                        if h in o["text"].lower():
                            chosen = o["value"]; break
                    if chosen:
                        break

            elif any(k in lbl for k in ["experience", "years"]):
                hints = ["0-1", "1", "fresher", "less than 1", "1 year", "0 to 1"]
                exp = _c("years_raw", "1")
                hints = [exp] + hints
                for h in hints:
                    for o in opts:
                        if h in o["text"].lower() or h == o["value"].lower():
                            chosen = o["value"]; break
                    if chosen:
                        break

            # Generic: pick first non-empty non-placeholder option
            if not chosen:
                non_empty = [o for o in opts if o["value"] not in ("", "0", "null", "undefined", "select")]
                # Skip if it looks like a placeholder question
                if non_empty and len(non_empty) > 0:
                    # Only auto-select if label suggests it's required info
                    required_labels = ["country", "state", "degree", "education",
                                       "experience", "notice", "hear about", "source"]
                    if any(k in lbl for k in required_labels):
                        chosen = non_empty[0]["value"]

            if chosen:
                try:
                    page.locator(sel_str).first.select_option(value=chosen)
                except Exception:
                    pass
    except Exception:
        pass


# ── Radio / checkbox helpers ──────────────────────────────────────────────────

def _fill_radios(page) -> None:
    try:
        groups = page.evaluate("""
        () => {
            const seen = new Set(), out = [];
            document.querySelectorAll('input[type="radio"]').forEach(r => {
                if (seen.has(r.name)) return;
                seen.add(r.name);
                const groupEl = r.closest('fieldset,[class*="question"],[class*="group"]');
                const legend = groupEl?.querySelector('legend,label')?.innerText?.toLowerCase()||'';
                const opts = Array.from(document.querySelectorAll('input[name="'+r.name+'"]')).map(o=>({
                    id:o.id, value:o.value, checked:o.checked,
                    label:(document.querySelector('label[for="'+o.id+'"]')?.innerText||o.value).trim()
                }));
                out.push({name:r.name, legend, opts});
            });
            return out;
        }
        """)
        for g in groups:
            opts = g["opts"]
            if not opts or any(o["checked"] for o in opts):
                continue  # already answered
            legend = g["legend"]
            chosen = None

            # EEO style — pick "no" / "prefer not"
            eeo_triggers = ["veteran", "disability", "gender", "race", "ethnicity", "identify"]
            if any(t in legend for t in eeo_triggers):
                for o in opts:
                    if any(p in o["label"].lower() for p in ["no", "prefer not", "decline", "not to"]):
                        chosen = o["id"]; break

            # Use _answer() to decide Yes/No based on the question label
            if not chosen:
                ans = _answer(legend, "radio").lower()
                if ans in ("yes", "true", "1"):
                    for o in opts:
                        if o["value"].lower() in ("yes", "true", "1") or "yes" in o["label"].lower():
                            chosen = o["id"]; break
                elif ans in ("no", "false", "0"):
                    for o in opts:
                        if o["value"].lower() in ("no", "false", "0") or o["label"].lower() == "no":
                            chosen = o["id"]; break
                # If _answer returns "" for unknown question, leave it unanswered

            if chosen:
                try:
                    page.locator(f"#{chosen}").check(force=True)
                except Exception:
                    pass
    except Exception:
        pass


def _fill_checkboxes(page) -> None:
    """Handle checkbox groups (e.g. salary bands, skill sets)."""
    try:
        groups = page.evaluate("""
        () => {
            const seen = new Set(), out = [];
            document.querySelectorAll('input[type="checkbox"]').forEach(el => {
                const base = el.name.replace(/\\[\\]$/,'');
                if (seen.has(base)) return;
                seen.add(base);
                const groupLabel = el.closest('[class*="question"],[class*="field"]')
                    ?.querySelector('label,legend')?.innerText?.toLowerCase()||'';
                const opts = Array.from(document.querySelectorAll('input[name="'+el.name+'"]')).map(o=>({
                    id:o.id, value:o.value, checked:o.checked,
                    label:(document.querySelector('label[for="'+o.id+'"]')?.innerText||'').trim()
                }));
                out.push({name:el.name, groupLabel, opts});
            });
            return out;
        }
        """)
        for g in groups:
            if any(o["checked"] for o in g["opts"]):
                continue
            opts = g["opts"]
            lbl = g["groupLabel"]
            chosen_id = None
            # Salary band → pick a mid-range option
            if any(k in lbl for k in ["salary", "ctc", "compensation", "lpa", "lac"]):
                for o in opts:
                    ot = o["label"]
                    if any(n in ot for n in ["10", "11", "12", "15", "20"]):
                        chosen_id = o["id"]; break
            if not chosen_id and opts:
                chosen_id = opts[0]["id"]
            if chosen_id:
                try:
                    page.locator(f"#{chosen_id}").check(force=True)
                except Exception:
                    pass
    except Exception:
        pass


# ── Custom question filler (text/textarea) ────────────────────────────────────

def _fill_text_questions(page, id_prefix: str = "question_") -> None:
    """Fill id^=question_ style text/textarea inputs (Greenhouse)."""
    try:
        items = page.evaluate(f"""
        () => Array.from(document.querySelectorAll(
            'input[id^="{id_prefix}"]:not([type=hidden]):not([type=file]):not([type=checkbox]):not([type=radio]),
             textarea[id^="{id_prefix}"]'
        )).map(el => ({{
            id: el.id, tag: el.tagName, value: el.value,
            label: (document.querySelector('label[for="'+el.id+'"]')?.innerText||'').trim()
        }}))
        """)
        for item in items:
            if item["value"]:
                continue
            answer = _answer(item["label"], item["tag"].lower())
            try:
                page.locator(f"#{item['id']}").first.fill(answer)
            except Exception:
                pass
    except Exception:
        pass


def _fill_all_text_inputs(page) -> None:
    """
    Catch-all: fill any visible, unfilled text/tel/email/textarea input
    that has a label, using _answer(). Uses the React native-setter approach
    so fills survive re-renders of controlled components (e.g. Greenhouse
    question_ fields that reset with plain .fill()).
    """
    _REACT_FILL_JS = """
    (args) => {
        const [elId, elName, proto, value] = args;
        const el = elId
            ? document.getElementById(elId)
            : document.querySelector('[name="' + elName + '"]');
        if (!el) return false;
        const setter = Object.getOwnPropertyDescriptor(window[proto].prototype, 'value')?.set;
        if (setter) setter.call(el, value);
        else el.value = value;
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
    }
    """
    try:
        items = page.evaluate("""
        () => Array.from(document.querySelectorAll(
            'input[type="text"]:not([type=hidden]),input[type="tel"],input[type="email"],input[type="url"],input[type="number"],textarea'
        )).filter(el => {
            if (el.offsetParent === null) return false;
            // Skip ALL combobox search inputs — they're React Select boxes filled via
            // _fill_greenhouse_comboboxes. Direct fills trigger dropdown opens and
            // React re-renders that reset other controlled inputs.
            if (el.getAttribute('role') === 'combobox') return false;
            return true;
        }).map(el => ({
            id: el.id, name: el.name, tag: el.tagName, type: el.type||'text',
            value: el.value,
            label: (document.querySelector('label[for="'+el.id+'"]')?.innerText ||
                    el.closest('[class*="field"],[class*="question"],[class*="form-group"]')
                      ?.querySelector('label,legend')?.innerText ||
                    el.placeholder || '').trim()
        }))
        """)
        for item in items:
            if item["value"]:
                continue
            lbl = item["label"]
            if not lbl:
                continue
            answer = _answer(lbl, item["tag"].lower())
            if not answer:
                continue
            if not item["id"] and not item["name"]:
                continue
            proto = "HTMLTextAreaElement" if item["tag"] == "TEXTAREA" else "HTMLInputElement"
            try:
                page.evaluate(_REACT_FILL_JS, [item["id"], item["name"], proto, answer])
            except Exception:
                pass
    except Exception:
        pass


# ── Upload resume ──────────────────────────────────────────────────────────────

def _upload_resume(page, resume_path: str) -> bool:
    if not resume_path:
        log.warning("upload_resume: no resume_path provided — Greenhouse/Lever will fail validation")
        return False
    if not Path(resume_path).exists():
        log.warning(f"upload_resume: file not found on disk: {resume_path}")
        return False
    try:
        # Try the most common file input selectors
        selectors = [
            "input[type='file']",
            "input[accept*='pdf']",
            "input[name*='resume']",
            "#resume",
        ]
        for sel in selectors:
            el = page.locator(sel).first
            if el.count():
                el.set_input_files(resume_path)
                page.wait_for_timeout(1200)
                return True
    except Exception:
        pass
    return False


# ── Submit form ───────────────────────────────────────────────────────────────

def _submit(page) -> bool:
    """Click the form submit button. Handles multi-step forms (Next → Next → Submit)."""
    SUBMIT_SELS = [
        "input[type='submit']",
        "button[type='submit']",
        "button:has-text('Submit Application')",
        "button:has-text('Submit my Application')",
        "button:has-text('Submit')",
        "button:has-text('Apply Now')",
        "button:has-text('Apply')",
        "button:has-text('Send Application')",
        "button:has-text('Send My Application')",
        "button:has-text('Complete Application')",
        "button:has-text('Finish')",
        "[data-qa='btn-submit']",
        "[data-qa='submit-button']",
        ".submit-application",
        "#submit-application",
    ]
    NEXT_SELS = [
        "button:has-text('Next')",
        "button:has-text('Continue')",
        "button:has-text('Proceed')",
        "button[type='button']:has-text('Next')",
        "[data-qa='btn-next']",
    ]

    for _step in range(5):
        # Scroll to bottom — sticky submit buttons only appear in viewport
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(300)
        except Exception:
            pass

        for sel in SUBMIT_SELS:
            try:
                el = page.locator(sel).last
                if el.count() and el.is_visible():
                    el.scroll_into_view_if_needed(timeout=3000)
                    el.click(timeout=8000, force=True)
                    return True
            except Exception:
                pass

        if _step >= 3:
            break  # Gave up after 4 Next-clicks without Submit

        # Advance a multi-step form
        clicked_next = False
        for sel in NEXT_SELS:
            try:
                el = page.locator(sel).last
                if el.count() and el.is_visible():
                    el.scroll_into_view_if_needed(timeout=3000)
                    el.click(timeout=6000, force=True)
                    page.wait_for_timeout(1500)
                    clicked_next = True
                    break
            except Exception:
                pass

        if not clicked_next:
            break

    # JS fallback: find & click any submit-like button
    try:
        clicked = page.evaluate("""
        () => {
            const WORDS = ['submit','apply','send','finish','complete'];
            for (const btn of document.querySelectorAll('button,input[type=submit],[role=button]')) {
                const t = (btn.innerText||btn.value||'').toLowerCase().trim();
                if (WORDS.some(w => t.includes(w)) && !btn.disabled) { btn.click(); return true; }
            }
            return false;
        }
        """)
        if clicked:
            return True
    except Exception:
        pass

    return False


# ── Greenhouse React Select combobox filler ───────────────────────────────────

def _fill_greenhouse_comboboxes(page) -> None:
    """
    Fill Greenhouse React Select custom ARIA comboboxes.
    Modern Greenhouse has zero native <select> elements — all dropdowns use
    React Select which renders [role=combobox] inputs, not <select> tags.
    Handles: Yes/No questions, year ranges, EEO (gender/race/veteran/disability).
    """
    import re as _re

    EEO_TRIGGERS = [
        "gender", "race", "ethnicity", "veteran", "disability",
        "hispanic", "latino", "aboriginal", "indigenous", "identify",
        "orientation", "pronouns", "religion",
    ]
    DECLINE_PHRASES = [
        "decline", "prefer not", "don't wish", "do not wish",
        "choose not", "not disclose", "no answer",
        "rather not say", "i don't wish", "not to disclose",
    ]

    # All select__control elements are indexed to match ctrlIndex stored per combo
    ALL_CONTROLS_SEL = '[class*="select__control"]'

    try:
        # Collect all visible React Select controls with label and DOM index
        combo_info = page.evaluate("""
        () => {
            const results = [];
            const seen = new Set();
            const allCtrls = Array.from(document.querySelectorAll('[class*="select__control"]'));

            const candidates = Array.from(document.querySelectorAll(
                'input[role="combobox"], div[role="combobox"], [aria-haspopup="listbox"]'
            ));

            candidates.forEach(el => {
                const ctrl = el.closest('[class*="select__control"],[class*="SelectControl"],[class*="react-select__control"]') || el;
                // Skip intl-tel-input phone country pickers — they use iti__country-list not React Select
                if (ctrl.closest('.iti, [class*="intl-tel"], .iti__flag-container')) return;
                const rect = ctrl.getBoundingClientRect();
                const key = Math.round(rect.top) + ',' + Math.round(rect.left);
                if (seen.has(key) || rect.width === 0 || rect.height === 0) return;
                seen.add(key);
                if (ctrl.offsetParent === null && ctrl.offsetWidth === 0) return;

                // Find label by walking up through parent containers
                let label = el.getAttribute('aria-label') || '';
                if (!label) {
                    let node = ctrl.parentElement;
                    for (let d = 0; d < 12 && node && node !== document.body; d++, node = node.parentElement) {
                        const directLbl = node.querySelector(':scope > label, :scope > legend, :scope > div > label');
                        if (directLbl && directLbl.innerText.trim()) {
                            label = directLbl.innerText.trim();
                            break;
                        }
                        const cls = (typeof node.className === 'string') ? node.className : '';
                        if (cls.includes('question') || cls.includes('field') ||
                            cls.includes('form-group') || cls.includes('application-question')) {
                            const lbl2 = node.querySelector('label, legend');
                            if (lbl2 && lbl2.innerText.trim()) {
                                label = lbl2.innerText.trim();
                                break;
                            }
                        }
                    }
                }
                if (!label) return;

                // Detect if already filled
                const wrap = ctrl.closest('[class*="container"],[class*="wrapper"],[class*="-Select"]') || ctrl.parentElement;
                const singleValue = wrap ? wrap.querySelector('[class*="single-value"],[class*="singleValue"]') : null;
                const placeholder = wrap ? wrap.querySelector('[class*="placeholder"]') : null;
                const filledText = singleValue ? singleValue.innerText.trim() : '';
                const isEmpty = !filledText || (placeholder && placeholder.offsetParent !== null);

                // DOM index within all select__control elements for reliable Playwright targeting
                const ctrlIndex = allCtrls.indexOf(ctrl);

                results.push({
                    label: label.trim(),
                    isEmpty,
                    currentValue: filledText,
                    ctrlIndex,
                });
            });

            return results;
        }
        """)

        _VISIBLE_LISTBOX_JS = """
        () => {
            const lbs = Array.from(document.querySelectorAll('[role="listbox"]'));
            const vis = lbs.find(lb => lb.offsetParent !== null);
            if (!vis) return [];
            return Array.from(vis.querySelectorAll('[role="option"]'))
                .map(o => o.innerText.trim()).filter(Boolean);
        }
        """

        for combo in combo_info:
            if not combo['isEmpty']:
                continue
            lbl = combo['label']
            lbl_lower = lbl.lower().replace('*', '').strip()
            is_eeo = any(t in lbl_lower for t in EEO_TRIGGERS)

            ctrl_idx = combo.get('ctrlIndex', -1)
            if ctrl_idx < 0:
                continue

            # Compute answer early — needed for typeahead type-to-search
            ans = "" if is_eeo else _answer(lbl, "select").strip()

            try:
                # Scroll the control into view, then click with Playwright (triggers React events)
                ctrl_locator = page.locator(ALL_CONTROLS_SEL).nth(ctrl_idx)
                ctrl_locator.scroll_into_view_if_needed(timeout=3000)
                page.wait_for_timeout(200)
                ctrl_locator.click(timeout=5000)
                page.wait_for_timeout(600)

                # Wait for a VISIBLE listbox (skip hidden phone-picker iti__country-list)
                # Greenhouse has two listboxes in DOM: phone country picker (hidden) + React Select
                try:
                    page.wait_for_function(
                        "() => Array.from(document.querySelectorAll('[role=\"listbox\"]')).some(lb => lb.offsetParent !== null)",
                        timeout=3000,
                    )
                except Exception:
                    page.keyboard.press("Escape")
                    continue

                # Read options from the VISIBLE listbox only
                option_texts = page.evaluate(_VISIBLE_LISTBOX_JS)

                # Typeahead fields (school/college/university): always type to search.
                # These show a default A-Z list on click that won't match our answer;
                # only after typing the institution name do matching options appear.
                _is_typeahead = any(k in lbl_lower for k in
                                    ["school", "college", "university", "institution"])
                if _is_typeahead and ans and not is_eeo:
                    search_term = ans.split()[0][:12]  # first word triggers async search
                    page.keyboard.type(search_term, delay=80)
                    page.wait_for_timeout(2500)
                    option_texts = page.evaluate(_VISIBLE_LISTBOX_JS)
                # For non-typeahead fields with no options: type and retry once
                elif not option_texts and ans and not is_eeo:
                    search_term = ans.split()[0][:12]
                    page.keyboard.type(search_term, delay=80)
                    page.wait_for_timeout(2000)
                    option_texts = page.evaluate(_VISIBLE_LISTBOX_JS)

                if not option_texts:
                    page.keyboard.press("Escape")
                    continue

                chosen_text = None

                if is_eeo:
                    # EEO: always pick "Decline to self identify" or last option
                    for ot in option_texts:
                        if any(p in ot.lower() for p in DECLINE_PHRASES):
                            chosen_text = ot
                            break
                    if not chosen_text:
                        chosen_text = option_texts[-1]

                else:
                    if ans:
                        # 1. Exact case-insensitive match
                        for ot in option_texts:
                            if ot.lower() == ans.lower():
                                chosen_text = ot
                                break
                        # 2. Option starts-with answer (handles "India" → "India+91")
                        if not chosen_text:
                            al = ans.lower()
                            for ot in option_texts:
                                if ot.lower().startswith(al):
                                    chosen_text = ot
                                    break
                        # 3. Word-boundary keyword match — avoids "India" matching "British Indian..."
                        # Exclude generic education/location words that cause false matches
                        _GENERIC = {"university", "college", "school", "institute",
                                    "technology", "international", "national"}
                        if not chosen_text:
                            sig_words = [w for w in ans.lower().split()
                                         if len(w) > 3 and w not in _GENERIC]
                            if sig_words:
                                for ot in option_texts:
                                    if any(_re.search(r'\b' + _re.escape(w) + r'\b', ot.lower())
                                           for w in sig_words):
                                        chosen_text = ot
                                        break

                    # Year range fallback — find range that contains years_raw
                    if not chosen_text and any(k in lbl_lower for k in ["years", "experience"]):
                        try:
                            yrs = int(float(_c("years_raw", "1") or "1"))
                        except Exception:
                            yrs = 1
                        for ot in option_texts:
                            nums = [int(n) for n in _re.findall(r'\d+', ot)]
                            if len(nums) >= 2 and nums[0] <= yrs <= nums[1]:
                                chosen_text = ot
                                break
                            elif len(nums) == 1 and yrs <= nums[0]:
                                chosen_text = ot
                                break

                    # Last resort: first non-placeholder — ONLY when _answer had no guidance
                    # Never fire for typeahead fields (school/college/university): the default
                    # A-Z list would produce a nonsense selection like "Aalborg University"
                    if not chosen_text and not ans and not _is_typeahead:
                        placeholder_words = ["select", "choose", "please", "—", "-"]
                        for ot in option_texts:
                            if not any(ot.lower().strip() == p for p in placeholder_words):
                                chosen_text = ot
                                break

                if chosen_text:
                    # Click via JS on the VISIBLE listbox (avoids picking hidden phone picker)
                    escaped = chosen_text.replace("\\", "\\\\").replace('"', '\\"')
                    clicked = page.evaluate(f"""
                    () => {{
                        const lbs = Array.from(document.querySelectorAll('[role="listbox"]'));
                        const vis = lbs.find(lb => lb.offsetParent !== null);
                        if (!vis) return false;
                        for (const o of vis.querySelectorAll('[role="option"]')) {{
                            if (o.innerText.trim() === "{escaped}") {{ o.click(); return true; }}
                        }}
                        return false;
                    }}
                    """)
                    if not clicked:
                        # Fallback: Playwright filter on visible listbox options
                        try:
                            page.locator('[role="listbox"]:visible [role="option"]').filter(
                                has_text=chosen_text
                            ).first.click(timeout=3000)
                            clicked = True
                        except Exception:
                            pass
                    page.wait_for_timeout(400)
                    log.debug(f"GH combobox '{lbl[:50]}' → '{chosen_text}' (clicked={clicked})")
                else:
                    page.keyboard.press("Escape")
                    log.debug(f"GH combobox '{lbl[:50]}': no match in {option_texts[:4]}")

            except Exception as e:
                log.debug(f"GH combobox '{lbl[:40]}': {e}")
                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass

    except Exception as e:
        log.debug(f"_fill_greenhouse_comboboxes: {e}")


# ── Greenhouse ────────────────────────────────────────────────────────────────

def apply_greenhouse(job: dict, resume_path: str) -> dict:
    company = job.get("company", "").lower().replace(" ", "-")
    job_id = job.get("job_id", "")
    apply_url = job.get("apply_url") or f"https://job-boards.greenhouse.io/{company}/jobs/{job_id}"

    pw, browser, ctx, page = _browser()
    try:
        page.goto(apply_url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        if _page_blocked(page):
            return {"status": "skipped", "detail": "bot-blocked / captcha"}

        # Check page actually loaded a job form
        if "404" in page.title() or "not found" in page.content().lower()[:500]:
            return {"status": "skipped", "detail": "job listing no longer available"}

        # Wait for React to finish rendering custom question fields.
        # Greenhouse SPA renders id^="question_" elements async — 2s base wait is
        # not always enough. Labels share the prefix so wait specifically for inputs.
        try:
            page.wait_for_selector(
                'input[id^="question_"], textarea[id^="question_"]',
                timeout=6000
            )
        except Exception:
            pass  # No custom questions on this form — that's fine

        # ── Standard Greenhouse fields ──────────────────────────────────────
        _fill(page, "#first_name, input[name='first_name']", _c("first_name"))
        _fill(page, "#last_name, input[name='last_name']", _c("last_name"))
        _fill(page, "#email, input[name='email'], input[type='email']", _c("email"))
        _fill(page, "#phone, input[name='phone'], input[type='tel']", _c("phone"))
        _fill(page, "#website, input[name='website'], input[placeholder*='LinkedIn'], input[placeholder*='linkedin'], input[id*='linkedin'], input[name*='linkedin']", _c("linkedin"))
        _fill(page, "input[name='job_application[location]'], #job_application_location", _c("location", "Bangalore, India"))

        # Education discipline text field (plain text input on some Greenhouse forms)
        _fill(page, "#discipline--0, input[name='discipline--0'], input[placeholder*='Discipline']", _c("major", "Computer Science"))

        # Country select
        _select_option(page, "#country, select[name='country'], select[id*='country']",
                       ["india", "in", "ind"])

        # Degree select
        _select_option(page, "#degree--0, select[name='degree--0'], select[id*='degree']",
                       ["bachelor", "b.e", "b.tech", "be ", "undergraduate"])

        # Resume upload
        _upload_resume(page, resume_path)

        # Fill custom question_ inputs
        _fill_text_questions(page, "question_")

        # Fill React Select comboboxes (modern Greenhouse — zero native <select> elements)
        _fill_greenhouse_comboboxes(page)

        # Fill any native selects + EEO (fallback for older Greenhouse or edge cases)
        _fill_all_selects(page)
        _fill_eeo(page)

        # Radios and checkboxes
        _fill_radios(page)
        _fill_checkboxes(page)

        # Catch-all: any remaining visible unfilled text inputs
        _fill_all_text_inputs(page)

        page.wait_for_timeout(500)

        # Submit
        submitted = _submit(page)
        if not submitted:
            return {"status": "skipped", "detail": "no submit button found"}

        page.wait_for_timeout(3500)

        if _page_blocked(page):
            return {"status": "skipped", "detail": "bot-blocked after submit"}

        if _is_success(page):
            return {"status": "applied"}

        # Check URL change FIRST — Greenhouse redirects to /confirmation on success
        new_url = page.url.lower()
        if new_url != apply_url.lower():
            return {"status": "applied"}

        # Short extra wait for slow AJAX submissions
        page.wait_for_timeout(2000)
        if _is_success(page):
            return {"status": "applied"}

        # Only now check for form errors — after confirming URL didn't change
        errors = _has_form_errors(page)
        if errors:
            log.warning(f"Greenhouse form errors: {errors[:2]}")
            return {"status": "failed", "detail": f"form errors: {'; '.join(errors[:2])[:100]}"}

        return {"status": "applied", "note": "submitted — no explicit confirmation detected"}

    except Exception as e:
        err = str(e)[:120]
        if "timeout" in err.lower():
            return {"status": "skipped", "detail": "page load timeout — site slow"}
        return {"status": "error", "detail": err}
    finally:
        _close(pw, browser, ctx)


# ── Lever ─────────────────────────────────────────────────────────────────────

def apply_lever(job: dict, resume_path: str) -> dict:
    apply_url = job.get("apply_url", "")
    if not apply_url or "lever.co" not in apply_url:
        return {"status": "skipped", "detail": "no lever apply url"}

    pw, browser, ctx, page = _browser()
    try:
        page.goto(apply_url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(1500)

        if _page_blocked(page):
            return {"status": "skipped", "detail": "bot-blocked / captcha"}

        full_name = f"{_c('first_name')} {_c('last_name')}"
        _fill(page, "input[name='name'], input[placeholder*='Full name'], input[placeholder*='full name']", full_name)
        _fill(page, "input[name='email'], input[type='email']", _c("email"))
        _fill(page, "input[name='phone'], input[type='tel']", _c("phone"))
        _fill(page, "input[name='org'], input[placeholder*='Company'], input[placeholder*='Current company']", _c("current_company", "Open to opportunities"))
        _fill(page, "input[name*='linkedin'], input[placeholder*='LinkedIn'], input[placeholder*='linkedin']", _c("linkedin"))
        _fill(page, "input[name*='github'], input[placeholder*='GitHub'], input[placeholder*='github']", _c("github"))
        _fill(page, "input[name*='portfolio'], input[placeholder*='Portfolio'], input[placeholder*='website']", _c("portfolio") or _c("linkedin"))
        _fill(page, "textarea[name*='comments'], textarea[name*='cover'], textarea[placeholder*='cover'], textarea[placeholder*='anything']", _cover_letter())
        _fill(page, "input[name*='location'], input[placeholder*='Location'], input[placeholder*='City']", _c("location", "Bangalore, India"))

        _upload_resume(page, resume_path)
        _fill_all_text_inputs(page)
        _fill_all_selects(page)
        _fill_eeo(page)
        _fill_radios(page)
        _fill_checkboxes(page)

        submitted = _submit(page)
        if not submitted:
            return {"status": "skipped", "detail": "no submit button"}

        page.wait_for_timeout(3500)

        if _is_success(page):
            return {"status": "applied"}
        if _page_blocked(page):
            return {"status": "skipped", "detail": "blocked after submit"}

        # URL changed → assume success (before error check to avoid false positives)
        if page.url.lower() != apply_url.lower():
            return {"status": "applied"}

        page.wait_for_timeout(2000)
        if _is_success(page):
            return {"status": "applied"}

        errors = _has_form_errors(page)
        if errors:
            log.warning(f"Lever form errors: {errors[:2]}")
            return {"status": "failed", "detail": "; ".join(errors[:2])[:100]}

        return {"status": "applied", "note": "submitted — no explicit confirmation detected"}

    except Exception as e:
        err = str(e)[:120]
        if "timeout" in err.lower():
            return {"status": "skipped", "detail": "page load timeout"}
        return {"status": "error", "detail": err}
    finally:
        _close(pw, browser, ctx)


# ── Ashby ─────────────────────────────────────────────────────────────────────

def apply_ashby(job: dict, resume_path: str) -> dict:
    apply_url = job.get("apply_url") or f"https://jobs.ashbyhq.com/{job.get('company','').lower()}/{job.get('job_id','')}"

    pw, browser, ctx, page = _browser()
    try:
        page.goto(apply_url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        if _page_blocked(page):
            return {"status": "skipped", "detail": "bot-blocked / captcha"}

        # Click Apply button if present (Ashby job listing page)
        for btn_text in ["Apply for this Job", "Apply Now", "Apply"]:
            try:
                btn = page.locator(f"button:has-text('{btn_text}'), a:has-text('{btn_text}')").first
                if btn.count() and btn.is_visible():
                    btn.click()
                    page.wait_for_timeout(2000)
                    break
            except Exception:
                pass

        full_name = f"{_c('first_name')} {_c('last_name')}"
        _fill(page, "input[name='_systemfield_name']", full_name)
        _fill(page, "input[name='_systemfield_email'], input[name='email'], input[type='email']", _c("email"))
        _fill(page, "input[name='firstName'], input[placeholder*='First']", _c("first_name"))
        _fill(page, "input[name='lastName'], input[placeholder*='Last']", _c("last_name"))
        _fill(page, "input[name='phone'], input[type='tel']", _c("phone"))
        _fill(page, "input[name='linkedInUrl'], input[placeholder*='LinkedIn']", _c("linkedin"))
        _fill(page, "input[name='githubUrl'], input[placeholder*='GitHub']", _c("github"))
        _fill(page, "input[name='websiteUrl'], input[placeholder*='Website'], input[placeholder*='Portfolio']", _c("portfolio") or _c("linkedin"))

        _upload_resume(page, resume_path)
        _fill_all_text_inputs(page)
        _fill_all_selects(page)
        _fill_eeo(page)
        _fill_radios(page)
        _fill_checkboxes(page)

        submitted = _submit(page)
        if not submitted:
            return {"status": "skipped", "detail": "no submit button"}

        page.wait_for_timeout(3500)

        if _is_success(page):
            return {"status": "applied"}
        if _page_blocked(page):
            return {"status": "skipped", "detail": "blocked after submit"}

        # Ashby redirects to thank-you page on same domain — check URL before errors
        if page.url != apply_url:
            return {"status": "applied"}

        page.wait_for_timeout(2000)
        if _is_success(page):
            return {"status": "applied"}

        errors = _has_form_errors(page)
        if errors:
            log.warning(f"Ashby form errors: {errors[:2]}")
            return {"status": "failed", "detail": "; ".join(errors[:2])[:100]}

        return {"status": "applied", "note": "submitted — no explicit confirmation detected"}

    except Exception as e:
        err = str(e)[:120]
        if "timeout" in err.lower():
            return {"status": "skipped", "detail": "page load timeout"}
        return {"status": "error", "detail": err}
    finally:
        _close(pw, browser, ctx)


# ── Entry point ───────────────────────────────────────────────────────────────

def apply_to_job(job: dict, resume_path: str, candidate: dict = None) -> dict:
    if candidate:
        set_candidate(candidate)
    set_job(job)
    source = job.get("source", "")
    t0 = time.time()
    if source == "greenhouse":
        result = apply_greenhouse(job, resume_path)
    elif source == "lever":
        result = apply_lever(job, resume_path)
    elif source == "ashby":
        result = apply_ashby(job, resume_path)
    else:
        return {"status": "skipped", "detail": f"unsupported source: {source}"}
    result["elapsed_sec"] = round(time.time() - t0, 1)
    return result
