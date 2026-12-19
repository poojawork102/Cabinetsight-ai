/* CabinetSight front end — talks only to the local API (/api). No external requests. */
'use strict';
const API = '/api';
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  for (const c of kids) if (c != null) e.append(c);
  return e;
};
const state = { run: null, filter: 'ALL', sel: null };
const VERDICTS = ['FAIL', 'UNREADABLE', 'PASS', 'CLOSED', 'NOT_AUTOMATED'];
const LABEL = { FAIL: 'Fail', UNREADABLE: 'Unreadable', PASS: 'Pass', CLOSED: 'Closed', NOT_AUTOMATED: 'Not automated', ALL: 'All' };

function banner(msg, err = false) {
  const b = $('#banner');
  if (!msg) { b.hidden = true; return; }
  b.textContent = msg; b.className = 'banner' + (err ? ' err' : ''); b.hidden = false;
}
async function api(path, opts) {
  let r;
  try { r = await fetch(API + path, opts); }
  catch (e) { throw new Error('Cannot reach the CabinetSight backend. Start it with "python run.py" (no results are ever faked).'); }
  if (!r.ok) {
    let m = r.statusText;
    try { const j = await r.json(); m = j.detail || j.message || m; if (typeof m !== 'string') m = JSON.stringify(m); } catch (_) {}
    throw new Error(m);
  }
  return r.json();
}
function show(view) {
  for (const v of ['new', 'result', 'history']) $('#view-' + v).hidden = v !== view;
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.view === view));
  if (view === 'history') loadHistory();
  if (view === 'result') requestAnimationFrame(drawMarkers);
}
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => !t.disabled && show(t.dataset.view)));

/* ---------- health + checks ---------- */
async function boot() {
  const h = $('#health');
  try {
    const j = await api('/health');
    h.textContent = j.ocr_engine ? `online · ${j.ocr_engine}` : 'online · OCR unavailable';
    h.className = 'health ' + (j.ocr_engine ? 'ok' : 'bad');
    if (!j.ocr_engine) banner('No OCR engine is installed, so every text-based check will report UNREADABLE (never FAIL). Install requirements.txt.', true);
  } catch (e) { h.textContent = 'offline'; h.className = 'health bad'; banner(e.message, true); }
  try {
    const j = await api('/checks');
    const box = $('#check-list'); box.textContent = '';
    for (const c of j.checks) {
      const cb = el('input', { type: 'checkbox', value: c.id });
      cb.checked = !!c.enabled;
      box.append(el('label', { class: 'chip' + (c.enabled ? '' : ' off'), title: `${c.id} v${c.version}` }, cb, `${c.name}`));
    }
  } catch (_) { $('#check-list').textContent = 'unavailable'; }
}
function selectedChecks() { return [...document.querySelectorAll('#check-list input:checked')].map(i => i.value).join(','); }

/* ---------- run ---------- */
function busy(on, text) { $('#progress').hidden = !on; $('#progress-text').textContent = text || ''; $('#btn-run').disabled = on; $('#btn-sample').disabled = on; }
$('#form').addEventListener('submit', async ev => {
  ev.preventDefault(); banner('');
  const f = ev.target, fd = new FormData();
  for (const [k, v] of new FormData(f).entries()) {
    if (v instanceof File) { if (v.size) fd.append(k, v); } else fd.append(k, v);
  }
  fd.set('checks', selectedChecks());
  busy(true, 'Running checks — OCR on a CPU can take up to a minute…');
  try { showRun(await api('/runs', { method: 'POST', body: fd })); }
  catch (e) { banner(e.message, true); } finally { busy(false); }
});
$('#btn-sample').addEventListener('click', async () => {
  banner(''); busy(true, 'Running the bundled sample cabinet…');
  try {
    const s = await api('/samples');
    if (!s.samples.length) throw new Error('No bundled samples found.');
    const fd = new FormData(); fd.set('checks', selectedChecks()); fd.set('profile', $('select[name=profile]').value);
    showRun(await api(`/samples/${s.samples[0]}/run`, { method: 'POST', body: fd }));
  } catch (e) { banner(e.message, true); } finally { busy(false); }
});
$('#btn-recheck').addEventListener('click', () => $('#recheck-file').click());
$('#recheck-file').addEventListener('change', async ev => {
  const file = ev.target.files[0]; ev.target.value = '';
  if (!file || !state.run) return;
  const fd = new FormData(); fd.append('photo', file);
  banner('Re-checking…');
  try { const r = await api(`/runs/${state.run.run_id}/recheck`, { method: 'POST', body: fd }); banner(''); showRun(r); }
  catch (e) { banner(e.message, true); }
});

