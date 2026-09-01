"""
Per-job resume tailoring.

Logic:
- If resume skills already match the JD well (≥50%) → upload original unchanged
- If LLM not configured → upload original unchanged
- Otherwise: call LLM to reorder skills + write tailored summary, generate a
  1-page PDF that matches the original CV's visual style, cache and return it.

Style follows the user's actual CV:
  ALL-CAPS section headers with HR underline
  Skills grouped by category ("Backend: Django, FastAPI …")
  •-bullet experience / project entries
  Helvetica throughout, tight margins to hit 1 page
"""

import hashlib
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

TAILOR_THRESHOLD = 0.50   # ≥50% of JD's skills in resume → use original


# ── PDF text extraction ───────────────────────────────────────────────────────

def parse_resume_text(pdf_path: str) -> str:
    try:
        from pdfminer.high_level import extract_text
        return extract_text(pdf_path) or ""
    except Exception as e:
        log.debug(f"PDF parse: {e}")
        return ""


# ── Match scoring ─────────────────────────────────────────────────────────────

def _skill_match_score(resume_text: str, jd_text: str, user_skills: list) -> float:
    if not user_skills or not jd_text or not resume_text:
        return 1.0
    jd_lower = jd_text.lower()
    resume_lower = resume_text.lower()
    jd_relevant = [s for s in user_skills if s.lower() in jd_lower]
    if not jd_relevant:
        return 1.0
    in_resume = [s for s in jd_relevant if s.lower() in resume_lower]
    return len(in_resume) / len(jd_relevant)


# ── Section parser for ALL-CAPS-header CVs ────────────────────────────────────

# Known section names in order of priority
_KNOWN_SECTIONS = [
    "professional summary", "summary", "objective",
    "technical skills", "skills", "core competencies",
    "industry experience", "work experience", "experience", "employment",
    "projects", "key projects",
    "education",
    "certifications", "certificates",
    "achievements", "accomplishments", "awards",
    "publications",
    "languages", "interests", "hobbies",
]

def _parse_sections(text: str) -> dict:
    """
    Split resume text into sections keyed by normalised section name.
    Detects ALL-CAPS lines (≤6 words, ≤50 chars) as headers.
    Returns OrderedDict-like list of (header, content) pairs.
    """
    lines = text.split("\n")
    sections = {}   # header → content lines
    order    = []   # header order
    current  = "__header__"
    content  = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            content.append("")
            continue

        words = stripped.split()
        # ALL-CAPS header heuristic: ≤6 words, ≤50 chars, mostly uppercase letters
        is_allcaps = (
            len(words) <= 6
            and len(stripped) <= 50
            and stripped.replace(" ", "").replace("&", "").isupper()
            and len(stripped.replace(" ", "")) >= 3
        )
        # Also accept "Title Case" short lines that match known section names
        lower = stripped.lower().rstrip(":").strip()
        is_known = lower in _KNOWN_SECTIONS

        if is_allcaps or is_known:
            # Save previous section
            sections[current] = content[:]
            order.append(current)
            current = lower if is_known else stripped.lower().rstrip(":").strip()
            content = []
        else:
            content.append(stripped)

    sections[current] = content[:]
    order.append(current)

    return sections, order


def _section_text(sections: dict, *keys) -> str:
    """Return joined text from first matching section key."""
    for k in keys:
        for sk in sections:
            if k in sk:
                lines = sections[sk]
                # Strip leading/trailing blanks
                while lines and not lines[0]:
                    lines = lines[1:]
                while lines and not lines[-1]:
                    lines = lines[:-1]
                return "\n".join(lines)
    return ""


# ── LLM call ──────────────────────────────────────────────────────────────────

