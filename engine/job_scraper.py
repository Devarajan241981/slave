"""
Scrape jobs from Greenhouse (boards-api), Lever, and Ashby public APIs.
No browser needed — direct JSON API calls. ~100 companies, ~1000 jobs/run.
"""

import requests
import time
import logging
import html
import re
from typing import Iterator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; JobAgent/1.0)"}
TIMEOUT = 10


def _strip_html(text: str) -> str:
    text = html.unescape(text or "")
    return re.sub(r"<[^>]+>", " ", text)


def _is_relevant(title: str, location: str) -> bool:
    ROLE_KW = [
        "python", "backend", "django", "fastapi", "flask", "full stack",
        "fullstack", "software engineer", "api developer", "node.js", "node js",
        "ai engineer", "ml engineer", "platform engineer", "react", "frontend",
        "associate software", "junior", "intern", "devops", "sde",
        "developer", "engineer",
    ]
    LOC_KW = ["india", "bangalore", "bengaluru", "remote", "hyderabad",
              "chennai", "mumbai", "pune", "gurugram", "gurgaon", "noida"]
    t, l = title.lower(), location.lower()
    # Empty location = unlisted/global — allow through; known non-India locations are filtered
    loc_ok = not l or any(kw in l for kw in LOC_KW)
    return any(kw in t for kw in ROLE_KW) and loc_ok


# ── Greenhouse boards-api ────────────────────────────────────────────────────
GREENHOUSE_COMPANIES = [
    # ── Confirmed working with India jobs ──
    "atomicwork",           # Bengaluru, SaaS — Backend Engineer ✅
    "earnin",               # Bengaluru — Platform, AI, SWE ✅
    "gleanwork",            # 45 India jobs — AI enterprise search ✅
    "postman",              # 27 India jobs — API platform ✅
    "gitlab",               # 137 fully remote jobs ✅
    "particle41llc",        # 27 remote jobs — Python dev ✅
    "slice",                # India fintech ✅
    "druva",                # Bengaluru cloud ✅
    "razorpaysoftwareprivatelimited",  # Razorpay India ✅
    "doordashindia",        # DoorDash India ✅
    "ownwell",              # Property tech ✅
    "speechify",            # India cities ✅
    "atomicwork",           # Bengaluru
    "clipboard-health",
    "smarshtech",
    # ── Likely working (large India teams) ──
    "chargebee",            # Chennai SaaS unicorn
    "freshworks",           # Chennai — large eng team
    "browserstack",         # Mumbai — testing platform
    "hasura",               # Bengaluru — GraphQL
    "clevertap",            # Mumbai — marketing SaaS
    "gupshup",              # Bengaluru — conversational AI
    "moengage",             # Bengaluru — SaaS
    "darwinbox",            # Hyderabad — HR SaaS
    "innovaccer",           # Delhi — health tech
    "capillarytech",        # Bengaluru — loyalty SaaS
    "lendingkart",          # Ahmedabad — fintech
    "loconav",              # Delhi — fleet tech
    "pixxel",               # Bengaluru — space tech
    "zetwerk",              # Bengaluru — manufacturing
    "delhivery",            # Delhi — logistics
    # ── Global companies with India engineering teams ──
    "cockroachlabs",        # distributed DB
    "yugabyte",             # distributed DB
    "aiven",                # managed cloud
    "redpanda-data",        # Kafka alternative
    "posthog",              # product analytics
    "dbt-labs",             # data transformation
    "prefect",              # workflow automation
    "airbyte",              # data integration
    "linear",               # project mgmt
    "notion",               # productivity — remote
    # ── Additional confirmed India engineering orgs ──
    "samsara",              # fleet/IoT tech — 264 India jobs ✅
    "rubrik",               # cloud security — Bangalore, 30 India jobs ✅
    "zscaler",              # security — Bangalore, 203 India jobs ✅
]