/* ---------- results ---------- */
function counts(run) {
  const c = {}; for (const r of run.results) c[r.verdict] = (c[r.verdict] || 0) + 1; return c;
}
function showRun(run) {
  state.run = run; state.filter = 'ALL'; state.sel = null;
  $('#tab-result').disabled = false;
  $('#r-title').textContent = run.project;
  const t = run.timings || {};
  $('#r-meta').textContent = `Run ${run.run_id} · ${new Date(run.created_at).toLocaleString()} · profile ${run.config_profile}` +
    (run.parent_run_id ? ` · re-check of ${run.parent_run_id}` : '') + (t.total_s ? ` · ${(+t.total_s).toFixed(1)} s` : '');
  $('#dl-xlsx').href = `${API}/runs/${run.run_id}/report.xlsx`; $('#dl-pdf').href = `${API}/runs/${run.run_id}/report.pdf`;
  const img = $('#photo'); img.onload = drawMarkers; img.src = run.photo_url || `${API}/runs/${run.run_id}/photo`;
  renderTiles(); renderFilters(); renderRows(); renderNotes(run);
  $('#declaration').textContent = [
    `Tool: CabinetSight ${run.plugin_versions ? '' : ''}(classical CV + OCR, no generative model)`,
    `Checks run: ${(run.checks_run || []).join(', ')}`,
    `Plug-in versions: ${JSON.stringify(run.plugin_versions || {})}`,
    `Thresholds: ${JSON.stringify(run.thresholds || {})}`,
    `Model/config hash: ${run.model_hash || '—'}`,
    `Perception: ${JSON.stringify(run.perception || {})}`,
    `Inputs: ${(run.inputs || []).map(i => `${i.role}=${i.filename} (sha256 ${i.sha256.slice(0, 12)}…)`).join('; ')}`
  ].join('\n');
  show('result');
}
function renderTiles() {
  const c = counts(state.run), box = $('#tiles'); box.textContent = '';
  const total = state.run.results.length;
  box.append(tile('ALL', total, 'Checks'));
  for (const v of ['PASS', 'FAIL', 'UNREADABLE', 'CLOSED', 'NOT_AUTOMATED']) if (c[v]) box.append(tile(v, c[v], LABEL[v]));
}
function tile(v, n, label) {
  return el('div', { class: `tile ${v}`, onclick: () => { state.filter = v; renderFilters(); renderRows(); } }, el('b', { text: String(n) }), el('span', { text: label }));
}
function renderFilters() {
  const c = counts(state.run), box = $('#filters'); box.textContent = '';
  for (const v of ['ALL', ...VERDICTS]) {
    if (v !== 'ALL' && !c[v]) continue;
    box.append(el('button', { class: 'f' + (state.filter === v ? ' on' : ''), type: 'button', onclick: () => { state.filter = v; renderFilters(); renderRows(); } }, `${LABEL[v]}${v === 'ALL' ? '' : ' ' + c[v]}`));
  }
}
function renderRows() {
  const box = $('#rows'); box.textContent = '';
  const rows = state.run.results.filter(r => state.filter === 'ALL' || r.verdict === state.filter)
    .sort((a, b) => VERDICTS.indexOf(a.verdict) - VERDICTS.indexOf(b.verdict) || a.row_no - b.row_no);
  if (!rows.length) box.append(el('p', { class: 'muted', text: 'Nothing in this view.' }));
  for (const r of rows) {
    const d = el('div', { class: `rw ${r.verdict}` + (state.sel === r.result_id ? ' sel' : ''), onclick: () => select(r.result_id) },
      el('div', { class: 't' }, el('span', { class: 'n', text: `${r.row_no}. ${r.name}` }), el('span', { class: `badge ${r.verdict}`, text: LABEL[r.verdict] || r.verdict })),
      el('div', { class: 'd', text: `Expected: ${r.expected} · Found: ${r.found}` }));
    if (r.detail) d.append(el('div', { class: 'd', text: r.detail }));
    if (r.reason_code) d.append(el('div', { class: 'code', text: `${r.reason_code} · confidence ${(r.confidence * 100).toFixed(0)}%` }));
    if (r.action && r.verdict !== 'PASS') d.append(el('div', { class: 'act', text: '→ ' + r.action }));
    if (r.evidence && r.evidence.snippet_path) {
      const ev = el('div', { class: 'ev' });
      if (r.evidence.before_snippet) ev.append(el('img', { src: `${API}/runs/${state.run.run_id}/evidence/${r.result_id}_before.png`, alt: 'before', loading: 'lazy' }));
      ev.append(el('img', { src: `${API}/runs/${state.run.run_id}/evidence/${r.result_id}.png`, alt: 'evidence', loading: 'lazy' }));
      d.append(ev);
    }
    box.append(d);
  }
}
function select(id) { state.sel = id; renderRows(); drawMarkers(); }
function drawMarkers() {
  const m = $('#markers'); m.textContent = '';
  if (!state.run || !$('#show-markers').checked) return;
  for (const r of state.run.results) {
    if (!r.box) continue;
    const [x, y, w, h] = r.box;
    const e = el('div', { class: `mk ${r.verdict}` + (state.sel === r.result_id ? ' sel' : ''), title: `${r.name}: ${r.verdict}`, onclick: () => select(r.result_id) });
    Object.assign(e.style, { left: x + '%', top: y + '%', width: w + '%', height: h + '%' });
    m.append(e);
  }
}
$('#show-markers').addEventListener('change', drawMarkers);
window.addEventListener('resize', drawMarkers);
function renderNotes(run) {
  const n = run.notes || [], ul = $('#notes'); ul.textContent = '';
  $('#notes-card').hidden = !n.length;
  for (const s of n) ul.append(el('li', { text: s }));
}

/* ---------- history ---------- */
async function loadHistory() {
  const body = $('#hist-body'); body.textContent = '';
  try {
    const j = await api('/runs');
    $('#hist-empty').hidden = j.runs.length > 0;
    for (const r of j.runs) {
      const tr = el('tr', {},
        el('td', { text: new Date(r.created_at).toLocaleString() }), el('td', { text: r.project }),
        el('td', { text: Object.entries(r.counts || {}).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(' · ') || '—' }),
        el('td', { text: r.parent_run_id || '' }),
        el('td', {}, el('a', { onclick: async () => { try { showRun(await api('/runs/' + r.run_id)); } catch (e) { banner(e.message, true); } } }, 'open')));
      body.append(tr);
    }
  } catch (e) { banner(e.message, true); }
}
boot();