def _call_llm_tailor(candidate: dict, job: dict, resume_text: str) -> dict | None:
    try:
        from llm_tailor import _llm, is_configured
        if not is_configured(candidate):
            return None
    except ImportError:
        return None

    jd_snippet = (job.get("description") or "")[:2000]
    role    = job.get("title", "Software Engineer")
    company = job.get("company", "the company")
    skills  = candidate.get("skills_csv", "")
    name    = f"{candidate.get('first_name','')} {candidate.get('last_name','')}".strip()
    exp     = candidate.get("years_experience", "1")

    # Extract skills section from resume for exact category names
    sections, _ = _parse_sections(resume_text)
    original_skills_text = _section_text(sections, "technical skills", "skills", "core competencies")

    prompt = (
        "You are editing a resume for a specific job application. Output ONLY valid JSON, no extra text.\n\n"
        f"Candidate: {name}, {exp}yr experience.\n"
        f"Target role: {role} at {company}\n"
        f"JD excerpt:\n{jd_snippet}\n\n"
        f"Current skills section (keep ALL categories, just reorder them):\n{original_skills_text}\n\n"
        "Task:\n"
        "1. skills_reordered: Output ALL skill categories from above, but reorder them so the most "
        "JD-relevant category comes first. Keep every skill exactly as written. Do NOT drop any category.\n"
        "2. summary: 2 sentences mentioning the specific role, company name, and 2-3 matching technologies. "
        "Sound genuine, first person, not generic.\n\n"
        f'Output JSON only: {{"skills_reordered": "Category1: skill, skill\\nCategory2: skill, skill\\n...", '
        f'"summary": "2-sentence summary"}}\n'
        "JSON:"
    )

    raw = _llm(prompt, candidate, max_tokens=600)
    if not raw:
        return None

    try:
        import json as _json
        m = re.search(r'\{.*\}', raw, re.DOTALL)
        if m:
            data = _json.loads(m.group())
            if "skills_reordered" in data and "summary" in data:
                return data
    except Exception as e:
        log.debug(f"LLM tailor JSON parse: {e}")
    return None


# ── PDF builder (matches user's CV style, 1 page) ─────────────────────────────

