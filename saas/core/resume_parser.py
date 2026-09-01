"""
Extract structured profile fields from resume PDF text.
Regex handles the basics; OpenAI (if key provided) does the deep extraction.
"""
import re
import json
from pathlib import Path


def extract_pdf_text(file_path: str) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(file_path) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception:
        return ""


# Tech keywords to scan for skills
_TECH = [
    "Python","JavaScript","TypeScript","Java","Go","Golang","Rust","C++","C#","PHP","Ruby","Swift","Kotlin",
    "React","Next.js","Vue","Angular","Svelte","Node.js","Express","FastAPI","Django","Flask","Spring",
    "PostgreSQL","MySQL","MongoDB","Redis","Elasticsearch","Cassandra","SQLite","DynamoDB",
    "Docker","Kubernetes","AWS","GCP","Azure","Terraform","Ansible","Linux","Nginx",
    "Git","REST","GraphQL","gRPC","WebSockets","Kafka","RabbitMQ","Celery",
    "TensorFlow","PyTorch","Hugging Face","scikit-learn","Pandas","NumPy","OpenCV",
    "HTML","CSS","Tailwind","Bootstrap","Figma","Playwright","Selenium","Jest","pytest",
    "CI/CD","Jenkins","GitHub Actions","Airflow","Spark","Hadoop","dbt",
]

_DEGREE_MAP = [
    (r"B\.?E\.?\b|Bachelor\s+of\s+Engineering", "Bachelor of Engineering"),
    (r"B\.?Tech\.?\b|Bachelor\s+of\s+Technology", "Bachelor of Technology"),
    (r"B\.?Sc\.?\b|Bachelor\s+of\s+Science", "Bachelor of Science"),
    (r"B\.?A\.?\b|Bachelor\s+of\s+Arts", "Bachelor of Arts"),
    (r"M\.?Tech\.?\b|Master\s+of\s+Technology", "Master of Technology"),
    (r"M\.?Sc\.?\b|Master\s+of\s+Science", "Master of Science"),
    (r"\bMBA\b", "MBA"),
    (r"Ph\.?D\.?\b|Doctor\s+of\s+Philosophy", "PhD"),
]

_NOTICE_MAP = [
    (r"immediately\s+available|immediate\s+joiner|serving\s+notice", "Immediate"),
    (r"15\s*days?\s+notice", "15 days"),
    (r"1\s*month\s+notice|30\s*days?\s+notice", "1 month"),
    (r"2\s*months?\s+notice|60\s*days?\s+notice", "2 months"),
    (r"3\s*months?\s+notice|90\s*days?\s+notice", "3 months"),
]


