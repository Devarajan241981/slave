import json
import urllib.request
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional

from saas.core.database import get_db
from saas.core.security import encrypt, decrypt
from saas.models.tables import User, Resume
from saas.routers.auth import get_current_user

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileUpdate(BaseModel):
    # Personal
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    whatsapp: str = ""
    date_of_birth: str = ""
    gender: str = ""
    profile_photo_url: str = ""
    address: str = ""
    pincode: str = ""
    nationality: str = "Indian"
    location: str = "Bangalore, India"
    notice_period: str = "Immediate"
    # Professional
    current_title: str = ""
    years_experience: str = "0-1"
    current_ctc: str = ""
    expected_ctc: str = ""
    current_company: str = ""
    bio: str = ""
    # Education
    degree: str = ""
    major: str = ""
    college: str = ""
    graduation_year: str = ""
    # Skills
    skills_primary: list[str] = []
    skills_secondary: list[str] = []
    certifications: list[str] = []
    # Links
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""
    # Job Preferences
    min_score: int = 50
    daily_limit: int = 100
    target_roles: list[str] = []
    target_locations: list[str] = []
    exclude_keywords: list[str] = []
    blacklist_companies: list[str] = []
    work_type_pref: list[str] = []
    experience_level: str = "fresher"
    salary_min: int = 0
    salary_max: int = 0
    company_type_pref: str = "any"
    industry_pref: list[str] = []


class OpenAIKeyUpdate(BaseModel):
    openai_key: str


class LLMConfigUpdate(BaseModel):
    provider: str = ""   # "claude" | "ollama" | ""
    api_key: str = ""    # Claude API key (blank = keep existing)
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3"


@router.get("")
def get_profile(user: User = Depends(get_current_user)):
    return {
        # Personal
        "first_name":         user.first_name,
        "last_name":          user.last_name,
        "email":              user.email,
        "phone":              user.phone,
        "whatsapp":           getattr(user, "whatsapp", ""),
        "date_of_birth":      getattr(user, "date_of_birth", ""),
        "gender":             getattr(user, "gender", ""),
        "profile_photo_url":  getattr(user, "profile_photo_url", ""),
        "address":            getattr(user, "address", ""),
        "pincode":            getattr(user, "pincode", ""),
        "nationality":        getattr(user, "nationality", "Indian"),
        "location":           user.location,
        "notice_period":      user.notice_period,
        # Professional
        "current_title":    getattr(user, "current_title", ""),
        "years_experience": getattr(user, "years_experience", "0-1"),
        "current_ctc":      getattr(user, "current_ctc", ""),
        "expected_ctc":     getattr(user, "expected_ctc", ""),
        "current_company":  getattr(user, "current_company", ""),
        "bio":              getattr(user, "bio", ""),
        # Education
        "degree":          getattr(user, "degree", ""),
        "major":           getattr(user, "major", ""),
        "college":         getattr(user, "college", ""),
        "graduation_year": getattr(user, "graduation_year", ""),
        # Skills
        "skills_primary":   json.loads(getattr(user, "skills_primary", "[]") or "[]"),
        "skills_secondary": json.loads(getattr(user, "skills_secondary", "[]") or "[]"),
        "certifications":   json.loads(getattr(user, "certifications", "[]") or "[]"),
        # Links
        "linkedin":  user.linkedin,
        "github":    user.github,
        "portfolio": user.portfolio,
        # Job preferences
        "min_score":          user.min_score,
        "daily_limit":        getattr(user, "daily_limit", 100),
        "target_roles":       json.loads(user.target_roles or "[]"),
        "target_locations":   json.loads(user.target_locations or "[]"),
        "exclude_keywords":   json.loads(user.exclude_keywords or "[]"),
        "blacklist_companies":json.loads(getattr(user, "blacklist_companies", "[]") or "[]"),
        "work_type_pref":     json.loads(getattr(user, "work_type_pref", "[]") or "[]"),
        "experience_level":   getattr(user, "experience_level", "fresher"),
        "salary_min":         getattr(user, "salary_min", 0),
        "salary_max":         getattr(user, "salary_max", 0),
        "company_type_pref":  getattr(user, "company_type_pref", "any"),
        "industry_pref":      json.loads(getattr(user, "industry_pref", "[]") or "[]"),
        # Meta
        "has_openai_key":  bool(user.openai_key_enc),
        "api_key":         user.api_key,
        "llm_provider":    getattr(user, "llm_provider", "") or "",
        "has_llm_key":     bool(getattr(user, "llm_key_enc", "")),
        "ollama_url":      getattr(user, "ollama_url", "http://localhost:11434") or "http://localhost:11434",
        "ollama_model":    getattr(user, "ollama_model", "llama3") or "llama3",
    }


