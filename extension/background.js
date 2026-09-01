// SLAVE Extension — Background Service Worker

// Open side panel when toolbar icon is clicked
chrome.runtime.onInstalled.addListener(() => {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "GET_PROFILE") {
    getProfile().then(sendResponse).catch(e => sendResponse({ error: e.message }));
    return true;
  }
  if (msg.type === "SET_SERVER") {
    chrome.storage.local.set({ serverUrl: msg.url, apiKey: msg.apiKey }, () => sendResponse({ ok: true }));
    return true;
  }
  if (msg.type === "GET_SETTINGS") {
    chrome.storage.local.get(["serverUrl", "apiKey", "profile", "profileTs"], data => sendResponse(data));
    return true;
  }
  if (msg.type === "GET_RESUME_BYTES") {
    getResumeBytes(msg.jd_text || "").then(sendResponse).catch(e => sendResponse({ error: e.message }));
    return true;
  }
  if (msg.type === "GET_STATS") {
    getStats().then(sendResponse).catch(e => sendResponse({ error: e.message }));
    return true;
  }
  if (msg.type === "SAVE_FILL_RECORD") {
    saveFillRecord(msg.record).then(() => sendResponse({ ok: true })).catch(() => sendResponse({ ok: false }));
    return true;
  }
  if (msg.type === "GET_FILL_HISTORY") {
    getFillHistory().then(sendResponse).catch(() => sendResponse([]));
    return true;
  }
  if (msg.type === "CLEAR_FILL_HISTORY") {
    chrome.storage.local.set({ fill_history: [] }, () => sendResponse({ ok: true }));
    return true;
  }
});

async function saveFillRecord(record) {
  const data = await chrome.storage.local.get(["fill_history"]);
  const history = data.fill_history || [];
  history.unshift({ ...record, id: Date.now() }); // most recent first
  if (history.length > 1000) history.length = 1000;
  await chrome.storage.local.set({ fill_history: history });
}

async function getFillHistory() {
  const data = await chrome.storage.local.get(["fill_history"]);
  return data.fill_history || [];
}

async function getProfile() {
  const data = await chrome.storage.local.get(["serverUrl", "apiKey", "profile", "profileTs"]);
  const { serverUrl, apiKey, profile, profileTs } = data;

  if (!serverUrl || !apiKey) throw new Error("not_configured");

  const now = Date.now();
  if (profile && profileTs && (now - profileTs) < 5 * 60 * 1000) {
    return profile;
  }

  const res = await fetch(`${serverUrl.replace(/\/$/, "")}/api/profile`, {
    headers: { "X-API-Key": apiKey }
  });
  if (!res.ok) throw new Error(`server_error_${res.status}`);
  const fresh = await res.json();
  await chrome.storage.local.set({ profile: fresh, profileTs: now });
  return fresh;
}

async function getResumeBytes(jdText) {
  const data = await chrome.storage.local.get(["serverUrl", "apiKey"]);
  const { serverUrl, apiKey } = data;
  if (!serverUrl || !apiKey) throw new Error("not_configured");

  const base = serverUrl.replace(/\/$/, "");
  // Try tailored resume if JD text provided, else fall back to default
  if (jdText && jdText.length > 50) {
    try {
      const res = await fetch(`${base}/api/resumes/generate-tailored`, {
        method: "POST",
        headers: { "X-API-Key": apiKey, "Content-Type": "application/json" },
        body: JSON.stringify({ jd_text: jdText }),
      });
      if (res.ok) {
        const ab = await res.arrayBuffer();
        return { bytes: Array.from(new Uint8Array(ab)), filename: "tailored_resume.pdf" };
      }
    } catch (_) {}
  }
  // Fallback: download default resume
  const res = await fetch(`${base}/api/resumes/download-default`, {
    headers: { "X-API-Key": apiKey }
  });
  if (!res.ok) throw new Error(`no_resume_${res.status}`);
  const ab = await res.arrayBuffer();
  const cd = res.headers.get("Content-Disposition") || "";
  const fn = (cd.match(/filename="([^"]+)"/) || [])[1] || "resume.pdf";
  return { bytes: Array.from(new Uint8Array(ab)), filename: fn };
}

async function getStats() {
  const data = await chrome.storage.local.get(["serverUrl", "apiKey"]);
  const { serverUrl, apiKey } = data;
  if (!serverUrl || !apiKey) throw new Error("not_configured");
  const base = serverUrl.replace(/\/$/, "");
  const [statusRes, appsRes] = await Promise.all([
    fetch(`${base}/api/agent/status`, { headers: { "X-API-Key": apiKey } }),
    fetch(`${base}/api/applications?limit=5`, { headers: { "X-API-Key": apiKey } }),
  ]);
  const status = statusRes.ok ? await statusRes.json() : {};
  const apps   = appsRes.ok  ? await appsRes.json()   : [];
  return { running: status.running || false, recent: Array.isArray(apps) ? apps.slice(0, 5) : [] };
}