def _regex_parse(text: str) -> dict:
    out = {}
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    # ── Name: first non-empty line that looks like a person's name ─────────
    for line in lines[:5]:
        # Name line: 2-5 words, all letters/spaces, no numbers/symbols
        words = line.split()
        if 2 <= len(words) <= 5 and all(re.match(r"^[A-Za-z\.'\-]+$", w) for w in words):
            parts = line.split()
            out["first_name"] = parts[0].title()
            out["last_name"] = " ".join(parts[1:]).title() if len(parts) > 1 else ""
            break

    # ── Email ───────────────────────────────────────────────────────────────
    emails = re.findall(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text)
    if emails:
        out["email"] = emails[0]

    # ── Phone ───────────────────────────────────────────────────────────────
    phones = re.findall(
        r"(?:\+91[\s\-]?)?[6-9]\d{9}|(?:\+\d{1,3}[\s\-]?)?(?:\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4})",
        text,
    )
    if phones:
        out["phone"] = re.sub(r"[\s\-]", "", phones[0])

    # ── LinkedIn URL ────────────────────────────────────────────────────────
    li = re.findall(r"linkedin\.com/in/[\w\-]+", text, re.I)
    if li:
        out["linkedin"] = "https://" + li[0].rstrip("/")

    # ── GitHub URL ──────────────────────────────────────────────────────────
    gh = re.findall(r"github\.com/[\w\-]+", text, re.I)
    if gh:
        out["github"] = "https://" + gh[0].rstrip("/")

    # ── Portfolio (any https URL that isn't linkedin/github) ────────────────
    urls = re.findall(r"https?://(?!(?:www\.)?(?:linkedin|github))[^\s,;)>]+", text, re.I)
    if urls:
        out["portfolio"] = urls[0].rstrip("/.,;)")

    # ── Location ────────────────────────────────────────────────────────────
    loc_m = re.search(
        r"\b(Bangalore|Bengaluru|Mumbai|Delhi|Hyderabad|Chennai|Pune|Kolkata|Noida|Gurgaon|Kochi|Ahmedabad|Remote)\b",
        text, re.I
    )
    if loc_m:
        out["location"] = loc_m.group(1).title() + ", India"

    # ── Degree ──────────────────────────────────────────────────────────────
    for pat, name in _DEGREE_MAP:
        if re.search(pat, text, re.I):
            out["degree"] = name
            break

    # ── College / University ────────────────────────────────────────────────
    # Match institution name on its own line or after EDUCATION keyword
    college_patterns = [
        r"(?:EDUCATION[\s\S]{0,200}?\n)([A-Z][A-Za-z0-9\s\.,'&\-]+(?:College|University|Institute|School|Academy|Tech)[A-Za-z\s]*)",
        r"^([A-Z][A-Za-z0-9\s\.,'&\-]+(?:College|University|Institute|School|Academy|Tech)[A-Za-z\s]*)$",
    ]
    for cpat in college_patterns:
        college_m = re.search(cpat, text, re.M)
        if college_m:
            college = college_m.group(1).strip().split("\n")[0].strip().rstrip(".,")
            if 5 < len(college) < 100:
                out["college"] = college
                break

    # ── Major / Branch ──────────────────────────────────────────────────────
    major_m = re.search(
        r"(?:B\.?E\.?|B\.?Tech\.?|M\.?Tech\.?|B\.?Sc\.?)[\s,\.]+(?:in\s+)?([A-Za-z\s&]+?)(?:\n|\.|,|\(|$)",
        text, re.I
    )
    if major_m:
        major = major_m.group(1).strip()
        if 3 < len(major) < 60:
            out["major"] = major.title()
    elif re.search(r"computer\s+science|cse\b|cs\b", text, re.I):
        out["major"] = "Computer Science"
    elif re.search(r"information\s+technology|it\b", text, re.I):
        out["major"] = "Information Technology"

    # ── Graduation year ─────────────────────────────────────────────────────
    years = re.findall(r"\b(20\d{2})\b", text)
    if years:
        out["graduation_year"] = max(years)

    # ── Notice period ───────────────────────────────────────────────────────
    for pat, val in _NOTICE_MAP:
        if re.search(pat, text, re.I):
            out["notice_period"] = val
            break

    # ── Current title ───────────────────────────────────────────────────────
    TITLE_KW = r"(?:Developer|Engineer|Designer|Analyst|Lead|Manager|Intern|Architect|Consultant|Specialist|Executive)"
    title_patterns = [
        # Non-greedy so it stops at the first TITLE_KW word, not the last
        r"(?:as\s+(?:a\s+)?|role\s*:\s*|position\s*:\s*)([A-Z][A-Za-z\s/\-]*?" + TITLE_KW + r")\b",
        r"^([A-Z][A-Za-z\s/\-]*?" + TITLE_KW + r")\s*[\|\·\-—]",
        r"\n([A-Z][A-Za-z\s/\-]*?" + TITLE_KW + r")\s*\|",
    ]
    for tpat in title_patterns:
        m = re.search(tpat, text, re.M)
        if m:
            title = m.group(1).strip().split("\n")[0].strip()
            # Strip trailing "and ..." or " &..." artifacts
            title = re.sub(r'\s+(?:and|&)\s+.*$', '', title, flags=re.I).strip()
            if 3 < len(title) < 80:
                out["current_title"] = title
                break

    # ── Bio / Summary ───────────────────────────────────────────────────────
    summary_m = re.search(
        r"(?:PROFESSIONAL\s+SUMMARY|SUMMARY|OBJECTIVE|PROFILE|ABOUT\s+ME)[:\s]*\n+([\s\S]{50,600}?)(?=\n[A-Z]{3,}|\n\n[A-Z]|$)",
        text, re.I
    )
    if summary_m:
        bio = re.sub(r"\s+", " ", summary_m.group(1)).strip()
        out["bio"] = bio[:500]

    # ── Skills ──────────────────────────────────────────────────────────────
    found = [s for s in _TECH if re.search(r"\b" + re.escape(s) + r"\b", text, re.I)]
    if found:
        out["skills_primary"] = found[:10]
        if len(found) > 10:
            out["skills_secondary"] = found[10:20]

    # ── Certifications ──────────────────────────────────────────────────────
    # Strategy 1: grab all bullet lines in the CERTIFICATIONS section
    cert_section_m = re.search(
        r'CERTIFICATIONS?[\s:]*\n([\s\S]+?)(?:\n[A-Z][A-Z\s]{2,}|\Z)',
        text, re.I
    )
    if cert_section_m:
        cert_lines = [
            re.sub(r'^[•\-–*]\s*', '', l).strip()
            for l in cert_section_m.group(1).split('\n')
            if l.strip() and not l.strip().startswith('#')
        ]
        out["certifications"] = [l for l in cert_lines if 4 < len(l) < 120][:6]
    else:
        # Strategy 2: find lines containing known issuers
        CERT_ISSUERS = (
            r"AWS|GCP|Azure|Google|Meta|Coursera|Udemy|HackerRank|Oracle|Cisco"
            r"|CompTIA|Walmart|Simplilearn|Microsoft|Infosys|NASSCOM|NPTEL|edX|LinkedIn|IBM"
        )
        cert_m = re.findall(
            r"[•\-–]?\s*([^\n•\-]+?(?:" + CERT_ISSUERS + r")[^\n•\-]{0,50})",
            text, re.I
        )
        if cert_m:
            out["certifications"] = [
                c.strip().rstrip(".,;") for c in cert_m
                if 5 < len(c.strip()) < 120
            ][:5]

    # ── Years of experience ─────────────────────────────────────────────────
    yoe_m = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp)", text, re.I)
    if yoe_m:
        y = float(yoe_m.group(1))
        if y < 1:
            out["years_experience"] = "0-1"
        elif y < 2:
            out["years_experience"] = "1-2"
        elif y < 4:
            out["years_experience"] = "2-4"
        elif y < 6:
            out["years_experience"] = "4-6"
        else:
            out["years_experience"] = "6+"
    elif re.search(r"fresher|recent\s+grad|entry.level|0\s*month|internship", text, re.I):
        out["years_experience"] = "0-1"

    return out