def _build_pdf(candidate: dict, tailored: dict, sections: dict,
               original_skills_text: str, out_path: str) -> bool:
    """
    Generate a 1-page PDF matching the user's existing CV visual style.
    Adjusts font size (8–9.5pt) until content fits on exactly one A4 page.
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.lib import colors
        from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                        HRFlowable, KeepTogether, Table, TableStyle)
        from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
        from io import BytesIO
        import pypdf

        NAVY = colors.HexColor("#0a0a23")
        GRAY = colors.HexColor("#444444")

        def _make_styles(body_fs):
            """Return style dict for a given body font size."""
            lead = body_fs + 3
            return {
                "name"   : ParagraphStyle("nm", fontSize=19, leading=23,
                                          fontName="Helvetica-Bold", alignment=TA_CENTER,
                                          textColor=NAVY, spaceAfter=1),
                "contact": ParagraphStyle("ct", fontSize=8, leading=11,
                                          fontName="Helvetica", alignment=TA_CENTER,
                                          textColor=GRAY),
                "sec_hdr": ParagraphStyle("sh", fontSize=body_fs+0.5, leading=body_fs+3,
                                          fontName="Helvetica-Bold", textColor=NAVY,
                                          spaceBefore=3, spaceAfter=1),
                "body"   : ParagraphStyle("bd", fontSize=body_fs, leading=lead,
                                          fontName="Helvetica", alignment=TA_JUSTIFY),
                "bullet" : ParagraphStyle("bl", fontSize=body_fs, leading=lead,
                                          fontName="Helvetica", leftIndent=9, firstLineIndent=-9),
                "skill_k": ParagraphStyle("sk", fontSize=body_fs, leading=lead,
                                          fontName="Helvetica-Bold"),
                "skill_v": ParagraphStyle("sv", fontSize=body_fs, leading=lead,
                                          fontName="Helvetica"),
                "small"  : ParagraphStyle("sm", fontSize=body_fs-0.5, leading=lead-1,
                                          fontName="Helvetica", textColor=GRAY),
            }

        def _hr():
            return HRFlowable(width="100%", thickness=0.4, color=NAVY,
                               spaceBefore=0, spaceAfter=2)

        def _section(title, st):
            return KeepTogether([
                Spacer(1, 2*mm),
                Paragraph(title.upper(), st["sec_hdr"]),
                _hr(),
            ])

        def _bullet_para(text, st):
            text = text.lstrip("•-–*· ").strip()
            return Paragraph(f"• {text}", st["bullet"])

        def _story(font_size):
            st = _make_styles(font_size)
            story = []

            # ── Name ──────────────────────────────────────────────────────
            full = f"{candidate.get('first_name','')} {candidate.get('last_name','')}".strip()
            story.append(Paragraph(full or "Candidate", st["name"]))

            # ── Contact line ───────────────────────────────────────────────
            loc  = candidate.get("location", "")
            ph   = candidate.get("phone", "")
            notice = candidate.get("notice_period", "Immediate Joiner")
            contact_parts = [x for x in [loc, ph, notice] if x]
            story.append(Paragraph("  |  ".join(contact_parts), st["contact"]))

            email = candidate.get("email", "")
            gh    = candidate.get("github", "")
            li    = candidate.get("linkedin", "")
            port  = candidate.get("portfolio", "")
            link_parts = [x for x in [email, gh, li, port] if x]
            if link_parts:
                story.append(Paragraph("  |  ".join(link_parts), st["contact"]))

            story.append(Spacer(1, 1*mm))
            story.append(HRFlowable(width="100%", thickness=0.8, color=NAVY, spaceAfter=1))

            # ── Professional Summary (tailored) ───────────────────────────
            summary = (tailored.get("summary") or "").strip()
            if not summary:
                summary = _section_text(sections, "professional summary", "summary", "objective")
            if summary:
                story.append(_section("PROFESSIONAL SUMMARY", st))
                story.append(Paragraph(summary, st["body"]))

            # ── Technical Skills (tailored or original) ───────────────────
            skills_text = (tailored.get("skills_reordered") or "").strip()
            if not skills_text:
                skills_text = original_skills_text
            if skills_text:
                story.append(_section("TECHNICAL SKILLS", st))
                for line in skills_text.split("\n"):
                    line = line.strip()
                    if not line:
                        continue
                    if ":" in line:
                        k, _, v = line.partition(":")
                        row = [[Paragraph(k.strip()+":", st["skill_k"]),
                                Paragraph(v.strip(), st["skill_v"])]]
                        tbl = Table(row, colWidths=[38*mm, None])
                        tbl.setStyle(TableStyle([
                            ("VALIGN", (0,0),(-1,-1),"TOP"),
                            ("LEFTPADDING",(0,0),(-1,-1),0),
                            ("RIGHTPADDING",(0,0),(-1,-1),0),
                            ("TOPPADDING",(0,0),(-1,-1),0.5),
                            ("BOTTOMPADDING",(0,0),(-1,-1),0.5),
                        ]))
                        story.append(tbl)
                    else:
                        story.append(Paragraph(line, st["body"]))

            # ── Industry Experience ────────────────────────────────────────
            exp_text = _section_text(sections, "industry experience", "work experience",
                                     "experience", "employment")
            if exp_text:
                story.append(_section("INDUSTRY EXPERIENCE", st))
                for line in exp_text.split("\n"):
                    line = line.strip()
                    if not line:
                        story.append(Spacer(1, 0.8*mm))
                    elif line.startswith(("•", "-", "–", "*")):
                        story.append(_bullet_para(line, st))
                    else:
                        story.append(Paragraph(line, st["body"]))

            # ── Projects ──────────────────────────────────────────────────
            proj_text = _section_text(sections, "projects", "key projects")
            if proj_text:
                story.append(_section("PROJECTS", st))
                proj_blocks = _split_projects(proj_text)
                # Regex to detect a prepended date like "Oct 2025 – Jun 2026  Title…"
                _date_prefix = re.compile(
                    r'^((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4})'
                    r'.{3,30}?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4}))'
                    r'\s{2,}(.+)', re.IGNORECASE
                )
                for proj in proj_blocks[:3]:
                    clean_lines = _clean_project(proj)
                    for idx, line in enumerate(clean_lines):
                        if not line.strip():
                            story.append(Spacer(1, 0.6*mm))
                            continue
                        if idx == 0:
                            # First line = project title, always bold
                            dm = _date_prefix.match(line)
                            if dm:
                                date_str = dm.group(1).strip()
                                title    = dm.group(2).strip()
                                row = [[Paragraph(f"<b>{title}</b>", st["body"]),
                                        Paragraph(date_str, st["small"])]]
                                tbl = Table(row, colWidths=[None, 34*mm])
                                tbl.setStyle(TableStyle([
                                    ("VALIGN",(0,0),(-1,-1),"TOP"),
                                    ("ALIGN",(1,0),(1,-1),"RIGHT"),
                                    ("LEFTPADDING",(0,0),(-1,-1),0),
                                    ("RIGHTPADDING",(0,0),(-1,-1),0),
                                    ("TOPPADDING",(0,0),(-1,-1),0),
                                    ("BOTTOMPADDING",(0,0),(-1,-1),0),
                                ]))
                                story.append(tbl)
                            else:
                                story.append(Paragraph(f"<b>{line}</b>", st["body"]))
                        elif line.startswith(("•", "-", "–", "*")):
                            story.append(_bullet_para(line, st))
                        else:
                            story.append(Paragraph(line, st["body"]))
                    story.append(Spacer(1, 0.5*mm))

            # ── Education ─────────────────────────────────────────────────
            edu_text = _section_text(sections, "education", "academics")
            if edu_text:
                story.append(_section("EDUCATION", st))
                for line in edu_text.split("\n"):
                    line = line.strip()
                    if line:
                        story.append(Paragraph(line, st["body"]))
                    else:
                        story.append(Spacer(1, 0.5*mm))

            # ── Certifications (compact — one line each) ──────────────────
            cert_text = _section_text(sections, "certifications", "certificates")
            if cert_text:
                certs = [l.strip().lstrip("•- ") for l in cert_text.split("\n") if l.strip()]
                if certs:
                    story.append(_section("CERTIFICATIONS", st))
                    for cert in certs:
                        story.append(_bullet_para(cert, st))

            # ── Achievements ───────────────────────────────────────────────
            ach_text = _section_text(sections, "achievements", "accomplishments", "awards")
            if ach_text:
                # Filter out cert-issuer names that bleed from the previous section
                # due to PDF column layout (e.g. "Cisco", "Walmart", "Simplilearn")
                ach_lines = []
                for line in ach_text.split("\n"):
                    line = line.strip()
                    if not line:
                        continue
                    # Skip bare company/brand names (1-2 words, no action verb/digits)
                    words = line.lstrip("•- ").split()
                    is_bare_name = (
                        len(words) <= 2
                        and not line.startswith("•")
                        and not any(c.isdigit() for c in line)
                        and not any(w.lower() in ("round","winner","finalist","solved","hackathon") for w in words)
                    )
                    if not is_bare_name:
                        ach_lines.append(line)
                if ach_lines:
                    story.append(_section("ACHIEVEMENTS", st))
                    for line in ach_lines:
                        story.append(_bullet_para(line, st))

            return story

        # ── Render with adaptive font size ────────────────────────────────
        # Try font sizes from 9.5 down to 7.5 until it fits one A4 page
        for fs in [9.5, 9.0, 8.5, 8.0, 7.5]:
            buf = BytesIO()
            doc = SimpleDocTemplate(
                buf, pagesize=A4,
                leftMargin=13*mm, rightMargin=13*mm,
                topMargin=11*mm, bottomMargin=11*mm,
            )
            doc.build(_story(fs))
            buf.seek(0)
            reader = pypdf.PdfReader(buf)
            if len(reader.pages) <= 1:
                # Write to disk
                with open(out_path, "wb") as f:
                    f.write(buf.getvalue())
                log.info(f"Tailored PDF: 1 page at {fs}pt → {Path(out_path).name}")
                return True

        # If still >1 page at 7.5pt, just write at 7.5pt (readable enough)
        with open(out_path, "wb") as f:
            buf.seek(0)
            f.write(buf.read())
        log.info(f"Tailored PDF: forced at 7.5pt → {Path(out_path).name}")
        return True

    except Exception as e:
        log.warning(f"Tailored PDF generation failed: {e}", exc_info=True)
        return False


_DATE_RE = re.compile(
    r'^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4})'
    r'.{0,30}(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4})$',
    re.IGNORECASE,
)

def _is_date_line(s: str) -> bool:
    return bool(_DATE_RE.match(s.strip()))


def _clean_project(proj: str) -> list:
    """
    Fix pdfminer line-wrap artifacts: rejoin continuation lines back to
    the parent bullet they belong to.

    pdfminer often splits a long bullet like:
      "• Built a full-stack platform with React + Next.js (App Router) frontend,"
      ""
      "featuring role-based Customer, Packer, and Driver modules..."
    into separate lines.  We detect continuations (non-bullet, non-title lines
    that appear after a bullet, with at most one blank line gap) and merge them.
    """
    raw = proj.split("\n")
    result: list = []
    in_bullet_ctx = False   # True = we're inside / just after a bullet

    for line in raw:
        s = line.strip()

        if not s:
            # Keep bullet context alive across ONE blank gap (common artifact)
            result.append("")
            continue

        is_bullet = s.startswith(("•", "-", "–", "*"))
        # A project sub-header has " – " and starts uppercase (but is not a date)
        is_subhdr = " – " in s and s[:1].isupper() and not _is_date_line(s) and not is_bullet

        if is_bullet:
            result.append(s)
            in_bullet_ctx = True
        elif is_subhdr and not result:
            # Very first line of a project block = the title
            result.append(s)
            in_bullet_ctx = False
        elif in_bullet_ctx:
            # Continuation of a bullet — find the most recent actual bullet in
            # result and append to it
            joined = False
            for i in range(len(result) - 1, -1, -1):
                cell = result[i]
                if not cell.strip():
                    continue   # skip blank lines we stored
                if cell.strip().startswith(("•", "-", "–", "*")):
                    sep = " " if cell.rstrip()[-1:] not in ("",) else ""
                    result[i] = cell.rstrip() + sep + s
                    joined = True
                break
            if not joined:
                result.append(s)
        else:
            result.append(s)
            in_bullet_ctx = False

    # Remove blank lines (no longer needed after joining)
    return [l for l in result if l.strip()]


def _split_projects(proj_text: str) -> list:
    """
    Split the projects section into individual project blocks.
    - Lines starting with "→" are project separators/titles.
    - Date-only lines (e.g. "Oct 2025 – Jun 2026") are attached to the
      following project title, not treated as standalone projects.
    - Bullet lines always belong to the current project.
    """
    # Pre-process: collapse → lines and attach hanging dates
    raw_lines = [l.strip() for l in proj_text.split("\n")]

    projects = []
    current  = []
    pending_date = ""

    for line in raw_lines:
        if not line:
            if current:
                current.append("")
            continue

        is_bullet = line.startswith(("•", "-", "–", "*"))
        # Only treat "→" as a project separator when it has real content after it
        # Bare "→" lines are decorative PDF artifacts — ignore them
        is_arrow  = line.startswith("→") and len(line.lstrip("→ ")) > 0
        is_date   = _is_date_line(line) and not is_bullet

        if is_date and not current:
            # Date before first project — attach it to the next title
            pending_date = line.lstrip("→").strip()
            continue

        # Project title detection:
        # Arrow-prefixed lines ("→ Project Name – Tech") are always titles.
        # Non-bullet, non-date lines that contain " – " and start uppercase
        # are project titles (e.g. "StackSense – Observability Platform").
        # Wrapped bullet continuations (start lowercase, or no " – ") are NOT titles.
        stripped = line.lstrip("→").strip()
        is_title = (
            is_arrow
            or (
                not is_bullet
                and not is_date
                and " – " in stripped
                and stripped[:1].isupper()
                and not _is_date_line(stripped)
            )
        )

        if is_title:
            if current:
                block = "\n".join(current).strip()
                if block:
                    projects.append(block)
            title_line = ((pending_date + "  ") if pending_date else "") + stripped
            pending_date = ""
            current = [title_line]
        else:
            current.append(stripped)

    if current:
        block = "\n".join(current).strip()
        if block:
            projects.append(block)

    return [p for p in projects if p]


# ── Public entry point ────────────────────────────────────────────────────────

def tailor_resume_for_job(
    candidate: dict,
    job: dict,
    resume_path: str,
    user_skills: list,
    cache_dir: str | None = None,
) -> str:
    """
    Return the best resume PDF path for this job.
    Uses original if match is already good or LLM is not configured.
    Otherwise generates a tailored 1-page PDF cached on disk.
    """
    if not resume_path or not Path(resume_path).exists():
        return resume_path

    resume_text = parse_resume_text(resume_path)
    if not resume_text:
        return resume_path

    jd_text = job.get("description") or ""
    match   = _skill_match_score(resume_text, jd_text, user_skills)
    log.debug(f"Resume↔JD match {match:.0%} for {job.get('title')}")

    # Only skip tailoring if no LLM is configured AND match is already strong
    try:
        from llm_tailor import is_configured
        llm_ready = is_configured(candidate)
    except ImportError:
        llm_ready = False

    if not llm_ready and match >= TAILOR_THRESHOLD:
        return resume_path  # no LLM + good keyword match → use original

    if not cache_dir:
        cache_dir = str(Path(resume_path).parent / "tailored_cache")
    Path(cache_dir).mkdir(parents=True, exist_ok=True)

    job_key  = f"{job.get('company','')}{job.get('title','')}{jd_text[:400]}"
    job_hash = hashlib.md5(job_key.encode()).hexdigest()[:10]
    stem     = Path(resume_path).stem[:12]
    cached   = str(Path(cache_dir) / f"{stem}_{job_hash}.pdf")

    if Path(cached).exists():
        return cached

    tailored = _call_llm_tailor(candidate, job, resume_text)
    if not tailored:
        return resume_path

    sections, _ = _parse_sections(resume_text)
    original_skills = _section_text(sections, "technical skills", "skills", "core competencies")

    ok = _build_pdf(candidate, tailored, sections, original_skills, cached)
    if ok and Path(cached).exists():
        return cached

    return resume_path
