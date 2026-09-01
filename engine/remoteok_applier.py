"""
RemoteOK — public API, no login needed. Remote Python/Backend jobs worldwide.
Applies by opening the job URL (usually company career page or email).
"""
import logging, time, requests

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0 JobAgent/1.0"}
API_URL = "https://remoteok.com/api?tag=python&location=india"
API_URL2 = "https://remoteok.com/api?tag=backend"
API_URL3 = "https://remoteok.com/api?tag=django"
API_URL4 = "https://remoteok.com/api?tag=fastapi"


def scrape_remoteok_jobs() -> list[dict]:
    jobs = []
    seen = set()

    for url in [API_URL, API_URL2, API_URL3, API_URL4]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            data = r.json()
            for item in data[1:]:
                if not isinstance(item, dict):
                    continue
                job_url = item.get("url", "") or f"https://remoteok.com/remote-jobs/{item.get('id','')}"
                if job_url in seen:
                    continue
                seen.add(job_url)
                title = item.get("position", "") or item.get("title", "")
                company = item.get("company", "Unknown")
                tags = " ".join(item.get("tags") or [])
                jobs.append({
                    "source": "remoteok",
                    "company": company,
                    "title": title,
                    "location": "Remote",
                    "job_id": str(item.get("id", "")),
                    "url": job_url,
                    "apply_url": item.get("apply_url") or job_url,
                    "description": f"{item.get('description','')[:500]} {tags}",
                    "work_type": "remote",
                    "salary": item.get("salary", ""),
                })
            time.sleep(0.5)
        except Exception as e:
            log.debug(f"RemoteOK API error: {e}")

    log.info(f"RemoteOK: scraped {len(jobs)} remote jobs")
    return jobs


def run_remoteok(
    already_applied: set,
    log_fn,
    candidate: dict | None = None,
    min_score: int = 60,
) -> tuple[list, int]:
    """RemoteOK: scrape + score. Returns candidate jobs for agent.py to apply."""
    from scorer import score_job
    _candidate = candidate or {}
    user_skills = _candidate.get("skills_list", [])

    jobs = scrape_remoteok_jobs()
    candidates = []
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
        candidates.append(job)
        already_applied.add(job["url"])

    log.info(f"RemoteOK: {len(candidates)} candidate jobs above score threshold")
    return candidates, 0
