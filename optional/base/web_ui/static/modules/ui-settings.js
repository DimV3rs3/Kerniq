/* settings */
function markSettingsDirty() {
  if (settingsHydrating || document.body.classList.contains('run-locked')) return;
  settingsDirty = true;
  const save = document.getElementById('btn-settings-save');
  const cancel = document.getElementById('btn-settings-cancel');
  if (!save || !cancel) return;
  save.disabled = false; cancel.disabled = false;
  save.className = 'save-active';
  cancel.className = 'cancel-active';
}
function syncSettingLocks() {
  const streaming = document.getElementById('s-chat-streaming');
  const reasoning = document.getElementById('s-chat-reasoning');
  const streamOn = !streaming || streaming.checked;
  const runLocked = document.body.classList.contains('run-locked');
  if (reasoning) {
    const line = reasoning.closest('.check-line');
    if (!streamOn) {
      reasoning.checked = false;
      reasoning.disabled = true;
      if (line) line.classList.add('locked');
    } else if (!runLocked) {
      reasoning.disabled = false;
      if (line) line.classList.remove('locked');
    }
  }
  streamingEnabled = streamOn;
  if (typeof resetTps === 'function') resetTps(!streamOn);
  const modeAutoEl = document.getElementById('s-mode-auto');
  const autoAct = document.getElementById('s-auto-act');
  const autoOn = !!(modeAutoEl && modeAutoEl.checked);
  modeAuto = modeAutoEl ? autoOn : modeAuto;
  if (autoAct) {
    const line = autoAct.closest('.check-line');
    if (autoOn) {
      autoAct.checked = true;
      autoAct.disabled = true;
      if (line) line.classList.add('locked');
    } else if (!runLocked) {
      autoAct.disabled = false;
      if (line) line.classList.remove('locked');
    }
  }
  const debugEl = document.getElementById('s-chat-debug');
  const approve = document.getElementById('s-auto-approve');
  if (approve) {
    const allOpt = approve.querySelector('option[value="all"]');
    const devOn = !!(debugEl && debugEl.checked);
    if (allOpt) {
      allOpt.hidden = !devOn;
      allOpt.disabled = !devOn;
    }
    if (!devOn && approve.value === 'all') approve.value = 'high';
  }
  if (typeof applyModeSwitch === 'function') applyModeSwitch();
  if (typeof syncPrivilegeFields === 'function') syncPrivilegeFields();
  syncModelWindows();
}
function syncModelWindows() {
  const model = document.getElementById('s-model');
  const ctx = document.getElementById('s-api-context');
  const max = document.getElementById('s-api-max-tokens');
  if (!ctx || !max) return;
  const autoModel = !model || !String(model.value || '').trim();
  ctx.disabled = autoModel;
  if (autoModel) ctx.value = '';
  const raw = String(ctx.value || '').trim();
  const autoCtx = !raw;
  max.disabled = autoCtx;
  if (autoCtx) {
    max.value = '';
    return;
  }
  const n = Number(raw);
  if (n > 0) {
    max.max = String(n);
    if (max.value && Number(max.value) > n) max.value = String(n);
  }
}
function bindSettingsDirty() {
  const root = document.getElementById('view-settings');
  if (!root || root.dataset.dirtyDelegated) return;
  root.dataset.dirtyDelegated = '1';
  const onEdit = (ev) => {
    if (ev.target && ev.target.closest && ev.target.closest('#tab-interface')) return;   // local prefs, not part of Save
    if (settingsHydrating || document.body.classList.contains('run-locked')) {
      ev.preventDefault();
      ev.stopPropagation();
      return;
    }
    const node = ev.target;
    if (!node || !node.closest) return;
    if (node.id === 's-show-hidden-plugins' || node.id === 's-auto-approve' || node.id === 's-leave-venv') return;
    if (node.closest('.settings-actions') || node.closest('#tab-reset')) return;
    syncSettingLocks();
    markSettingsDirty();
  };
  root.addEventListener('input', onEdit);
  root.addEventListener('change', onEdit);
}
function bindLangDirty() {
  const langSel = document.getElementById('s-chat-lang');
  if (langSel && !langSel.dataset.dirtyBound) {
    langSel.dataset.dirtyBound = '1';
    langSel.addEventListener('change', () => markSettingsDirty());
  }
}
function clearSettingsDirty() {
  settingsDirty = false;
  const save = document.getElementById('btn-settings-save');
  const cancel = document.getElementById('btn-settings-cancel');
  save.disabled = true; cancel.disabled = true;
  save.className = ''; cancel.className = '';
}
function bindNullMax(numId, chkId, val) {
  const num = document.getElementById(numId), chk = document.getElementById(chkId);
  const isNull = val === null || val === undefined;
  chk.checked = isNull; num.disabled = isNull; if (!isNull) num.value = val;
  chk.onchange = () => { num.disabled = chk.checked; markSettingsDirty(); };
  num.oninput = () => markSettingsDirty();
}
function readNullMax(numId, chkId) {
  if (document.getElementById(chkId).checked) return null;
  const v = document.getElementById(numId).value;
  return v === '' ? null : Number(v);
}

function serverModeOn() {
  return !!(window.__SERVER_INFO && window.__SERVER_INFO.server_mode);
}
function debugUnlocked() {
  return !!(window.__SERVER_INFO && window.__SERVER_INFO.debug_unlocked);
}
function applyServerChrome() {
  const server = serverModeOn();
  const debug = debugUnlocked();
  document.documentElement.dataset.server = server ? '1' : '0';
  document.documentElement.dataset.debug = debug ? '1' : '0';
  const dev = document.getElementById('developer-mode-field');
  if (dev) dev.hidden = server && !debug;
  const wsField = document.getElementById('workspace-field');
  if (wsField) wsField.hidden = server && !debug;
  const attField = document.getElementById('attachments-field');
  if (attField) attField.hidden = server && !debug;
  const dlField = document.getElementById('downloads-field');
  if (dlField) dlField.hidden = server && !debug;
  const top = document.getElementById('top-workspace');
  const input = document.getElementById('s-workspace');
  const pick = document.getElementById('btn-pick-ws');
  if (server && !debug) {
    if (top) { top.hidden = true; top.textContent = ''; top.title = ''; }
    if (input) { input.value = ''; input.readOnly = true; }
    if (pick) pick.hidden = true;
    const box = document.getElementById('s-chat-debug');
    if (box) box.checked = false;
    return;
  }
  if (top) top.hidden = false;
  if (pick) pick.hidden = server;
  if (server && debug) {
    const real = String((window.__SERVER_INFO && window.__SERVER_INFO.workspace_real) || '');
    if (input) { input.value = real; input.readOnly = true; }
    if (top) { fitPathTail(top, real || 'debug'); }
  }
}
function applyServerWorkspace() {
  applyServerChrome();
}
function fitPathTail(el, full) {
  const text = String(full || '');
  if (!el) return;
  el.title = text;
  el.textContent = text;
  if (!text || el.clientWidth <= 0) return;
  if (el.scrollWidth <= el.clientWidth + 1) return;
  let lo = 1;
  let hi = text.length;
  let best = 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    el.textContent = '…' + text.slice(text.length - mid);
    if (el.scrollWidth <= el.clientWidth + 1) { best = mid; lo = mid + 1; }
    else hi = mid - 1;
  }
  el.textContent = best < text.length ? ('…' + text.slice(text.length - best)) : text;
}
function paintWorkspaceLabel(fromServer) {
  if (serverModeOn()) {
    applyServerChrome();
    return;
  }
  const top = document.getElementById('top-workspace');
  const input = document.getElementById('s-workspace');
  if (!top) return;
  const typed = input && input.value ? String(input.value) : '';
  let text = fromServer || typed || './workspace';
  const absolute = text.startsWith('/') || /^[A-Za-z]:[\\/]/.test(text);
  const typedAbsolute = typed.startsWith('/') || /^[A-Za-z]:[\\/]/.test(typed);
  if (absolute && !typedAbsolute) text = typed || './workspace';
  fitPathTail(top, text);
}
if (!window.__pathTailResize) {
  window.__pathTailResize = true;
  window.addEventListener('resize', () => {
    const top = document.getElementById('top-workspace');
    if (top && top.title) fitPathTail(top, top.title);
  });
}
function lockServerModelField() {
  const input = document.getElementById('s-base-url');
  if (!input) return;
  if (input.readOnly) {
    input.readOnly = false;
    input.title = '';
  }
}
function setEditorMark(fileOpen) {
  const mark = document.getElementById('editor-mark');
  if (mark) mark.hidden = !!fileOpen;
}
function announceServer(info) {
  window.__SERVER_INFO = info || window.__SERVER_INFO || {};
  applyServerWorkspace();
  lockServerModelField();
  if (!info) return;
  let seen = false;
  try { seen = sessionStorage.getItem('kerniq-lan-note') === '1'; } catch (_) {}
  if (seen) return;
  try { sessionStorage.setItem('kerniq-lan-note', '1'); } catch (_) {}
  const publicBind = !!(info.server_mode || info.bind_host === '0.0.0.0' || info.bind_host === '::');
  if (publicBind && (info.urls || []).length) {
    const urls = (info.urls || []).filter(url => String(url).indexOf('127.0.0.1') < 0);
    const shown = (urls.length ? urls : info.urls).join('   ');
    const extra = info.firewall_note ? (' ' + info.firewall_note) : '';
    toast(t('windowsOpen') + ' ' + shown + extra + ' ' + t('proxyBypass'), false, '', true);
  }
  if (info.storage_warning) toast(t('storageJson'), false, '', true);
  if (info.disk && info.disk.message && (info.disk.near || info.disk.full)) {
    toast(info.disk.message, !!info.disk.full, '', true);
  }
}
function _cookieMap() {
  const map = {};
  String(document.cookie || '').split(';').forEach(part => {
    const idx = part.indexOf('=');
    if (idx < 0) return;
    map[part.slice(0, idx).trim()] = part.slice(idx + 1).trim();
  });
  return map;
}
function writeSettingsCookie(text) {
  const size = 900;
  const parts = [];
  for (let i = 0; i < text.length; i += size) parts.push(text.slice(i, i + size));
  const clear = (name) => { document.cookie = name + '=; Path=/; Max-Age=0; SameSite=Lax'; };
  if (parts.length > 6) {
    for (let i = 0; i < 8; i++) clear('kerniq_s' + i);
    document.cookie = 'kerniq_sn=local; Path=/; Max-Age=31536000; SameSite=Lax';
    return;
  }
  for (let i = 0; i < 8; i++) {
    if (i < parts.length) {
      document.cookie = 'kerniq_s' + i + '=' + encodeURIComponent(parts[i]) + '; Path=/; Max-Age=31536000; SameSite=Lax';
    } else {
      clear('kerniq_s' + i);
    }
  }
  document.cookie = 'kerniq_sn=' + parts.length + '; Path=/; Max-Age=31536000; SameSite=Lax';
}
function readSettingsCookie() {
  const map = _cookieMap();
  if (map.kerniq_sn === 'local') return null;
  const n = Number(map.kerniq_sn || 0);
  if (!n) return null;
  let text = '';
  for (let i = 0; i < n; i++) {
    if (!map['kerniq_s' + i]) return null;
    try { text += decodeURIComponent(map['kerniq_s' + i]); }
    catch (_) { return null; }
  }
  try { return JSON.parse(text); } catch (_) { return null; }
}
async function settingsCryptoKey() {
  const name = 'kerniq.settings.key';
  let raw = '';
  try { raw = localStorage.getItem(name) || ''; } catch (_) { raw = ''; }
  if (!raw) {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    raw = btoa(String.fromCharCode.apply(null, bytes));
    try { localStorage.setItem(name, raw); } catch (_) {}
  }
  const bin = Uint8Array.from(atob(raw), c => c.charCodeAt(0));
  return crypto.subtle.importKey('raw', bin, 'AES-GCM', false, ['encrypt', 'decrypt']);
}
async function sealToken(plain) {
  if (!plain || !window.crypto || !crypto.subtle) return '';
  const key = await settingsCryptoKey();
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const enc = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, new TextEncoder().encode(plain));
  const blob = new Uint8Array(iv.length + enc.byteLength);
  blob.set(iv, 0);
  blob.set(new Uint8Array(enc), iv.length);
  let text = '';
  blob.forEach(b => { text += String.fromCharCode(b); });
  return btoa(text);
}
async function openToken(sealed) {
  if (!sealed || !window.crypto || !crypto.subtle) return '';
  try {
    const key = await settingsCryptoKey();
    const blob = Uint8Array.from(atob(sealed), c => c.charCodeAt(0));
    const dec = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: blob.slice(0, 12) }, key, blob.slice(12));
    return new TextDecoder().decode(dec);
  } catch (_) {
    return '';
  }
}
async function writeBrowserSettings(parts) {
  const apiCopy = Object.assign({}, parts.api || {});
  const plain = apiCopy.api_token || '';
  delete apiCopy.api_token_sealed;
  const sealed = plain ? await sealToken(plain) : '';
  apiCopy.api_token = '';
  apiCopy.api_token_sealed = sealed || '';
  const blob = {
    agent: parts.agent || {},
    api: apiCopy,
    prompt: parts.prompt || {},
    chat: parts.chat || {},
    interface: parts.interface || {},
  };
  const text = JSON.stringify(blob);
  try { localStorage.setItem('kerniq.settings.blob', text); } catch (_) {}
  try {
    if (plain && !sealed) localStorage.setItem('kerniq.settings.token', plain);
    else localStorage.removeItem('kerniq.settings.token');
  } catch (_) {}
  writeSettingsCookie(text);
}
async function readBrowserSettings() {
  const cookieBlob = readSettingsCookie();
  let localBlob = null;
  try { localBlob = JSON.parse(localStorage.getItem('kerniq.settings.blob') || 'null'); } catch (_) { localBlob = null; }
  const blob = (cookieBlob && typeof cookieBlob === 'object') ? cookieBlob : localBlob;
  if (!blob || typeof blob !== 'object') return null;
  const localApi = (localBlob && localBlob.api) || {};
  blob.api = Object.assign({}, blob.api || {});
  if (!blob.api.api_token_sealed && localApi.api_token_sealed) {
    blob.api.api_token_sealed = localApi.api_token_sealed;
  }
  if (blob.api.api_token_sealed) blob.api.api_token = await openToken(blob.api.api_token_sealed);
  if (!blob.api.api_token) {
    try { blob.api.api_token = localStorage.getItem('kerniq.settings.token') || ''; } catch (_) {}
  }
  if (!blob.api.base_url && localApi.base_url) blob.api.base_url = localApi.base_url;
  return blob;
}
function askExternalWrite() {
  return new Promise(resolve => {
    const bg = document.getElementById('external-modal');
    const ok = document.getElementById('external-ok');
    const cancel = document.getElementById('external-cancel');
    if (!bg || !ok || !cancel) { resolve(false); return; }
    const title = document.getElementById('external-title');
    const text = document.getElementById('external-text');
    if (title) title.textContent = t('externalTitle');
    if (text) text.textContent = t('externalBody');
    cancel.textContent = translate('Cancel');
    let left = 3;
    let settled = false;
    let timer = null;
    const paint = () => {
      ok.disabled = left > 0;
      ok.textContent = left > 0 ? String(left) : t('externalAllow');
    };
    const finish = (yes) => {
      if (settled) return;
      settled = true;
      if (timer) clearInterval(timer);
      bg.classList.remove('on');
      if (!document.querySelector('.modal-bg.on')) document.body.classList.remove('modal-open');
      document.removeEventListener('keydown', onKey, true);
      resolve(!!yes);
    };
    const onKey = (e) => {
      if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); finish(false); }
    };
    ok.onclick = (e) => { e.preventDefault(); e.stopPropagation(); if (!ok.disabled) finish(true); };
    cancel.onclick = (e) => { e.preventDefault(); finish(false); };
    bg.onclick = (e) => { if (e.target === bg) finish(false); };
    document.addEventListener('keydown', onKey, true);
    bg.classList.add('on');
    document.body.classList.add('modal-open');
    paint();
    timer = setInterval(() => {
      left -= 1;
      if (left <= 0) { clearInterval(timer); left = 0; }
      paint();
    }, 1000);
  });
}

