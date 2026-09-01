"""
Dynamic job scorer — adapts to any user's skills and target roles.
Falls back to Python/backend defaults if no user skills provided.
"""

import re

TITLE_EXCLUDE_GENERIC = [
    "principal engineer", "staff engineer", "distinguished engineer",
    "engineering manager", "vp of engineering", "head of engineering",
    "embedded systems", "firmware", "hardware engineer",
    "manual qa", "quality assurance engineer",
    "solutions engineer", "sales engineer", "support engineer",
    "product manager", "ux designer", "ui designer", "recruiter",
]

TEXT_EXCLUDE_GENERIC = [
    "10+ years", "15+ years", "12+ years",
    "minimum 9 years", "at least 8 years",
]

# Default skill sets used when user provides no custom skills
DEFAULT_CORE_KW = ["python", "django", "fastapi", "flask", "drf", "django rest framework"]
DEFAULT_BACKEND_KW = ["backend", "back-end", "back end", "server-side", "api developer", "rest api"]
DEFAULT_FULLSTACK_KW = ["full stack", "fullstack", "full-stack"]
DEFAULT_AI_KW = ["openai", "llm", "langchain", "ai agent", "generative ai", "gemini", "rag",
                 "vector db", "machine learning", "artificial intelligence"]
DEFAULT_DB_KW = ["postgresql", "postgres", "redis", "mongodb", "mysql", "nosql", "sql"]
DEFAULT_DEVOPS_KW = ["docker", "kubernetes", "ci/cd", "github actions", "aws", "gcp", "microservices"]
DEFAULT_REACT_KW = ["react", "reactjs", "next.js", "nextjs", "typescript", "javascript"]
ENTRY_KW = ["0-1 year", "0-2 year", "fresher", "graduate", "intern", "associate", "junior", "entry"]
GENERAL_SWE = ["software engineer", "sde", "software developer", "developer"]

INDIA_LOC = [
    "india", "bangalore", "bengaluru", "remote", "hyderabad",
    "chennai", "mumbai", "pune", "gurugram", "gurgaon", "noida",
    "delhi", "kolkata", "jaipur", "ahmedabad",
]


def _build_skill_kws(user_skills: list[str]) -> list[str]:
    """Normalise user skill list to lowercase keywords."""
    return [s.lower().strip() for s in user_skills if s.strip()]


def _build_exclude_from_skills(user_skills: list[str]) -> list[str]:
    """
    Build a tech-exclude list of things clearly NOT in the user's skills.
    Only add hard excludes for technologies that are unambiguously different stacks.
    """
    skill_lower = {s.lower() for s in user_skills}
    excludes = []
    # Only hard-exclude java/c#/.net if user has no java skills at all
    if not any(k in skill_lower for k in ["java", "spring", "kotlin"]):
        excludes.extend(["java developer", "java engineer", "spring boot developer"])
    if not any(k in skill_lower for k in [".net", "c#", "csharp"]):
        excludes.extend([".net developer", "c# developer"])
    if not any(k in skill_lower for k in ["ruby", "rails"]):
        excludes.extend(["ruby on rails"])
    if not any(k in skill_lower for k in ["android", "kotlin"]):
        excludes.extend(["android developer"])
    if not any(k in skill_lower for k in ["ios", "swift"]):
        excludes.extend(["ios developer", "swift developer"])
    if not any(k in skill_lower for k in ["php", "laravel"]):
        excludes.extend(["php developer"])
    if not any(k in skill_lower for k in ["salesforce"]):
        excludes.extend(["salesforce developer"])
    return excludes


# Minimum set of tech signals required in the job title.
# Without at least one of these, the job is not a tech role — score 0.
TITLE_TECH_REQUIRED = [
    "software", "engineer", "developer", "backend", "back-end", "back end",
    "frontend", "front-end", "front end", "fullstack", "full stack", "full-stack",
    "python", "java", "data", "machine learning", "ml", "ai ", " ai",
    "devops", "cloud", "sde", "swe", "programmer", "architect",
    "tech ", " tech", "api ", " api", "mobile", "android", "ios",
    "security", "analyst", "network", "system", "infrastructure",
    "database", "qa ", " qa", "sdet", "automation engineer",
    "product engineer", "platform", "site reliability", "sre",
    "computer", "information technology", " it ", "digital",
]


