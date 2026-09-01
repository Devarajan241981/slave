"""
Tailored resume generator.
Parses the user's uploaded PDF, modifies ONLY the skills (JD-match highlighting)
and optionally tweaks the summary — everything else stays identical.
Renders HTML → PDF via Playwright so the output matches the original format exactly.
"""
import re
import asyncio
import tempfile
import os
from pathlib import Path
from typing import Optional


# ── Section header detection ──────────────────────────────────────────────────
_HEADERS = [
    'PROFESSIONAL SUMMARY', 'SUMMARY', 'OBJECTIVE', 'PROFILE',
    'TECHNICAL SKILLS', 'SKILLS', 'CORE SKILLS',
    'INDUSTRY EXPERIENCE', 'WORK EXPERIENCE', 'PROFESSIONAL EXPERIENCE', 'EXPERIENCE',
    'PROJECTS', 'PROJECT',
    'EDUCATION',
    'CERTIFICATIONS ACHIEVEMENTS', 'CERTIFICATIONS', 'CERTIFICATION',
    'ACHIEVEMENTS', 'ACHIEVEMENT', 'AWARDS',
    'PUBLICATIONS', 'PUBLICATION',
    'EXTRA-CURRICULAR', 'EXTRA CURRICULAR',
]


def _parse_sections(text: str) -> dict:
    """Split raw PDF text into named sections."""
    lines = text.split('\n')
    boundaries = []
    for i, line in enumerate(lines):
        upper = line.strip().upper()
        if upper in _HEADERS:
            boundaries.append((i, upper))
    sections = {}
    for idx, (ln, hdr) in enumerate(boundaries):
        end = boundaries[idx + 1][0] if idx + 1 < len(boundaries) else len(lines)
        sections[hdr] = '\n'.join(l for l in lines[ln + 1:end] if l.strip())
    return sections, lines


def _jd_keywords(jd_text: str) -> set:
    """Extract tech keywords from JD (lowercase)."""
    if not jd_text:
        return set()
    # Common tech words (uppercase initials or all-upper)
    words = re.findall(r'\b[A-Za-z][a-zA-Z0-9+#\.]+\b', jd_text)
    STOP = {
        'and', 'the', 'for', 'with', 'our', 'you', 'can', 'will', 'have',
        'your', 'are', 'this', 'that', 'work', 'team', 'role', 'join',
        'build', 'write', 'using', 'use', 'experience', 'years', 'required',
        'preferred', 'knowledge', 'skill', 'skills', 'ability', 'ability',
        'strong', 'good', 'must', 'nice', 'hire', 'candidate', 'developer',
        'engineer', 'manager', 'company', 'startup', 'product', 'driven',
    }
    return {w.lower() for w in words if len(w) > 2 and w.lower() not in STOP}


def _highlight_skill_line(line: str, kws: set) -> str:
    """Bold JD-matched skills within a skill line like 'Backend: Django, FastAPI, Flask'."""
    if ':' not in line:
        return _esc(line)
    cat, rest = line.split(':', 1)
    skills = [s.strip() for s in rest.split(',')]
    out = []
    for sk in skills:
        # Check if any keyword matches this skill (substring)
        matched = any(
            kw in sk.lower() or sk.lower().startswith(kw) or kw.startswith(sk.lower())
            for kw in kws
        )
        if matched:
            out.append(f'<strong><u>{_esc(sk)}</u></strong>')
        else:
            out.append(_esc(sk))
    return f'<strong>{_esc(cat)}:</strong> ' + ', '.join(out)


def _esc(s: str) -> str:
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _render_section_body(text: str, kws: set = None) -> str:
    """Render section body lines as HTML, handling bullet points."""
    html = []
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        # Bullet
        if line.startswith('•') or line.startswith('–') or line.startswith('-'):
            content = line.lstrip('•–-').strip()
            html.append(f'<div class="bullet">• {_esc(content)}</div>')
        else:
            html.append(f'<div class="body-line">{_esc(line)}</div>')
    return '\n'.join(html)