function askCountdown(title, body, seconds, opts) {
  opts = opts || {};
  return new Promise(resolve => {
    const bg = document.getElementById('guard-modal');
    const ok = document.getElementById('guard-ok');
    const cancel = document.getElementById('guard-cancel');
    const titleEl = document.getElementById('guard-title');
    const textEl = document.getElementById('guard-text');
    if (!bg || !ok || !cancel) { resolve(false); return; }
    if (titleEl) titleEl.textContent = title;
    if (textEl) textEl.textContent = body;
    const okLabel = opts.ok || translate('Confirm');
    cancel.textContent = opts.cancel || translate('Cancel');
    ok.classList.toggle('danger', !!opts.danger);
    ok.classList.toggle('save-active', !opts.danger);
    let left = seconds || 3;
    let settled = false;
    let timer = null;
    const paint = () => {
      ok.disabled = left > 0;
      ok.textContent = left > 0 ? String(left) : okLabel;
    };
    const finish = (yes) => {
      if (settled) return;
      settled = true;
      if (timer) clearInterval(timer);
      bg.classList.remove('on');
      ok.classList.remove('danger');
      ok.classList.add('save-active');
      if (!document.querySelector('.modal-bg.on')) document.body.classList.remove('modal-open');
      resolve(!!yes);
    };
    ok.onclick = (e) => { e.preventDefault(); if (!ok.disabled) finish(true); };
    cancel.onclick = (e) => { e.preventDefault(); finish(false); };
    bg.onclick = (e) => { if (e.target === bg) finish(false); };
    bg.classList.add('on');
    document.body.classList.add('modal-open');
    paint();
    timer = setInterval(() => {
      left -= 1;
      if (left <= 0) { clearInterval(timer); left = 0; }
      paint();
    }, 1000);
  });
}
function syncPrivilegeFields() {
  const devBox = document.getElementById('s-chat-debug');
  const devChecked = !!(devBox && devBox.checked);
  const devOn = !serverModeOn() && devChecked;
  const parallelOn = devChecked && (!serverModeOn() || debugUnlocked());
  const venv = document.getElementById('s-leave-venv');
  const venvRow = document.getElementById('use-venv-field');
  const host = document.getElementById('s-host-freedom');
  const hostRow = document.getElementById('host-freedom-field');
  const par = document.getElementById('s-parallel-tools');
  const parRow = document.getElementById('parallel-tools-field');
  const details = document.getElementById('s-tool-details');
  const detailsRow = document.getElementById('tool-details-field');
  const silent = (node, value) => {
    if (!node) return;
    node.dataset.silent = '1';
    node.checked = value;
    node.dataset.silent = '';
  };
  if (!devOn) {
    if (venvRow) venvRow.hidden = true;
    if (hostRow) hostRow.hidden = true;
    silent(venv, true);
    silent(host, false);
  } else {
    if (venvRow) venvRow.hidden = false;
    const venvOn = !venv || venv.checked;
    if (hostRow) hostRow.hidden = venvOn;
    if (venvOn) silent(host, false);
  }
  if (!parallelOn) {
    if (parRow) parRow.hidden = true;
    if (detailsRow) detailsRow.hidden = true;
    silent(par, false);
    silent(details, false);
  } else {
    if (parRow) parRow.hidden = false;
    if (detailsRow) detailsRow.hidden = false;
  }
}
function wirePrivilege() {
  const venv = document.getElementById('s-leave-venv');
  const approve = document.getElementById('s-auto-approve');
  if (venv && !venv.dataset.privWired) {
    venv.dataset.privWired = '1';
    venv.addEventListener('change', async () => {
      if (venv.dataset.silent) return;
      if (venv.checked) {
        syncPrivilegeFields();
        markSettingsDirty();
        return;
      }
      venv.dataset.silent = '1';
      venv.checked = true;
      venv.dataset.silent = '';
      const ok = await askCountdown(t('venvOffTitle'), t('venvOffBody'), 3, {
        ok: t('dontNeedVenv'),
        cancel: t('useVenvShort'),
      });
      if (!ok) return;
      venv.dataset.silent = '1';
      venv.checked = false;
      venv.dataset.silent = '';
      const host = document.getElementById('s-host-freedom');
      if (host) host.checked = false;
      syncPrivilegeFields();
      markSettingsDirty();
    });
  }
  const elev = document.getElementById('s-allow-elevated');
  if (elev && !elev.dataset.elevWired) {
    elev.dataset.elevWired = '1';
    elev.addEventListener('change', () => {
      if (elev.dataset.silent) return;
      const restartBtn = document.getElementById('btn-restart-elevated');
      if (restartBtn) restartBtn.hidden = !elev.checked || serverModeOn();
      markSettingsDirty();
    });
  }
  if (approve && !approve.dataset.privWired) {
    approve.dataset.privWired = '1';
    let previous = approve.value || 'low';
    approve.addEventListener('focus', () => { previous = approve.value; });
    approve.addEventListener('change', async () => {
      if (approve.dataset.silent) return;
      if (approve.value !== 'all') {
        previous = approve.value;
        markSettingsDirty();
        return;
      }
      const back = previous;
      approve.dataset.silent = '1';
      approve.value = back;
      approve.dataset.silent = '';
      const ok = await askCountdown(t('approveAllTitle'), t('approveAllBody'), 3, {
        ok: t('approveConfirm'),
        cancel: t('cancel'),
        danger: true,
      });
      if (!ok) return;
      approve.dataset.silent = '1';
      approve.value = 'all';
      approve.dataset.silent = '';
      previous = 'all';
      markSettingsDirty();
    });
  }
}
function formatBytes(n) {
  let v = Math.max(0, Number(n) || 0);
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  if (i === 0) return Math.round(v) + ' B';
  const floored = Math.floor(v * 10 + 1e-9) / 10;
  return floored.toFixed(1) + ' ' + units[i];
}
const USAGE_COLORS = { workspace: '#6ea8fe', attachments: '#e5c97a', downloads: '#7dcea0', service: '#b39ddb' };
function donutSvg(used, limit, color) {
  const r = 34;
  const c = 2 * Math.PI * r;
  const frac = limit > 0 ? Math.max(0, Math.min(1, used / limit)) : 0;
  const dash = (frac * c).toFixed(2);
  return '<svg class="donut" viewBox="0 0 100 100" aria-hidden="true">'
    + '<circle class="donut-track" cx="50" cy="50" r="' + r + '"></circle>'
    + '<circle class="donut-arc" cx="50" cy="50" r="' + r + '" stroke="' + color + '" stroke-dasharray="' + dash + ' ' + c.toFixed(2) + '"></circle>'
    + '</svg>';
}
function usageAmount(limit) {
  const gb = limit / (1024 * 1024 * 1024);
  const asGb = gb >= 1;
  return {
    value: String(asGb ? Math.max(1, Math.round(gb)) : Math.max(1, Math.round(limit / (1024 * 1024)))),
    unit: asGb ? 'gb' : 'mb',
  };
}
function paintFolderUsage(data) {
  const donuts = document.getElementById('memory-donuts');
  const legend = document.getElementById('memory-legend');
  const rows = document.getElementById('usage-rows');
  const serviceBox = document.getElementById('memory-service');
  if (!rows) return;
  const folders = (data && data.folders) || [];
  const counted = folders.filter(row => row.counted !== false && Number(row.limit) > 0);
  if (donuts) {
    donuts.innerHTML = '';
    counted.forEach(row => {
      const used = Math.max(0, Number(row.used) || 0);
      const limit = Math.max(1, Number(row.limit) || 1);
      const card = document.createElement('div');
      card.className = 'donut-card';
      card.innerHTML = donutSvg(used, limit, USAGE_COLORS[row.name] || '#6ea8fe')
        + '<div class="donut-label"></div>';
      card.querySelector('.donut-label').textContent = formatBytes(used);
      donuts.appendChild(card);
    });
    const service = data && data.service;
    if (service && service.measurable) {
      const used = Math.max(0, Number(service.used) || 0);
      const limit = Math.max(1, Number(service.limit) || 1);
      const card = document.createElement('div');
      card.className = 'donut-card';
      card.innerHTML = donutSvg(used, limit, USAGE_COLORS.service) + '<div class="donut-label"></div>';
      card.querySelector('.donut-label').textContent = formatBytes(used);
      donuts.appendChild(card);
    }
  }
  if (legend) {
    legend.innerHTML = '';
    counted.forEach(row => {
      const line = document.createElement('div');
      line.className = 'legend-row';
      line.innerHTML = '<i class="legend-swatch"></i><span></span>';
      line.querySelector('i').style.background = USAGE_COLORS[row.name] || '#6ea8fe';
      const used = Math.max(0, Number(row.used) || 0);
      const limit = Math.max(1, Number(row.limit) || 1);
      line.querySelector('span').textContent = t(row.name === 'workspace' ? 'workspace' : row.name)
        + ' · ' + formatBytes(used) + ' / ' + formatBytes(limit);
      legend.appendChild(line);
    });
    const service = data && data.service;
    if (service && service.measurable) {
      const line = document.createElement('div');
      line.className = 'legend-row';
      line.innerHTML = '<i class="legend-swatch"></i><span></span>';
      line.querySelector('i').style.background = USAGE_COLORS.service;
      line.querySelector('span').textContent = t('serviceData') + ' · '
        + formatBytes(Math.max(0, Number(service.used) || 0)) + ' / ' + formatBytes(Math.max(1, Number(service.limit) || 1));
      legend.appendChild(line);
    }
  }
  rows.innerHTML = '';
  folders.forEach(row => {
    const box = document.createElement('div');
    box.className = 'usage-row';
    box.setAttribute('data-name', row.name || '');
    if (row.counted === false) {
      box.setAttribute('data-counted', '0');
      box.innerHTML = '<div class="usage-meta"><span></span><span></span></div>';
      box.querySelector('span').textContent = t(row.name === 'workspace' ? 'workspace' : row.name);
      box.querySelector('span + span').textContent = t('notCounted');
      rows.appendChild(box);
      return;
    }
    box.setAttribute('data-counted', '1');
    const used = Math.max(0, Number(row.used) || 0);
    const limit = Math.max(1, Number(row.limit) || 1);
    const picked = usageAmount(limit);
    box.innerHTML = '<div class="usage-meta"><span></span><span></span></div>'
      + '<div class="row"><input type="number" min="1" step="1" class="usage-amount"/>'
      + '<select class="usage-unit"><option value="gb">GB</option><option value="mb">MB</option></select>'
      + '<button type="button" class="ghost usage-clear"></button></div>';
    box.querySelector('.usage-meta span').textContent = t(row.name === 'workspace' ? 'workspace' : row.name);
    box.querySelector('.usage-meta span + span').textContent = formatBytes(used) + ' / ' + formatBytes(limit)
      + (row.retention_days ? ' · ' + row.retention_days + 'd' : '');
    const amount = box.querySelector('.usage-amount');
    const unit = box.querySelector('.usage-unit');
    amount.value = picked.value;
    unit.value = picked.unit;
    amount.oninput = () => markSettingsDirty();
    unit.onchange = () => markSettingsDirty();
    const button = box.querySelector('.usage-clear');
    button.textContent = t('clearFolder');
    button.onclick = async () => {
      const ok = await askCountdown(t('clearFolder'), t('clearFolderBody'), 3, {
        ok: t('clearConfirm'),
        cancel: t('goBack'),
        danger: true,
      });
      if (!ok) return;
      const result = await api('/api/fs/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ root: row.name }) });
      if (result && result.error) toast(String(result.error), true);
      else { toast(t('saved')); if (typeof refreshTree === 'function') refreshTree(); }
      loadFolderUsage();
    };
    rows.appendChild(box);
  });
  paintService(data && data.service);
  paintDatabase(data && data.database);
}
function paintService(service) {
  const box = document.getElementById('memory-service');
  if (!box) return;
  box.innerHTML = '';
  if (!service || !service.measurable) {
    const note = document.createElement('p');
    note.className = 'memory-note';
    note.textContent = t('serviceUnknown');
    box.appendChild(note);
    return;
  }
  const used = Math.max(0, Number(service.used) || 0);
  const limit = Math.max(1, Number(service.limit) || 1);
  const picked = usageAmount(limit);
  const row = document.createElement('div');
  row.className = 'usage-row';
  row.innerHTML = '<div class="usage-meta"><span></span><span></span></div>'
    + '<p class="hint"></p>'
    + '<div class="row"><input type="number" min="1" step="1" class="usage-amount"/>'
    + '<select class="usage-unit"><option value="gb">GB</option><option value="mb">MB</option></select></div>';
  row.querySelector('.usage-meta span').textContent = t('serviceData');
  row.querySelector('.usage-meta span + span').textContent = formatBytes(used) + ' / ' + formatBytes(limit);
  row.querySelector('.hint').textContent = t('serviceHint');
  const amount = row.querySelector('.usage-amount');
  const unit = row.querySelector('.usage-unit');
  amount.value = picked.value;
  unit.value = picked.unit;
  amount.oninput = () => markSettingsDirty();
  unit.onchange = () => markSettingsDirty();
  box.appendChild(row);
}
function paintDatabase(db) {
  const box = document.getElementById('memory-db');
  if (!box) return;
  const info = db || {};
  const engines = info.engines || [];
  const sig = [info.bound ? 1 : 0, info.degraded ? 1 : 0, info.engine || '', engines.map(row => row.id).join(',')].join('|');
  if (box.getAttribute('data-sig') === sig && box.childElementCount) return;
  box.setAttribute('data-sig', sig);
  box.innerHTML = '';
  const note = document.createElement('p');
  note.className = 'memory-note';
  if (info.bound && info.degraded) note.textContent = t('dbDegraded');
  else if (info.bound) note.textContent = (info.label ? info.label + ' · ' : '') + t('dbBound');
  else note.textContent = t('dbFiles');
  box.appendChild(note);
  if (info.bound) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'ghost';
    button.textContent = t('unbindDb');
    button.onclick = async () => {
      const ok = await askConfirm(t('unbindConfirm'), { title: t('memoryData'), ok: t('unbindDb'), cancel: t('cancel'), danger: true });
      if (!ok) return;
      const result = await api('/api/memory/unbind', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (result && result.error) toast(String(result.error), true);
      else toast(t('saved'));
      box.removeAttribute('data-sig');
      loadFolderUsage();
    };
    box.appendChild(button);
    return;
  }
  const form = document.createElement('div');
  form.className = 'db-login';
  const engine = document.createElement('select');
  engine.id = 'mem-engine';
  const ready = engines.filter(row => row.driver);
  (ready.length ? ready : engines).forEach(row => {
    const option = document.createElement('option');
    option.value = row.id;
    option.textContent = row.label || row.id;
    option.dataset.login = row.needs_login ? '1' : '0';
    engine.appendChild(option);
  });
  const host = document.createElement('input');
  host.placeholder = t('dbHost');
  host.value = '127.0.0.1';
  const port = document.createElement('input');
  port.placeholder = t('dbPort');
  port.value = '3306';
  const user = document.createElement('input');
  user.placeholder = t('dbUser');
  user.autocomplete = 'off';
  const password = document.createElement('input');
  password.type = 'password';
  password.placeholder = t('dbPassword');
  password.autocomplete = 'off';
  const name = document.createElement('input');
  name.placeholder = t('dbName');
  name.value = 'kerniq';
  const hint = document.createElement('p');
  hint.className = 'hint';
  hint.textContent = t('dbPasswordHint');
  const login = [host, port, user, password, name, hint];
  const sync = () => {
    const picked = engine.selectedOptions[0];
    const needs = picked && picked.dataset.login === '1';
    login.forEach(el => { el.hidden = !needs; });
    if (needs && engine.value === 'postgres' && port.value === '3306') port.value = '5432';
    if (needs && engine.value === 'mysql' && port.value === '5432') port.value = '3306';
  };
  engine.onchange = sync;
  form.appendChild(engine);
  login.forEach(el => form.appendChild(el));
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'ghost';
  button.textContent = t('bindDb');
  button.onclick = async () => {
    const body = {
      engine: engine.value,
      host: host.value,
      port: port.value,
      user: user.value,
      password: password.value,
      name: name.value,
    };
    const result = await api('/api/memory/bind', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (result && result.error) toast(String(result.error), true);
    else toast(t('saved'));
    password.value = '';
    box.removeAttribute('data-sig');
    loadFolderUsage();
  };
  form.appendChild(button);
  box.appendChild(form);
  sync();
}
async function loadFolderUsage() {
  try {
    const data = await api('/api/usage');
    paintFolderUsage(data);
    const db = data && data.database;
    if (db && db.bound && db.degraded && !window.__dbAsked) {
      window.__dbAsked = true;
      const ok = await askConfirm(t('dbCameBack'), { title: t('memoryData'), ok: t('checkDb'), cancel: t('keepFiles') });
      if (!ok) return;
      const result = await api('/api/memory/resume', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (result && result.error) toast(String(result.error), true);
      else toast(t('saved'));
      const panel = document.getElementById('memory-db');
      if (panel) panel.removeAttribute('data-sig');
      loadFolderUsage();
    }
  } catch (_) {}
}
async function saveFolderLimits() {
  const rows = document.querySelectorAll('#usage-rows .usage-row[data-counted="1"]');
  const body = {};
  rows.forEach(row => {
    const name = row.getAttribute('data-name');
    const amount = row.querySelector('.usage-amount');
    const unit = row.querySelector('.usage-unit');
    if (!name || !amount || !unit) return;
    body[name + '_amount'] = amount.value;
    body[name + '_unit'] = unit.value;
  });
  const service = document.querySelector('#memory-service .usage-amount');
  const serviceUnit = document.querySelector('#memory-service .usage-unit');
  if (service && serviceUnit) {
    body.service_amount = service.value;
    body.service_unit = serviceUnit.value;
  }
  if (!Object.keys(body).length) return;
  await api('/api/usage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}
if (!window.__usageTimer) {
  window.__usageTimer = setInterval(() => { if (typeof loadFolderUsage === 'function') loadFolderUsage(); }, 5 * 60 * 1000);
}

async function loadSettings() {
  settingsHydrating = true;
  try {
  const loaded = await api('/api/settings');
  if (!window.__SERVER_INFO) {
    try { window.__SERVER_INFO = await api('/api/server/info'); } catch (_) {}
  }
  if (!loaded || loaded.error || !loaded.agent) {
    toast((loaded && loaded.error) || t('settingsFailed'), true);
  }
  settings = (loaded && loaded.agent) ? loaded : (settings || {});
  if (serverModeOn()) {
    const local = await readBrowserSettings();
    if (local) {
      ['chat', 'agent', 'api', 'prompt', 'interface'].forEach(section => {
        if (local[section] && typeof local[section] === 'object') {
          settings[section] = Object.assign({}, settings[section] || {}, local[section]);
        }
      });
    }
    if (settings.api) settings.api.api_token = (settings.api.api_token || '');
  }
  settingsSnapshot = JSON.stringify(settings);
  applyInterface(settings.interface || {});
  const a = settings.agent || {}, apiS = settings.api || {}, p = settings.prompt || {};
  document.getElementById('s-workspace').value = serverModeOn() ? '' : (a.workspace || './workspace');
  const attInput = document.getElementById('s-attachments');
  if (attInput) attInput.value = a.attachments || './attachments';
  const dlInput = document.getElementById('s-downloads');
  if (dlInput) dlInput.value = a.downloads || './downloads';
  paintWorkspaceLabel(serverModeOn() ? '' : (a.workspace || './workspace'));
  applyServerChrome();
  document.getElementById('s-max-iter').value = a.max_iterations != null ? a.max_iterations : '';
  // timeout with unit
  let ts = a.timeout_seconds ?? 120;
  let unit = 's';
  if (ts >= 3600 && ts % 3600 === 0) { unit = 'h'; ts = ts / 3600; }
  else if (ts >= 60 && ts % 60 === 0) { unit = 'm'; ts = ts / 60; }
  document.getElementById('s-timeout').value = ts;
  document.getElementById('s-timeout-unit').value = unit;
  document.getElementById('s-undo-size').value = a.undo_history_size ?? 100;
  const loopEl = document.getElementById('s-loop-retries');
  if (loopEl) loopEl.value = a.loop_retries ?? 4;
  if (window.KerniqHostFreedom) {
    KerniqHostFreedom.sync({ server: serverModeOn(), enabled: !serverModeOn() && !!a.host_freedom });
  }
  const elev = document.getElementById('s-allow-elevated');
  const elevRow = document.getElementById('allow-elevated-field');
  if (elev) elev.checked = !!a.allow_elevated;
  if (elevRow) elevRow.hidden = serverModeOn() || !a.host_freedom;
  const restartBtn = document.getElementById('btn-restart-elevated');
  if (restartBtn) restartBtn.hidden = !a.allow_elevated || serverModeOn();
  const leave = document.getElementById('s-leave-venv');
  const leaveRow = document.getElementById('use-venv-field');
  if (leaveRow) leaveRow.hidden = serverModeOn();
  if (leave) leave.checked = serverModeOn() || a.use_venv !== false;
  const siteFilter = document.getElementById('s-site-filter');
  if (siteFilter) siteFilter.checked = !!a.site_filter_enabled;
  const siteMode = document.getElementById('s-site-filter-mode');
  if (siteMode) siteMode.value = a.site_filter_mode === 'allow' ? 'allow' : 'deny';
  const siteHosts = document.getElementById('s-site-filter-hosts');
  if (siteHosts) siteHosts.value = a.site_filter_hosts || '';
  if (typeof wirePrivilege === 'function') wirePrivilege();
  if (typeof syncPrivilegeFields === 'function') syncPrivilegeFields();
  undoLimit = a.undo_history_size ?? 100;
  document.getElementById('s-api-max-tokens').value = apiS.max_tokens != null ? apiS.max_tokens : '';
  const ctxEl = document.getElementById('s-api-context');
  if (ctxEl) ctxEl.value = apiS.context_length != null ? apiS.context_length : '';
  document.getElementById('s-api-temp').value = apiS.temperature ?? 0.7;
  await loadProviderCatalog(apiS.provider || 'lm_studio');
  document.getElementById('s-system').value = p.system_prompt || '';
  document.getElementById('s-include-tools').checked = !!p.include_tool_catalog;
  const ch = settings.chat || {};
  const elS = document.getElementById('s-chat-streaming');
  if (elS) elS.checked = ch.streaming !== false;
  streamingEnabled = ch.streaming !== false;
  if (!streamingEnabled) resetTps(true);
  const elR = document.getElementById('s-chat-reasoning');
  if (elR) elR.checked = ch.show_reasoning_live !== false;
  const elE = document.getElementById('s-chat-empty');
  if (elE) elE.checked = ch.empty_response_status !== false;
  const elTitle = document.getElementById('s-chat-title');
  if (elTitle) elTitle.checked = !!ch.generate_chat_title;
  const elD = document.getElementById('s-chat-debug');
  if (elD) elD.checked = !!ch.developer_mode;
  const elDetails = document.getElementById('s-tool-details');
  if (elDetails) elDetails.checked = !!ch.show_tool_details && !!ch.developer_mode;
  const elP = document.getElementById('s-parallel-tools');
  if (elP) elP.checked = !!ch.parallel_tools && !!ch.developer_mode;
  const elPlan = document.getElementById('s-show-plan');
  if (elPlan) elPlan.checked = ch.show_plan !== false;
  const elF = document.getElementById('s-chat-fileops');
  if (elF) elF.checked = !!ch.file_ops_only;
  const elA = document.getElementById('s-chat-agg');
  if (elA) elA.checked = ch.aggregate_tools !== false;
  const ap = document.getElementById('s-auto-approve');
  if (ap) ap.value = ch.auto_approve_up_to || 'low';
  const extRo = document.getElementById('s-external-ro');
  if (extRo) extRo.checked = ch.read_only_external_attachments !== false;
  const autoAct = document.getElementById('s-auto-act');
  if (autoAct) autoAct.checked = ch.auto_act_after_plan !== false;
  const modeAutoEl = document.getElementById('s-mode-auto');
  if (modeAutoEl) modeAutoEl.checked = ch.mode_auto !== false;
  modeAuto = ch.mode_auto !== false;
  const composeEl = document.getElementById('s-compose-plan');
  if (composeEl) composeEl.checked = ch.compose_plan !== false;
  syncComposePlanLock();
  applyModeSwitch();
  const splitEl = document.getElementById('s-split-models');
  const actField = document.getElementById('act-model-field');
  const actInput = document.getElementById('s-act-model');
  const apiCfg = settings.api || {};
  if (splitEl) splitEl.checked = !!apiCfg.split_models;
  if (actField) actField.hidden = !(apiCfg.split_models);
  if (actInput && !actInput.value) actInput.value = apiCfg.act_model || apiCfg.model || '';
  const sortEl = document.getElementById('s-model-sort');
  const sortDirEl = document.getElementById('s-model-sort-dir');
  if (sortEl) sortEl.value = apiCfg.model_sort || 'name';
  if (sortDirEl) sortDirEl.value = apiCfg.model_sort_dir || 'asc';
  const autoLoad = document.getElementById('s-auto-load');
  const loadAction = document.getElementById('s-load-action');
  if (autoLoad) autoLoad.checked = !!apiCfg.auto_model_load;
  if (loadAction) loadAction.value = savedLoadAction();
  syncAutoLoad();
  const langSel = document.getElementById('s-chat-lang');
  if (langSel) {
    const langs = window.__RESPONSE_LANGS || {};
    if (Object.keys(langs).length && langSel.options.length < 3) {
      langSel.innerHTML = '';
      Object.keys(langs).forEach(k => {
        const o = document.createElement('option');
        o.value = k; o.textContent = langs[k];
        langSel.appendChild(o);
      });
    }
    langSel.value = ch.response_language || 'en';
    if (![...langSel.options].some(o => o.value === langSel.value)) langSel.value = 'en';
  }
  const sk = ch.send_key || 'enter';
  sendKeyMode = sk;
  const se = document.getElementById('s-send-enter');
  const ss = document.getElementById('s-send-shift-enter');
  if (se && ss) {
    se.checked = sk !== 'shift_enter';
    ss.checked = sk === 'shift_enter';
  }
  setFooterProvider(apiS.provider || 'lm_studio');
  draftTools = {}; draftPlugins = {}; draftPacks = {};
  toolBaseline = {}; pluginBaseline = {};
  await Promise.all([
    loadProviderCatalog(apiS.provider || 'lm_studio').catch((e) => toast(String(e), true)),
    loadComponents().catch((e) => toast(String(e), true)),
  ]);
  syncSettingLocks();
  clearSettingsDirty();
  bindSettingsDirty();
  refreshModelsSelect(apiS.model).catch(() => {});
  } catch (e) {
    toast(t('settingsFailed') + ' ' + (e && e.message ? e.message : e), true);
    loadProviderCatalog('lm_studio').catch(() => {});
    loadComponents().catch(() => {});
  } finally {
    settingsHydrating = false;
    bindSettingsDirty();
    syncSettingLocks();
    wirePrivilege();
    loadFolderUsage();
  }
}

let modelsInflight = null;
let modelsInflightKey = '';
let modelsCache = null;
let modelsCacheAt = 0;
let modelsCacheKey = '';
let modelChoices = [];
function liveApiSettings() {
  const apiS = Object.assign({}, (settings && settings.api) || {});
  const providerEl = document.getElementById('s-provider');
  const urlEl = document.getElementById('s-base-url');
  const tokenEl = document.getElementById('s-api-token');
  const modelEl = document.getElementById('s-model');
  if (providerEl && providerEl.value) apiS.provider = providerEl.value;
  if (urlEl) apiS.base_url = urlEl.value;
  if (tokenEl) apiS.api_token = tokenEl.value;
  if (modelEl) apiS.model = modelEl.value;
  delete apiS.api_token_sealed;
  return apiS;
}
function modelProbe() {
  const probe = liveApiSettings();
  const body = { provider: probe.provider || '' };
  const spec = providerCatalog.find(p => p.id === body.provider);
  const keys = new Set(((spec && spec.fields) || []).map(f => f.key));
  const urlEl = document.getElementById('s-base-url');
  const tokenEl = document.getElementById('s-api-token');
  if (!spec) {
    if (probe.base_url) body.base_url = probe.base_url;
    if (probe.api_token) body.api_token = probe.api_token;
    return body;
  }
  if (keys.has('base_url')) body.base_url = urlEl ? (urlEl.value || '') : (probe.base_url || '');
  if (keys.has('api_token')) body.api_token = tokenEl ? (tokenEl.value || '') : (probe.api_token || '');
  return body;
}
async function fetchModels() {
  const body = modelProbe();
  const key = [body.provider || '', body.base_url || '', body.api_token || ''].join('\n');
  const now = Date.now();
  if (modelsCache && modelsCacheKey === key && now - modelsCacheAt < 1500) return modelsCache;
  if (modelsInflight && modelsInflightKey === key) return modelsInflight;
  modelsInflightKey = key;
  modelsInflight = fetch('/api/models', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(8000),
  })
    .then(r => r.text())
    .then(text => {
      try { return JSON.parse(text); } catch { return { models: [], reachable: false, error: text }; }
    })
    .catch(() => ({ models: [], reachable: false, error: 'timed out' }))
    .then(data => {
      modelsCache = data;
      modelsCacheKey = key;
      modelsCacheAt = Date.now();
      return data;
    }).finally(() => { modelsInflight = null; modelsInflightKey = ''; });
  return modelsInflight;
}
function modelParamCount(row) {
  const text = String((row && (row.id || row.name)) || '').toLowerCase();
  const moe = text.match(/(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*b/);
  if (moe) return parseFloat(moe[1]) * parseFloat(moe[2]);
  const hit = text.match(/(\d+(?:\.\d+)?)\s*b\b/);
  return hit ? parseFloat(hit[1]) : -1;
}
function modelSortValue() {
  const el = document.getElementById('s-model-sort');
  const saved = (settings && settings.api && settings.api.model_sort) || 'name';
  const value = el && el.value ? el.value : saved;
  return value === 'params' || value === 'context' ? value : 'name';
}
function modelSortDir() {
  const el = document.getElementById('s-model-sort-dir');
  const saved = (settings && settings.api && settings.api.model_sort_dir) || 'asc';
  const value = el && el.value ? el.value : saved;
  return value === 'desc' ? 'desc' : 'asc';
}
function sortModelRows(rows) {
  const key = modelSortValue();
  const dir = modelSortDir() === 'desc' ? -1 : 1;
  return rows.slice().sort((a, b) => {
    let cmp = 0;
    if (key === 'params') cmp = modelParamCount(a) - modelParamCount(b);
    else if (key === 'context') cmp = (contextOfRow(a) || 0) - (contextOfRow(b) || 0);
    else cmp = String(a.id || a.name || '').localeCompare(String(b.id || b.name || ''));
    if (cmp === 0) cmp = String(a.id || '').localeCompare(String(b.id || ''));
    return cmp * dir;
  });
}
function activeContextLimit() {
  const picked = String(footerModelId() || '').trim();
  const row = picked ? modelRow(picked, modelChoices) : null;
  if (row && contextOfRow(row)) return contextOfRow(row);
  const auto = pickAutoModel(modelChoices);
  const autoRow = auto ? modelRow(auto, modelChoices) : null;
  return contextOfRow(autoRow);
}
function clampMaxTokensField() {
  const input = document.getElementById('s-api-max-tokens');
  if (!input) return;
  const limit = activeContextLimit();
  if (!limit) return;
  input.max = String(limit);
  input.placeholder = 'auto (' + limit + ')';
  if (input.value !== '' && Number(input.value) > limit) {
    input.value = String(limit);
    input.classList.add('clamped');
    setTimeout(() => input.classList.remove('clamped'), 900);
  }
}
function fillModelMenu(filter) {
  const menu = document.getElementById('model-menu');
  const input = document.getElementById('s-model');
  if (!menu) return;
  const q = String(filter || '').trim().toLowerCase();
  menu.innerHTML = '';
  const rows = sortModelRows(modelChoices.filter(m => !q || String(m.id || '').toLowerCase().includes(q) || String(m.name || '').toLowerCase().includes(q)));
  if (!rows.length) {
    const empty = document.createElement('div');
    empty.className = 'hint';
    empty.style.padding = '8px';
    empty.textContent = t('noMatches');
    menu.appendChild(empty);
    return;
  }
  rows.forEach(m => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = m.name && m.name !== m.id ? (m.name + ' – ' + m.id) : (m.id || '');
    b.onclick = (ev) => {
      ev.preventDefault();
      if (input) input.value = m.id || '';
      menu.hidden = true;
      if (typeof markSettingsDirty === 'function') markSettingsDirty();
      if (typeof paintModelFooter === 'function') paintModelFooter(m.id || '', modelChoices, true);
    };
    menu.appendChild(b);
  });
}
function fillActMenu(filter) {
  const menu = document.getElementById('act-model-menu');
  const input = document.getElementById('s-act-model');
  if (!menu) return;
  const q = String(filter || '').trim().toLowerCase();
  menu.innerHTML = '';
  modelChoices.filter(m => !q || String(m.id || '').toLowerCase().includes(q)).forEach(m => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = m.id || '';
    b.onclick = (ev) => {
      ev.preventDefault();
      if (input) input.value = m.id || '';
      menu.hidden = true;
      markSettingsDirty();
    };
    menu.appendChild(b);
  });
}
document.getElementById('s-split-models')?.addEventListener('change', (ev) => {
  const on = !!ev.target.checked;
  const field = document.getElementById('act-model-field');
  if (field) field.hidden = !on;
  const act = document.getElementById('s-act-model');
  const plan = document.getElementById('s-model');
  if (on && act && !act.value && plan) act.value = plan.value || '';
  markSettingsDirty();
});
document.getElementById('s-auto-load')?.addEventListener('change', () => {
  syncAutoLoad();
  markSettingsDirty();
});
document.getElementById('s-load-action')?.addEventListener('change', () => markSettingsDirty());
document.getElementById('s-external-ro')?.addEventListener('change', async (ev) => {
  const box = ev.target;
  if (box.checked) { markSettingsDirty(); return; }
  const ok = await askExternalWrite();
  if (!ok) { box.checked = true; return; }
  markSettingsDirty();
});
document.getElementById('btn-db-save')?.addEventListener('click', async () => {
  const host = document.getElementById('db-host')?.value || '';
  if (!host.trim()) { toast(t('dbTip'), true); return; }
  const r = await api('/api/server/database', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      host: host.trim(),
      port: Number(document.getElementById('db-port')?.value || 3306),
      user: document.getElementById('db-user')?.value || '',
      password: document.getElementById('db-pass')?.value || '',
      name: document.getElementById('db-name')?.value || 'kerniq',
    }),
  });
  const pass = document.getElementById('db-pass');
  if (pass) pass.value = '';
  if (!r || r.error) { toast((r && r.error) || t('settingsFailed'), true); return; }
  toast(t('dbReady'));
});
document.getElementById('act-model-arrow')?.addEventListener('click', (ev) => {
  ev.preventDefault();
  const menu = document.getElementById('act-model-menu');
  if (!menu) return;
  menu.hidden = !menu.hidden;
  if (!menu.hidden) fillActMenu(document.getElementById('s-act-model')?.value || '');
});
document.getElementById('s-act-model')?.addEventListener('input', () => {
  const menu = document.getElementById('act-model-menu');
  if (menu) { menu.hidden = false; fillActMenu(document.getElementById('s-act-model').value); }
  markSettingsDirty();
});
async function refreshModelsSelect(selected) {
  const sel = document.getElementById('s-model');
  if (!sel) return;
  const prev = selected != null ? selected : sel.value;
  if (prev != null) sel.value = prev;
  const prov = (document.getElementById('s-provider') || {}).value || ((settings && settings.api && settings.api.provider) || 'lm_studio');
  const data = await fetchModels();
  modelChoices = data.models || [];
  fillModelMenu(sel.value || '');
  if (data.error || data.reachable === false) setFooterProvider(prov, false);
  else setFooterProvider(prov, true);
  paintModelFooter(footerModelId(), modelChoices, !(data.error || data.reachable === false));
  sel.oninput = () => {
    markSettingsDirty();
    paintModelFooter(sel.value.trim(), modelChoices, !(data.error || data.reachable === false));
  };
}