def _openai_parse(text: str, api_key: str) -> dict:
    import urllib.request

    prompt = (
        "Extract the following fields from this resume. Return ONLY valid JSON with these exact keys "
        "(omit a key if the info isn't clearly stated):\n"
        "first_name, last_name, phone, location (city + country), current_title (most recent job title), "
        "years_experience (string like '0-1','1-2','2-4','4-6','6+'), current_ctc (string, LPA if Indian), "
        "bio (2-3 sentence professional summary written in first person), "
        "degree, major (field of study), college (institution name), graduation_year (string), "
        "skills_primary (list of ≤10 core technical skills), "
        "skills_secondary (list of ≤10 supporting skills), "
        "certifications (list), linkedin (full URL), github (full URL), "
        "notice_period (one of: Immediate, 15 days, 1 month, 2 months, 3 months)\n\n"
        f"Resume:\n{text[:4000]}\n\nReturn only JSON."
    )

    payload = json.dumps({
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }).encode()

    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())

    return json.loads(data["choices"][0]["message"]["content"])


def _split_two_col(line: str) -> list:
    """Split a merged two-column PDF line into two parts at the date boundary."""
    m = re.search(
        r'(\d{4}\s*[–\-]\s*(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+)?\d{4})\s+([A-Z])',
        line
    )
    if m and m.start() > 5:
        return [line[:m.end(1)].strip(), line[m.end(1):].strip()]
    return [line]


def extract_pdf_links(file_path: str) -> list:
    """
    Extract all hyperlinks from PDF with the text they cover.
    Returns list of {text, uri, top} dicts sorted by vertical position.
    Skips mailto: and Google Maps links.
    """
    try:
        import pdfplumber
        raw = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                words = page.extract_words()
                for a in (page.hyperlinks or []):
                    uri = a.get('uri', '') or ''
                    if not uri or uri.startswith('mailto:') or 'maps.google' in uri:
                        continue
                    ax0, atop, ax1, abot = a['x0'], a['top'], a['x1'], a['bottom']
                    covered = ' '.join(
                        w['text'] for w in words
                        if w['x0'] < ax1 and w['x1'] > ax0
                        and w['top'] < abot and w['bottom'] > atop
                    ).strip()
                    raw.append({'text': covered, 'uri': uri, 'top': a.get('doctop', atop)})
        raw.sort(key=lambda x: x['top'])
        return raw
    except Exception:
        return []


