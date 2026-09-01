"""
LLM-based CV tailoring and dynamic answer generation.
Supports Anthropic Claude API, Google Gemini, and local Ollama.
Falls back silently to rule-based answers if no LLM configured.
"""

import logging
log = logging.getLogger(__name__)


def _call_claude(prompt: str, api_key: str, max_tokens: int = 300) -> str:
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return (msg.content[0].text or "").strip()
    except Exception as e:
        log.debug(f"Claude API error: {e}")
        return ""


def _call_gemini(prompt: str, api_key: str, max_tokens: int = 300) -> str:
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-1.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(max_output_tokens=max_tokens, temperature=0.7),
        )
        return (resp.text or "").strip()
    except Exception as e:
        log.debug(f"Gemini API error: {e}")
        return ""


def _call_ollama(prompt: str, model: str, url: str, max_tokens: int = 300) -> str:
    try:
        import requests
        r = requests.post(
            f"{url.rstrip('/')}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"num_predict": max_tokens, "temperature": 0.7},
            },
            timeout=90,
        )
        return r.json().get("response", "").strip()
    except Exception as e:
        log.debug(f"Ollama error: {e}")
        return ""


def _llm(prompt: str, candidate: dict, max_tokens: int = 300) -> str:
    provider = (candidate.get("llm_provider") or "").lower().strip()
    if provider == "claude":
        return _call_claude(prompt, candidate.get("llm_key", ""), max_tokens)
    elif provider == "gemini":
        return _call_gemini(prompt, candidate.get("llm_key", ""), max_tokens)
    elif provider == "ollama":
        return _call_ollama(
            prompt,
            candidate.get("ollama_model", "llama3"),
            candidate.get("ollama_url", "http://localhost:11434"),
            max_tokens,
        )
    return ""


def get_cover_letter(candidate: dict, job: dict) -> str:
    """
    Generate a tailored cover letter for the given job.
    Returns "" if no LLM is configured so caller can fall back to rule-based.
    """
    name = f"{candidate.get('first_name', '')} {candidate.get('last_name', '')}".strip() or "I"
    title = candidate.get("current_title", "Software Engineer")
    exp = candidate.get("years_experience", "1")
    skills = candidate.get("skills_csv", "Python, Django, FastAPI")
    location = candidate.get("location", "India")
    notice = candidate.get("notice_period", "Immediate")

    co = job.get("company", "the company")
    role = job.get("title", "this position")
    desc = (job.get("description", "") or "")[:1500]

    prompt = (
        f"Write a 3-sentence professional cover letter body for a job application.\n\n"
        f"Candidate: {name}, {title}, {exp} year(s) experience in {skills}, "
        f"based in {location}. Notice period: {notice}.\n"
        f"Applying to: {co} for {role}\n"
        f"Job description (excerpt): {desc}\n\n"
        f"Rules:\n"
        f"- Exactly 3 sentences, under 100 words total\n"
        f"- Sentence 1: who you are and direct fit for THIS role\n"
        f"- Sentence 2: most relevant skills matching THIS job's requirements\n"
        f"- Sentence 3: genuine enthusiasm for {co} specifically (mention company name)\n"
        f"- No salutation, no sign-off, just the body\n"
        f"- Sound human and confident, not generic\n\n"
        f"Cover letter body:"
    )

    result = _llm(prompt, candidate, max_tokens=180)
    return result


def get_question_answer(question: str, candidate: dict, job: dict) -> str:
    """
    Generate a tailored answer to a specific job application question.
    Returns "" if no LLM configured so caller can fall back to rule-based.
    """
    name = f"{candidate.get('first_name', '')} {candidate.get('last_name', '')}".strip()
    title = candidate.get("current_title", "Software Engineer")
    exp = candidate.get("years_experience", "1")
    skills = candidate.get("skills_csv", "Python, Django, FastAPI")
    location = candidate.get("location", "India")
    notice = candidate.get("notice_period", "Immediate")

    co = job.get("company", "the company")
    role = job.get("title", "this role")

    prompt = (
        f"Answer this job application question. Be direct, specific, professional (1-3 sentences).\n\n"
        f"Candidate: {name}, {title}, {exp} yr experience, skills: {skills}, location: {location}, "
        f"notice: {notice}.\n"
        f"Applying for: {role} at {co}\n"
        f"Question: \"{question}\"\n\n"
        f"Rules:\n"
        f"- First person, specific and relevant\n"
        f"- Max 60 words\n"
        f"- For yes/no: start with Yes/No then explain in 1 sentence\n"
        f"- Do not repeat the question\n\n"
        f"Answer:"
    )

    return _llm(prompt, candidate, max_tokens=100)


def is_configured(candidate: dict) -> bool:
    """Return True if the candidate has an LLM provider configured."""
    return bool((candidate.get("llm_provider") or "").strip() not in ("", "none"))