async function loadComponents() {
  const data = await api('/api/components');
  if (data.error) { toast('Components: ' + data.error, true); console.error(data); }
  componentsCache = data || { tools: [], plugins: [] };
  if (!(componentsCache.tools || []).length) {
    console.warn('empty tools', data);
  }
  (data.tools || []).forEach(t => {
    if (!draftTools[t.id]) {
      draftTools[t.id] = { enabled: t.enabled !== false, values: { ...(t.values || {}) } };
      toolBaseline[t.id] = componentStamp(draftTools[t.id]);
    }
  });
  (data.plugins || []).forEach(p => {
    if (!draftPlugins[p.id]) {
      draftPlugins[p.id] = { values: { ...(p.values || {}) } };
      pluginBaseline[p.id] = componentStamp(draftPlugins[p.id]);
    }
  });
  renderToolsList();
  renderPluginsList();
  renderResetLists();
  if (typeof mountPluginTabs === 'function') mountPluginTabs();
  // footer from plugin settings
  const ui = (data.plugins || []).find(p => p.id === 'plugin_web_ui');
  let storedLocale = '';
  try { storedLocale = localStorage.getItem('kerniq.ui_locale') || ''; } catch (_) {}
  if (!storedLocale && !serverModeOn() && ui && ui.values && ui.values.ui_locale != null) {
    applyUiLocale(preferredLocale(ui.values.ui_locale));
  }
  if (ui && ui.values && ui.values.show_footer === false) {
    footerEnabled = false;
    document.getElementById('app-footer').classList.add('hidden');
  }  refreshInterfaceControls();
  syncComposePlanLock();
}