def _render_skills_section(skills_text: str, kws: set) -> str:
    """Render skills section with JD-matching highlights."""
    html = []
    for line in skills_text.split('\n'):
        line = line.strip()
        if not line:
            continue
        html.append(f'<div class="skill-line">{_highlight_skill_line(line, kws)}</div>')
    return '\n'.join(html)


def _render_experience(text: str) -> str:
    html = []
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        if line.startswith('•') or line.startswith('–') or line.startswith('-'):
            html.append(f'<div class="bullet">• {_esc(line.lstrip("•–-").strip())}</div>')
        elif '|' in line and not line.startswith('•'):
            # Sub-header like "Tech Lead & Project Manager | Bangalore"
            html.append(f'<div class="exp-subtitle">{_esc(line)}</div>')
        else:
            # Role header: "Full Stack Developer Intern, Netpy Technologies Oct 2025 – Jun 2026"
            # Try to split date off
            date_m = re.search(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|20\d\d).{0,30}(Present|Current|20\d\d)\b', line)
            if date_m:
                left = line[:date_m.start()].rstrip(', ')
                date = line[date_m.start():]
                html.append(f'<div class="exp-header"><span class="exp-title">{_esc(left)}</span><span class="exp-date">{_esc(date)}</span></div>')
            else:
                html.append(f'<div class="exp-header"><span class="exp-title">{_esc(line)}</span></div>')
    return '\n'.join(html)


def _render_projects(text: str, proj_links: dict = None) -> str:
    """Render projects section preserving → link placeholders as actual links."""
    html = []
    proj_links = proj_links or {}
    _view_q = list(proj_links.get('_view_links', []))
    _gh_q   = list(proj_links.get('_github_repos', []))
    vi = gi = 0
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue
        if line.startswith('•') or line.startswith('–') or line.startswith('-'):
            html.append(f'<div class="bullet">• {_esc(line.lstrip("•–-").strip())}</div>')
        else:
            # Project header line — may end with →, GitHub, View
            link_url = ''
            if line.endswith('→') or line.endswith('View') or line.endswith('GitHub'):
                if vi < len(_view_q):
                    link_url = _view_q[vi]; vi += 1
                elif gi < len(_gh_q):
                    link_url = _gh_q[gi]; gi += 1
                line = re.sub(r'\s*(→|View|GitHub)\s*$', '', line).strip()
            safe = _esc(line)
            if link_url:
                html.append(f'<div class="proj-header">{safe} <a href="{link_url}" class="proj-link">→</a></div>')
            else:
                html.append(f'<div class="proj-header">{safe}</div>')
    return '\n'.join(html)


def _render_education(text: str) -> str:
    html = []
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    i = 0
    while i < len(lines):
        line = lines[i]
        date_m = re.search(r'\d{4}', line)
        if date_m:
            # Institution line with date
            date_str = re.search(r'\d{4}\s*[–\-]\s*(?:Jun\s+)?\d{4}', line)
            if date_str:
                inst = line[:date_str.start()].strip().rstrip(',')
                dates = date_str.group()
                html.append(
                    f'<div class="edu-row"><span class="edu-inst-name">{_esc(inst)}</span>'
                    f'<span class="edu-date">{_esc(dates)}</span></div>'
                )
            else:
                html.append(f'<div class="edu-row"><span class="edu-inst-name">{_esc(line)}</span></div>')
        else:
            # Degree line
            html.append(f'<div class="edu-degree">{_esc(line)}</div>')
        i += 1
    return '\n'.join(html)