# ── Lever ────────────────────────────────────────────────────────────────────
LEVER_COMPANIES = [
    # ── Verified active (returns jobs) ──
    "stable-money1",        # Bengaluru fintech ✅
    "drivetrain",           # India remote ✅
    "smarsh",               # India ✅
    "zaimler",              # India ✅
    "zimperium",            # Bangalore — Python/AI engineer ✅
    "acceldata",            # Bengaluru — data platform ✅
    "meesho",               # India — 44 jobs ✅
    "cred",                 # Bengaluru — 4 jobs ✅
    "lingarogroup",         # 28 jobs — data/backend ✅
    "epifi",                # Fi Money neobank — Bangalore ✅
    # ── More India companies ──
    "practo",               # Bengaluru — healthtech
    "cleartax",             # Bengaluru — fintech
    "slice-financials",     # Bengaluru — fintech
    "kreditbee",            # Bengaluru — fintech
    "rupeek",               # Bengaluru — fintech
    "scripbox",             # Bengaluru — wealth tech
    "smallcase",            # Bengaluru — investment
    "fynd",                 # Mumbai — e-commerce
    "licious",              # Bengaluru — foodtech
    "dunzo-daily",          # Bengaluru — quick commerce
    "shiprocket",           # Delhi — logistics
    "cashfree",             # Bengaluru — payments
    "decentro",             # Bengaluru — banking APIs
    "hyperface",            # Delhi — credit cards
    "setu",                 # Bengaluru — fintech APIs
]

# ── Ashby ────────────────────────────────────────────────────────────────────
ASHBY_COMPANIES = [
    # ── Verified active via REST API ──
    "ema",                  # 36 jobs — AI enterprise ✅
    "reacher",              # 8 jobs — Backend India ✅
    "skyflow",              # 6 jobs — Data privacy ✅
    "sardine",              # 35 jobs — Fraud prevention ✅
    "Wisdom-AI",            # 17 jobs — AI ✅
    "sarvam",               # 63 jobs — Indian AI startup ✅
    "Commure",              # 66 jobs — Health tech ✅
    "plane",                # 8 jobs — Hyderabad ✅
    "smallest",             # 1 job — AI startup ✅
    "almabase",             # 5 jobs — Bangalore ✅
    "GigaML",               # 31 jobs — AI infra India ✅
    "nudge",                # 27 jobs — India SaaS ✅
    "bounce",               # 17 jobs — India mobility ✅
    "Ditto",                # 20 jobs — insurance fintech ✅
    "Bureau",               # 10 jobs — fraud/identity ✅
    "aghanim",              # 22 jobs — gaming analytics ✅
    "cointracker",          # 3 jobs — crypto tax ✅
    "infisical",            # 8 jobs — secrets mgmt ✅
    "twenty",               # 36 jobs — open source CRM ✅
    "Nudge",                # 27 jobs — India SaaS ✅
    "notion",               # 141 jobs — productivity ✅
    # ── More India / global startups ──
    "lemon-io",             # remote dev platform
    "permit-io",            # authorization platform
    "drata",                # compliance automation
    "vanta",                # security compliance
    "hex-tech",             # data collaboration
    "baseten",              # ML deployment
    "modal-labs",           # serverless GPU
    "qdrant",               # vector database
    "weaviate",             # vector database
    "chroma",               # embedding database
    "supabase",             # open source Firebase
    "neon-tech",            # serverless Postgres
    "turso",                # edge SQLite
]


def fetch_greenhouse(company: str) -> Iterator[dict]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs?content=true"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            return
        for job in r.json().get("jobs", []):
            title = job.get("title", "")
            loc = job.get("location", {})
            location = loc.get("name", "") if isinstance(loc, dict) else str(loc)
            if not _is_relevant(title, location):
                continue
            yield {
                "source": "greenhouse",
                "company": company.replace("-", " ").title(),
                "title": title,
                "location": location,
                "job_id": str(job.get("id", "")),
                "url": job.get("absolute_url", f"https://job-boards.greenhouse.io/{company}/jobs/{job.get('id')}"),
                "apply_url": f"https://job-boards.greenhouse.io/{company}/jobs/{job.get('id')}",
                "description": _strip_html(job.get("content", "")),
                "work_type": "",
                "salary": "",
            }
    except Exception as e:
        log.debug(f"greenhouse/{company}: {e}")