def _is_github_profile(uri: str) -> bool:
    """True if URI is a GitHub profile page (not a repo)."""
    path = re.sub(r'^https?://(?:www\.)?github\.com/', '', uri).rstrip('/')
    return bool(path) and '/' not in path


def _categorize_links(raw_links: list) -> dict:
    """
    Categorize raw hyperlinks into named buckets.
    Returns: {linkedin, github, portfolio, company_urls, project_link_map,
              cert_urls, achievement_url_map, pub_urls}
    """
    out = {
        'linkedin': '', 'github': '', 'portfolio': '',
        'company_urls': {},        # {name_lower: url}
        'project_link_map': {},    # {domain_text: url}
        'cert_urls': [],           # drive URLs in order of "Link" appearance
        'achievement_url_map': {}, # {text_lower: url}
        'pub_urls': [],
    }
    github_repos = []
    view_links   = []

    for item in raw_links:
        t = item['text'].lower().strip()
        u = item['uri']

        # ── LinkedIn ─────────────────────────────────────────────────────────
        if 'linkedin.com/in/' in u or t == 'linkedin':
            out['linkedin'] = u; continue

        # ── GitHub: profile vs repo ───────────────────────────────────────────
        if t == 'github' and 'github.com/' in u:
            if _is_github_profile(u):
                out['github'] = u
            else:
                github_repos.append(u)
            continue

        # ── Portfolio / github.io ─────────────────────────────────────────────
        if t == 'portfolio' or 'github.io' in u:
            out['portfolio'] = u; continue

        # ── Publication ───────────────────────────────────────────────────────
        if t in ('view paper', 'pdf') or 'ijfmr' in u or ('journal' in u.lower() and 'drive' not in u):
            out['pub_urls'].append(u); continue

        # ── Cert Drive links (text is literally "Link") ───────────────────────
        if t == 'link' and 'drive.google' in u:
            out['cert_urls'].append(u); continue

        # ── Achievement Drive links (text is achievement name, not "Link") ────
        if 'drive.google' in u and t and t != 'link':
            out['achievement_url_map'][t] = u; continue

        # ── Project live/view link ────────────────────────────────────────────
        if t == 'view':
            view_links.append(u); continue

        # ── Company URL: multi-word proper noun pointing to a website ─────────
        if len(t.split()) >= 2 and u and 'github' not in u and 'drive' not in u:
            out['company_urls'][t] = u; continue

        # ── Project domain (text is the domain itself, e.g. stacksense.in) ────
        if re.search(r'\.(com|in|io|org|net|app)', u):
            out['project_link_map'][t] = u

    out['project_link_map']['_github_repos'] = github_repos
    out['project_link_map']['_view_links']   = view_links
    return out