def _render_certs_achievements(
    certs_text: str,
    achievs_text: str,
    cert_urls: list = None,
    achiev_urls: list = None,
) -> str:
    """Render certifications and achievements side-by-side as in the original."""
    cert_urls  = cert_urls  or []
    achiev_urls = achiev_urls or []
    cert_lines  = [l.strip().lstrip('•').strip() for l in certs_text.split('\n')  if l.strip()]
    achiev_lines= [l.strip().lstrip('•').strip() for l in achievs_text.split('\n') if l.strip()]
    # Remove trailing "Cisco", "Walmart", "Simplilearn" etc. — they appear on the right
    # Actually in the original they appear as the cert source, shown right-aligned
    # Format: "Introduction to Data Science | Cisco Link"
    html = []
    for idx, cert in enumerate(cert_lines):
        # Cert may be "Introduction to Data Science Cisco" (source glued to name)
        # Try to split on last capitalized word (the source)
        parts = cert.rsplit(' ', 1)
        if len(parts) == 2 and parts[1][0].isupper() and len(parts[1]) > 2:
            name, source = parts
        else:
            name, source = cert, ''
        url = cert_urls[idx] if idx < len(cert_urls) else ''
        source_html = f'<a href="{url}" class="cert-link">{_esc(source)}</a>' if url and source else _esc(source)
        html.append(f'<div class="cert-row"><span>• {_esc(name)}</span><span class="cert-source">{source_html}</span></div>')
    for idx, achiev in enumerate(achiev_lines):
        url = achiev_urls[idx] if idx < len(achiev_urls) else ''
        if url:
            html.append(f'<div class="achiev-row">• <a href="{url}" class="cert-link">{_esc(achiev)}</a></div>')
        else:
            html.append(f'<div class="achiev-row">• {_esc(achiev)}</div>')
    return '\n'.join(html)


def _render_publications(pubs_text: str, pub_urls: list = None) -> str:
    pub_urls = pub_urls or []
    html = []
    lines = [l.strip().lstrip('•').strip() for l in pubs_text.split('\n') if l.strip()]
    # Clean trailing → and "View Paper"
    for idx, line in enumerate(lines):
        clean = re.sub(r'[,\s]*(→|View\s*Paper|View|Link)\s*$', '', line, flags=re.I).strip()
        url = pub_urls[idx] if idx < len(pub_urls) else ''
        if url:
            html.append(f'<div class="pub-item">• <a href="{url}" class="cert-link">{_esc(clean)}</a></div>')
        else:
            html.append(f'<div class="pub-item">• {_esc(clean)}</div>')
    return '\n'.join(html)


