// SLAVE Extension — Side Panel v3

document.addEventListener('DOMContentLoaded', () => {

  const el  = id => document.getElementById(id);
  const esc = s  => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  // ── Tab switching ──────────────────────────────────────────────────────────
  const tabs = ['fill', 'profile', 'resume', 'cover', 'history', 'settings'];
  let activeTab = 'fill';

  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  function switchTab(name) {
    activeTab = name;
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    tabs.forEach(t => {
      const s = el('tab-' + t);
      if (s) s.classList.toggle('active', t === name);
    });
    if (name === 'history') loadHistory();
    if (name === 'profile') renderProfileTab();
    if (name === 'settings') loadSettingsTab();
  }

  // ── Message helper ─────────────────────────────────────────────────────────
  function bg(type, extra) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage({ type, ...extra }, res => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (res && res.error) return reject(new Error(res.error));
        resolve(res);
      });
    });
  }

  async function apiCall(path, method = 'GET', body = null) {
    const data = await chrome.storage.local.get(['serverUrl', 'apiKey']);
    const { serverUrl, apiKey } = data;
    if (!serverUrl || !apiKey) throw new Error('not_configured');
    const opts = { method, headers: { 'X-API-Key': apiKey, 'Content-Type': 'application/json' } };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(`${serverUrl.replace(/\/$/, '')}${path}`, opts);
    if (!res.ok) throw new Error(`server_${res.status}`);
    return res;
  }

  // ── Boot ──────────────────────────────────────────────────────────────────
  let _profile = null;
  let _stats   = null;

  async function init() {
    try {
      const data = await bg('GET_SETTINGS');
      if (!data?.serverUrl || !data?.apiKey) {
        // Show settings tab
        el('fill-not-connected').style.display = '';
        el('fill-connected').style.display = 'none';
        return;
      }
      el('fill-not-connected').style.display = 'none';
      el('fill-connected').style.display = '';
      el('cur-url').textContent = data.serverUrl;

      // Load profile + stats in parallel
      const [profile, stats] = await Promise.all([
        bg('GET_PROFILE').catch(() => data.profile || null),
        bg('GET_STATS').catch(() => null),
      ]);
      if (profile) {
        _profile = profile;
        renderMiniProfile(profile);
        el('cur-model').textContent = profile.llm_provider || 'template';
      }
      if (stats) {
        _stats = stats;
        renderStats(stats);
      }
      el('cur-status').textContent = '✓ Connected';
    } catch (e) {
      el('fill-not-connected').style.display = '';
      el('fill-connected').style.display = 'none';
    }
  }

  // ── Mini profile (fill tab) ───────────────────────────────────────────────
  function renderMiniProfile(p) {
    const full = [p.first_name, p.last_name].filter(Boolean).join(' ') || p.email || 'User';
    const initials = full.split(' ').map(w => w[0]).join('').slice(0, 2).toUpperCase();

    if (p.profile_photo_url) {
      el('mini-avatar').innerHTML = `<img src="${esc(p.profile_photo_url)}" alt="${esc(initials)}"/>`;
    } else {
      el('mini-avatar').textContent = initials;
    }
    el('mini-name').textContent = full;
    const role = [p.current_title, p.years_experience ? p.years_experience + ' yrs' : ''].filter(Boolean).join(' · ');
    el('mini-role').textContent = role;

    const chips = [];
    if (p.location) chips.push({ label: p.location.split(',')[0].trim(), cls: '' });
    if (p.notice_period) chips.push({ label: p.notice_period, cls: 'green' });
    (p.skills_primary || []).slice(0, 3).forEach(s => chips.push({ label: s, cls: 'blue' }));
    el('mini-chips').innerHTML = chips.map(c => `<span class="chip ${c.cls}">${esc(c.label)}</span>`).join('');
  }

  // ── Stats ─────────────────────────────────────────────────────────────────
  function renderStats(stats) {
    const recent  = stats.recent || [];
    const running = stats.running || false;

    const badge = el('agent-badge');
    const dot   = el('agent-dot');
    const text  = el('agent-status-text');
    if (running) {
      badge.className = 'agent-badge';
      dot.className   = 'agent-dot pulse';
      text.textContent = 'Running';
    } else {
      badge.className = 'agent-badge idle';
      dot.className   = 'agent-dot';
      text.textContent = 'Idle';
    }

    const applied = recent.filter(a => a.status === 'applied').length;
    const total   = recent.length;
    const rate    = total > 0 ? Math.round(applied / total * 100) : 0;
    el('stat-applied').textContent = applied;
    el('stat-today').textContent   = total;
    el('stat-rate').textContent    = rate > 0 ? rate + '%' : '—';
    if (applied > 0) el('sb-applied').classList.add('active');

    if (recent.length) {
      el('fill-recent-apps').innerHTML = recent.slice(0, 5).map(a => buildAppItem(a)).join('');
    }
  }

  function buildAppItem(a) {
    const dotCls = a.status === 'applied' ? 's-applied'
                 : a.status === 'skipped' ? 's-skipped'
                 : a.status === 'failed'  ? 's-failed' : 's-error';
    const score = a.score ? `<div class="app-score">${Math.round(a.score)}%</div>` : '';
    return `<div class="app-item">
      <div class="status-dot ${dotCls}"></div>
      <div class="app-info">
        <div class="app-role">${esc(a.role || 'Unknown role')}</div>
        <div class="app-co">${esc(a.company || '')} · ${esc(a.status || '')}</div>
      </div>
      ${score}
    </div>`;
  }

  // ── FILL button ────────────────────────────────────────────────────────────
  el('btn-fill').addEventListener('click', async () => {
    el('btn-fill').innerHTML = '<span>⏳</span><span>Filling…</span>';
    el('btn-fill').disabled = true;
    el('fill-result').style.display = 'none';
    el('fill-result').className = 'fill-result';

    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['content.js'] }).catch(() => {});
      const result = await new Promise((resolve, reject) => {
        chrome.tabs.sendMessage(tab.id, { type: 'FILL_NOW' }, res => {
          if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
          resolve(res);
        });
      });
      const count = result?.filled ?? 0;
      const msg = count > 0
        ? `✓ ${count} field${count > 1 ? 's' : ''} filled${count >= 10 ? ' — great coverage!' : '!'}`
        : '⚠ No fillable fields found on this page';
      el('fill-result').textContent = msg;
      el('fill-result').className = 'fill-result ' + (count > 0 ? 'fill-ok' : 'fill-warn');
      el('fill-result').style.display = 'block';
    } catch (e) {
      el('fill-result').textContent = '✗ ' + (e.message || 'Fill failed');
      el('fill-result').className = 'fill-result fill-err';
      el('fill-result').style.display = 'block';
    }

    el('btn-fill').innerHTML = '<span>⚡</span><span>Auto-Fill This Page</span>';
    el('btn-fill').disabled = false;
  });

  // ── Quick: Tailored Resume ─────────────────────────────────────────────────
  async function doGenerateResume(resultEl) {
    resultEl.style.display = 'none';
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const [{ result: jdText }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => (document.body?.innerText || '').slice(0, 3500),
      }).catch(() => [{ result: '' }]);

      const data = await chrome.storage.local.get(['serverUrl', 'apiKey']);
      const res = await fetch(`${(data.serverUrl || '').replace(/\/$/, '')}/api/resumes/generate-tailored`, {
        method: 'POST',
        headers: { 'X-API-Key': data.apiKey, 'Content-Type': 'application/json' },
        body: JSON.stringify({ jd_text: jdText || '' }),
      });
      if (!res.ok) throw new Error(`Server ${res.status}`);
      const blob = await res.blob();
      const url  = URL.createObjectURL(blob);
      Object.assign(document.createElement('a'), { href: url, download: 'tailored_resume.pdf' }).click();
      URL.revokeObjectURL(url);
      resultEl.textContent = '✓ Resume downloaded!';
      resultEl.className   = 'fill-result fill-ok';
      resultEl.style.display = 'block';
    } catch (e) {
      resultEl.textContent = '✗ ' + (e.message || 'Failed');
      resultEl.className   = 'fill-result fill-err';
      resultEl.style.display = 'block';
    }
  }

  el('quick-resume').addEventListener('click', async () => {
    el('quick-resume').disabled = true;
    el('quick-resume').querySelector('.sub').textContent = 'Generating…';
    await doGenerateResume(el('fill-result'));
    el('quick-resume').disabled = false;
    el('quick-resume').querySelector('.sub').textContent = 'Download JD-matched';
  });

  el('btn-gen-resume').addEventListener('click', async () => {
    el('btn-gen-resume').innerHTML = '<span>⏳</span><span>Generating…</span>';
    el('btn-gen-resume').disabled = true;
    await doGenerateResume(el('resume-result'));
    el('btn-gen-resume').innerHTML = '<span>📥</span><span>Generate &amp; Download</span>';
    el('btn-gen-resume').disabled = false;
  });

  // ── Quick: Cover letter ───────────────────────────────────────────────────
  let _lastCoverText = '';
  async function doGenerateCover(resultEl, previewEl) {
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const [{ result: jdText }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => (document.body?.innerText || '').slice(0, 2500),
      }).catch(() => [{ result: '' }]);

      const data = await chrome.storage.local.get(['serverUrl', 'apiKey']);
      const res = await fetch(`${(data.serverUrl || '').replace(/\/$/, '')}/api/profile/tailor-cv`, {
        method: 'POST',
        headers: { 'X-API-Key': data.apiKey, 'Content-Type': 'application/json' },
        body: JSON.stringify({ jd_text: jdText || '' }),
      });
      if (!res.ok) throw new Error(`Server ${res.status}`);
      const result = await res.json();
      const text = result.cover_line || result.tailored_summary || '';
      _lastCoverText = text;
      if (previewEl) previewEl.textContent = text || 'No content returned.';
      await navigator.clipboard.writeText(text);
      if (resultEl) {
        resultEl.textContent = '✓ Copied to clipboard!';
        resultEl.className = 'fill-result fill-ok';
        resultEl.style.display = 'block';
      }
      if (el('btn-copy-cover')) el('btn-copy-cover').style.display = '';
      return text;
    } catch (e) {
      if (resultEl) {
        resultEl.textContent = '✗ ' + (e.message || 'Failed');
        resultEl.className = 'fill-result fill-err';
        resultEl.style.display = 'block';
      }
    }
  }

  el('quick-cover').addEventListener('click', async () => {
    el('quick-cover').disabled = true;
    el('quick-cover').querySelector('.sub').textContent = 'Generating…';
    await doGenerateCover(el('fill-result'), null);
    el('quick-cover').disabled = false;
    el('quick-cover').querySelector('.sub').textContent = 'Copy to clipboard';
  });

  el('btn-gen-cover').addEventListener('click', async () => {
    el('btn-gen-cover').innerHTML = '<span>⏳</span><span>Generating…</span>';
    el('btn-gen-cover').disabled = true;
    await doGenerateCover(el('cover-result'), el('cover-preview'));
    el('btn-gen-cover').innerHTML = '<span>✍️</span><span>Generate from this JD</span>';
    el('btn-gen-cover').disabled = false;
  });

  el('btn-copy-cover').addEventListener('click', async () => {
    if (_lastCoverText) {
      await navigator.clipboard.writeText(_lastCoverText).catch(() => {});
      el('btn-copy-cover').textContent = '✓ Copied!';
      setTimeout(() => { el('btn-copy-cover').textContent = '📋 Copy to Clipboard'; }, 1500);
    }
  });

  // ── Answer open-ended questions ───────────────────────────────────────────
  const QA_QUESTIONS = [
    'Why should we hire you?',
    'Tell us about yourself',
    'What are your strengths?',
    'Where do you see yourself in 5 years?',
    'Why do you want to work here?',
    'What is your greatest achievement?',
    'Why are you leaving your current job?',
  ];

  el('btn-answer-qa').addEventListener('click', async () => {
    el('btn-answer-qa').innerHTML = '<span>⏳</span><span>Generating Answers…</span>';
    el('btn-answer-qa').disabled = true;
    el('qa-list').innerHTML = '';

    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const [{ result: jdText }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => (document.body?.innerText || '').slice(0, 2000),
      }).catch(() => [{ result: '' }]);

      const data = await chrome.storage.local.get(['serverUrl', 'apiKey']);
      const base = (data.serverUrl || '').replace(/\/$/, '');

      const answers = await Promise.all(QA_QUESTIONS.map(async q => {
        try {
          const res = await fetch(`${base}/api/profile/answer-question`, {
            method: 'POST',
            headers: { 'X-API-Key': data.apiKey, 'Content-Type': 'application/json' },
            body: JSON.stringify({ question: q, jd_text: jdText }),
          });
          const json = await res.json();
          return { q, a: json.answer || '' };
        } catch (_) {
          return { q, a: '' };
        }
      }));

      el('qa-list').innerHTML = answers.filter(x => x.a).map((item, i) => `
        <div class="qa-item">
          <div class="qa-q">${esc(item.q)}</div>
          <div class="qa-a" id="qa-a-${i}">${esc(item.a)}</div>
          <button class="qa-copy" onclick="navigator.clipboard.writeText(document.getElementById('qa-a-${i}').textContent);this.textContent='✓ Copied!';setTimeout(()=>this.textContent='📋 Copy',1200)">📋 Copy</button>
        </div>
      `).join('');
    } catch (e) {
      el('qa-list').innerHTML = `<div class="fill-result fill-err" style="display:block">✗ ${esc(e.message)}</div>`;
    }

    el('btn-answer-qa').innerHTML = '<span>💬</span><span>Generate Answers</span>';
    el('btn-answer-qa').disabled = false;
  });

  el('quick-qa').addEventListener('click', () => {
    switchTab('cover');
    setTimeout(() => el('btn-answer-qa').click(), 100);
  });

  // ── Refresh profile ────────────────────────────────────────────────────────
  el('quick-refresh').addEventListener('click', async () => {
    el('quick-refresh').disabled = true;
    el('quick-refresh').querySelector('.sub').textContent = 'Refreshing…';
    await chrome.storage.local.remove(['profile', 'profileTs']);
    await init().catch(() => {});
    el('quick-refresh').disabled = false;
    el('quick-refresh').querySelector('.sub').textContent = 'Reload from server';
  });

  // ── Profile tab ────────────────────────────────────────────────────────────
  function renderProfileTab() {
    if (!_profile) {
      el('profile-loading').style.display = '';
      el('profile-content').style.display = 'none';
      return;
    }
    const p = _profile;
    el('profile-loading').style.display = 'none';
    el('profile-content').style.display = '';

    const full = [p.first_name, p.last_name].filter(Boolean).join(' ') || p.email || 'User';
    const initials = full.split(' ').map(w => w[0]).join('').slice(0, 2).toUpperCase();

    if (p.profile_photo_url) {
      el('prof-avatar').innerHTML = `<img src="${esc(p.profile_photo_url)}" alt="${esc(initials)}"/>`;
    } else {
      el('prof-avatar').textContent = initials;
    }
    el('prof-name').textContent = full;
    el('prof-role').textContent = [p.current_title, p.current_company].filter(Boolean).join(' @ ');

    const chips2 = [];
    if (p.location) chips2.push({ label: '📍 ' + p.location.split(',')[0], cls: '' });
    if (p.notice_period) chips2.push({ label: '⏱ ' + p.notice_period, cls: 'green' });
    el('prof-chips').innerHTML = chips2.map(c => `<span class="chip ${c.cls}">${esc(c.label)}</span>`).join('');

    const meta = [
      { l: 'Email',       v: p.email },
      { l: 'Phone',       v: p.phone },
      { l: 'Experience',  v: p.years_experience ? p.years_experience + ' yrs' : '' },
      { l: 'CTC (Current)', v: p.current_ctc },
      { l: 'Expected CTC',  v: p.expected_ctc },
      { l: 'DOB',           v: p.date_of_birth },
      { l: 'Gender',        v: p.gender },
      { l: 'Nationality',   v: p.nationality },
    ].filter(m => m.v);

    el('prof-meta').innerHTML = meta.map(m => `
      <div class="meta-item">
        <div class="meta-lbl">${esc(m.l)}</div>
        <div class="meta-val">${esc(m.v)}</div>
      </div>`).join('');

    const sp = p.skills_primary || [];
    const ss = p.skills_secondary || [];
    el('prof-skills-primary').innerHTML = sp.map(s => `<span class="chip blue">${esc(s)}</span>`).join('');
    el('prof-skills-secondary').innerHTML = ss.map(s => `<span class="chip">${esc(s)}</span>`).join('');

    let eduHtml = '';
    if (p.education_institution || p.degree || p.graduation_year) {
      eduHtml += `<div class="card-title" style="margin-bottom:8px">Education</div>`;
      eduHtml += `<div class="meta-grid">`;
      if (p.education_institution) eduHtml += `<div class="meta-item"><div class="meta-lbl">College</div><div class="meta-val">${esc(p.education_institution)}</div></div>`;
      if (p.degree) eduHtml += `<div class="meta-item"><div class="meta-lbl">Degree</div><div class="meta-val">${esc(p.degree)}</div></div>`;
      if (p.major) eduHtml += `<div class="meta-item"><div class="meta-lbl">Major</div><div class="meta-val">${esc(p.major)}</div></div>`;
      if (p.graduation_year) eduHtml += `<div class="meta-item"><div class="meta-lbl">Graduation</div><div class="meta-val">${esc(p.graduation_year)}</div></div>`;
      eduHtml += `</div>`;
    }
    el('prof-edu-card').innerHTML = eduHtml || '<div class="card-title">Education</div><div class="card-sub" style="margin-top:4px">No education data in profile.</div>';
  }

  // ── History tab ────────────────────────────────────────────────────────────
  let _allFills = [];
  let _histDateFilt = 'all';

  async function loadHistory() {
    el('history-list').innerHTML = '<div class="empty"><div class="empty-icon">⏳</div><div class="empty-text">Loading…</div></div>';
    _allFills = await bg('GET_FILL_HISTORY').catch(() => []);
    updateHistStats();
    filterHistory();
  }

  function updateHistStats() {
    const now = new Date();
    const todayStr = now.toDateString();
    const weekAgo  = new Date(now - 7 * 86400000);
    const todayCount = _allFills.filter(f => new Date(f.filled_at).toDateString() === todayStr).length;
    const weekCount  = _allFills.filter(f => new Date(f.filled_at) >= weekAgo).length;
    el('h-stat-total').textContent = _allFills.length;
    el('h-stat-today').textContent = todayCount;
    el('h-stat-week').textContent  = weekCount;
  }

  function setHistDate(chip, val) {
    document.querySelectorAll('.h-chip').forEach(c => c.classList.remove('active'));
    chip.classList.add('active');
    _histDateFilt = val;
    filterHistory();
  }
  // expose to inline onclick
  window.setHistDate = setHistDate;

  function filterHistory() {
    const q = (el('hist-search')?.value || '').toLowerCase().trim();
    const now = new Date();
    const todayStr = now.toDateString();
    const weekAgo  = new Date(now - 7 * 86400000);
    const monthAgo = new Date(now - 30 * 86400000);

    let items = _allFills;

    // Date filter
    if (_histDateFilt === 'today')
      items = items.filter(f => new Date(f.filled_at).toDateString() === todayStr);
    else if (_histDateFilt === 'week')
      items = items.filter(f => new Date(f.filled_at) >= weekAgo);
    else if (_histDateFilt === 'month')
      items = items.filter(f => new Date(f.filled_at) >= monthAgo);

    // Search filter
    if (q) items = items.filter(f =>
      (f.company || '').toLowerCase().includes(q) ||
      (f.role    || '').toLowerCase().includes(q)
    );

    if (!items.length) {
      el('history-list').innerHTML = `<div class="empty">
        <div class="empty-icon">🔍</div>
        <div class="empty-text">${_allFills.length ? 'No fills match your filter.' : 'No fills yet.<br>Use ⚡ Fill on job pages!'}</div>
      </div>`;
      return;
    }

    el('history-list').innerHTML = items.map(f => buildHistItem(f)).join('');
  }
  // expose for inline oninput
  window.filterHistory = filterHistory;

  function buildHistItem(f) {
    const dt = f.filled_at ? new Date(f.filled_at) : null;
    const dateStr = dt ? fmtRelTime(dt) : '';
    const fields  = f.fields_count ? `<span class="hist-fields">${f.fields_count} fields</span>` : '';
    const link    = f.url ? `<a href="${esc(f.url)}" target="_blank" style="font-size:10px;color:#22C55E;text-decoration:none">↗ Open</a>` : '';
    return `<div class="hist-item">
      <div class="hist-bullet"></div>
      <div class="hist-info">
        <div class="hist-role">${esc(f.role || 'Unknown role')}</div>
        <div class="hist-co">${esc(f.company || '—')}</div>
        <div class="hist-meta">
          ${fields}
          <span class="hist-tag">${esc(dateStr)}</span>
          ${link}
        </div>
      </div>
    </div>`;
  }

  function fmtRelTime(dt) {
    const diff = Date.now() - dt.getTime();
    const m = Math.floor(diff / 60000);
    if (m < 1)  return 'just now';
    if (m < 60) return `${m}m ago`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}h ago`;
    const d = Math.floor(h / 24);
    if (d < 7)  return `${d}d ago`;
    return dt.toLocaleDateString();
  }

  el('btn-clear-hist').addEventListener('click', async () => {
    if (!confirm('Clear all extension fill history? This cannot be undone.')) return;
    await bg('CLEAR_FILL_HISTORY');
    _allFills = [];
    updateHistStats();
    filterHistory();
  });

  el('btn-open-slave-hist').addEventListener('click', openSlave);
  el('btn-open-slave-resume').addEventListener('click', openSlave);
  el('btn-open-slave-settings').addEventListener('click', openSlave);

  async function openSlave() {
    const data = await chrome.storage.local.get(['serverUrl']);
    if (data?.serverUrl) chrome.tabs.create({ url: data.serverUrl });
  }

  // ── Default resume download ────────────────────────────────────────────────
  el('btn-dl-default').addEventListener('click', async () => {
    el('btn-dl-default').textContent = 'Downloading…';
    el('btn-dl-default').disabled = true;
    try {
      const data = await chrome.storage.local.get(['serverUrl', 'apiKey']);
      const res = await fetch(`${(data.serverUrl || '').replace(/\/$/, '')}/api/resumes/download-default`, {
        headers: { 'X-API-Key': data.apiKey }
      });
      if (!res.ok) throw new Error(`Server ${res.status}`);
      const blob = await res.blob();
      const url  = URL.createObjectURL(blob);
      Object.assign(document.createElement('a'), { href: url, download: 'resume.pdf' }).click();
      URL.revokeObjectURL(url);
    } catch (e) {
      el('resume-result').textContent = '✗ ' + (e.message || 'Download failed');
      el('resume-result').className = 'fill-result fill-err';
      el('resume-result').style.display = 'block';
    }
    el('btn-dl-default').textContent = 'Download Original';
    el('btn-dl-default').disabled = false;
  });

  // ── Settings tab ──────────────────────────────────────────────────────────
  async function loadSettingsTab() {
    const data = await chrome.storage.local.get(['serverUrl', 'apiKey']);
    if (data.serverUrl) {
      el('s-url').value = data.serverUrl;
      el('cur-url').textContent = data.serverUrl;
    }
    if (_profile) {
      el('cur-model').textContent = _profile.llm_provider || 'template';
      el('cur-status').textContent = '✓ Connected';
    }
  }

  el('btn-save-settings').addEventListener('click', async () => {
    const url = el('s-url').value.trim();
    const key = el('s-key').value.trim();
    if (!url) { showSettingErr('Enter server URL'); return; }
    if (!key) { showSettingErr('Enter API key'); return; }

    el('btn-save-settings').innerHTML = '<span>⏳</span><span>Connecting…</span>';
    el('btn-save-settings').disabled = true;
    el('s-err').style.display = 'none';
    el('s-ok').style.display = 'none';

    try {
      await bg('SET_SERVER', { url, apiKey: key });
      const profile = await bg('GET_PROFILE');
      _profile = profile;
      el('s-key').value = '';
      el('cur-url').textContent = url;
      el('cur-status').textContent = '✓ Connected';
      el('s-ok').textContent = '✓ Connected! Profile loaded.';
      el('s-ok').style.display = 'block';
      renderMiniProfile(profile);
      el('fill-not-connected').style.display = 'none';
      el('fill-connected').style.display = '';

      // Load stats
      const stats = await bg('GET_STATS').catch(() => null);
      if (stats) { _stats = stats; renderStats(stats); }
    } catch (e) {
      let msg = e.message || 'Connection failed';
      if (msg.includes('not_configured'))   msg = 'Settings not saved — try again';
      if (msg.includes('server_error_401')) msg = 'Invalid API key';
      if (msg.includes('server_error_404')) msg = 'Wrong server URL';
      if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) msg = 'Server unreachable — is it running?';
      showSettingErr(msg);
    }

    el('btn-save-settings').innerHTML = '<span>🔗</span><span>Connect</span>';
    el('btn-save-settings').disabled = false;
  });

  function showSettingErr(msg) {
    el('s-err').textContent = msg;
    el('s-err').style.display = 'block';
  }

  // ── Start ─────────────────────────────────────────────────────────────────
  init();
});