def score_job(
    title: str,
    description: str,
    location: str = "",
    user_skills: list[str] | None = None,
    target_roles: list[str] | None = None,
    experience_level: str = "junior",
) -> int:
    text = (title + " " + description).lower()
    t = title.lower()
    loc = location.lower()

    # Reject immediately if job title has zero tech signal.
    # Prevents false positives from RemoteOK tags or description keyword leakage.
    if not any(kw in t for kw in TITLE_TECH_REQUIRED):
        return 0

    # Hard exclude generic senior/wrong roles
    for kw in TITLE_EXCLUDE_GENERIC:
        if kw in t:
            return 0
    for kw in TEXT_EXCLUDE_GENERIC:
        if kw in text:
            return 0

    # User-specific excludes based on their skills
    if user_skills:
        for kw in _build_exclude_from_skills(user_skills):
            if kw in t:
                return 0

    score = 0

    if user_skills:
        skill_kws = _build_skill_kws(user_skills)

        # Primary skill hits in full text — up to 40 pts
        hits = sum(1 for kw in skill_kws if kw in text)
        score += min(40, hits * 10)

        # Relevance bonus: any skill match means this job is worth trying
        if hits >= 1:
            score += 15

        # Primary skill hit in title — big bonus
        title_hits = sum(1 for kw in skill_kws if kw in t)
        score += min(30, title_hits * 15)

        # Target role match
        if target_roles:
            for role in target_roles:
                if role.lower() in t:
                    score += 20
                    break

        # Title-based relevance — many jobs (esp. LinkedIn) have no description,
        # so backend/SWE title matches must score even without skill keyword hits
        if any(kw in t for kw in DEFAULT_BACKEND_KW):
            score += 30
        elif any(kw in t for kw in DEFAULT_FULLSTACK_KW):
            score += 25
        elif any(kw in t for kw in GENERAL_SWE):
            score += 20
        elif "engineer" in t or "developer" in t:
            score += 15

    else:
        # Default Python/backend scoring
        python_hits = sum(1 for kw in DEFAULT_CORE_KW if kw in text)
        if python_hits > 0:
            score += min(35, python_hits * 15)

        if any(kw in t for kw in DEFAULT_BACKEND_KW):
            score += 35
        elif any(kw in t for kw in DEFAULT_FULLSTACK_KW):
            score += 28
        elif any(kw in t for kw in GENERAL_SWE):
            score += 25

        if any(kw in text for kw in DEFAULT_AI_KW):
            score += 12
        if any(kw in text for kw in DEFAULT_DB_KW):
            score += 8
        if any(kw in text for kw in DEFAULT_DEVOPS_KW):
            score += 5
        if any(kw in text for kw in DEFAULT_REACT_KW):
            score += 5

    # Location boost — Bangalore/India preferred, remote acceptable
    if any(kw in loc for kw in ["bangalore", "bengaluru"]):
        score += 15
    elif "remote" in loc or "work from home" in loc or loc.strip() == "":
        score += 8
    elif any(kw in loc for kw in INDIA_LOC):
        score += 5

    # Entry level / junior boost
    if any(kw in text for kw in ENTRY_KW):
        score += 8

    # Experience requirement penalty
    yrs = re.findall(r'(\d+)\+?\s*(?:to\s*\d+\s*)?years?\s*(?:of\s*)?(?:experience|exp)', text)
    if yrs:
        max_yrs = max(int(y) for y in yrs)
        if max_yrs >= 8:
            score = 0
        elif max_yrs >= 6:
            score = max(0, score - 30)
        elif max_yrs >= 4:
            score = max(0, score - 15)
        elif max_yrs >= 3:
            score = max(0, score - 5)

    return min(100, score)


def pick_resume_variant(title: str, description: str, resumes: list[dict] | None = None) -> str | None:
    """
    Pick the best resume variant for a job.
    If resumes list is provided (from DB), pick the best matching one.
    Otherwise returns None (let caller use its default resume path).
    """
    if not resumes:
        return None

    text = (title + " " + description).lower()
    ai_kw = ["ai", "llm", "openai", "langchain", "agent", "ml", "rag", "gemini", "machine learning"]

    # Sort by label match
    for resume in resumes:
        label = (resume.get("label") or "").lower()
        if any(kw in text for kw in ai_kw) and any(k in label for k in ["ai", "ml", "llm"]):
            return resume.get("file_path")

    # Return default resume
    default = next((r for r in resumes if r.get("is_default")), None)
    if default:
        return default.get("file_path")

    return resumes[0].get("file_path") if resumes else None