def _build_html(
    raw_text: str,
    sections: dict,
    profile: dict,
    kws: set,
    links: dict,
) -> str:
    # Header info — from raw text first 3 lines
    first_lines = [l.strip() for l in raw_text.split('\n') if l.strip()][:5]
    name = first_lines[0] if first_lines else (profile.get('first_name', '') + ' ' + profile.get('last_name', '')).upper()
    contact_line = first_lines[1] if len(first_lines) > 1 else ''
    links_line   = first_lines[2] if len(first_lines) > 2 else ''

    # Build links line from actual hyperlinks if available
    email    = profile.get('email', '')
    linkedin = links.get('linkedin') or profile.get('linkedin', '')
    github   = links.get('github')   or profile.get('github', '')
    portfolio= links.get('portfolio')or profile.get('portfolio', '')
    # Rebuild the links row using real URLs
    link_items = []
    if email:
        link_items.append(f'<a href="mailto:{email}">Mail</a>')
    if github:
        link_items.append(f'<a href="{github}">GitHub</a>')
    if linkedin:
        link_items.append(f'<a href="{linkedin}">LinkedIn</a>')
    if portfolio:
        link_items.append(f'<a href="{portfolio}">Portfolio</a>')
    links_html = ' | '.join(link_items) if link_items else _esc(links_line)

    # Sections
    get = lambda *keys: next((sections[k] for k in keys if k in sections), '')
    summary_text  = get('PROFESSIONAL SUMMARY', 'SUMMARY', 'OBJECTIVE', 'PROFILE')
    skills_text   = get('TECHNICAL SKILLS', 'SKILLS', 'CORE SKILLS')
    exp_text      = get('INDUSTRY EXPERIENCE', 'WORK EXPERIENCE', 'PROFESSIONAL EXPERIENCE', 'EXPERIENCE')
    proj_text     = get('PROJECTS', 'PROJECT')
    edu_text      = get('EDUCATION')
    cert_text     = get('CERTIFICATIONS', 'CERTIFICATION', 'CERTIFICATIONS ACHIEVEMENTS')
    achiev_text   = get('ACHIEVEMENTS', 'ACHIEVEMENT', 'AWARDS')
    pub_text      = get('PUBLICATIONS', 'PUBLICATION')

    # Rendered HTML sections
    summary_html  = f'<p class="summary-text">{_esc(summary_text)}</p>' if summary_text else ''
    skills_html   = _render_skills_section(skills_text, kws) if skills_text else ''
    exp_html      = _render_experience(exp_text) if exp_text else ''
    proj_link_map = links.get('project_link_map', {})
    proj_html     = _render_projects(proj_text, proj_link_map) if proj_text else ''
    edu_html      = _render_education(edu_text) if edu_text else ''
    cert_urls     = links.get('certifications_urls', [])
    achiev_urls   = links.get('achievements_urls', [])
    pub_urls      = links.get('publications_urls', [])
    certs_html    = _render_certs_achievements(cert_text, achiev_text, cert_urls, achiev_urls)
    pub_html      = _render_publications(pub_text, pub_urls) if pub_text else ''

    def section(hdr, content):
        if not content.strip():
            return ''
        return f'''
  <div class="section">
    <div class="section-header">{hdr}</div>
    <div class="section-body">{content}</div>
  </div>'''

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: 'Calibri', 'Aptos', 'Arial', sans-serif;
    font-size: 10pt;
    color: #000;
    line-height: 1.45;
    padding: 0.55in 0.65in;
    background: #fff;
  }}
  /* Header */
  .resume-name {{
    text-align: center;
    font-size: 18pt;
    font-weight: bold;
    letter-spacing: 0.04em;
    margin-bottom: 3px;
  }}
  .contact-row {{
    text-align: center;
    font-size: 9pt;
    color: #444;
    margin-bottom: 2px;
  }}
  .links-row {{
    text-align: center;
    font-size: 9pt;
    margin-bottom: 10px;
  }}
  .links-row a {{
    color: #1155CC;
    text-decoration: none;
  }}
  .links-row a:hover {{ text-decoration: underline; }}

  /* Sections */
  .section {{ margin-bottom: 7px; }}
  .section-header {{
    font-size: 10pt;
    font-weight: bold;
    color: #1F497D;
    border-bottom: 1px solid #1F497D;
    padding-bottom: 1px;
    margin-bottom: 4px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
  }}
  .section-body {{ }}

  /* Summary */
  .summary-text {{ font-size: 10pt; line-height: 1.5; }}

  /* Skills */
  .skill-line {{ margin-bottom: 2.5px; font-size: 9.5pt; }}

  /* Experience */
  .exp-header {{ display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 0; }}
  .exp-title {{ font-weight: bold; font-size: 10pt; }}
  .exp-date {{ font-size: 9pt; color: #444; white-space: nowrap; }}
  .exp-subtitle {{ font-style: italic; color: #555; font-size: 9pt; margin-bottom: 2px; }}

  /* Projects */
  .proj-header {{ font-weight: bold; font-size: 10pt; margin-top: 3px; margin-bottom: 1px; }}
  .proj-link {{ color: #1155CC; text-decoration: none; font-weight: normal; }}

  /* Bullets */
  .bullet {{ padding-left: 12px; font-size: 9.5pt; margin-bottom: 1.5px; }}

  .body-line {{ font-size: 10pt; margin-bottom: 1px; }}

  /* Education */
  .edu-row {{ display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 0; }}
  .edu-inst-name {{ color: #1F497D; font-weight: bold; font-size: 10pt; }}
  .edu-date {{ font-size: 9pt; color: #444; }}
  .edu-degree {{ font-style: italic; color: #555; font-size: 9.5pt; margin-bottom: 4px; }}

  /* Certs & Achievements */
  .cert-row {{ display: flex; justify-content: space-between; align-items: baseline; font-size: 9.5pt; margin-bottom: 2px; }}
  .cert-source {{ color: #1155CC; font-size: 9pt; }}
  .cert-link {{ color: #1155CC; text-decoration: none; }}
  .achiev-row {{ font-size: 9.5pt; margin-bottom: 2px; }}

  /* Publications */
  .pub-item {{ font-size: 9.5pt; margin-bottom: 2px; }}

  @media print {{
    @page {{ margin: 0; size: A4; }}
    body {{ padding: 0.55in 0.65in; }}
  }}
</style>
</head>
<body>

<div class="resume-name">{_esc(name)}</div>
<div class="contact-row">{_esc(contact_line)}</div>
<div class="links-row">{links_html}</div>

{section('Professional Summary', summary_html)}
{section('Technical Skills', skills_html)}
{section('Industry Experience', exp_html)}
{section('Projects', proj_html)}
{section('Education', edu_html)}
{section('Certifications &amp; Achievements', certs_html)}
{section('Publications', pub_html)}

</body>
</html>'''


def _count_pdf_pages(pdf_bytes: bytes) -> int:
    """Count pages in a PDF using pdfplumber."""
    try:
        import pdfplumber, io
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as doc:
            return len(doc.pages)
    except Exception:
        return 1


def _count_original_pages(file_path: str) -> int:
    """Count pages in the user's uploaded resume."""
    try:
        import pdfplumber
        with pdfplumber.open(file_path) as doc:
            return len(doc.pages)
    except Exception:
        return 1


async def _html_to_pdf_async(html: str, target_pages: int = 0) -> bytes:
    """
    Render HTML → PDF via Playwright.
    If target_pages > 0, auto-scales the output so the page count matches exactly.
    Tries up to 6 scale values before giving up.
    """
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch()

        scale = 1.0
        pdf   = b''

        for attempt in range(6):
            pg = await browser.new_page()
            await pg.set_content(html, wait_until='networkidle')
            pdf = await pg.pdf(
                format='A4',
                scale=round(scale, 3),
                margin={'top': '0', 'bottom': '0', 'left': '0', 'right': '0'},
                print_background=True,
            )
            await pg.close()

            if target_pages <= 0:
                break  # no constraint requested

            actual = _count_pdf_pages(pdf)
            if actual <= target_pages:
                break

            # Reduce scale proportionally + 3% safety margin per extra page
            scale = scale * (target_pages / actual) * 0.97
            scale = max(0.45, scale)

        await browser.close()
    return pdf


def _html_to_pdf(html: str, target_pages: int = 0) -> bytes:
    return asyncio.run(_html_to_pdf_async(html, target_pages))


def generate_resume_pdf(profile: dict, jd_text: str = "") -> bytes:
    """
    Generate a tailored PDF resume.
    If the user has an uploaded resume, reproduce its format exactly with
    JD-matched skills highlighted (bold + underlined). Otherwise generate
    a clean professional format.
    """
    resume_path = profile.get('_resume_path', '')
    raw_text    = profile.get('_resume_text', '')

    if resume_path and Path(resume_path).exists():
        from saas.core.resume_parser import (
            extract_pdf_text, parse_resume_sections, extract_pdf_links, _categorize_links
        )
        if not raw_text:
            raw_text = extract_pdf_text(resume_path)
        structured = parse_resume_sections(raw_text, resume_path)
        links = {
            **structured.get('contact_links', {}),
            'project_link_map': structured['projects'][0].get('link', '') if structured.get('projects') else {},
            'certifications_urls': structured.get('certifications_urls', []),
            'achievements_urls':   structured.get('achievements_urls', []),
            'publications_urls':   structured.get('publications_urls', []),
        }
        # Re-build project_link_map from raw
        cl = _categorize_links(extract_pdf_links(resume_path))
        links['project_link_map'] = cl.get('project_link_map', {})

        kws = _jd_keywords(jd_text)
        sections, _ = _parse_sections(raw_text)
        html = _build_html(raw_text, sections, profile, kws, links)
    else:
        # Fallback: generate from profile data alone
        html = _fallback_html(profile, jd_text)

    # Count pages of original PDF and scale to match
    target_pages = 1
    if resume_path and Path(resume_path).exists():
        target_pages = _count_original_pages(resume_path)

    return _html_to_pdf(html, target_pages)


def _fallback_html(profile: dict, jd_text: str) -> str:
    """Generate a clean resume HTML from profile data when no uploaded PDF is available."""
    name = f"{profile.get('first_name', '')} {profile.get('last_name', '')}".upper().strip()
    loc  = profile.get('location', 'Bangalore, India')
    phone= profile.get('phone', '')
    email= profile.get('email', '')
    linkedin  = profile.get('linkedin', '')
    github    = profile.get('github', '')
    portfolio = profile.get('portfolio', '')

    contact = ' | '.join(filter(None, [loc, phone and f'+91 {phone}', 'Immediate Joiner']))
    link_items = []
    if email:    link_items.append(f'<a href="mailto:{email}">Mail</a>')
    if github:   link_items.append(f'<a href="{github}">GitHub</a>')
    if linkedin: link_items.append(f'<a href="{linkedin}">LinkedIn</a>')
    if portfolio:link_items.append(f'<a href="{portfolio}">Portfolio</a>')
    links_html = ' | '.join(link_items)

    sp = profile.get('skills_primary', [])
    ss = profile.get('skills_secondary', [])
    kws = _jd_keywords(jd_text)
    all_skills = list(dict.fromkeys(sp + ss))

    def hl(s):
        matched = any(kw in s.lower() for kw in kws)
        return f'<strong><u>{_esc(s)}</u></strong>' if matched else _esc(s)

    skills_html = f'<div class="skill-line"><strong>Skills:</strong> {", ".join(hl(s) for s in all_skills)}</div>'

    bio = profile.get('bio', '')
    if not bio:
        bio = f"{profile.get('current_title', 'Software Developer')} with {profile.get('years_experience', '0-1')} year(s) of experience."

    edu_parts = filter(None, [profile.get('degree'), 'in', profile.get('major'), '—', profile.get('college'), f"({profile.get('graduation_year')})"])
    edu = ' '.join(p for p in edu_parts if p)

    return f'''<!DOCTYPE html>
<html><head><meta charset="UTF-8"/>
<style>
* {{ margin:0;padding:0;box-sizing:border-box; }}
body {{ font-family:'Calibri','Arial',sans-serif;font-size:10pt;color:#000;line-height:1.45;padding:0.55in 0.65in; }}
.resume-name {{ text-align:center;font-size:18pt;font-weight:bold;letter-spacing:.04em;margin-bottom:3px; }}
.contact-row {{ text-align:center;font-size:9pt;color:#444;margin-bottom:2px; }}
.links-row {{ text-align:center;font-size:9pt;margin-bottom:10px; }}
.links-row a {{ color:#1155CC;text-decoration:none; }}
.section {{ margin-bottom:7px; }}
.section-header {{ font-size:10pt;font-weight:bold;color:#1F497D;border-bottom:1px solid #1F497D;padding-bottom:1px;margin-bottom:4px;text-transform:uppercase;letter-spacing:.06em; }}
.skill-line {{ margin-bottom:2.5px;font-size:9.5pt; }}
.bullet {{ padding-left:12px;font-size:9.5pt;margin-bottom:1.5px; }}
.edu-row {{ font-size:10pt;font-weight:bold;color:#1F497D;margin-bottom:2px; }}
</style></head><body>
<div class="resume-name">{_esc(name)}</div>
<div class="contact-row">{_esc(contact)}</div>
<div class="links-row">{links_html}</div>
<div class="section">
  <div class="section-header">Professional Summary</div>
  <p>{_esc(bio)}</p>
</div>
<div class="section">
  <div class="section-header">Technical Skills</div>
  {skills_html}
</div>
<div class="section">
  <div class="section-header">Education</div>
  <div class="edu-row">{_esc(edu)}</div>
</div>
</body></html>'''
