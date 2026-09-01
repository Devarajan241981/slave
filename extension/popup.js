// SLAVE Extension — Popup v3  (Supabase-style light theme)

document.addEventListener('DOMContentLoaded', () => {

  const el  = id => document.getElementById(id);
  const esc = s  => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  function show(id) { el(id).style.display = ''; }
  function hide(id) { el(id).style.display = 'none'; }
  function showSetup() { show('screen-setup'); hide('screen-main'); }
  function showMain()  { hide('screen-setup'); show('screen-main'); }

  function bg(type, extra) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage({ type, ...extra }, res => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (res && res.error) return reject(new Error(res.error));
        resolve(res);
      });
    });
  }

  // ── Boot ──────────────────────────────────────────────────────────────────
  async function init() {
    try {
      const data = await bg('GET_SETTINGS');
      if (!data || !data.serverUrl || !data.apiKey) { showSetup(); return; }
      el('inp-url').value = data.serverUrl || '';
      showMain();
      if (data.profile) { renderProfile(data.profile); }
      else              { el('pc-name').textContent = 'Loading…'; }
      // Always refresh profile + stats on open
      loadAll(data.profile != null);
    } catch (e) { showSetup(); }
  }

  async function loadAll(skipProfile = false) {
    const [profilePromise, statsPromise] = [
      skipProfile ? Promise.resolve(null) : bg('GET_PROFILE').catch(() => null),
      bg('GET_STATS').catch(() => null),
    ];
    const [profile, stats] = await Promise.all([profilePromise, statsPromise]);
    if (profile) renderProfile(profile);
    if (stats)   renderStats(stats);
  }

  // ── Connect ───────────────────────────────────────────────────────────────
  el('btn-connect').addEventListener('click', async () => {
    const url = el('inp-url').value.trim();
    const key = el('inp-key').value.trim();
    if (!url) { showError('Enter server URL'); return; }
    if (!key) { showError('Enter API key'); return; }

    el('btn-connect').textContent = 'Connecting…';
    el('btn-connect').disabled = true;
    el('err-msg').style.display = 'none';

    try {
      await bg('SET_SERVER', { url, apiKey: key });
      const profile = await bg('GET_PROFILE');
      el('inp-key').value = '';
      showMain();
      renderProfile(profile);
      loadAll(true);
    } catch (e) {
      el('btn-connect').textContent = 'Connect';
      el('btn-connect').disabled = false;
      let msg = e.message || 'Connection failed';
      if (msg.includes('not_configured'))   msg = 'Settings not saved — try again';
      if (msg.includes('server_error_401')) msg = 'Invalid API key';
      if (msg.includes('server_error_404')) msg = 'Wrong server URL';
      if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) msg = 'Server unreachable — is it running on port 8765?';
      showError(msg);
    }
  });

  function showError(msg) {
    el('err-msg').textContent = msg;
    el('err-msg').style.display = 'block';
    el('btn-connect').textContent = 'Connect';
    el('btn-connect').disabled = false;
  }

  // ── Render profile ─────────────────────────────────────────────────────────
  function renderProfile(p) {
    if (!p) return;
    const full = [p.first_name, p.last_name].filter(Boolean).join(' ') || p.email || 'User';
    const initials = full.split(' ').map(w => w[0]).join('').slice(0, 2).toUpperCase();

    // Avatar — photo or initials
    if (p.profile_photo_url) {
      el('pc-avatar').innerHTML = `<img src="${esc(p.profile_photo_url)}" alt="${esc(initials)}"/>`;
    } else {
      el('pc-avatar').textContent = initials;
    }

    el('pc-name').textContent = full;
    const roleLines = [p.current_title, p.years_experience ? p.years_experience + ' yrs exp' : ''].filter(Boolean);
    el('pc-role').textContent = roleLines.join(' · ');
    el('pc-email').textContent = p.email || '';

    // Chips: location, notice, notice period, top 3 skills
    const chips = [];
    if (p.location) chips.push({ label: p.location.split(',')[0].trim(), cls: '' });
    if (p.notice_period) chips.push({ label: p.notice_period, cls: 'green' });
    (p.skills_primary || []).slice(0, 4).forEach(s => chips.push({ label: s, cls: '' }));
    el('pc-chips').innerHTML = chips.map(c =>
      `<span class="chip ${c.cls}">${esc(c.label)}</span>`
    ).join('');
  }

  // ── Render stats ───────────────────────────────────────────────────────────
  function renderStats(stats) {
    const recent  = stats.recent || [];
    const running = stats.running || false;

    // Agent status badge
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

    // Counts from recent list
    const applied  = recent.filter(a => a.status === 'applied').length;
    const total    = recent.length;
    const rate     = total > 0 ? Math.round(applied / total * 100) : 0;

    el('stat-applied').textContent = applied;
    el('stat-today').textContent   = total;
    el('stat-rate').textContent    = rate > 0 ? rate + '%' : '—';
    if (applied > 0) el('stat-applied').closest('.stat-box').classList.add('active');

    // Recent apps list
    if (recent.length) {
      el('recent-apps').innerHTML = recent.slice(0, 5).map(a => {
        const dotCls = a.status === 'applied' ? 's-applied'
                     : a.status === 'skipped' ? 's-skipped'
                     : a.status === 'failed'  ? 's-failed'
                     : 's-error';
        const score = a.score ? `${Math.round(a.score)}%` : '';
        return `<div class="app-item">
          <div class="status-dot ${dotCls}"></div>
          <div class="app-info">
            <div class="app-role">${esc(a.role || 'Unknown role')}</div>
            <div class="app-co">${esc(a.company || '')} · ${esc(a.status || '')}</div>
          </div>
          ${score ? `<div class="app-score">${score}</div>` : ''}
        </div>`;
      }).join('');
      show('recent-section');
    }
  }

  // ── Fill button ───────────────────────────────────────────────────────────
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
      const msg   = count > 0
        ? `✓ ${count} field${count > 1 ? 's' : ''} filled${count >= 10 ? ' — great coverage!' : '!'}`
        : '⚠ No fillable fields found on this page';
      el('fill-result').textContent = msg;
      el('fill-result').className   = 'fill-result ' + (count > 0 ? 'fill-ok' : 'fill-warn');
      el('fill-result').style.display = 'block';
    } catch (e) {
      el('fill-result').textContent = '✗ ' + (e.message || 'Fill failed');
      el('fill-result').className   = 'fill-result fill-err';
      el('fill-result').style.display = 'block';
    }

    el('btn-fill').innerHTML = '<span>⚡</span><span>Auto-Fill This Page</span>';
    el('btn-fill').disabled = false;
  });

  // ── Tailored Resume ───────────────────────────────────────────────────────
  el('btn-resume').addEventListener('click', async () => {
    el('btn-resume').style.opacity = '.5';
    el('btn-resume').disabled = true;
    const orig = el('btn-resume').innerHTML;
    el('btn-resume').querySelector('.label').textContent = 'Generating…';

    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const [{ result: jdText }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => (document.body?.innerText || '').slice(0, 3500),
      }).catch(() => [{ result: '' }]);

      const data = await bg('GET_SETTINGS');
      const res  = await fetch(`${(data.serverUrl || '').replace(/\/$/, '')}/api/resumes/generate-tailored`, {
        method: 'POST',
        headers: { 'X-API-Key': data.apiKey, 'Content-Type': 'application/json' },
        body: JSON.stringify({ jd_text: jdText || '' }),
      });
      if (!res.ok) throw new Error(`Server ${res.status}`);
      const blob = await res.blob();
      const url  = URL.createObjectURL(blob);
      Object.assign(document.createElement('a'), { href: url, download: 'tailored_resume.pdf' }).click();
      URL.revokeObjectURL(url);
    } catch (e) {
      alert('Resume generation failed: ' + e.message);
    }

    el('btn-resume').innerHTML = orig;
    el('btn-resume').style.opacity = '';
    el('btn-resume').disabled = false;
  });

  // ── Cover Letter ──────────────────────────────────────────────────────────
  el('btn-cover').addEventListener('click', async () => {
    el('btn-cover').style.opacity = '.5';
    el('btn-cover').disabled = true;
    const orig = el('btn-cover').innerHTML;
    el('btn-cover').querySelector('.label').textContent = 'Generating…';

    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const [{ result: jdText }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => (document.body?.innerText || '').slice(0, 2500),
      }).catch(() => [{ result: '' }]);

      const data = await bg('GET_SETTINGS');
      const res  = await fetch(`${(data.serverUrl || '').replace(/\/$/, '')}/api/profile/tailor-cv`, {
        method: 'POST',
        headers: { 'X-API-Key': data.apiKey, 'Content-Type': 'application/json' },
        body: JSON.stringify({ jd_text: jdText || '' }),
      });
      if (!res.ok) throw new Error(`Server ${res.status}`);
      const result = await res.json();
      const text   = result.cover_line || result.tailored_summary || 'No cover letter generated';
      await navigator.clipboard.writeText(text);
      el('btn-cover').querySelector('.label').textContent = '✓ Copied!';
      setTimeout(() => { el('btn-cover').innerHTML = orig; el('btn-cover').disabled = false; el('btn-cover').style.opacity = ''; }, 2000);
      return;
    } catch (e) {
      alert('Cover letter failed: ' + e.message);
    }

    el('btn-cover').innerHTML = orig;
    el('btn-cover').style.opacity = '';
    el('btn-cover').disabled = false;
  });

  // ── Refresh ───────────────────────────────────────────────────────────────
  el('btn-refresh').addEventListener('click', async () => {
    el('btn-refresh').style.opacity = '.5';
    el('btn-refresh').disabled = true;
    await chrome.storage.local.remove(['profile', 'profileTs']);
    await loadAll(false).catch(() => {});
    el('btn-refresh').style.opacity = '';
    el('btn-refresh').disabled = false;
  });

  // ── Open SLAVE dashboard ──────────────────────────────────────────────────
  el('btn-open-slave').addEventListener('click', async () => {
    const data = await bg('GET_SETTINGS');
    if (data?.serverUrl) {
      chrome.tabs.create({ url: data.serverUrl });
    } else {
      showSetup();
    }
  });

  // ── Change server ─────────────────────────────────────────────────────────
  el('btn-change').addEventListener('click', () => {
    el('inp-key').value = '';
    showSetup();
  });

  // ── Start ─────────────────────────────────────────────────────────────────
  init();
});
