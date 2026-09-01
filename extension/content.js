// SLAVE Extension — Content Script v2
// Precise label-based form filler

(function () {
  if (window.__slaveInjected) return;
  window.__slaveInjected = true;

  let _profile = null;

  // ── Floating FILL button ───────────────────────────────────────────────────
  function injectFAB() {
    if (document.getElementById('slave-fab')) return;
    const btn = document.createElement('button');
    btn.id = 'slave-fab';
    btn.innerHTML = '⚡ FILL';
    Object.assign(btn.style, {
      position: 'fixed', bottom: '24px', right: '24px', zIndex: '2147483647',
      padding: '10px 20px', background: '#22C55E',
      color: '#fff', border: 'none', borderRadius: '50px', cursor: 'pointer',
      fontFamily: '-apple-system,BlinkMacSystemFont,Inter,sans-serif',
      fontSize: '13px', fontWeight: '700', letterSpacing: '.02em',
      boxShadow: '0 4px 20px rgba(34,197,94,.45)',
      transition: 'transform .15s, box-shadow .15s, background .15s',
    });
    btn.onmouseover = () => { btn.style.transform = 'scale(1.06)'; btn.style.background = '#16A34A'; };
    btn.onmouseout  = () => { btn.style.transform = ''; btn.style.background = '#22C55E'; };
    btn.onclick = doFill;
    document.body.appendChild(btn);
  }

  function setFABText(txt, color) {
    const b = document.getElementById('slave-fab');
    if (!b) return;
    b.innerHTML = txt;
    if (color) b.style.background = color;
    setTimeout(() => {
      b.innerHTML = '⚡ FILL';
      b.style.background = '#22C55E';
    }, 3000);
  }

  // ── Message listener (popup triggers fill via FILL_NOW) ───────────────────
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === 'FILL_NOW') {
      loadProfileAndFill().then(n => sendResponse({ filled: n })).catch(() => sendResponse({ filled: 0 }));
      return true;
    }
  });

  // ── Main ──────────────────────────────────────────────────────────────────
  async function doFill() {
    setFABText('⏳ Loading…');
    try {
      const n = await loadProfileAndFill();
      setFABText(n > 0 ? `✓ ${n} filled` : '⚠ Nothing found', n > 0 ? '#16A34A' : '#D97706');
    } catch (e) {
      if (e.message === 'not_configured') {
        alert('SLAVE: click the extension icon first and connect with your API key.');
      }
      setFABText('✗ Error', '#DC2626');
    }
  }

  async function loadProfileAndFill() {
    _profile = await new Promise((resolve, reject) => {
      chrome.runtime.sendMessage({ type: 'GET_PROFILE' }, res => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (res && res.error) return reject(new Error(res.error));
        resolve(res);
      });
    });
    const n = await fillPage(_profile);
    if (n > 0) saveFillRecord(n);
    return n;
  }

  function extractPageMeta() {
    const title  = document.title || '';
    const h1     = document.querySelector('h1')?.textContent?.trim() || '';
    const h2     = document.querySelector('h2')?.textContent?.trim() || '';
    const host   = location.hostname.replace(/^www\./, '');
    // Try to pull "Role – Company" or "Company | Role" from the title/h1
    let role    = h1 || h2 || title.split(/[-–|·]/)[0].trim() || 'Unknown Role';
    let company = title.split(/[-–|·]/)[1]?.trim() || host;
    // LinkedIn: title is "Role at Company – LinkedIn"
    const atMatch = title.match(/^(.+?)\s+at\s+(.+?)\s*[–-]/i);
    if (atMatch) { role = atMatch[1].trim(); company = atMatch[2].trim(); }
    return { role: role.slice(0, 80), company: company.slice(0, 60), url: location.href };
  }

  function saveFillRecord(fieldsCount) {
    const { role, company, url } = extractPageMeta();
    chrome.runtime.sendMessage({
      type: 'SAVE_FILL_RECORD',
      record: { role, company, url, fields_count: fieldsCount, filled_at: new Date().toISOString() },
    });
  }

  // ── Fields to SKIP (never fill — wrong data could hurt) ───────────────────
  // DOB and gender are skipped here but handled separately with profile data check
  const SKIP = [
    'pan number', 'pan card', 'pan no', 'aadhar', 'aadhaar', 'passport number',
    'graduation percentage', 'post-graduation percentage', 'post graduation percentage',
    'diploma percentage', 'percentage', 'cgpa', 'gpa', 'marks', '10th', '12th',
    'ssc', 'hsc', 'aggregate',
    'captcha', 'security code', 'otp', 'verification',
    'password', 'confirm password', 'secret',
    'father', 'mother', 'guardian', 'emergency',
    'bank account', 'ifsc', 'account number',
    'reference', 'referee',
  ];

  function shouldSkip(lbl) {
    return SKIP.some(s => lbl.includes(s));
  }

  // ── Precise answer lookup ──────────────────────────────────────────────────
  function getAnswer(lbl, p) {
    if (!lbl || shouldSkip(lbl)) return null;

    const skills = [...(p.skills_primary || []), ...(p.skills_secondary || [])].join(', ');
    const fullName = [p.first_name, p.last_name].filter(Boolean).join(' ');
    const coverText = p.bio ||
      `I am ${fullName}, a ${p.current_title || 'Software Developer'} with ${p.years_experience || '1'} year(s) of experience. ` +
      `Based in ${p.location || 'Bangalore, India'}. ${p.notice_period || 'Immediate'} joiner. ` +
      `Skills: ${(p.skills_primary || []).slice(0, 5).join(', ')}.`;

    // Ordered matchers — first match wins
    const rules = [

      // ── Name ──────────────────────────────────────────────────────────────
      [l => l === 'first name' || l === 'firstname' || l === 'given name' || l === 'first',
        () => p.first_name],
      [l => l === 'last name' || l === 'lastname' || l === 'surname' || l === 'family name' || l === 'last',
        () => p.last_name],
      [l => l.includes('full name') || l === 'name' || l === 'your name' || l === 'candidate name' || l === 'applicant name',
        () => fullName],

      // ── Personal details (DOB, gender — only if set in profile) ────────────
      [l => l.includes('date of birth') || l === 'dob' || l === 'birth date' || l === 'date of birth',
        () => p.date_of_birth || null],
      [l => l === 'nationality' || l.includes('citizenship'),
        () => p.nationality || 'Indian'],
      [l => l.includes('address') && !l.includes('email') && !l.includes('web'),
        () => p.address || ''],
      [l => l.includes('zip') || l.includes('postal code') || l.includes('pin code') || l === 'pincode',
        () => p.pincode || '560001'],

      // ── Contact ───────────────────────────────────────────────────────────
      [l => l.includes('email') && !l.includes('company') && !l.includes('college'),
        () => p.email],
      [l => (l.includes('mobile') || l.includes('phone') || l.includes('contact no') || l.includes('mob no') || l.includes('cell')) && !l.includes('code') && !l.includes('country'),
        () => p.phone],
      [l => l.includes('whatsapp'),
        () => p.whatsapp || p.phone],
      [l => l === 'code' || l === 'isd code' || l === 'country code' || l === 'std code',
        () => '91'],

      // ── Location ──────────────────────────────────────────────────────────
      [l => (l.includes('preferred') && (l.includes('city') || l.includes('location') || l.includes('interview'))) ||
             l === 'preferred city',
        () => (p.location || 'Bangalore, India').split(',')[0].trim()],
      [l => l === 'city' || l === 'current city' || l === 'home city',
        () => (p.location || 'Bangalore').split(',')[0].trim()],
      [l => l === 'location' || l === 'current location' || l === 'preferred location',
        () => p.location || 'Bangalore, India'],
      [l => l === 'country',
        () => 'India'],
      [l => l === 'state' || l === 'state/province',
        () => 'Karnataka'],

      // ── Links ─────────────────────────────────────────────────────────────
      [l => l.includes('linkedin'),
        () => p.linkedin],
      [l => l.includes('github'),
        () => p.github],
      [l => l.includes('portfolio') || (l.includes('website') && !l.includes('company')),
        () => p.portfolio || p.linkedin],

      // ── Salary / CTC ──────────────────────────────────────────────────────
      [l => l.includes('current ctc') || (l.includes('current') && l.includes('salary') && !l.includes('expected')),
        () => p.current_ctc || ''],
      [l => l.includes('expected ctc') || l.includes('desired ctc') || (l.includes('expected') && l.includes('salary')),
        () => p.expected_ctc || ''],
      [l => l.includes('hike') || l.includes('increment'),
        () => '30'],

      // ── Experience ────────────────────────────────────────────────────────
      [l => l.includes('total experience') || l.includes('years of experience') || l.includes('experience in years') || (l.includes('experience') && l.includes('year')),
        () => p.years_raw || (p.years_experience ? p.years_experience.split('-')[0] : '1')],
      [l => l.includes('notice period') || l.includes('joining period') || l === 'notice' || l === 'availability',
        () => p.notice_period || 'Immediate'],
      [l => l.includes('current') && (l.includes('company') || l.includes('employer') || l.includes('organisation') || l.includes('organization')) && !l.includes('email'),
        () => p.current_company || 'Currently seeking opportunities'],
      [l => l.includes('designation') || l.includes('job title') || l.includes('current title') || l.includes('current role'),
        () => p.current_title || ''],

      // ── Education ─────────────────────────────────────────────────────────
      [l => l === 'college' || l === 'university' || l === 'institution' || l === 'school name' || l.includes('college name') || l.includes('university name'),
        () => p.college || ''],
      [l => (l === 'degree' || l === 'qualification' || l === 'highest qualification') && !l.includes('%'),
        () => p.degree || 'Bachelor of Engineering'],
      [l => l.includes('major') || l === 'field of study' || l === 'branch' || l === 'specialization' || l === 'discipline',
        () => p.major || 'Computer Science'],
      [l => l === 'graduation year' || l === 'year of passing' || l === 'passing year' || l.includes('year of graduation') || l === 'batch',
        () => p.graduation_year || ''],

      // ── Skills ────────────────────────────────────────────────────────────
      [l => l === 'skills' || l === 'technical skills' || l === 'key skills' || l === 'skill set',
        () => skills],
      [l => l.includes('primary skill') || l.includes('core skill'),
        () => (p.skills_primary || []).join(', ')],
      [l => l.includes('secondary skill') || l.includes('other skill'),
        () => (p.skills_secondary || []).join(', ')],

      // ── Open-ended questions (template-based, instant) ────────────────────
      // NOTE: Only match GENERIC intro/summary questions here.
      // Specific questions ("tell us about a product you built", "describe a workflow", etc.)
      // must fall through to the LLM path so they get contextual answers.
      [l => l === 'bio' || l === 'summary' || l === 'professional summary',
        () => p.bio || coverText],
      [l => (l.includes('introduce yourself') || l.includes('about yourself') ||
             (l.includes('tell us about') && (l.includes('yourself') || l.includes('your background') || l === 'tell us about you'))) ||
            (l.includes('tell me about') && (l.includes('yourself') || l.includes('your background'))),
        () => p.bio || coverText],
      [l => l.includes('cover letter'),
        () => coverText],
      [l => l.includes('why do you want') || l.includes('why are you interested') || (l.includes('why') && l.includes('join') && l.length < 60),
        () => `I am excited about this opportunity because it aligns perfectly with my expertise in ${(p.skills_primary||[]).slice(0,3).join(', ')}. I am eager to contribute to a dynamic team and grow my skills in a production environment.`],
      [l => l.includes('why should we hire') || l.includes('why hire you') || l.includes('why should i hire') || (l.includes('hire') && l.includes('you') && l.length < 50),
        () => `You should hire me because I bring ${p.years_experience || '0-1'} year(s) of hands-on experience as a ${p.current_title || 'Software Developer'}, with proven expertise in ${(p.skills_primary||[]).slice(0,4).join(', ')}. I have delivered production-grade solutions and am an immediate joiner ready to contribute from day one.`],
      [l => (l.includes('strength') || (l.includes('best') && (l.includes('quality') || l.includes('skill'))) || l.includes('what can you bring')) && l.length < 60,
        () => `My key strengths are ${(p.skills_primary||[]).slice(0,3).join(', ')} — skills I have applied in real-world projects. I bring strong problem-solving ability, attention to detail, and a proactive attitude, and consistently deliver on time.`],
      [l => (l.includes('weakness') || l.includes('area of improvement') || l.includes('areas to improve')) && l.length < 60,
        () => `I continuously work on improving my system design and documentation skills, actively seeking feedback. I also invest time in areas outside my primary stack to become a more well-rounded developer.`],
      [l => (l.includes('5 year') || l.includes('five year') || l.includes('future') || l.includes('long term')) && (l.includes('goal') || l.includes('plan') || l.includes('see yourself')),
        () => `In the next 5 years, I aim to grow into a senior ${p.current_title || 'Software Engineer'} role, deepen my expertise in ${(p.skills_primary||[]).slice(0,2).join(' and ')}, and contribute to architecting scalable systems. I look forward to mentoring junior developers and making a measurable impact on product outcomes.`],
      [l => (l.includes('greatest achievement') || l.includes('proud of') || l.includes('accomplishment')) && l.length < 60,
        () => `One of my proudest achievements was building and delivering ${p.current_company ? 'production-grade systems at ' + p.current_company : 'a full-stack production application'} using ${(p.skills_primary||[]).slice(0,3).join(', ')}. It required cross-functional collaboration and resulted in a reliable, scalable product.`],
      [l => l.includes('motivat') && (l.includes('what motivates') || l.includes('what is your motivation') || l === 'motivation') && l.length < 60,
        () => `I am motivated by solving complex problems and seeing my work make a real impact. Building systems that are both technically sound and user-friendly drives me, along with the opportunity to learn new technologies.`],
      [l => l.includes('team') && (l === 'describe your teamwork' || l === 'how do you work in a team' || (l.includes('work in') && l.includes('team') && l.length < 50)),
        () => `I am a strong team player who communicates proactively and respects diverse perspectives. I have experience collaborating in Agile teams, participating in code reviews, and aligning on delivery timelines.`],
      [l => l === 'describe your experience' || l === 'your background' || l === 'work experience',
        () => `I am a ${p.current_title || 'Software Developer'} with ${p.years_experience || '0-1'} year(s) of experience specializing in ${(p.skills_primary||[]).slice(0,4).join(', ')}. ${p.bio || 'I have built production-ready applications and APIs, and consistently delivered high-quality software.'}`],

      // ── AI/tech-specific question templates ──────────────────────────────
      [l => (l.includes('ai product') || l.includes('ai project') || (l.includes('built') && l.includes('ai')) ||
             (l.includes('tell us about') && (l.includes('product') || l.includes('project') || l.includes('built') || l.includes('client')))) ||
            (l.includes('paying client') || l.includes('individual contribution')),
        () => {
          const aiSkills = (p.skills_primary||[]).filter(s => /ai|llm|openai|langchain|gemini|gpt|ml|agent/i.test(s)).join(', ');
          const techSkills = (p.skills_primary||[]).slice(0,4).join(', ');
          return `During my internship as a ${p.current_title || 'Python Backend Developer'}, I built an autonomous job application agent (SLAVE) — an AI system that scrapes job listings from Greenhouse, Lever, Ashby, LinkedIn, and Naukri, scores them against the candidate profile using skill-matching algorithms, and auto-fills application forms using Playwright browser automation. The system integrates ${aiSkills || 'LLM APIs'} for tailored cover letter generation and per-job resume customization. I designed and implemented the entire pipeline: job scraping, scoring logic, form-filling engine, and the FastAPI backend with a real-time web dashboard. This was an individual project built end-to-end using ${techSkills}.`;
        }],
      [l => (l.includes('ai workflow') || l.includes('workflow') && l.includes('built')) ||
            (l.includes('connected system') || l.includes('multiple steps') || l.includes('integrations') ||
             (l.includes('describe') && (l.includes('workflow') || l.includes('system') || l.includes('pipeline')))),
        () => {
          const techSkills = (p.skills_primary||[]).slice(0,5).join(', ');
          return `I built SLAVE — an end-to-end autonomous job application agent. The workflow: (1) a scraper layer fetches live jobs from Greenhouse/Lever/Ashby company boards and LinkedIn; (2) a scoring engine ranks each job against my skills and experience using keyword matching and penalty rules; (3) jobs above a relevance threshold are passed to a Playwright-based form filler that auto-completes every field — name, contact, education, EEO questions — and uploads my resume; (4) an LLM layer generates a tailored cover letter and per-job resume variant based on the JD; (5) all results are logged to a FastAPI backend with a real-time web dashboard showing applied/skipped/failed counts. Built with ${techSkills}. It runs fully autonomously and has submitted hundreds of applications.`;
        }],
      [l => (l.includes('stay current') || l.includes('keep up') || l.includes('keep updated')) && l.includes('ai'),
        () => `I stay current with AI through a mix of hands-on building and active reading. I follow the Anthropic, OpenAI, and Google DeepMind blogs, track papers on arXiv (especially around LLM agents and RAG), and regularly ship personal AI projects — including an autonomous job application agent using LLM APIs. I also use tools like Claude, GPT-4, and Gemini daily in my workflow. I would rate my overall AI knowledge at 7/10: strong in practical LLM integration, prompt engineering, and building AI pipelines with tools like LangChain, but still growing in foundational ML theory and model training.`],
      [l => (l.includes('ai knowledge') || (l.includes('ai') && l.includes('scale') && (l.includes('rate') || l.includes('1 to 10') || l.includes('1-10')))),
        () => `I would rate my AI knowledge at 7/10. I have hands-on production experience integrating LLMs (OpenAI GPT-4, Gemini, Claude) via APIs, building AI agent pipelines, and working with vector databases and RAG architectures. I follow the field actively — reading Anthropic/OpenAI research updates, experimenting with new models. My gap is in foundational ML theory (backpropagation, training from scratch) which I am actively studying.`],
      [l => l.includes('expected') && l.includes('salary'),
        () => p.expected_ctc || ''],
      [l => l.includes('why are you leaving') || l.includes('why did you leave') || l.includes('reason for leaving'),
        () => `I am looking for a role where I can take on greater responsibility, work with a talented team, and contribute to impactful products. I am excited about growing my career at a company that values innovation and collaboration.`],
      [l => l.includes('how did you hear') || l.includes('referred by') || l.includes('source of application'),
        () => 'Company website / job portal'],
      [l => l.includes('notice period') && l.includes('explain'),
        () => `My notice period is ${p.notice_period || 'Immediate'}. I am available to join as soon as needed.`],

      // ── Work authorization ────────────────────────────────────────────────
      [l => l.includes('relocat'),
        () => 'Yes'],
      [l => l.includes('authoriz') || l.includes('authoris') || l.includes('work permit') || l.includes('eligible to work'),
        () => 'Yes'],
      [l => l.includes('sponsorship'),
        () => 'No'],
    ];

    for (const [test, getValue] of rules) {
      if (test(lbl)) {
        const val = getValue();
        if (val !== undefined && val !== null && val !== '') return val;
      }
    }
    return null;
  }

  // ── Label extraction ───────────────────────────────────────────────────────
  function getLabel(el) {
    // 1. Explicit <label for="id">
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) return lbl.innerText.trim();
    }
    // 2. aria-label / aria-labelledby
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();
    if (el.getAttribute('aria-labelledby')) {
      const ref = document.getElementById(el.getAttribute('aria-labelledby'));
      if (ref) return ref.innerText.trim();
    }
    // 3. Nearest ancestor with a label/legend child
    const wrap = el.closest('[class*="field"],[class*="form-group"],[class*="input-wrap"],[class*="form-item"],[class*="question"],[class*="row"]');
    if (wrap) {
      const lbl = wrap.querySelector('label,legend,span[class*="label"],div[class*="label"]');
      if (lbl && lbl !== el && lbl.innerText.trim()) return lbl.innerText.trim();
    }
    // 4. Preceding sibling label
    let sib = el.previousElementSibling;
    while (sib) {
      if (sib.tagName === 'LABEL' || sib.tagName === 'LEGEND') return sib.innerText.trim();
      sib = sib.previousElementSibling;
    }
    // 5. Placeholder as last resort (but only for strong matches, not loose ones)
    return el.placeholder || el.name || '';
  }

  // ── React/Vue-safe value setter ───────────────────────────────────────────
  function setNativeValue(el, val) {
    const proto = el.tagName === 'TEXTAREA'
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value');
    if (setter && setter.set) setter.set.call(el, val);
    else el.value = val;
    ['input', 'change', 'blur'].forEach(ev =>
      el.dispatchEvent(new Event(ev, { bubbles: true, cancelable: true }))
    );
  }

  // ── Fill selects ───────────────────────────────────────────────────────────
  function fillSelects(p) {
    let count = 0;
    document.querySelectorAll('select').forEach(sel => {
      if (!sel.offsetParent) return;
      if (sel.value && sel.value !== '0' && sel.value !== '') return;
      const lbl = getLabel(sel).toLowerCase().trim();
      if (!lbl || shouldSkip(lbl)) return;
      const opts = Array.from(sel.options).map(o => ({ v: o.value, t: o.text.trim().toLowerCase() }));

      const pick = (...hints) => {
        for (const h of hints) {
          const m = opts.find(o => o.t.includes(h) || o.v.toLowerCase() === h);
          if (m && m.v) { sel.value = m.v; sel.dispatchEvent(new Event('change', { bubbles: true })); count++; return true; }
        }
        return false;
      };

      if (lbl.includes('country') || lbl.includes('nationality'))        pick('india', 'in');
      else if (lbl.includes('state') || lbl.includes('province'))       pick('karnataka');
      else if (lbl.includes('gender') && p.gender) {
        const g = p.gender.toLowerCase();
        pick(g, g === 'male' ? 'm' : g === 'female' ? 'f' : 'other');
      }
      else if (lbl.includes('degree') || lbl.includes('qualification'))  pick('bachelor', 'b.e', 'b.tech', 'be ', 'b.e.', 'undergraduate');
      else if (lbl.includes('major') || lbl.includes('branch') || lbl.includes('discipline')) pick('computer science', 'computer', 'cse', 'it', 'information technology');
      else if (lbl.includes('notice') || lbl.includes('joining'))        pick('immediate', '0', '15 days', 'less than 15');
      else if (lbl.includes('experience') && lbl.includes('year'))       pick('0-1', '0 to 1', '1 year', 'less than 1', 'fresher');
      else if (lbl.includes('current ctc') || lbl.includes('current salary')) {
        const ctc = p.current_ctc || '';
        if (ctc) pick(ctc);
      }
      else if (['gender','race','ethnicity','veteran','disability','hispanic','origin'].some(k => lbl.includes(k))) {
        pick('prefer not', 'decline', 'not to disclose', 'do not wish', 'choose not');
      }
    });
    return count;
  }

  // ── Fill radios ────────────────────────────────────────────────────────────
  function fillRadios() {
    let count = 0;
    const groups = {};
    document.querySelectorAll('input[type="radio"]').forEach(r => {
      if (!groups[r.name]) groups[r.name] = [];
      groups[r.name].push(r);
    });
    Object.values(groups).forEach(radios => {
      if (radios.some(r => r.checked)) return;
      const lbl = getLabel(radios[0]).toLowerCase();
      const getLblFor = r => (document.querySelector(`label[for="${CSS.escape(r.id)}"]`)?.innerText || r.value).toLowerCase().trim();

      // Gender radios — use profile value if set
      if (lbl.includes('gender') && _profile && _profile.gender) {
        const g = _profile.gender.toLowerCase();
        const gPick = radios.find(r => getLblFor(r).startsWith(g));
        if (gPick) { gPick.click(); count++; return; }
      }

      const eeo = ['veteran','disability','race','ethnicity','identify','sexual','orientation'].some(k => lbl.includes(k));
      let pick = null;
      if (eeo) {
        pick = radios.find(r => { const t = getLblFor(r); return t.includes('no') || t.includes('decline') || t.includes('prefer not'); });
      } else {
        pick = radios.find(r => { const t = getLblFor(r); return t === 'yes' || t.includes('yes'); });
      }
      if (!pick) pick = radios[0];
      if (pick) { pick.click(); count++; }
    });
    return count;
  }

  // ── Profile photo upload ──────────────────────────────────────────────────
  async function uploadProfilePhoto(p) {
    if (!p.profile_photo_url) return 0;
    const photoInputs = Array.from(document.querySelectorAll('input[type="file"]')).filter(el => {
      if (!el.offsetParent) return false;
      const accept = (el.accept || "").toLowerCase();
      const name   = (el.name  || "").toLowerCase();
      const id     = (el.id    || "").toLowerCase();
      const lbl    = getLabel(el).toLowerCase();
      return [accept, name, id, lbl].some(t =>
        t.includes('photo') || t.includes('picture') || t.includes('image') || t.includes('avatar') || t.includes('profile')
      );
    });
    if (!photoInputs.length) return 0;

    try {
      const resp = await fetch(p.profile_photo_url);
      if (!resp.ok) return 0;
      const blob = await resp.blob();
      const ext  = blob.type.split('/')[1] || 'jpg';
      const file = new File([blob], `profile.${ext}`, { type: blob.type });
      const dt   = new DataTransfer();
      dt.items.add(file);
      let count = 0;
      photoInputs.forEach(el => {
        try { el.files = dt.files; el.dispatchEvent(new Event('change', { bubbles: true })); count++; } catch (_) {}
      });
      return count;
    } catch (_) { return 0; }
  }

  // ── Resume file upload ────────────────────────────────────────────────────
  async function uploadResumeToInputs() {
    const fileInputs = Array.from(document.querySelectorAll('input[type="file"]')).filter(el => {
      if (!el.offsetParent) return false;
      const accept = (el.accept || "").toLowerCase();
      const name   = (el.name  || "").toLowerCase();
      const id     = (el.id    || "").toLowerCase();
      const lbl    = getLabel(el).toLowerCase();
      const isPhoto = [accept, name, id, lbl].some(t =>
        t.includes('photo') || t.includes('picture') || t.includes('avatar')
      );
      if (isPhoto) return false; // handled by uploadProfilePhoto
      return [accept, name, id, lbl].some(t =>
        t.includes('resume') || t.includes(' cv') || t === 'cv' ||
        t.includes('pdf') || t.includes('upload') || t.includes('attachment')
      );
    });
    if (!fileInputs.length) return 0;

    // Get JD text from page for tailoring
    const jdText = (document.body.innerText || "").slice(0, 3000);

    let resumeData;
    try {
      resumeData = await new Promise((resolve, reject) => {
        chrome.runtime.sendMessage({ type: 'GET_RESUME_BYTES', jd_text: jdText }, res => {
          if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
          if (res && res.error) return reject(new Error(res.error));
          resolve(res);
        });
      });
    } catch (e) {
      return 0;
    }

    const bytes = new Uint8Array(resumeData.bytes);
    const blob  = new Blob([bytes], { type: 'application/pdf' });
    const file  = new File([blob], resumeData.filename, { type: 'application/pdf' });
    const dt    = new DataTransfer();
    dt.items.add(file);

    let count = 0;
    fileInputs.forEach(el => {
      try {
        el.files = dt.files;
        ['change','input'].forEach(ev => el.dispatchEvent(new Event(ev, { bubbles: true })));
        count++;
      } catch (_) {}
    });
    return count;
  }

  // ── Main fill ──────────────────────────────────────────────────────────────
  // ── LLM question answerer ─────────────────────────────────────────────────
  // Patterns that are "open-ended questions" worth sending to the server LLM
  const QUESTION_PATTERNS = [
    'why should', 'why hire', 'why do you want', 'why are you',
    'tell us', 'tell me', 'describe yourself', 'describe your',
    'introduce', 'about yourself', 'cover letter', 'motivation',
    'strength', 'weakness', 'achievement', '5 year', 'five year',
    'goal', 'contribute', 'passion', 'fit for', 'suitable for',
    'what makes you', 'what can you', 'how do you', 'how would you',
    'experience with', 'background in', 'why did you', 'reason for',
    'what is your', 'any additional', 'anything else', 'further information',
    'comment', 'message to', 'note to', 'additional note',
  ];

  function isOpenEnded(lbl) {
    return QUESTION_PATTERNS.some(p => lbl.includes(p));
  }

  async function fillOpenEndedWithLLM(unfilledTextareas, p) {
    if (!unfilledTextareas.length) return 0;
    let count = 0;
    const jdText = (document.body.innerText || '').slice(0, 2000);

    // Get settings for server call
    const settings = await new Promise(resolve => {
      chrome.runtime.sendMessage({ type: 'GET_SETTINGS' }, res => resolve(res || {}));
    });
    const { serverUrl, apiKey } = settings;
    if (!serverUrl || !apiKey) return 0;

    for (const el of unfilledTextareas) {
      if (!el.offsetParent || el.readOnly || el.disabled) continue;
      if (el.value && el.value.trim()) continue;
      const rawLabel = getLabel(el);
      if (!rawLabel || rawLabel.length < 5) continue;
      const lbl = rawLabel.toLowerCase().trim();
      if (!isOpenEnded(lbl)) continue;

      try {
        const res = await fetch(`${serverUrl.replace(/\/$/, '')}/api/profile/answer-question`, {
          method: 'POST',
          headers: { 'X-API-Key': apiKey, 'Content-Type': 'application/json' },
          body: JSON.stringify({ question: rawLabel, jd_text: jdText }),
        });
        if (res.ok) {
          const data = await res.json();
          if (data.answer) {
            setNativeValue(el, data.answer);
            count++;
          }
        }
      } catch (_) {
        // Server call failed — use template already applied in getAnswer
      }
    }
    return count;
  }

  // ── Main fill ──────────────────────────────────────────────────────────────
  async function fillPage(p) {
    if (!p) return 0;
    let count = 0;
    const unfilledTextareas = [];

    // Text / textarea / email / tel / url / number inputs
    const inputs = document.querySelectorAll(
      'input[type="text"],input[type="email"],input[type="tel"],input[type="url"],input[type="number"],input:not([type]),textarea'
    );
    inputs.forEach(el => {
      if (!el.offsetParent) return;
      if (el.readOnly || el.disabled) return;
      if (el.value && el.value.trim()) return;
      const rawLabel = getLabel(el);
      if (!rawLabel) return;
      const lbl = rawLabel.toLowerCase().trim()
        .replace(/\s*\(.*?\)\s*/g, ' ')
        .replace(/\s*\*\s*/g, ' ')
        .replace(/\s+/g, ' ').trim();
      const answer = getAnswer(lbl, p);
      if (answer) {
        setNativeValue(el, String(answer));
        count++;
      } else if (el.tagName === 'TEXTAREA' || el.rows > 1) {
        // Save unfilled textareas for LLM second pass
        unfilledTextareas.push(el);
      }
    });

    count += fillSelects(p);
    count += fillRadios();
    count += await uploadProfilePhoto(p);
    count += await uploadResumeToInputs();

    // Second pass: LLM answers for open-ended questions not matched by templates
    count += await fillOpenEndedWithLLM(unfilledTextareas, p);

    return count;
  }

  // ── Init ───────────────────────────────────────────────────────────────────
  function init() {
    const url = window.location.href.toLowerCase();
    const hasForm = document.querySelector('form, input[type="email"], input[name*="email"], input[name*="phone"]');
    const isJobPage = ['apply','application','jobs','careers','greenhouse','lever','ashby',
      'linkedin','naukri','internshala','wellfound','indeed','infosys','tcs','wipro',
      'accenture','cognizant','capgemini','deloitte','amazon','google','microsoft'].some(s => url.includes(s));
    if (hasForm && isJobPage) injectFAB();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  // Re-check on SPA navigation
  let lastUrl = location.href;
  new MutationObserver(() => {
    if (location.href !== lastUrl) { lastUrl = location.href; setTimeout(init, 1200); }
  }).observe(document.body, { childList: true, subtree: true });

})();