def fetch_lever(company: str) -> Iterator[dict]:
    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            return
        for job in r.json():
            title = job.get("text", "")
            cats = job.get("categories", {})
            location = cats.get("location", "") or job.get("workplaceType", "")
            if not _is_relevant(title, location):
                continue
            desc_parts = []
            for lst in job.get("lists", []):
                desc_parts.append(lst.get("text", ""))
                desc_parts.extend(lst.get("content", []))
            desc = _strip_html(" ".join(desc_parts))
            yield {
                "source": "lever",
                "company": company.replace("-", " ").title(),
                "title": title,
                "location": location,
                "job_id": job.get("id", ""),
                "url": job.get("hostedUrl", ""),
                "apply_url": job.get("applyUrl", ""),
                "description": desc,
                "work_type": job.get("workplaceType", ""),
                "salary": "",
            }
    except Exception as e:
        log.debug(f"lever/{company}: {e}")


def fetch_ashby(company: str) -> Iterator[dict]:
    """Ashby REST posting API — returns all public job postings."""
    url = f"https://api.ashbyhq.com/posting-api/job-board/{company}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            return
        postings = r.json().get("jobs") or []
        for job in postings:
            if not job.get("isListed"):
                continue
            title = job.get("title", "")
            # location is a plain string e.g. "Bengaluru"; address has postalAddress.addressLocality
            location = job.get("location", "") or ""
            if isinstance(location, dict):
                location = location.get("name", "")
            if not location:
                addr = (job.get("address") or {}).get("postalAddress", {})
                location = addr.get("addressLocality", "") or addr.get("addressCountry", "")
            if not _is_relevant(title, location):
                continue
            job_url = job.get("jobUrl", "") or f"https://jobs.ashbyhq.com/{company}/{job.get('id', '')}"
            apply_url = job.get("applyUrl", "") or job_url
            yield {
                "source": "ashby",
                "company": company.replace("-", " ").title(),
                "title": title,
                "location": location,
                "job_id": str(job.get("id", "")),
                "url": job_url,
                "apply_url": apply_url,
                "description": _strip_html(job.get("descriptionHtml", "") or job.get("descriptionPlain", "")),
                "work_type": job.get("employmentType", "") or ("remote" if job.get("isRemote") else ""),
                "salary": "",
            }
    except Exception as e:
        log.debug(f"ashby/{company}: {e}")


def scrape_all_jobs() -> list[dict]:
    jobs = []
    seen_urls = set()
    total = len(GREENHOUSE_COMPANIES) + len(LEVER_COMPANIES) + len(ASHBY_COMPANIES)
    done = 0

    for co in GREENHOUSE_COMPANIES:
        for j in fetch_greenhouse(co):
            if j["url"] not in seen_urls:
                seen_urls.add(j["url"])
                jobs.append(j)
        done += 1
        if done % 10 == 0:
            log.info(f"Progress: {done}/{total} companies | {len(jobs)} jobs")
        time.sleep(0.15)

    for co in LEVER_COMPANIES:
        for j in fetch_lever(co):
            if j["url"] not in seen_urls:
                seen_urls.add(j["url"])
                jobs.append(j)
        done += 1
        time.sleep(0.15)

    for co in ASHBY_COMPANIES:
        for j in fetch_ashby(co):
            if j["url"] not in seen_urls:
                seen_urls.add(j["url"])
                jobs.append(j)
        done += 1
        time.sleep(0.15)

    log.info(f"Scrape complete: {len(jobs)} relevant jobs from {total} companies")
    return jobs
