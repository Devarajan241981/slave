"""Jai's candidate profile — used for scoring and form-filling."""

CANDIDATE = {
    "first_name": "Jai Chandra Kumar",
    "last_name": "Devarajan",
    "email": "devarajanchandu@gmail.com",
    "phone": "+919663397727",
    "linkedin": "https://www.linkedin.com/in/devarajan241981/",
    "github": "https://github.com/Devarajan241981",
    "portfolio": "https://devarajan241981.github.io/my-portfolio/",
    "location": "Bangalore, Karnataka, India",
    "resume_pdf": "/Users/rachithak/Desktop/Jai_Chandra_Kumar_Resume.pdf",
    "notice_period": "Immediate",
    "willing_to_relocate": True,
    "work_authorization": "India",
}

# Skills for scoring — grouped by weight
CORE_SKILLS = [
    "python", "django", "django rest framework", "drf", "fastapi", "flask",
    "rest api", "restful", "backend", "backend developer", "software engineer",
    "postgresql", "postgres", "redis", "mongodb", "nosql", "sql",
]

AI_SKILLS = [
    "openai", "gpt", "llm", "langchain", "ai agent", "n8n", "generative ai",
    "gemini", "machine learning", "rag", "vector", "prompt engineering",
]

DEVOPS_SKILLS = [
    "docker", "kubernetes", "ci/cd", "github actions", "aws", "ec2", "lambda",
    "gcp", "cloud", "microservices", "distributed",
]

FRONTEND_SKILLS = [
    "react", "reactjs", "next.js", "javascript", "node.js", "mern", "full stack",
    "frontend", "typescript",
]

ALL_SKILLS = CORE_SKILLS + AI_SKILLS + DEVOPS_SKILLS + FRONTEND_SKILLS

# Keywords that strongly match Jai's profile
HIGH_MATCH_KEYWORDS = [
    "python", "django", "fastapi", "drf", "django rest framework",
    "backend", "rest api", "postgresql", "redis", "docker", "microservices",
    "openai", "llm", "ai", "full stack", "react",
]

# Keywords to skip (strongly mismatched)
EXCLUDE_KEYWORDS = [
    "java developer", "ruby on rails", ".net", "c# developer",
    "embedded", "firmware", "hardware", "salesforce", "sap",
    "10+ years", "15+ years", "principal engineer", "staff engineer",
]

# Minimum match score to apply
MIN_SCORE_TO_APPLY = 35

# Target roles to search
TARGET_ROLES = [
    "Python Developer",
    "Backend Developer",
    "Backend Engineer",
    "Django Developer",
    "FastAPI Developer",
    "Software Engineer Backend",
    "Full Stack Developer",
    "Software Engineer Python",
    "Python Engineer",
    "API Developer",
]

# Target locations
TARGET_LOCATIONS = ["india", "bangalore", "bengaluru", "remote", "hyderabad", "chennai", "mumbai", "pune"]

# ── Portal login credentials ───────────────────────────────────────────────
# Fill these in the dashboard Settings → Credentials, or edit here directly
PORTAL_CREDENTIALS = {
    "naukri":      {"email": "devarajanchandu@gmail.com", "password": ""},
    "wellfound":   {"email": "devarajanchandu@gmail.com", "password": "Jessi@241981"},
    "linkedin":    {"email": "devarajanchandu@gmail.com", "password": "rj241981"},
    "internshala": {"email": "devarajanchandu@gmail.com", "password": ""},
    "cutshort":    {"email": "devarajanchandu@gmail.com", "password": ""},
    "instahyre":   {"email": "devarajanchandu@gmail.com", "password": "Rj@241981"},
    "indeed":      {"email": "devarajanchandu@gmail.com", "password": ""},
}