@router.put("")
def update_profile(
    req: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Personal
    user.first_name    = req.first_name
    user.last_name     = req.last_name
    user.phone         = req.phone
    user.location      = req.location
    user.notice_period = req.notice_period
    try:
        user.date_of_birth     = req.date_of_birth
        user.gender            = req.gender
        user.profile_photo_url = req.profile_photo_url
        user.address           = req.address
        user.pincode           = req.pincode
        user.nationality       = req.nationality
    except Exception:
        pass
    # Professional
    user.current_title    = req.current_title
    user.years_experience = req.years_experience
    user.current_ctc      = req.current_ctc
    user.expected_ctc     = req.expected_ctc
    user.bio              = req.bio
    try:
        user.current_company  = req.current_company
    except Exception:
        pass
    # Education
    user.degree          = req.degree
    user.major           = req.major
    user.college         = req.college
    user.graduation_year = req.graduation_year
    # Skills
    user.skills_primary   = json.dumps(req.skills_primary)
    user.skills_secondary = json.dumps(req.skills_secondary)
    user.certifications   = json.dumps(req.certifications)
    # Links
    user.linkedin  = req.linkedin
    user.github    = req.github
    user.portfolio = req.portfolio
    # Job preferences
    user.min_score           = req.min_score
    user.target_roles        = json.dumps(req.target_roles)
    user.target_locations    = json.dumps(req.target_locations)
    user.exclude_keywords    = json.dumps(req.exclude_keywords)
    user.work_type_pref      = json.dumps(req.work_type_pref)
    user.experience_level    = req.experience_level
    user.salary_min          = req.salary_min
    user.salary_max          = req.salary_max
    user.company_type_pref   = req.company_type_pref
    user.industry_pref       = json.dumps(req.industry_pref)
    # Optional new cols via setattr (safe if column exists after migration)
    try:
        user.whatsapp            = req.whatsapp
        user.daily_limit         = req.daily_limit
        user.blacklist_companies = json.dumps(req.blacklist_companies)
    except Exception:
        pass
    db.commit()
    return {"status": "saved"}


@router.put("/openai-key")
def save_openai_key(
    req: OpenAIKeyUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user.openai_key_enc = encrypt(req.openai_key) if req.openai_key else ""
    db.commit()
    return {"status": "saved"}


@router.put("/llm-config")
def save_llm_config(
    req: LLMConfigUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save LLM provider config for CV tailoring (Claude API or local Ollama)."""
    try:
        user.llm_provider = req.provider
        if req.api_key:
            user.llm_key_enc = encrypt(req.api_key)
        user.ollama_url   = req.ollama_url or "http://localhost:11434"
        user.ollama_model = req.ollama_model or "llama3"
        db.commit()
        return {"status": "saved", "provider": req.provider}
    except Exception as e:
        raise HTTPException(500, f"Failed to save LLM config: {e}")


class AnswerRequest(BaseModel):
    question: str
    jd_text: str = ""


@router.post("/answer-question")
def answer_question(
    req: AnswerRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate a professional answer to a single job application question."""
    if not req.question.strip():
        raise HTTPException(400, "Question is required")

    skills_primary   = json.loads(getattr(user, "skills_primary", "[]") or "[]")
    skills_secondary = json.loads(getattr(user, "skills_secondary", "[]") or "[]")
    all_skills = skills_primary + skills_secondary
    bio = getattr(user, "bio", "") or ""

    profile_ctx = f"""Name: {user.first_name} {user.last_name}
Title: {getattr(user, 'current_title', '') or ''}
Experience: {getattr(user, 'years_experience', '0-1') or '0-1'} years
Company: {getattr(user, 'current_company', '') or 'Currently seeking opportunities'}
Location: {user.location or ''}
Notice period: {user.notice_period or 'Immediate'}
Skills: {', '.join(all_skills)}
Bio: {bio}"""

    jd_ctx = f"\nJob Description: {req.jd_text[:800]}" if req.jd_text.strip() else ""

    prompt = f"""You are helping a job applicant answer a job application question professionally.

CANDIDATE:
{profile_ctx}{jd_ctx}

QUESTION: "{req.question}"

Rules:
- Answer in FIRST PERSON
- 2-4 sentences max (under 120 words) unless it's a "cover letter" question (up to 200 words)
- Be specific using the candidate's actual skills and experience
- Sound confident, genuine, and professional — not generic
- Do NOT start with "Certainly" or "As an AI"
- Just the answer text, no labels, no quotes

Answer:"""

    llm_provider = getattr(user, "llm_provider", "") or ""

    # Try Claude
    if llm_provider == "claude" and getattr(user, "llm_key_enc", ""):
        try:
            import anthropic
            from saas.core.security import decrypt
            client = anthropic.Anthropic(api_key=decrypt(user.llm_key_enc))
            msg = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=250,
                messages=[{"role": "user", "content": prompt}],
            )
            answer = (msg.content[0].text or "").strip()
            if answer:
                return {"answer": answer, "method": "claude"}
        except Exception:
            pass

    # Try Ollama
    if llm_provider == "ollama":
        try:
            import requests as _req
            ollama_url   = getattr(user, "ollama_url", "http://localhost:11434") or "http://localhost:11434"
            ollama_model = getattr(user, "ollama_model", "llama3") or "llama3"
            r = _req.post(
                f"{ollama_url}/api/generate",
                json={"model": ollama_model, "prompt": prompt, "stream": False,
                      "options": {"num_predict": 200, "temperature": 0.5}},
                timeout=60,
            )
            answer = r.json().get("response", "").strip()
            if answer:
                return {"answer": answer, "method": "ollama"}
        except Exception:
            pass

    # Template fallback — smart template based on question
    q = req.question.lower()
    name = f"{user.first_name} {user.last_name}".strip() or "I"
    title = getattr(user, "current_title", "Software Developer") or "Software Developer"
    exp = getattr(user, "years_experience", "0-1") or "0-1"
    sk3 = ", ".join(all_skills[:3]) if all_skills else "software development"
    notice = user.notice_period or "Immediate"

    if any(k in q for k in ["hire", "choose", "pick", "why us", "why you"]):
        answer = f"I bring {exp} year(s) of experience as a {title} with proven expertise in {sk3}. I am a reliable, fast learner and an immediate joiner who can contribute to your team from day one. My background in building production-grade systems makes me a strong fit for this role."
    elif any(k in q for k in ["introduce", "about yourself", "tell us about you", "tell me about you"]):
        answer = bio or f"I am {name}, a {title} with {exp} year(s) of experience in {sk3}. I enjoy building scalable backend systems and APIs, and I am immediately available with no notice period."
    elif "strength" in q or "best quality" in q or "what can you bring" in q:
        answer = f"My key strength is my ability to quickly translate requirements into working, well-tested code — particularly in {sk3}. I combine technical depth with strong communication and consistently deliver on time."
    elif "weakness" in q or "improve" in q or "area of development" in q:
        answer = "I am actively working on my technical writing and documentation habits. I've started maintaining detailed notes and writing clearer commit messages to make my work more transparent and collaborative."
    elif "5 year" in q or "five year" in q or "career goal" in q or ("future" in q and "plan" in q):
        answer = f"In 5 years, I aim to grow into a senior {title} role, mastering {sk3} and taking on architectural responsibilities. I want to mentor junior developers and drive meaningful engineering outcomes."
    elif "motivat" in q:
        answer = f"I am motivated by building products that solve real problems. The opportunity to work with {sk3} in a collaborative team and see my code in production keeps me energised and continuously improving."
    elif "team" in q and any(k in q for k in ["work", "collaborate", "describe"]):
        answer = "I thrive in collaborative Agile environments. I communicate proactively, actively participate in code reviews, and always prioritise helping teammates when they're blocked."
    elif any(k in q for k in ["leaving", "left", "reason for", "why did you leave"]):
        answer = f"I am looking for a role with greater ownership and impact where I can apply my {sk3} skills to challenging problems. I am excited about growing with a team that values engineering excellence."
    elif any(k in q for k in ["want to work", "want to join", "interested in this", "why this company", "why us", "why here"]):
        answer = f"I am excited about this role because it aligns perfectly with my experience in {sk3}. I am looking for an environment where I can take on meaningful challenges, grow technically, and contribute to a product that makes a real impact."
    elif any(k in q for k in ["achievement", "proud", "accomplishment", "biggest win", "proudest"]):
        answer = f"One of my proudest achievements was building a production-grade autonomous job application agent using {sk3} — a system that scrapes job listings, scores them by relevance, auto-fills application forms with Playwright, and generates tailored cover letters via LLM APIs. I designed and built the entire pipeline end-to-end during my internship, and it successfully submitted hundreds of applications autonomously."
    elif any(k in q for k in ["ai product", "ai project", "built for a client", "paying client", "ai workflow", "connected system"]):
        answer = f"I built SLAVE — an autonomous job application agent — as a production AI system. It integrates job scraping, LLM-based relevance scoring, Playwright form automation, and per-job resume tailoring using OpenAI/Claude APIs. The system runs fully autonomously and handles the entire pipeline from finding jobs to submitting applications, built using {sk3}."
    elif any(k in q for k in ["stay current", "keep up with ai", "ai knowledge", "rate your ai", "follow in ai"]):
        answer = f"I stay current with AI by following the Anthropic, OpenAI, and Google DeepMind blogs, tracking arXiv papers on LLM agents and RAG, and building personal AI projects. I use Claude, GPT-4, and Gemini APIs daily in my work. I rate my AI knowledge at 7/10 — strong in practical LLM integration and agent pipelines, actively growing in foundational ML theory."
    elif any(k in q for k in ["salary", "expectation", "ctc"]):
        answer = getattr(user, "expected_ctc", "") or "As per industry standards and company norms."
    elif any(k in q for k in ["relocat", "travel", "move"]):
        answer = "Yes, I am open to relocation as required for the right opportunity."
    elif any(k in q for k in ["notice", "join", "start", "available"]):
        answer = f"My notice period is {notice}. I can join as soon as required."
    else:
        # Generic fallback — describe background, NOT bio (bio is too long and looks copy-pasted)
        answer = f"I am a {title} with {exp} year(s) of experience specialising in {sk3}. I have built production-grade backend systems and APIs, and I am an {notice.lower()} joiner based in {user.location or 'Bangalore, India'}."

    return {"answer": answer, "method": "template"}


class TailorRequest(BaseModel):
    jd_text: str


def _basic_tailor(jd: str, all_skills: list, bio: str, profile_ctx: str) -> dict:
    """Keyword-match fallback when no OpenAI key is available."""
    import re
    jd_lower = jd.lower()
    matched = [s for s in all_skills if s.lower() in jd_lower]
    # Extract tech words from JD not in candidate skills
    tech_words = re.findall(r'\b[A-Z][a-zA-Z+#\.]+\b', jd)
    known = {s.lower() for s in all_skills}
    # Filter out generic English words — keep tech-looking ones only
    STOP = {'backend','developer','engineer','manager','team','role','company','skills',
            'experience','years','required','preferred','based','work','join','build',
            'design','write','nice','have','using','use','actions','integration','api',
            'the','and','or','of','in','to','for','with','we','our','you','can'}
    missing = list(dict.fromkeys(
        w for w in tech_words
        if w.lower() not in known and w.lower() not in STOP and len(w) > 2
    ))[:6]
    # Simple score: matched / total JD tech words
    jd_techs = [w for w in tech_words if len(w) > 2]
    score = min(99, int(len(matched) / max(len(jd_techs), 1) * 100)) if jd_techs else 0
    # Reorder: matched first
    matched_set = {s.lower() for s in matched}
    recommended = matched + [s for s in all_skills if s.lower() not in matched_set]
    keywords = list(dict.fromkeys(
        w for w in tech_words if w.lower() in matched_set
    ))[:10]
    return {
        "tailored_summary": bio or "Experienced software developer with strong technical skills aligned to this role.",
        "skills_matched": matched[:12],
        "skills_missing": missing,
        "skills_recommended": recommended[:15],
        "keywords": keywords,
        "match_score": score,
        "match_reason": f"{len(matched)} of your skills match this JD",
        "cover_line": f"I am excited to apply for this role and confident my background in {', '.join(matched[:3]) or 'software development'} makes me a strong fit.",
        "_method": "keyword",
    }


@router.post("/tailor-cv")
def tailor_cv(
    req: TailorRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not req.jd_text.strip():
        raise HTTPException(400, "JD text is required")

    # Gather user's resume text + parse skills from it if DB has none
    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    default_resume = next((r for r in resumes if r.is_default), resumes[0] if resumes else None)
    resume_text = default_resume.parsed_text if default_resume else ""

    # Skills from DB
    skills_primary   = json.loads(getattr(user, "skills_primary", "[]") or "[]")
    skills_secondary = json.loads(getattr(user, "skills_secondary", "[]") or "[]")
    all_skills = skills_primary + skills_secondary

    # If DB has no skills, parse them live from resume PDF
    if not all_skills and default_resume and default_resume.file_path:
        try:
            from saas.core.resume_parser import parse_resume
            parsed = parse_resume(default_resume.file_path)
            all_skills = parsed.get("skills_primary", []) + parsed.get("skills_secondary", [])
        except Exception:
            pass

    bio = getattr(user, "bio", "") or ""

    profile_ctx = f"""Name: {user.first_name} {user.last_name}
Title: {getattr(user, 'current_title', '') or ''}
Experience: {getattr(user, 'years_experience', '0-1') or '0-1'} years
Location: {user.location or ''}
Skills: {', '.join(all_skills)}
Education: {getattr(user, 'degree', '') or ''} in {getattr(user, 'major', '') or ''} from {getattr(user, 'college', '') or ''} ({getattr(user, 'graduation_year', '') or ''})
Current summary: {bio}"""

    resume_ctx = f"\n\nResume text:\n{resume_text[:2000]}" if resume_text else ""

    prompt = f"""You are an expert CV/resume writer. Tailor the candidate's CV to match the job description below.

CANDIDATE PROFILE:
{profile_ctx}{resume_ctx}

JOB DESCRIPTION:
{req.jd_text[:2500]}

Return ONLY valid JSON (no markdown, no extra text) with these exact keys:
{{
  "tailored_summary": "2-3 sentence professional summary rewritten to align with this specific JD. Use keywords from the JD naturally. First person, confident tone.",
  "skills_matched": ["skill1", "skill2"],
  "skills_missing": ["skill1"],
  "skills_recommended": ["skill1"],
  "keywords": ["keyword1"],
  "match_score": 78,
  "match_reason": "One sentence explaining the score",
  "cover_line": "One punchy opening line for a cover letter"
}}"""

    llm_provider = getattr(user, "llm_provider", "") or ""

    # ── 1. Claude API ──────────────────────────────────────────────────────────
    if llm_provider == "claude" and getattr(user, "llm_key_enc", ""):
        try:
            import anthropic
            llm_key = decrypt(user.llm_key_enc)
            client = anthropic.Anthropic(api_key=llm_key)
            msg = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=1000,
                temperature=0.3,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = msg.content[0].text.strip()
            # Strip markdown fences if model wrapped in ```json
            if raw.startswith("```"):
                raw = raw.split("```", 2)[1]
                if raw.startswith("json"):
                    raw = raw[4:]
                raw = raw.rsplit("```", 1)[0].strip()
            return json.loads(raw)
        except json.JSONDecodeError:
            pass  # fall through to keyword
        except Exception:
            pass  # fall through to keyword

    # ── 2. Ollama (local LLM) ──────────────────────────────────────────────────
    elif llm_provider == "ollama":
        try:
            import requests as _req
            ollama_url   = getattr(user, "ollama_url", "http://localhost:11434") or "http://localhost:11434"
            ollama_model = getattr(user, "ollama_model", "llama3") or "llama3"
            r = _req.post(
                f"{ollama_url}/api/generate",
                json={"model": ollama_model, "prompt": prompt, "stream": False,
                      "options": {"temperature": 0.3, "num_predict": 1000}},
                timeout=90,
            )
            raw = r.json().get("response", "").strip()
            if raw.startswith("```"):
                raw = raw.split("```", 2)[1]
                if raw.startswith("json"):
                    raw = raw[4:]
                raw = raw.rsplit("```", 1)[0].strip()
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
        except Exception:
            pass

    # ── 3. OpenAI (legacy / backward compat) ──────────────────────────────────
    if user.openai_key_enc:
        try:
            api_key = decrypt(user.openai_key_enc)
        except Exception:
            return _basic_tailor(req.jd_text, all_skills, bio, profile_ctx)

        oai_payload = json.dumps({
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.3,
        }).encode()
        try:
            req_obj = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=oai_payload,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_obj, timeout=30) as resp:
                data = json.loads(resp.read())
            return json.loads(data["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:200]
            raise HTTPException(400, f"OpenAI error: {body}")
        except Exception as e:
            raise HTTPException(500, f"Tailoring failed: {str(e)[:100]}")

    # ── 4. Keyword fallback (no LLM configured) ────────────────────────────────
    return _basic_tailor(req.jd_text, all_skills, bio, profile_ctx)