let expandedPacks = {};
let selectedPack = null;
let draftPacks = {};
let toolBaseline = {};
let pluginBaseline = {};
function componentStamp(row) {
  if (!row) return '';
  const body = { enabled: row.enabled !== false, values: row.values || {} };
  if (row.schema) body.schema = row.schema;
  return JSON.stringify(body);
}
function planComposeAvailable() {
  const tools = componentsCache.tools || [];
  if (!tools.length) return true;
  const plan = tools.find(t => t.name === 'update_plan');
  if (!plan) return false;
  const draft = draftTools[plan.id] || { enabled: plan.enabled !== false, values: { ...(plan.values || {}) } };
  if (draft.enabled === false) return false;
  if (draft.values && Object.prototype.hasOwnProperty.call(draft.values, 'include_in_plan')) {
    return !!draft.values.include_in_plan;
  }
  return plan.include_in_plan !== false;
}
const COMPOSE_PLAN_TIP = 'When this is on, the first model turn can only edit the TODO. It is forced off when the plan tool is missing, disabled, or not included in Plan mode.';
const COMPOSE_PLAN_LOCK = 'Build a plan is unavailable because the plan tool is missing, disabled, or not included in Plan mode.';
function syncComposePlanLock() {
  const el = document.getElementById('s-compose-plan');
  if (!el) return;
  const ok = planComposeAvailable();
  el.disabled = !ok;
  if (!ok) el.checked = false;
  const line = el.closest('.check-line');
  if (line) line.classList.toggle('is-locked', !ok);
  const tip = document.getElementById('compose-plan-tip');
  const text = translate(ok ? COMPOSE_PLAN_TIP : COMPOSE_PLAN_LOCK);
  el.title = ok ? '' : text;
  if (tip) tip.setAttribute('data-tip', text);
}
function pluginIsOn(pluginId) {
  if (!pluginId) return true;
  const plugin = (componentsCache.plugins || []).find(item => item.id === pluginId);
  if (!plugin) return true;
  const vals = (draftPlugins[plugin.id] && draftPlugins[plugin.id].values) || plugin.values || {};
  return vals.enabled !== false;
}
function renderToolsList() {
  const by = {};
  const order = ['filesystem', 'terminal', 'web', 'fetch', 'plan', 'git', 'agents', 'other'];
  const labels = { filesystem: 'Filesystem', terminal: 'Terminal', web: 'Web', fetch: 'Fetch', plan: 'Plan', git: 'Git', agents: 'Agents', other: 'Other' };
  (componentsCache.tools || []).forEach(t => {
    if (!pluginIsOn(t.plugin_id)) return;
    const c = (t.category && t.category !== 'other') ? t.category : (t.plugin_id ? ('plugin:' + t.plugin_id) : 'other');
    if (c.indexOf('plugin:') === 0) {
      const plugin = (componentsCache.plugins || []).find(item => item.id === t.plugin_id);
      labels[c] = (plugin && (plugin.name || plugin.title)) || t.plugin_id;
    }
    (by[c] = by[c] || []).push(t);
  });
  Object.keys(by).forEach(k => { if (!order.includes(k)) order.push(k); });
  const cats = document.getElementById('s-cats');
  if (cats) cats.innerHTML = '';
  const el = document.getElementById('s-tools-list');
  if (!el) return;
  el.innerHTML = '';
  if (!(componentsCache.tools || []).length) {
    el.innerHTML = '<div class="empty"></div>';
    el.querySelector('.empty').textContent = t('toolsEmpty');
    return;
  }
  order.forEach(k => {
    if (!by[k]?.length) return;
    const pack = document.createElement('div');
    pack.className = 'pack';
    const head = document.createElement('div');
    head.className = 'pack-row' + (selectedPack === k && !selectedToolId ? ' selected' : '');
    const anyOn = by[k].some(t => {
      const draft = draftTools[t.id];
      return draft ? draft.enabled !== false : t.enabled !== false;
    });
    const open = !!expandedPacks[k];
    head.innerHTML = `<input type="checkbox" class="soft-check" ${anyOn ? 'checked' : ''}/><button type="button" class="twist">${open ? '▾' : '▸'}</button><span class="pname"></span>`;
    head.querySelector('.pname').textContent = labels[k] || k;
    const cb = head.querySelector('input');
    cb.onclick = e => e.stopPropagation();
    cb.onchange = e => {
      draftPacks[k] = { forceEnabled: !!e.target.checked };
      by[k].forEach(t => {
        draftTools[t.id] = draftTools[t.id] || { enabled: t.enabled !== false, values: {} };
        draftTools[t.id].enabled = e.target.checked;
      });
      markSettingsDirty();
      syncComposePlanLock();
      renderToolsList();
    };
    head.querySelector('.twist').onclick = e => {
      e.stopPropagation();
      expandedPacks[k] = !expandedPacks[k];
      renderToolsList();
    };
    head.querySelector('.pname').onclick = () => {
      selectedPack = k;
      selectedToolId = null;
      renderToolsList();
      renderPackDetail(k, by[k]);
    };
    pack.appendChild(head);
    if (open) {
      by[k].forEach(t => {
        const d = draftTools[t.id] || { enabled: t.enabled !== false, values: { ...(t.values || {}) } };
        const row = document.createElement('div');
        row.className = 'tool-sub' + (selectedToolId === t.id ? ' selected' : '');
        row.innerHTML = `<input type="checkbox" class="soft-check" ${d.enabled !== false ? 'checked' : ''}/><span class="tname"></span>`;
        row.querySelector('.tname').textContent = t.name;
        const tcb = row.querySelector('input');
        tcb.onclick = e => e.stopPropagation();
        tcb.onchange = e => {
          draftTools[t.id] = draftTools[t.id] || { enabled: t.enabled !== false, values: {} };
          draftTools[t.id].enabled = e.target.checked;
          if (draftPacks[k]) draftPacks[k].forceEnabled = null;
          markSettingsDirty();
          syncComposePlanLock();
          renderToolsList();
        };
        row.querySelector('.tname').onclick = () => {
          selectedToolId = t.id;
          selectedPack = k;
          renderToolsList();
          renderToolDetail(t.id);
        };
        pack.appendChild(row);
      });
    }
    el.appendChild(pack);
  });
}
function renderPackDetail(cat, tools) {
  const panel = document.getElementById('s-tool-detail');
  if (!panel) return;
  const list = tools || [];
  const pack = (componentsCache.packs || []).find(p => p.id === cat);
  const fields = (pack && pack.schema && pack.schema.fields) || [];
  let html = `<h3>${esc((pack && pack.name) || cat)}</h3><div class="hint">${list.length}</div>`;
  if (!fields.length) html += '<div class="empty">No pack settings</div>';
  fields.forEach(f => {
    const vals = list.map(tool => {
      const draft = draftTools[tool.id] || { values: {} };
      if (draft.values && draft.values[f.key] !== undefined) return draft.values[f.key];
      return f.default;
    });
    const mixed = vals.length > 1 && vals.some(v => v !== vals[0]);
    const val = mixed ? '' : vals[0];
    const label = translate(f.label || f.key);
    if (f.type === 'bool') {
      html += `<label class="field-row-check"><input type="checkbox" class="soft-check" data-pk="${esc(f.key)}" ${!mixed && val ? 'checked' : ''}/><span>${esc(label)}</span></label>`;
    } else {
      html += `<div class="field"><label class="lbl">${esc(label)}</label>`;
      html += `<input type="${f.type === 'int' || f.type === 'float' ? 'number' : 'text'}" data-pk="${esc(f.key)}" value="${esc(val ?? '')}"/>`;
      html += `</div>`;
    }
  });
  panel.innerHTML = html;
  fields.forEach(f => {
    if (f.type !== 'bool') return;
    const inp = panel.querySelector(`[data-pk="${f.key}"]`);
    if (!inp) return;
    const vals = list.map(tool => {
      const draft = draftTools[tool.id] || { values: {} };
      if (draft.values && draft.values[f.key] !== undefined) return !!draft.values[f.key];
      return !!f.default;
    });
    if (vals.length > 1 && vals.some(v => v !== vals[0])) inp.indeterminate = true;
  });
  panel.querySelectorAll('[data-pk]').forEach(inp => {
    inp.addEventListener(inp.type === 'checkbox' ? 'change' : 'input', () => {
      const value = inp.type === 'checkbox' ? inp.checked : (inp.type === 'number' ? Number(inp.value) : inp.value);
      if (inp.type === 'checkbox') inp.indeterminate = false;
      list.forEach(tool => {
        draftTools[tool.id] = draftTools[tool.id] || { enabled: tool.enabled !== false, values: {} };
        draftTools[tool.id].values = draftTools[tool.id].values || {};
        draftTools[tool.id].values[inp.dataset.pk] = value;
      });
      if (inp.dataset.pk === 'include_in_plan') syncComposePlanLock();
      markSettingsDirty();
    });
  });
}
function renderToolDetail(id) {
  const panel = document.getElementById('s-tool-detail');
  const t = (componentsCache.tools || []).find(x => x.id === id);
  if (!panel || !t) return;
  const draft = draftTools[id] || { enabled: t.enabled !== false, values: { ...(t.values || {}) } };
  let html = `<h3>${esc(t.name)}</h3><div class="hint">risk: ${esc(t.risk_level || 'medium')} · ${esc(t.description || '')}</div>`;
  const fields = (t.schema && t.schema.fields) || [];
  if (!fields.length) html += '<div class="empty">No extra settings</div>';
  else fields.forEach(f => {
    const val = draft.values[f.key] !== undefined ? draft.values[f.key] : f.default;
    const label = pluginText(t.plugin_id, f.label || '', f.key);
    if (f.type === 'bool') {
      html += `<label class="field-row-check"><input type="checkbox" class="soft-check" data-fk="${esc(f.key)}" ${val ? 'checked' : ''}/><span>${esc(label)}</span></label>`;
    } else if (f.type === 'path') {
      html += `<div class="field"><label class="lbl">${esc(label)}</label><div class="path-pick"><input class="input-std" data-fk="${esc(f.key)}" value="${esc(val ?? '')}"/><button type="button" class="ghost" data-pick="${esc(f.key)}">${esc(translate('Browse…'))}</button></div></div>`;
    } else {
      html += `<div class="field"><label class="lbl">${esc(label)}</label>`;
      html += `<input type="${f.type === 'int' || f.type === 'float' ? 'number' : 'text'}"${numAttrs(f)} data-fk="${esc(f.key)}" value="${esc(val ?? '')}"/>`;
      html += `</div>`;
    }
  });
  panel.innerHTML = html;
  panel.querySelectorAll('[data-fk]').forEach(inp => {
    inp.addEventListener(inp.type === 'checkbox' ? 'change' : 'input', () => {
      draftTools[id].values[inp.dataset.fk] = inp.type === 'checkbox' ? inp.checked : (inp.type === 'number' ? Number(inp.value) : inp.value);
      if (inp.dataset.fk === 'include_in_plan') syncComposePlanLock();
      markSettingsDirty();
    });
  });
  panel.querySelectorAll('[data-pick]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const picked = await api('/api/fs/pick_folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (!picked || picked.cancelled) return;
      if (picked.error) { toast(String(picked.error), true); return; }
      const input = panel.querySelector('[data-fk="' + btn.dataset.pick + '"]');
      if (input && picked.path) {
        input.value = picked.path;
        draftTools[id] = draftTools[id] || { enabled: t.enabled !== false, values: {} };
        draftTools[id].values[btn.dataset.pick] = picked.path;
        markSettingsDirty();
      }
    });
  });
}
let showHiddenPlugins = false;
let pluginUpdateMap = {};
function pluginHasOwnSettings(p) {
  if (!p) return false;
  const fields = ((p.schema && p.schema.fields) || []).filter(f => f && f.key !== 'enabled' && f.key !== 'listed');
  return fields.length > 0 || (p.actions || []).length > 0;
}
function renderPluginsList() {
  const el = document.getElementById('s-plugins-list');
  if (!el) return;
  el.innerHTML = '';
  const rows = (componentsCache.plugins || []).filter(p => {
    const vals = (draftPlugins[p.id] && draftPlugins[p.id].values) || p.values || {};
    const listed = vals.listed !== false;
    return showHiddenPlugins || listed;
  });
  if (!rows.length) {
    el.innerHTML = '<div class="empty"></div>';
    el.querySelector('.empty').textContent = t('pluginsEmpty');
    return;
  }
  rows.forEach(p => {
    const vals = (draftPlugins[p.id] && draftPlugins[p.id].values) || p.values || {};
    const enabled = vals.enabled !== false;
    const listed = vals.listed !== false;
    const own = pluginHasOwnSettings(p);
    const row = document.createElement('div');
    row.className = 'tool-row plugin-row' + (selectedPluginId === p.id ? ' selected' : '');
    const name = document.createElement('span');
    name.className = 'tname' + (own ? ' can-open' : '');
    name.textContent = p.name || p.id;
    if (own) name.addEventListener('click', () => openPlugin(p.id));
    row.appendChild(name);
    if (p.status && p.status !== 'available') {
      const st = document.createElement('span');
      st.className = 'plugin-badge err';
      st.textContent = p.status;
      row.appendChild(st);
    }
    const news = pluginUpdateMap[p.id];
    if (news && news.update) {
      const up = document.createElement('span');
      up.className = 'plugin-badge hide';
      up.textContent = t('pluginUpdateReady');
      row.appendChild(up);
    }
    const ops = document.createElement('span');
    ops.className = 'plugin-ops';
    const sw = document.createElement('input');
    sw.type = 'checkbox';
    sw.className = 'soft-check';
    sw.checked = enabled;
    sw.title = enabled ? t('skillOff') : t('skillOn');
    sw.addEventListener('click', ev => ev.stopPropagation());
    sw.addEventListener('change', async () => {
      const next = sw.checked;
      const ok = await savePluginFlag(p, 'enabled', next);
      if (!ok) sw.checked = !next;
      else renderPluginsList();
    });
    const eye = document.createElement('button');
    eye.type = 'button';
    eye.className = 'ghost icon-btn' + (listed ? '' : ' is-hidden');
    eye.title = listed ? t('pluginHide') : t('pluginShow');
    eye.setAttribute('aria-label', eye.title);
    eye.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18"/><path d="M10.6 10.6a2 2 0 0 0 2.8 2.8"/><path d="M9.9 5.1A10.8 10.8 0 0 1 12 5c5 0 9.3 3.1 11 7a11.7 11.7 0 0 1-2.6 3.8"/><path d="M6.1 6.1C4.3 7.3 2.9 9 2 12c1.7 3.9 6 7 10 7 1.6 0 3.1-.4 4.4-1"/></svg>';
    eye.addEventListener('click', async ev => {
      ev.stopPropagation();
      const next = !listed;
      const ok = await savePluginFlag(p, 'listed', next);
      if (ok) renderPluginsList();
    });
    ops.appendChild(sw);
    ops.appendChild(eye);
    if (!p.source || p.source.kind !== 'kit') {
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'ghost icon-btn';
      del.title = t('pluginRemove');
      del.setAttribute('aria-label', t('pluginRemove'));
      del.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16"/><path d="M9 7V5h6v2"/><path d="M8 7l1 12h6l1-12"/></svg>';
      del.addEventListener('click', async ev => {
        ev.stopPropagation();
        if (!(await askConfirm(t('pluginRemoveAsk'), { danger: true, ok: t('pluginRemove') }))) return;
        const result = await api('/api/plugins/remove', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: p.id }),
        });
        if (result && result.ok) {
          if (selectedPluginId === p.id) {
            selectedPluginId = null;
            openSettingsAt('plugins', null);
          }
        }
        pluginResult(result);
      });
      ops.appendChild(del);
    }
    row.appendChild(ops);
    el.appendChild(row);
  });
}
async function savePluginFlag(p, key, value) {
  if (!draftPlugins[p.id]) draftPlugins[p.id] = { values: Object.assign({}, p.values || {}) };
  draftPlugins[p.id].values[key] = value;
  const saved = await api('/api/component/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind: 'plugin', id: p.id, values: { [key]: value } }),
  });
  if (!saved || saved.ok === false || saved.error) {
    draftPlugins[p.id].values[key] = !value;
    toast((saved && (saved.error || saved.message)) || t('error'), true);
    return false;
  }
  p.values = Object.assign({}, p.values || {}, saved.values || { [key]: value });
  draftPlugins[p.id].values = Object.assign({}, draftPlugins[p.id].values, p.values);
  if (key === 'enabled' && typeof renderToolsList === 'function') renderToolsList();
  return true;
}
function fieldVisible(field, values, fields) {
  if (field.slot == null) return true;
  const counter = (fields || []).find(item => item.key === 'slot_count');
  const raw = values && values.slot_count != null ? values.slot_count : (counter && counter.default);
  const count = Math.max(1, Math.min(3, Number(raw || 1)));
  return Number(field.slot) <= count;
}
function mountPluginTabs() {
  const nav = document.getElementById('settings-nav');
  const main = document.querySelector('.settings-main');
  if (!nav || !main) return;
  const reset = nav.querySelector('.stab[data-tab="reset"]');
  const live = new Set();
  (componentsCache.plugins || []).forEach(p => {
    if (!p || !p.id || p.id === 'plugin_web_ui') return;
    if (!pluginHasOwnSettings(p)) return;
    live.add(p.id);
    const tab = 'plug-' + p.id;
    let stab = nav.querySelector('.stab[data-tab="' + tab + '"]');
    if (!stab) {
      stab = document.createElement('div');
      stab.className = 'stab';
      stab.dataset.tab = tab;
      stab.innerHTML = '<i class="stab-ico" data-i="plugins"></i><span class="stab-tx"></span>';
      if (reset) nav.insertBefore(stab, reset);
      else nav.appendChild(stab);
    }
    const label = stab.querySelector('.stab-tx');
    if (label) label.textContent = p.name || p.id;
    let panel = document.getElementById('tab-' + tab);
    if (!panel) {
      panel = document.createElement('div');
      panel.className = 'scard tabp';
      panel.id = 'tab-' + tab;
      panel.style.display = 'none';
      panel.innerHTML = '<button type="button" class="ghost plug-back"></button><h2></h2><div class="ext-host"></div>';
      const back = panel.querySelector('.plug-back');
      back.textContent = t('back');
      back.addEventListener('click', () => openSettingsAt('plugins', null));
      main.appendChild(panel);
    }
    const title = panel.querySelector('h2');
    if (title) title.textContent = p.name || p.id;
    const host = panel.querySelector('.ext-host');
    if (host && host.dataset.stamp !== componentStamp({ values: (draftPlugins[p.id] && draftPlugins[p.id].values) || p.values || {}, schema: p.schema })) {
      host.dataset.stamp = componentStamp({ values: (draftPlugins[p.id] && draftPlugins[p.id].values) || p.values || {}, schema: p.schema });
      host.innerHTML = pluginFormHtml(p);
      bindPluginForm(host, p);
    } else if (host && !host.childElementCount) {
      host.innerHTML = pluginFormHtml(p);
      bindPluginForm(host, p);
    }
  });
  nav.querySelectorAll('.stab[data-tab^="plug-"]').forEach(stab => {
    const id = stab.dataset.tab.slice(5);
    if (live.has(id)) return;
    const tab = stab.dataset.tab;
    stab.remove();
    const panel = document.getElementById('tab-' + tab);
    if (panel) panel.remove();
  });
  placePluginNav();
}
function placePluginNav() {
  const nav = document.getElementById('settings-nav');
  if (!nav) return;
  const plugins = nav.querySelector('.stab[data-tab="plugins"]');
  const reset = nav.querySelector('.stab[data-tab="reset"]');
  if (!plugins || !reset) return;
  let top = document.getElementById('nav-split-plugins');
  let bottom = document.getElementById('nav-split-reset');
  if (!top) {
    top = document.createElement('div');
    top.className = 'nav-split';
    top.id = 'nav-split-plugins';
    top.setAttribute('aria-hidden', 'true');
  }
  if (!bottom) {
    bottom = document.createElement('div');
    bottom.className = 'nav-split';
    bottom.id = 'nav-split-reset';
    bottom.setAttribute('aria-hidden', 'true');
  }
  const rows = [...nav.querySelectorAll('.stab')].filter(stab => {
    const tab = stab.dataset.tab || '';
    return tab.indexOf('plug-') === 0 || tab.indexOf('ext-') === 0;
  });
  plugins.after(top);
  let cursor = top;
  rows.forEach(row => { cursor.after(row); cursor = row; });
  cursor.after(bottom);
  bottom.after(reset);
  top.hidden = rows.length === 0;
}
function openPlugin(id) {
  const plug = (componentsCache.plugins || []).find(p => p.id === id);
  if (id === 'plugin_web_ui') {
    selectedPluginId = null;
    renderPluginsList();
    closePluginModal();
    openSettingsAt('interface', null);
    return;
  }
  if (!plug || !pluginHasOwnSettings(plug)) return;
  selectedPluginId = id;
  renderPluginsList();
  mountPluginTabs();
  closePluginModal();
  openSettingsAt('plug-' + id, null);
  if (id === 'plugin_skill_manager') refreshSkillLibrary();
}
function closePluginModal() {
  const bg = document.getElementById('plugin-modal');
  if (bg) bg.classList.remove('on');
  document.body.classList.remove('modal-open');
  if (selectedPluginId) {
    selectedPluginId = null;
    renderPluginsList();
  }
}
function refreshOpenPlugin() {
  const bg = document.getElementById('plugin-modal');
  if (selectedPluginId && bg && bg.classList.contains('on')) openPlugin(selectedPluginId);
}
const KIT_UI_LANG = {
  plugin_web_ui: true,
  plugin_context_compact: true,
  plugin_plugin_manager: true,
  plugin_skill_manager: true,
};
function pluginKeepsOwnLanguage(pluginId) {
  if (!pluginId || !KIT_UI_LANG[pluginId]) return true;
  const rows = (typeof componentsCache !== 'undefined' && componentsCache && componentsCache.plugins) || [];
  const row = rows.find(item => item && item.id === pluginId);
  return !!(row && row.schema && row.schema.translate === false);
}
function pluginText(pluginId, text, fieldKey) {
  const raw = text == null ? '' : String(text);
  if (pluginKeepsOwnLanguage(pluginId) && fieldKey !== 'listed' && fieldKey !== 'enabled') return raw;
  return translate(raw);
}
function fieldBlock(f, draft, pluginId) {
  const val = draft.values[f.key] !== undefined ? draft.values[f.key] : f.default;
  const label = pluginText(pluginId, f.label || '', f.key);
  const tip = pluginText(pluginId, f.description || '', f.key);
  const tipHtml = tip ? '<span class="info-tip" tabindex="0" data-tip="' + esc(tip) + '">i</span>' : '';
  if (f.source === 'providers' || f.source === 'models') {
    const note = f.source === 'models' ? '<p class="hint" data-model-note></p>' : '';
    return '<div class="field"><label class="lbl">' + esc(label) + tipHtml + '</label><select class="input-std" data-fk="' + esc(f.key) + '" data-source="' + esc(f.source) + '"></select>' + note + '</div>';
  }
  if (f.unit_key) {
    const unit = draft.values[f.unit_key] || 'minutes';
    const opts = ['seconds', 'minutes', 'hours'].map(name => '<option value="' + name + '"' + (unit === name ? ' selected' : '') + '>' + name + '</option>').join('');
    return '<div class="field"><label class="lbl">' + esc(label) + tipHtml + '</label><div class="row"><input class="input-std" type="number" min="1" step="1" data-fk="' + esc(f.key) + '" value="' + esc(val ?? '') + '" style="flex:1"/><select data-fk="' + esc(f.unit_key) + '" style="width:110px">' + opts + '</select></div></div>';
  }
  if (f.type === 'bool') {
    return '<div class="field field-check"><label class="check-line"><input type="checkbox" class="soft-check" data-fk="' + esc(f.key) + '"' + (val ? ' checked' : '') + '/><span>' + esc(label) + '</span>' + tipHtml + '</label></div>';
  }
  let control = '';
  if (f.type === 'select' && f.options && f.options.length) {
    control = '<select data-fk="' + esc(f.key) + '" class="input-std">';
    f.options.forEach(o => {
      const ov = o.value != null ? o.value : o;
      const ol = pluginText(pluginId, o.label != null ? o.label : String(ov), f.key);
      control += '<option value="' + esc(ov) + '"' + (String(val) === String(ov) ? ' selected' : '') + '>' + esc(ol) + '</option>';
    });
    control += '</select>';
  } else if (f.type === 'text') {
    const note = f.readonly ? ' is-note" readonly' : '"';
    control = '<textarea class="input-std plug-text' + note + ' rows="4" data-fk="' + esc(f.key) + '">' + esc(val ?? '') + '</textarea>';
  } else if (f.type === 'path') {
    control = '<div class="path-pick"><input class="input-std" data-fk="' + esc(f.key) + '" value="' + esc(val ?? '') + '"/><button type="button" class="ghost" data-pick="' + esc(f.key) + '">' + esc(translate('Browse…')) + '</button></div>';
  } else {
    const secret = /password/i.test(f.key || '');
    control = '<input class="input-std" type="' + (secret ? 'password' : (f.type === 'int' || f.type === 'float' ? 'number' : 'text')) + '"' + (secret ? ' autocomplete="off"' : numAttrs(f)) + ' data-fk="' + esc(f.key) + '" value="' + esc(val ?? '') + '"/>';
  }
  return '<div class="field"><label class="lbl">' + esc(label) + tipHtml + '</label>' + control + '</div>';
}
const SKILL_FORM_HIDE = {
  import_source: 1,
  replace_existing: 1,
  search_query: 1,
  search_hits: 1,
  skill_id: 1,
  library: 1,
  enabled: 1,
  listed: 1,
};
function skillManagerHtml(p) {
  const draft = draftPlugins[p.id] || { values: Object.assign({}, p.values || {}) };
  const allFields = (p.schema && p.schema.fields) || [];
  const fields = allFields.filter(f => f && !SKILL_FORM_HIDE[f.key]);
  let html = '';
  if (fields.length) {
    html += '<div class="set-cols"><div class="set-group span-2">';
    html += '<div class="field-grid">';
    fields.forEach(f => { html += fieldBlock(f, draft, p.id); });
    html += '</div></div></div>';
  }
  html += '<div class="plugin-catalog skill-catalog">';
  html += '<div class="path-pick">';
  html += '<input class="input-std" id="skill-query" data-i18n-placeholder="pluginRepoPh" placeholder="' + esc(t('pluginRepoPh')) + '" autocomplete="off"/>';
  html += '<button type="button" id="skill-search" title="' + esc(t('pluginSearch')) + '" aria-label="' + esc(t('pluginSearch')) + '">';
  html += '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6"/><path d="M20 20l-3.5-3.5"/></svg>';
  html += '</button>';
  html += '<button type="button" id="skill-install">' + esc(t('pluginInstall')) + '</button>';
  html += '</div>';
  html += '<div id="skill-search-hits" class="plugin-hits"></div>';
  html += '</div>';
  html += '<div class="tools-list" id="skill-library"></div>';
  return html;
}
function skillIncludeProject() {
  const box = document.querySelector('#tab-plug-plugin_skill_manager [data-fk="include_project"]');
  if (!box) return null;
  return !!box.checked;
}
function skillBlockCritical() {
  const box = document.querySelector('#tab-plug-plugin_skill_manager [data-fk="block_critical"]');
  if (!box) return null;
  return !!box.checked;
}
async function refreshSkillLibrary() {
  const box = document.getElementById('skill-library');
  if (!box) return;
  const include = skillIncludeProject();
  const query = include === null ? '' : ('?include_project=' + (include ? '1' : '0'));
  const data = await api('/api/skills' + query);
  box.innerHTML = '';
  if (!data || data.ok === false) {
    box.innerHTML = '<div class="empty"></div>';
    box.querySelector('.empty').textContent = (data && data.error) || t('error');
    return;
  }
  const skills = data.skills || [];
  if (!skills.length) {
    box.innerHTML = '<div class="empty"></div>';
    box.querySelector('.empty').textContent = t('skillsEmpty');
    return;
  }
  skills.forEach(skill => {
    const row = document.createElement('div');
    row.className = 'tool-row skill-row';
    const main = document.createElement('div');
    main.className = 'skill-main';
    const name = document.createElement('span');
    name.className = 'tname';
    name.textContent = skill.name || skill.id;
    main.appendChild(name);
    const repo = skill.repo || (skill.origin === 'project' ? skill.id : '');
    if (repo && repo !== (skill.name || skill.id)) {
      const sub = document.createElement('span');
      sub.className = 'tdesc';
      sub.textContent = repo;
      main.appendChild(sub);
    }
    const ops = document.createElement('span');
    ops.className = 'plugin-ops';
    const sw = document.createElement('input');
    sw.type = 'checkbox';
    sw.className = 'soft-check';
    sw.checked = skill.enabled !== false;
    sw.title = skill.enabled === false ? t('skillOn') : t('skillOff');
    sw.addEventListener('change', async () => {
      const result = await api('/api/skills/state', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: skill.id, enabled: sw.checked, include_project: skillIncludeProject() }),
      });
      if (!result || result.ok === false) {
        toast((result && (result.error || result.message)) || t('error'), true);
        sw.checked = !sw.checked;
        return;
      }
      refreshSkillLibrary();
    });
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'ghost icon-btn';
    del.title = t('pluginRemove');
    del.disabled = skill.origin === 'project';
    del.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16"/><path d="M9 7V5h6v2"/><path d="M8 7l1 12h6l1-12"/></svg>';
    del.addEventListener('click', async () => {
      if (del.disabled) return;
      if (!(await askConfirm(t('skillRemoveAsk'), { danger: true, ok: t('pluginRemove') }))) return;
      const result = await api('/api/skills/remove', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: skill.id, include_project: skillIncludeProject() }),
      });
      if (!result || result.ok === false) {
        toast((result && (result.error || result.message)) || t('error'), true);
        return;
      }
      toast(result.message || t('pluginReady'));
      refreshSkillLibrary();
    });
    ops.appendChild(sw);
    ops.appendChild(del);
    row.appendChild(main);
    row.appendChild(ops);
    box.appendChild(row);
  });
}
function bindSkillManager(panel) {
  const query = panel.querySelector('#skill-query');
  const hits = panel.querySelector('#skill-search-hits');
  const search = panel.querySelector('#skill-search');
  const install = panel.querySelector('#skill-install');
  const runSearch = async () => {
    if (!hits) return;
    hits.innerHTML = '';
    const found = await api('/api/skills/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: (query && query.value) || '' }),
    });
    if (!found || found.ok === false) {
      toast((found && found.error) || t('error'), true);
      return;
    }
    const repos = found.repos || [];
    if (!repos.length) { hits.textContent = t('pluginNoMatches'); return; }
    repos.forEach(repo => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'ghost plugin-hit';
      const desc = repo.description ? (' · ' + repo.description) : '';
      row.textContent = (repo.full_name || '') + desc;
      row.addEventListener('click', () => { if (query) query.value = repo.full_name || ''; });
      hits.appendChild(row);
    });
  };
  if (query) query.addEventListener('keydown', ev => {
    if (ev.key !== 'Enter') return;
    ev.preventDefault();
    runSearch();
  });
  if (search) search.addEventListener('click', runSearch);
  if (install) install.addEventListener('click', async () => {
    const source = (query && query.value || '').trim();
    if (!source) return;
    const result = await api('/api/skills/install', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        source: source,
        block_critical: skillBlockCritical(),
        include_project: skillIncludeProject(),
      }),
    });
    if (!result || result.ok === false) {
      toast((result && (result.error || result.message)) || t('error'), true);
      return;
    }
    toast(result.message || t('pluginReady'));
    refreshSkillLibrary();
  });
  const project = panel.querySelector('[data-fk="include_project"]');
  if (project) project.addEventListener('change', () => refreshSkillLibrary());
  refreshSkillLibrary();
}
function pluginFormHtml(p) {
  if (p && p.id === 'plugin_skill_manager') return skillManagerHtml(p);
  const draft = draftPlugins[p.id] || { values: Object.assign({}, p.values || {}) };
  const allFields = (p.schema && p.schema.fields) || [];
  const unitKeys = new Set(allFields.filter(f => f.unit_key).map(f => f.unit_key));
  const fields = allFields.filter(f => fieldVisible(f, draft.values, allFields) && !unitKeys.has(f.key));
  let html = '';
  const actions = p.actions || [];
  if (actions.length) {
    html += '<div class="plugin-actions">';
    actions.forEach(action => {
      html += '<button type="button" class="save-active" data-action="' + esc(action.id) + '">' + esc(pluginText(p.id, action.label || action.id, '')) + '</button>';
    });
    html += '</div>';
  }
  const groups = [];
  fields.forEach(f => {
    const key = f.group || 'general';
    let group = groups.find(item => item.key === key);
    if (!group) { group = { key: key, fields: [] }; groups.push(group); }
    group.fields.push(f);
  });
  if (groups.length) html += '<div class="set-cols">';
  groups.forEach(group => {
    const texts = group.fields.filter(f => f.type === 'text');
    const shorts = group.fields.filter(f => f.type !== 'text');
    const wide = texts.length > 0 || shorts.length > 1;
    html += '<div class="set-group' + (wide ? ' span-2' : '') + '">';
    if (group.key !== 'general') {
      const title = group.key.replace(/_/g, ' ').replace(/\b\w/g, ch => ch.toUpperCase());
      html += '<h3>' + esc(pluginText(p.id, title, '')) + '</h3>';
    }
    if (shorts.length > 1) html += '<div class="field-grid">';
    shorts.forEach(f => { html += fieldBlock(f, draft, p.id); });
    if (shorts.length > 1) html += '</div>';
    texts.forEach(f => { html += fieldBlock(f, draft, p.id); });
    html += '</div>';
  });
  if (groups.length) html += '</div>';
  if (!fields.length && !actions.length) html += '<div class="empty">No settings</div>';
  return html;
}
function bindPluginForm(panel, p) {
  const id = p.id;
  if (!draftPlugins[id]) draftPlugins[id] = { values: Object.assign({}, p.values || {}) };
  const redraw = () => { panel.innerHTML = pluginFormHtml(p); bindPluginForm(panel, p); };
  panel.querySelectorAll('[data-fk]').forEach(inp => {
    const ev = (inp.type === 'checkbox' || inp.tagName === 'SELECT') ? 'change' : 'input';
    inp.addEventListener(ev, () => {
      let v;
      if (inp.type === 'checkbox') v = inp.checked;
      else if (inp.type === 'number') v = Number(inp.value);
      else v = inp.value;
      draftPlugins[id].values[inp.dataset.fk] = v;
      if (inp.dataset.fk === 'model_strategy') {
        syncAgentStrategy(panel);
        fillKerniqModels(panel, id);
      }
      if (inp.dataset.fk === 'enabled') renderToolsList();
      if (inp.dataset.fk === 'slot_count') redraw();
      else {
        if (inp.dataset.fk === 'target_mode' || inp.dataset.fk === 'trigger_percent' || inp.dataset.fk === 'target_percent') syncCompactLimit(panel);
        markSettingsDirty();
      }
    });
  });
  panel.querySelectorAll('[data-pick]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const picked = await api('/api/fs/pick_folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (!picked || picked.cancelled) return;
      if (picked.error) { toast(String(picked.error), true); return; }
      const input = panel.querySelector('[data-fk="' + btn.dataset.pick + '"]');
      if (input && picked.path) {
        input.value = picked.path;
        draftPlugins[id].values[btn.dataset.pick] = picked.path;
        markSettingsDirty();
      }
    });
  });
  panel.querySelectorAll('[data-action]').forEach(btn => {
    btn.addEventListener('click', () => runPluginAction(id, btn.dataset.action, btn));
  });
  panel.querySelectorAll('select[data-fk]').forEach(inp => {
    if (inp.dataset.source) return;
    const cur = draftPlugins[id].values[inp.dataset.fk];
    const text = cur == null ? '' : String(cur);
    const match = [...inp.options].some(o => o.value === text);
    if (match) return;
    if (text) {
      const extra = document.createElement('option');
      extra.value = text;
      extra.textContent = text;
      inp.appendChild(extra);
      inp.value = text;
      return;
    }
    if (inp.options.length) draftPlugins[id].values[inp.dataset.fk] = inp.value;
  });
  syncCompactLimit(panel);
  syncAgentStrategy(panel);
  fillKerniqPickers(panel, id);
  if (id === 'plugin_skill_manager') bindSkillManager(panel);
}
function syncAgentStrategy(panel) {
  const strategy = panel.querySelector('[data-fk="model_strategy"]');
  if (!strategy) return;
  const swap = strategy.value === 'swap';
  ['background_provider', 'background_model'].forEach(key => {
    const input = panel.querySelector('[data-fk="' + key + '"]');
    const field = input && input.closest('.field');
    if (field) field.hidden = !swap;
  });
}
async function fillKerniqPickers(panel, pluginId) {
  const providerSel = panel.querySelector('[data-source="providers"]');
  const modelSel = panel.querySelector('[data-source="models"]');
  if (!providerSel && !modelSel) return;
  const draft = draftPlugins[pluginId];
  if (typeof providerCatalog === 'undefined' || !providerCatalog.length) {
    try { await loadProviderCatalog((settings && settings.api && settings.api.provider) || 'lm_studio'); } catch (_) {}
  }
  if (providerSel) {
    const current = (draft && draft.values && draft.values.background_provider) || providerSel.value || '';
    const agent = (settings && settings.api && settings.api.provider) || '';
    providerSel.innerHTML = '';
    const same = document.createElement('option');
    same.value = '';
    same.textContent = agent ? ('Same as Agent (' + agent + ')') : 'Same as Agent';
    providerSel.appendChild(same);
    (providerCatalog || []).forEach(row => {
      const option = document.createElement('option');
      option.value = row.id;
      option.textContent = row.label || row.id;
      providerSel.appendChild(option);
    });
    providerSel.value = [...providerSel.options].some(option => option.value === current) ? current : '';
    if (draft) draft.values.background_provider = providerSel.value;
    if (!providerSel.dataset.wired) {
      providerSel.dataset.wired = '1';
      providerSel.addEventListener('change', () => fillKerniqModels(panel, pluginId));
    }
  }
  await fillKerniqModels(panel, pluginId);
}
async function fillKerniqModels(panel, pluginId) {
  const modelSel = panel.querySelector('[data-source="models"]');
  if (!modelSel) return;
  const draft = draftPlugins[pluginId];
  const providerSel = panel.querySelector('[data-source="providers"]');
  const agentProvider = (settings && settings.api && settings.api.provider) || '';
  const provider = (providerSel && providerSel.value) || agentProvider;
  const note = panel.querySelector('[data-model-note]');
  const spec = (providerCatalog || []).find(row => row.id === provider);
  const body = { provider: provider };
  if (provider && provider === agentProvider && settings && settings.api) {
    if (settings.api.base_url) body.base_url = settings.api.base_url;
    if (settings.api.api_token) body.api_token = settings.api.api_token;
  } else if (spec && spec.default_base_url) {
    body.base_url = spec.default_base_url;
  }
  let data = { models: [], reachable: false, error: 'This provider did not answer.' };
  try {
    const response = await fetch('/api/models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(8000),
    });
    data = JSON.parse(await response.text());
  } catch (_) {
    data = { models: [], reachable: false, error: 'timed out' };
  }
  const current = (draft && draft.values && draft.values.background_model) || '';
  modelSel.innerHTML = '';
  const same = document.createElement('option');
  same.value = '';
  const agentModel = (settings && settings.api && settings.api.model) || '';
  same.textContent = agentModel ? ('Same as Agent (' + agentModel + ')') : 'Same as Agent';
  modelSel.appendChild(same);
  if (!data || data.reachable === false || data.error) {
    if (note) note.textContent = 'This provider did not answer. Open the Agent tab and set it up there.';
  } else if (note) {
    note.textContent = '';
  }
  (data.models || []).forEach(row => {
    const id = row.id || row.name;
    if (!id) return;
    const option = document.createElement('option');
    option.value = id;
    option.textContent = id;
    modelSel.appendChild(option);
  });
  if (current && ![...modelSel.options].some(option => option.value === current)) {
    const extra = document.createElement('option');
    extra.value = current;
    extra.textContent = current;
    modelSel.appendChild(extra);
  }
  modelSel.value = [...modelSel.options].some(option => option.value === current) ? current : '';
  if (draft) draft.values.background_model = modelSel.value;
  const strategy = panel.querySelector('[data-fk="model_strategy"]');
  if (note && !note.textContent && strategy && strategy.value === 'swap' && !modelSel.value) {
    note.textContent = "Pick the agents' model.";
  }
}
function liveKerniqSettings() {
  const snap = {
    api: (typeof liveApiSettings === 'function') ? liveApiSettings() : Object.assign({}, (settings && settings.api) || {}),
    agent: Object.assign({}, (settings && settings.agent) || {}),
    chat: Object.assign({}, (settings && settings.chat) || {}),
    prompt: Object.assign({}, (settings && settings.prompt) || {}),
  };
  const num = (id) => {
    const el = document.getElementById(id);
    if (!el || el.value === '') return null;
    const n = Number(el.value);
    return isFinite(n) ? n : null;
  };
  const iter = num('s-max-iter');
  if (iter != null) snap.agent.max_iterations = iter;
  const timeout = document.getElementById('s-timeout');
  const unit = document.getElementById('s-timeout-unit');
  if (timeout && timeout.value !== '' && unit) {
    const n = Number(timeout.value) || 0;
    snap.agent.timeout_seconds = unit.value === 'm' ? n * 60 : unit.value === 'h' ? n * 3600 : n;
  }
  const retries = num('s-loop-retries');
  if (retries != null) snap.agent.loop_retries = retries;
  const temp = num('s-api-temp');
  if (temp != null) snap.api.temperature = temp;
  const maxTok = document.getElementById('s-api-max-tokens');
  if (maxTok) snap.api.max_tokens = maxTok.value === '' ? null : Number(maxTok.value);
  const split = document.getElementById('s-split-models');
  if (split) snap.api.split_models = !!split.checked;
  const act = document.getElementById('s-act-model');
  if (act) snap.api.act_model = act.value || '';
  const bin = document.getElementById('s-binary-path');
  if (bin) snap.api.binary_path = bin.value || '';
  const modeAutoEl = document.getElementById('s-mode-auto');
  if (modeAutoEl) snap.chat.mode_auto = !!modeAutoEl.checked;
  const compose = document.getElementById('s-compose-plan');
  if (compose) snap.chat.compose_plan = !!compose.checked && (typeof planComposeAvailable !== 'function' || planComposeAvailable());
  const autoAct = document.getElementById('s-auto-act');
  if (autoAct) snap.chat.auto_act_after_plan = !!autoAct.checked;
  const lang = document.getElementById('s-chat-lang');
  if (lang && lang.value) snap.chat.response_language = lang.value;
  const streaming = document.getElementById('s-chat-streaming');
  if (streaming) snap.chat.streaming = !!streaming.checked;
  return snap;
}
let benchHiddenKey = '';
let benchLastKey = '';
function benchKey(state) {
  if (!state || !state.status || state.status === 'idle') return '';
  return [state.status, state.index || '', state.model || '', state.slot || '', state.error || ''].join('|');
}
function benchNote(state) {
  const el = document.getElementById('bench-note');
  const text = document.getElementById('bench-note-text');
  if (!el || !text) return;
  const status = state && state.status;
  const key = benchKey(state);
  benchLastKey = key;
  if (!status || status === 'idle') { el.hidden = true; el.className = 'bench-note'; benchHiddenKey = ''; return; }
  if (benchHiddenKey && benchHiddenKey === key) { el.hidden = true; return; }
  if (benchHiddenKey && benchHiddenKey !== key) benchHiddenKey = '';
  el.hidden = false;
  el.className = 'bench-note on' + (status === 'done' ? ' done' : status === 'failed' ? ' failed' : '');
  if (status === 'running') {
    const model = state.model ? ' · ' + state.model : '';
    const slot = state.slot ? ' · ' + translate('task') + ' ' + state.slot + '/' + (state.slots || '') : '';
    const index = state.total ? ' (' + (state.index || 0) + '/' + state.total + ')' : '';
    text.textContent = 'Benchmark is running in the background.' + index + model + slot;
  } else if (status === 'done') {
    text.textContent = 'Benchmark finished' + (state.folder ? ' · ' + state.folder : '');
  } else {
    text.textContent = 'Benchmark failed' + (state.error ? ': ' + state.error : '');
  }
}
document.getElementById('bench-note-hide')?.addEventListener('click', () => {
  benchHiddenKey = benchLastKey || 'hidden';
  const el = document.getElementById('bench-note');
  if (el) { el.hidden = true; el.className = 'bench-note'; }
});
let benchWatchTimer = 0;
async function watchBenchmark() {
  if (benchWatchTimer) { clearTimeout(benchWatchTimer); benchWatchTimer = 0; }
  const tick = async () => {
    let state = null;
    try { state = await api('/api/benchmark/active'); } catch (e) { state = null; }
    let id = '';
    try { id = sessionStorage.getItem('kerniq_benchmark_job') || ''; } catch (_) {}
    if (id) {
      try {
        const job = await api('/api/plugins/job?id=' + encodeURIComponent(id));
        if (job && job.status && job.status !== 'running' && (!state || state.status === 'running' || state.status === 'idle')) {
          state = { status: job.status === 'done' ? 'done' : 'failed', error: job.error || '', folder: (job.result && job.result.folder) || '' };
        }
      } catch (_) {}
    }
    benchNote(state);
    const running = state && state.status === 'running';
    if (!running) {
      try { sessionStorage.removeItem('kerniq_benchmark_job'); } catch (_) {}
      if (state && (state.status === 'done' || state.status === 'failed')) {
        benchWatchTimer = setTimeout(() => benchNote(null), 12000);
      }
      return;
    }
    benchWatchTimer = setTimeout(tick, 2000);
  };
  tick();
}
async function pollPluginJob(jobId) {
  for (let i = 0; i < 180; i++) {
    const job = await api('/api/plugins/job?id=' + encodeURIComponent(jobId));
    if (!job || job.error || (job.status && job.status !== 'running')) return job;
    await new Promise(resolve => setTimeout(resolve, 400));
  }
  return { error: 'Timed out' };
}
async function runPluginAction(pluginId, actionId, button) {
  if (button) button.disabled = true;
  const draft = draftPlugins[pluginId];
  if (draft) {
    await api('/api/component/settings', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind: 'plugin', id: pluginId, values: draft.values }),
    });
  }
  const started = await api('/api/plugins/action', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      plugin_id: pluginId,
      action_id: actionId,
      values: draft ? draft.values : {},
      client_settings: settings ? liveKerniqSettings() : null,
    }),
  });
  if (!started || started.error || !started.job_id) {
    toast((started && started.error) || translate('Could not start'), true);
    if (button) button.disabled = false;
    return;
  }
  if (pluginId === 'llm-benchmark') {
    try { sessionStorage.setItem('kerniq_benchmark_job', started.job_id); } catch (_) {}
    toast('Benchmark started');
    watchBenchmark();
    if (button) button.disabled = false;
    return;
  }
  const job = await pollPluginJob(started.job_id);
  if (button) button.disabled = false;
  if (!job || job.error || job.status === 'failed') {
    toast((job && (job.error || (job.result && job.result.error))) || t('error'), true);
    return;
  }
  const result = job.result || {};
  const text = result.summary || result.message || t('done');
  toast(text);
  if (draft && result.values && typeof result.values === 'object') {
    Object.keys(result.values).forEach(key => {
      draft.values[key] = result.values[key];
    });
  }
  if (result.reload) {
    delete draftPlugins[pluginId];
    const panel = document.getElementById('tab-plug-' + pluginId);
    const openHost = panel && panel.querySelector('.ext-host');
    if (openHost) delete openHost.dataset.stamp;
    await loadComponents();
    return;
  }
  const host = button && button.closest ? button.closest('#plugin-modal-body, .ext-host, .scard') : null;
  if (host && draft && result.values) {
    Object.keys(result.values).forEach(key => {
      const input = host.querySelector('[data-fk="' + key + '"]');
      if (!input) return;
      if (input.type === 'checkbox') input.checked = !!result.values[key];
      else input.value = result.values[key] == null ? '' : result.values[key];
    });
  }
  if (host) {
    let box = host.querySelector('.plugin-action-result');
    if (!box) {
      box = document.createElement('pre');
      box.className = 'plugin-action-result';
      host.appendChild(box);
    }
    box.textContent = text;
  }
}
function renderPluginDetail(id) { openPlugin(id); }
function syncCompactLimit(panel) {
  if (!panel) return;
  const mode = panel.querySelector('[data-fk="target_mode"]');
  const trigger = panel.querySelector('[data-fk="trigger_percent"]');
  const pctInput = panel.querySelector('[data-fk="target_percent"]');
  const tokenInput = panel.querySelector('[data-fk="target_tokens"]');
  const pctField = pctInput && pctInput.closest('.field');
  const tokenField = tokenInput && tokenInput.closest('.field');
  const tokens = !mode || mode.value === 'tokens';
  if (pctField) pctField.style.display = tokens ? 'none' : '';
  if (tokenField) tokenField.style.display = tokens ? '' : 'none';
  if (trigger && pctInput) {
    const cap = Math.max(20, Number(trigger.value || 85) - 1);
    if (Number(pctInput.value) >= Number(trigger.value || 85)) pctInput.value = String(cap);
    pctInput.max = String(cap);
  }
}
function renderResetLists() {
  const tl = document.getElementById('reset-tools-list');
  const pl = document.getElementById('reset-plugins-list');
  if (tl) {
    tl.innerHTML = '';
    (componentsCache.tools || []).forEach(t => {
      const d = document.createElement('div');
      d.className = 'reset-item';
      d.innerHTML = `<span>${esc(t.name)}</span><button class="secondary" data-id="${esc(t.id)}">Reset</button>`;
      d.querySelector('button').onclick = async () => {
        if (!await askConfirm(translate('Reset settings for this item?') + '\n' + t.name)) return;
        await api('/api/settings/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'tool', id: t.id }) });
        draftTools[t.id] = undefined;
        await loadComponents();
        toast('Reset: ' + t.name);
      };
      tl.appendChild(d);
    });
  }
  if (pl) {
    pl.innerHTML = '';
    (componentsCache.plugins || []).forEach(p => {
      const d = document.createElement('div');
      d.className = 'reset-item';
      d.innerHTML = `<span>${esc(p.name)}</span><button class="secondary" data-id="${esc(p.id)}">Reset</button>`;
      d.querySelector('button').onclick = async () => {
        if (!await askConfirm(translate('Reset settings for this item?') + '\n' + p.name)) return;
        await api('/api/settings/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'plugin', id: p.id }) });
        draftPlugins[p.id] = undefined;
        await loadComponents();
        toast('Reset: ' + p.name);
      };
      pl.appendChild(d);
    });
  }
}

async function saveAllSettings() {
  const toSec = () => {
    const n = Number(document.getElementById('s-timeout').value) || 120;
    const u = document.getElementById('s-timeout-unit').value;
    if (u === 'm') return n * 60;
    if (u === 'h') return n * 3600;
    return n;
  };
  const emptyNum = (id) => {
    const v = document.getElementById(id).value;
    if (v === '' || v == null) return null;
    return Number(v);
  };
  const agent = {
    workspace: document.getElementById('s-workspace').value,
    attachments: document.getElementById('s-attachments')?.value || './attachments',
    downloads: document.getElementById('s-downloads')?.value || './downloads',
    max_iterations: emptyNum('s-max-iter'),
    timeout_seconds: toSec(),
    undo_history_size: Number(document.getElementById('s-undo-size').value) || 100,
    loop_retries: Number(document.getElementById('s-loop-retries')?.value) || 4,
    host_freedom: window.KerniqHostFreedom ? KerniqHostFreedom.checked() : false,
    allow_elevated: !!document.getElementById('s-allow-elevated')?.checked,
    use_venv: serverModeOn() ? true : document.getElementById('s-leave-venv')?.checked !== false,
    site_filter_enabled: !!document.getElementById('s-site-filter')?.checked,
    site_filter_mode: document.getElementById('s-site-filter-mode')?.value === 'allow' ? 'allow' : 'deny',
    site_filter_hosts: document.getElementById('s-site-filter-hosts')?.value || '',
  };
  undoLimit = agent.undo_history_size;
  const apiBody = {
    provider: document.getElementById('s-provider').value,
    base_url: document.getElementById('s-base-url')
      ? document.getElementById('s-base-url').value
      : ((settings && settings.api && settings.api.base_url) || ''),
    api_token: document.getElementById('s-api-token')
      ? document.getElementById('s-api-token').value
      : ((settings && settings.api && settings.api.api_token) || ''),
    binary_path: document.getElementById('s-binary-path')
      ? document.getElementById('s-binary-path').value
      : ((settings && settings.api && settings.api.binary_path) || ''),
    model: document.getElementById('s-model')?.value || '',
    split_models: !!document.getElementById('s-split-models')?.checked,
    act_model: document.getElementById('s-act-model')?.value || document.getElementById('s-model')?.value || '',
    temperature: Number(document.getElementById('s-api-temp').value),
    max_tokens: emptyNum('s-api-max-tokens'),
    context_length: emptyNum('s-api-context'),
    auto_model_load: !!document.getElementById('s-auto-load')?.checked,
    model_load_action: document.getElementById('s-load-action')?.value || 'notify',
    model_sort: document.getElementById('s-model-sort')?.value || 'name',
    model_sort_dir: document.getElementById('s-model-sort-dir')?.value || 'asc',
    provider_descriptions: (settings && settings.api && settings.api.provider_descriptions) || {},
  };
  rememberProviderDraft(apiBody.provider, {
    base_url: apiBody.base_url,
    api_token: apiBody.api_token,
    model: apiBody.model,
    binary_path: apiBody.binary_path,
  });
  const prompt = {
    system_prompt: document.getElementById('s-system').value,
    include_tool_catalog: document.getElementById('s-include-tools').checked,
  };
  const chat = {
    streaming: document.getElementById('s-chat-streaming')?.checked !== false,
    show_reasoning_live: document.getElementById('s-chat-reasoning')?.checked !== false,
    empty_response_status: document.getElementById('s-chat-empty')?.checked !== false,
    generate_chat_title: !!document.getElementById('s-chat-title')?.checked,
    developer_mode: !!document.getElementById('s-chat-debug')?.checked,
    show_tool_details: !!document.getElementById('s-chat-debug')?.checked && !!document.getElementById('s-tool-details')?.checked,
    parallel_tools: !!document.getElementById('s-chat-debug')?.checked && !!document.getElementById('s-parallel-tools')?.checked,
    show_plan: document.getElementById('s-show-plan')?.checked !== false,
    send_key: document.getElementById('s-send-shift-enter')?.checked ? 'shift_enter' : 'enter',
    file_ops_only: !!document.getElementById('s-chat-fileops')?.checked,
    aggregate_tools: document.getElementById('s-chat-agg')?.checked !== false,
    auto_approve_up_to: document.getElementById('s-auto-approve')?.value || 'low',
    auto_act_after_plan: document.getElementById('s-auto-act')?.checked !== false,
    mode_auto: document.getElementById('s-mode-auto')?.checked !== false,
    compose_plan: planComposeAvailable() && !!document.getElementById('s-compose-plan')?.checked,
    response_language: document.getElementById('s-chat-lang')?.value || 'auto',
    read_only_external_attachments: document.getElementById('s-external-ro')?.checked !== false,
  };
  modeAuto = chat.mode_auto;
  applyModeSwitch();
  sendKeyMode = chat.send_key;
  const interfaceNow = (settings && settings.interface) || {};
  if (serverModeOn()) {
    await writeBrowserSettings({ agent, api: apiBody, prompt, chat, interface: interfaceNow });
  } else {
    await api('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ agent, api: apiBody, prompt, chat }) });
  }
  const langNow = (document.getElementById('ui-lang') && document.getElementById('ui-lang').value) || preferredLocale('');
  try { localStorage.setItem('kerniq.ui_locale', langNow); } catch (_) {}
  const uiDraft = draftPlugins['plugin_web_ui'] || (draftPlugins['plugin_web_ui'] = { values: {} });
  uiDraft.values = Object.assign({}, uiDraft.values, { ui_locale: langNow });
  const jobs = [];
  for (const t of (componentsCache.tools || [])) {
    const d = draftTools[t.id];
    if (!d) continue;
    const stamp = componentStamp(d);
    if (toolBaseline[t.id] === stamp) continue;
    jobs.push(api('/api/component/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'tool', id: t.id, values: d.values, enabled: d.enabled }) }).then(result => {
      if (!result || !result.error) toolBaseline[t.id] = stamp;
    }));
  }
  for (const pack of (componentsCache.packs || [])) {
    const intent = draftPacks[pack.id];
    if (!intent || typeof intent.forceEnabled !== 'boolean') continue;
    jobs.push(api('/api/component/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'pack', id: pack.id, values: {}, enabled: intent.forceEnabled }) }));
  }
  for (const p of (componentsCache.plugins || [])) {
    const d = draftPlugins[p.id];
    if (!d) continue;
    const stamp = componentStamp(d);
    if (pluginBaseline[p.id] === stamp) continue;
    jobs.push(api('/api/component/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'plugin', id: p.id, values: d.values }) }).then(result => {
      if (!result || !result.error) pluginBaseline[p.id] = stamp;
    }));
  }
  jobs.push(saveFolderLimits());
  await Promise.all(jobs);
  paintWorkspaceLabel(serverModeOn() ? '' : agent.workspace);
  applyServerChrome();
  settings = settings || {};
  settings.agent = Object.assign({}, settings.agent || {}, agent);
  settings.api = Object.assign({}, settings.api || {}, apiBody);
  settings.prompt = Object.assign({}, settings.prompt || {}, prompt);
  settings.chat = Object.assign({}, settings.chat || {}, chat);
  streamingEnabled = chat.streaming !== false;
  resetTps(!streamingEnabled);
  syncSettingLocks();
  const footerDraft = draftPlugins['plugin_web_ui'];
  if (footerDraft && footerDraft.values && footerDraft.values.show_footer === false) {
    document.getElementById('app-footer').classList.add('hidden');
  } else {
    document.getElementById('app-footer').classList.remove('hidden');
  }
  clearSettingsDirty();
  if (!serverModeOn()) {
    const loc = preferredLocale(draftPlugins['plugin_web_ui']?.values?.ui_locale || '');
    applyUiLocale(loc);
  }
  toast(t('saved'));
  await refreshTree();
  await refreshModelFooter();
}

document.getElementById('btn-settings-save').onclick = saveAllSettings;
document.getElementById('btn-settings-cancel').onclick = async () => {
  if (!settingsDirty) return;
  if (!await askConfirm(translate('Discard unsaved changes?'))) return;
  draftTools = {}; draftPlugins = {};
  await loadSettings();
  toast('Changes discarded');
  refreshModelFooter().catch(() => {});
};

(async () => {
  try {
    const d = await api('/api/languages');
    if (d && d.languages) {
      window.__RESPONSE_LANGS = d.languages;
      const langSel = document.getElementById('s-chat-lang');
      if (langSel && langSel.options.length < 5) {
        const cur = langSel.value || 'en';
        langSel.innerHTML = '';
        Object.keys(d.languages).forEach(k => {
          const o = document.createElement('option');
          o.value = k; o.textContent = d.languages[k];
          langSel.appendChild(o);
        });
        langSel.value = cur;
      }
    }
  } catch (e) {}
})();

/* server notice is a toast, not a bar */
document.getElementById('btn-factory-reset').onclick = async () => {
  if (!await askConfirm(translate('Reset every setting to the factory defaults?'), { danger: true, ok: translate('Reset everything'), title: translate('Reset settings') })) return;
  if (!await askConfirm(translate('This clears local settings and cannot be undone.'), { danger: true, ok: translate('Reset everything'), title: translate('Reset settings') })) return;
  await api('/api/settings/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope: 'all' }) });
  draftTools = {}; draftPlugins = {};
  await loadSettings();
  toast('Factory defaults applied');
};

/* workspace folder picker (best-effort) */
document.getElementById('btn-pick-ws').onclick = async () => {
  if (serverModeOn()) {
    toast('Each user stays in /workspace.', true);
    return;
  }
  const r = await api('/api/fs/pick_folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  if (r.error) { toast(r.error, true); return; }
  if (r.cancelled) return;
  if (r.path) {
    document.getElementById('s-workspace').value = r.path;
    markSettingsDirty();
  }
};
async function pickDataFolder(inputId) {
  if (serverModeOn() && !debugUnlocked()) return;
  const r = await api('/api/fs/pick_folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  if (r.error) { toast(r.error, true); return; }
  if (r.cancelled) return;
  const input = document.getElementById(inputId);
  if (r.path && input) {
    input.value = r.path;
    markSettingsDirty();
  }
}
const pickAtt = document.getElementById('btn-pick-att');
if (pickAtt) pickAtt.onclick = () => pickDataFolder('s-attachments');
const pickDl = document.getElementById('btn-pick-dl');
if (pickDl) pickDl.onclick = () => pickDataFolder('s-downloads');

function flashSetting(el) {
  if (!el) return;
  const field = el.closest ? el.closest('.field') : null;
  const target = (field && field.querySelector('input, select, textarea')) || el;
  target.classList.remove('settings-flash');
  void target.offsetWidth;
  try { target.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (_) {}
  target.classList.add('settings-flash');
  window.setTimeout(() => target.classList.remove('settings-flash'), 1600);
}
async function openSettingsAt(tab, focusId) {
  const view = document.getElementById('view-settings');
  const btn = document.getElementById('nav-settings');
  const already = settingsOpen();
  showView('settings');
  if (btn) {
    btn.classList.add('active-settings');
    btn.textContent = '✕';
    btn.title = 'Close settings';
  }
  const prov = document.getElementById('s-provider');
  if (!already && (!prov || !prov.options.length)) {
    try { await loadSettings(); } catch (_) {}
  }
  const stab = document.querySelector('.stab[data-tab="' + tab + '"]');
  if (stab) stab.click();
  if (focusId) window.setTimeout(() => {
    const panel = document.getElementById('tab-' + tab);
    const el = document.getElementById(focusId) || (panel && panel.querySelector('[data-fk="' + focusId + '"]'));
    flashSetting(el || panel);
  }, 40);
}
async function openContextSettings() {
  await openSettingsAt('plugins', null);
  if (!(componentsCache.plugins || []).length) {
    try { await loadComponents(); } catch (_) {}
  }
  const plugins = componentsCache.plugins || [];
  const plug = plugins.find(p => p.id === 'plugin_context_compact')
    || plugins.find(p => /compact|context/i.test(String(p.id || '') + String(p.name || '')));
  if (!plug) return;
  selectedPluginId = plug.id;
  renderPluginsList();
  openPlugin(plug.id);
  setTimeout(() => flashSetting(document.querySelector('#tab-plug-' + plug.id + ' [data-fk="trigger_percent"]')), 80);
}

/* nav */
document.getElementById('nav-logo').onclick = async () => {
  if (document.documentElement.dataset.phone === '1') {
    const open = !document.documentElement.classList.contains('chats-open');
    document.documentElement.classList.toggle('chats-open', open);
    document.body.classList.toggle('chats-open', open);
    return;
  }
  if (settingsDirty && !await askConfirm(translate('Settings are not saved. Leave anyway?'))) return;
  showView('main');
};
document.getElementById('nav-settings').onclick = () => {
  const btn = document.getElementById('nav-settings');
  const open = settingsOpen();
  if (open) {
    showView('main');
    btn.classList.remove('active-settings');
    btn.textContent = '⚙';
    btn.title = 'Settings';
    renderMessages();
  } else {
    showView('settings');
    btn.classList.add('active-settings');
    btn.textContent = '✕';
    btn.title = 'Close settings';
    loadSettings();
  }
};
document.getElementById('footer-provider').onclick = () => { openSettingsAt('api', 's-provider'); };
document.getElementById('footer-model').onclick = () => { openSettingsAt('api', 's-model'); };
document.getElementById('footer-ctx').onclick = () => { openSettingsAt('api', 's-api-context'); };
document.getElementById('footer-compact').onclick = () => { openContextSettings(); };
document.getElementById('top-workspace').onclick = () => { openSettingsAt('agent', 's-workspace'); };
document.getElementById('btn-toggle-explorer').onclick = () => { if (!layoutBusy) setExplorerCollapsed(!explorerCollapsed); };
document.getElementById('btn-toggle-chat').onclick = () => setChatCollapsed(!chatCollapsed);
const refreshTreeBtn = document.getElementById('btn-refresh-tree');
if (refreshTreeBtn) refreshTreeBtn.onclick = () => refreshTree();
document.getElementById('btn-new-chat').onclick = () => newChat(false);
const _refreshModelsBtn = document.getElementById('btn-refresh-models');
if (_refreshModelsBtn) _refreshModelsBtn.onclick = () => refreshModelsSelect(document.getElementById('s-model').value);

document.getElementById('s-show-hidden-plugins')?.addEventListener('change', (ev) => {
  showHiddenPlugins = !!ev.target.checked;
  renderPluginsList();
});
function pluginResult(result) {
  if (!result || result.ok === false || result.error) {
    toast((result && (result.error || result.message)) || t('error'), true);
    return;
  }
  toast(result.message || t('pluginReady'));
  if (result.restart) toast(t('pluginRestart'));
  loadComponents().then(() => { if (typeof mountPluginTabs === 'function') mountPluginTabs(); }).catch(() => {});
}
document.getElementById('plugin-repo')?.addEventListener('keydown', (ev) => {
  if (ev.key !== 'Enter') return;
  ev.preventDefault();
  document.getElementById('plugin-search')?.click();
});
document.getElementById('plugin-search')?.addEventListener('click', async () => {
  const q = document.getElementById('plugin-repo');
  const hits = document.getElementById('plugin-search-hits');
  if (!hits) return;
  hits.innerHTML = '';
  const found = await api('/api/plugins/search', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: (q && q.value) || '' }),
  });
  if (!found || found.ok === false) { toast((found && found.error) || t('error'), true); return; }
  const repos = found.repos || [];
  if (!repos.length) { hits.textContent = t('pluginNoMatches'); return; }
  repos.forEach(repo => {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'ghost plugin-hit';
    row.textContent = repo.full_name + (repo.description ? ' – ' + repo.description : '');
    row.addEventListener('click', () => { if (q) q.value = repo.full_name; });
    hits.appendChild(row);
  });
});
document.getElementById('plugin-install')?.addEventListener('click', async () => {
  const q = document.getElementById('plugin-repo');
  const repo = (q && q.value || '').trim();
  if (!repo) return;
  const result = await api('/api/plugins/install', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ repo: repo }),
  });
  pluginResult(result);
});
document.getElementById('plugin-updates')?.addEventListener('click', async () => {
  const box = document.getElementById('plugin-update-list');
  const data = await api('/api/plugins/updates', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  pluginUpdateMap = {};
  (data.updates || []).forEach(row => { pluginUpdateMap[row.plugin_id] = row; });
  renderPluginsList();
  if (!box) return;
  box.innerHTML = '';
  (data.updates || []).filter(row => row.kind !== 'kit').forEach(row => {
    const line = document.createElement('div');
    line.className = 'plugin-hit';
    line.textContent = (row.name || row.plugin_id) + ' – ' + (row.note || row.error || '');
    if (row.update && row.repo) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = t('pluginUpdateReady');
      btn.addEventListener('click', async () => {
        const body = row.kind === 'path' ? { path: row.repo, force: true } : { repo: row.repo, force: true };
        pluginResult(await api('/api/plugins/install', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }));
      });
      line.appendChild(btn);
    }
    box.appendChild(line);
  });
});
document.addEventListener('click', async (ev) => {
  const link = ev.target.closest && ev.target.closest('.settings-link');
  if (link) {
    ev.preventDefault();
    openSettingsAt(link.dataset.tab, link.dataset.focus);
    return;
  }
  const btn = ev.target.closest && ev.target.closest('[data-plugin-remove]');
  if (!btn) return;
  const result = await api('/api/plugins/remove', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: btn.getAttribute('data-plugin-remove') }),
  });
  if (result && result.ok) {
    closePluginModal();
    openSettingsAt('plugins', null);
  }
  pluginResult(result);
});
function settingsHaystack() {
  const items = [];
  document.querySelectorAll('#settings-nav .stab').forEach(stab => {
    const tab = stab.dataset.tab;
    if (!tab) return;
    const tabLabel = ((stab.querySelector('.stab-tx') || stab).textContent || '').trim();
    const panel = document.getElementById('tab-' + tab);
    if (!panel) {
      items.push({ tab: tab, id: '', label: tabLabel, where: tabLabel });
      return;
    }
    let found = false;
    panel.querySelectorAll('.field, .field-check').forEach(field => {
      const labelEl = field.querySelector('.lbl, .check-line span');
      const label = ((labelEl && labelEl.textContent) || '').replace(/\s+/g, ' ').trim();
      const input = field.querySelector('input, select, textarea');
      const id = (input && (input.id || input.getAttribute('data-fk'))) || '';
      if (!label && !id) return;
      found = true;
      items.push({ tab: tab, id: id, label: label || id, where: tabLabel });
    });
    if (!found) items.push({ tab: tab, id: '', label: tabLabel, where: tabLabel });
  });
  return items;
}
function paintSettingsHits(hits) {
  const box = document.getElementById('settings-hits');
  if (!box) return;
  box.innerHTML = '';
  if (!hits.length) {
    box.hidden = false;
    box.textContent = t('settingsNoMatch');
    return;
  }
  box.hidden = false;
  hits.forEach(hit => {
    const b = document.createElement('button');
    b.type = 'button';
    const name = document.createElement('span');
    name.textContent = hit.label;
    const where = document.createElement('small');
    where.textContent = hit.where;
    b.appendChild(name);
    b.appendChild(where);
    b.addEventListener('click', () => {
      box.hidden = true;
      openSettingsAt(hit.tab, hit.id || null);
    });
    box.appendChild(b);
  });
}
function runSettingsSearch(jump) {
  const input = document.getElementById('settings-search');
  const box = document.getElementById('settings-hits');
  if (!input || !box) return;
  const words = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) { box.hidden = true; box.innerHTML = ''; return; }
  const hits = settingsHaystack().filter(item => {
    const hay = (item.label + ' ' + item.where + ' ' + item.id).toLowerCase();
    return words.every(word => hay.indexOf(word) >= 0);
  }).slice(0, 12);
  if (jump && hits.length) {
    box.hidden = true;
    openSettingsAt(hits[0].tab, hits[0].id || null);
    return;
  }
  paintSettingsHits(hits);
}
const settingsSearch = document.getElementById('settings-search');
if (settingsSearch) {
  settingsSearch.addEventListener('input', () => runSettingsSearch(false));
  settingsSearch.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { ev.preventDefault(); runSettingsSearch(true); }
    if (ev.key === 'Escape') {
      const box = document.getElementById('settings-hits');
      if (box) box.hidden = true;
    }
  });
}
document.getElementById('settings-nav')?.addEventListener('click', (ev) => {
  const s = ev.target.closest && ev.target.closest('.stab');
  if (!s || !s.dataset.tab) return;
  document.querySelectorAll('.stab').forEach(x => x.classList.remove('active'));
  s.classList.add('active');
  document.querySelectorAll('.tabp').forEach(p => p.style.display = 'none');
  const panel = document.getElementById('tab-' + s.dataset.tab);
  if (panel) panel.style.display = 'block';
  requestAnimationFrame(() => { if (typeof syncAllSegs === 'function') syncAllSegs(); });
});