def parse_resume_sections(text: str, file_path: str = '') -> dict:
    """
    Parse full resume text into structured sections.
    Returns a dict with: summary, skills_lines, experience, projects,
    education_lines, certifications_lines, achievements_lines, publications_lines
    """
    HEADERS = [
        'PROFESSIONAL SUMMARY','SUMMARY','OBJECTIVE','PROFILE',
        'TECHNICAL SKILLS','SKILLS','CORE SKILLS',
        'INDUSTRY EXPERIENCE','WORK EXPERIENCE','PROFESSIONAL EXPERIENCE','EXPERIENCE',
        'PROJECTS','PROJECT',
        'EDUCATION',
        'CERTIFICATIONS ACHIEVEMENTS','CERTIFICATIONS','CERTIFICATION',
        'ACHIEVEMENTS','ACHIEVEMENT','AWARDS',
        'PUBLICATIONS','PUBLICATION',
        'EXTRA-CURRICULAR','EXTRA CURRICULAR',
    ]
    lines = text.split('\n')
    # Find section boundaries
    boundaries = []
    for i, line in enumerate(lines):
        upper = line.strip().upper()
        if upper in HEADERS:
            boundaries.append((i, upper))
    # Slice into sections
    raw = {}
    for idx, (ln, hdr) in enumerate(boundaries):
        end = boundaries[idx+1][0] if idx+1 < len(boundaries) else len(lines)
        raw[hdr] = [l.strip() for l in lines[ln+1:end] if l.strip()]

    def get(*keys):
        for k in keys:
            if k in raw:
                return raw[k]
        return []

    result = {}

    # Summary
    summ = get('PROFESSIONAL SUMMARY','SUMMARY','OBJECTIVE','PROFILE')
    result['summary'] = ' '.join(summ)

    # Skills: split lines that merge multiple categories with " · Category:"
    raw_skill_lines = get('TECHNICAL SKILLS','SKILLS','CORE SKILLS')
    skill_lines = []
    for line in raw_skill_lines:
        parts = re.split(r'\s+·\s+(?=[A-Z][a-zA-Z&]+:)', line)
        skill_lines.extend(parts)
    result['skills_lines'] = skill_lines

    # Experience
    exp_lines = get('INDUSTRY EXPERIENCE','WORK EXPERIENCE','PROFESSIONAL EXPERIENCE','EXPERIENCE')
    result['experience'] = _parse_exp_entries(exp_lines)

    # Projects
    result['projects'] = _parse_project_entries(get('PROJECTS','PROJECT'))

    # Education: split two-column merged lines
    edu_raw = get('EDUCATION')
    edu_lines = []
    for line in edu_raw:
        edu_lines.extend(_split_two_col(line))

    # Re-pair: separate institution lines (have years) from degree lines (no years),
    # split any merged degree line, then interleave inst+degree pairs.
    date_pat = re.compile(r'\d{4}')
    inst_lines = [l for l in edu_lines if date_pat.search(l)]
    deg_lines  = [l for l in edu_lines if not date_pat.search(l)]
    if len(deg_lines) == 1 and len(inst_lines) >= 2:
        dl = deg_lines[0]
        m = re.search(r'(?<=\s)([A-Z]{2,5}\.?\s*[–\-])', dl[3:])
        if m:
            sp = m.start() + 3
            deg_lines = [dl[:sp].strip(), dl[sp:].strip()]
    if len(inst_lines) == len(deg_lines) and inst_lines:
        edu_lines = []
        for inst, deg in zip(inst_lines, deg_lines):
            edu_lines.append(inst)
            edu_lines.append(deg)

    result['education_lines'] = edu_lines

    # Certifications + Achievements (PDF merges them with "•" separator per row)
    combined = get('CERTIFICATIONS ACHIEVEMENTS')
    if combined:
        certs, achievs = [], []
        for line in combined:
            if '•' in line:
                left, right = line.split('•', 1)
                c = re.sub(r'\s+(Link|View)\s*$', '', left, flags=re.I).strip()
                a = right.strip()
                if c: certs.append(c)
                if a: achievs.append(a)
            else:
                c = re.sub(r'\s+(Link|View)\s*$', '', line, flags=re.I).strip()
                if c: certs.append(c)
        result['certifications_lines'] = certs
        result['achievements_lines'] = achievs
    else:
        result['certifications_lines'] = get('CERTIFICATIONS','CERTIFICATION')
        result['achievements_lines'] = [l.lstrip('•').strip() for l in get('ACHIEVEMENTS','ACHIEVEMENT','AWARDS')]

    # Publications: clean up View/Link placeholders and merge trailing year lines
    pub_raw = get('PUBLICATIONS','PUBLICATION')
    pub_result = []
    for line in pub_raw:
        if re.match(r'^\d{4}$', line.strip()) and pub_result:
            pub_result[-1] = pub_result[-1] + ', ' + line.strip()
        else:
            clean = re.sub(r',?\s*View\s+Paper\s*', '', line, flags=re.I).strip()
            clean = re.sub(r',?\s*View\s*$', '', clean, flags=re.I).strip()
            clean = re.sub(r',?\s*Link\s*$', '', clean, flags=re.I).strip()
            if clean:
                pub_result.append(clean)
    result['publications_lines'] = pub_result

    # ── Enrich with PDF hyperlinks ───────────────────────────────────────────
    cl = _categorize_links(extract_pdf_links(file_path)) if file_path else {
        'linkedin':'','github':'','portfolio':'','company_urls':{},
        'project_link_map':{},'cert_urls':[],'achievement_url_map':{},'pub_urls':[]
    }

    # Contact links from PDF
    result['contact_links'] = {
        'linkedin': cl['linkedin'],
        'github':   cl['github'],
        'portfolio': cl['portfolio'],
    }

    # Resolve project links: replace generic labels with actual URLs
    github_q = list(cl['project_link_map'].get('_github_repos', []))
    view_q   = list(cl['project_link_map'].get('_view_links', []))
    g_idx = v_idx = 0
    for proj in result['projects']:
        lk = (proj.get('link') or '').strip().lower()
        if lk == 'github' and g_idx < len(github_q):
            proj['link'] = github_q[g_idx]; g_idx += 1
        elif lk == 'view' and v_idx < len(view_q):
            proj['link'] = view_q[v_idx]; v_idx += 1
        elif lk and '.' in lk:
            # Domain text — check if we have a richer URL in project_link_map
            mapped = cl['project_link_map'].get(lk)
            if mapped:
                proj['link'] = mapped

    # Cert links (in order of "Link" appearances)
    result['certifications_urls'] = cl['cert_urls']

    # Achievement links (substring match: link text may be a subset of achievement text)
    def _match_achiev_url(achiev_text: str, url_map: dict) -> str:
        al = achiev_text.lower()
        for k, v in url_map.items():
            if k in al or al in k:
                return v
        return ''
    result['achievements_urls'] = [
        _match_achiev_url(a, cl['achievement_url_map'])
        for a in result['achievements_lines']
    ]

    # Publication URL
    result['publications_urls'] = cl['pub_urls']

    # Company links in experience
    for exp in result['experience']:
        h = exp.get('header', '')
        mid = h.find(' · ')
        if mid > -1:
            rest = h[mid+3:]
            co_m = re.match(r'^(.+?)\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4})', rest)
            if co_m:
                co_raw = co_m.group(1).replace('|','').strip()
                co_lw  = co_raw.lower()
                for ck, cv in cl['company_urls'].items():
                    if ck in co_lw or co_lw in ck:
                        exp['company_url'] = cv
                        break

    return result