async function resumeServerChat() {
  const c = currentChat();
  if (!c) return;
  let snap;
  try {
    snap = await api('/api/chat/snapshot?chat_id=' + encodeURIComponent(c.id));
  } catch (_) {
    return;
  }
  if (!snap || snap.error && !(snap.messages || []).length) return;
  const localLen = (c.messages || []).length;
  const serverLen = (snap.messages || []).length;
  if (!snap.active && serverLen <= localLen) return;
  if (snap.active && serverLen) {
    let lastUser = -1;
    c.messages.forEach((m, i) => { if (m.role === 'user') lastUser = i; });
    const prefix = lastUser > 0 ? c.messages.slice(0, lastUser) : [];
    c.messages = prefix.concat(snap.messages);
  } else if (serverLen) {
    c.messages = snap.messages;
  }
  saveChats();
  renderMessages();
  (snap.pending_approvals || []).forEach(showApproval);
  if (snap.active && snap.run_id) {
    running = true;
    setRunLock(true);
    currentRunId = snap.run_id;
    updateActionBtn();
    setStatus(statusLabel('processing'), true);
    await pollRun(snap.run_id, snap.cursor || 0, 45);
    finalizeLiveMessages();
    running = false;
    autoFooterModel = '';
    runModel = '';
    settlePlan();
    setRunLock(false);
    currentRunId = null;
    updateActionBtn();
    saveChats();
    renderMessages();
    refreshModelFooter().catch(() => {});
  }
}

/* init */
loadPanelWidths();
bindResizer('resizer-left', 'left');
bindResizer('resizer-right', 'right');
(async function bootChats() {
  await loadChatsFromServer();
  try { applyChatContextFooter(); } catch (_) {}
  if (!chatsLoaded) {
    toast(t('chatsLoadFailed'), true);
    renderChatList();
    renderMessages();
    return;
  }
  if (!chats.length) newChat(true);
  else { renderChatList(); renderMessages(); }
  applyStoredMode();
  try { await resumeServerChat(); } catch (_) {}
})();
clearEditor();
refreshTree();
bindSettingsDirty();
loadSettings();
(async () => {
  try {
    const d = await api('/api/languages');
    if (d && d.languages) {
      window.__RESPONSE_LANGS = d.languages;
      const langSel = document.getElementById('s-chat-lang');
      if (langSel && langSel.options.length < 5) {
        const cur = langSel.value || 'en';
        langSel.innerHTML = '';
        Object.keys(d.languages).forEach(k => {
          const o = document.createElement('option');
          o.value = k; o.textContent = d.languages[k];
          langSel.appendChild(o);
        });
        langSel.value = cur;
      }
    }
  } catch (e) {}
})();

/* server notice is a toast, not a bar */
updateActionBtn();
autoGrow();
startTreePoll();
(async () => {
  try { announceServer(await api('/api/server/info')); } catch (e) {}
})();
document.querySelector('.settings-actions').style.display = 'none';