def _parse_exp_entries(lines):
    entries, cur = [], None
    DATE_RE = re.compile(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|20\d\d|Present|Current)\b', re.I)
    for line in lines:
        # Role line: contains "·" or has a date pattern near end
        is_header = ('·' in line or ('|' in line and DATE_RE.search(line)))
        if is_header and len(line) > 20:
            if cur:
                entries.append(cur)
            # Split title/company from date/location
            cur = {'header': line, 'bullets': []}
        elif cur:
            bullet = line.lstrip('•-–').strip()
            if bullet:
                cur['bullets'].append(bullet)
    if cur:
        entries.append(cur)
    return entries


def _parse_project_entries(lines):
    entries, cur = [], None
    LINK_RE = re.compile(
        r'((?:https?://)?[\w\-]+\.(?:com|in|io|org|net)[^\s]*|GitHub|View\s+Paper|View|Link)\s*$',
        re.I
    )
    for line in lines:
        # Project header: has parentheses with tech OR a domain/GitHub/View/Link at end
        is_header = (
            ('(' in line and ')' in line) or
            LINK_RE.search(line)
        )
        if is_header and len(line) > 10:
            if cur:
                entries.append(cur)
            link_m = LINK_RE.search(line)
            link = link_m.group(1).strip() if link_m else ''
            header = line[:link_m.start()].strip() if link_m else line
            cur = {'header': header, 'link': link, 'bullets': []}
        elif cur:
            bullet = line.lstrip('•-–').strip()
            if bullet:
                cur['bullets'].append(bullet)
    if cur:
        entries.append(cur)
    return entries


def parse_resume(file_path: str, openai_key: str = "") -> dict:
    """Return dict of extracted profile fields. Never raises — returns {} on total failure."""
    try:
        text = extract_pdf_text(file_path)
        if not text.strip():
            return {"_error": "Could not read text from PDF"}

        base = _regex_parse(text)

        # Enrich with PDF hyperlinks — catches email, linkedin, github, portfolio
        # that are hyperlinks rather than plain text in the PDF
        try:
            raw_links = extract_pdf_links(file_path)
            cl = _categorize_links(raw_links)
            if cl.get("linkedin") and not base.get("linkedin"):
                base["linkedin"] = cl["linkedin"]
            if cl.get("github") and not base.get("github"):
                base["github"] = cl["github"]
            if cl.get("portfolio") and not base.get("portfolio"):
                base["portfolio"] = cl["portfolio"]
            # email from mailto links
            if not base.get("email"):
                for item in raw_links:
                    uri = item.get("uri", "")
                    if uri.startswith("mailto:"):
                        base["email"] = uri[7:].strip()
                        break
        except Exception:
            pass

        if openai_key:
            try:
                ai = _openai_parse(text, openai_key)
                # AI result takes priority; regex fills in anything AI missed
                merged = {**base, **{k: v for k, v in ai.items() if v not in (None, "", [], {})}}
                return merged
            except Exception as e:
                base["_ai_error"] = str(e)
                return base

        return base
    except Exception as e:
        return {"_error": str(e)}
