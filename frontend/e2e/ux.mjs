// Responsive layout, keyboard use, empty states, browser history and client-side secrets, against mocked API responses.
//   BASE_URL=http://localhost:8000 node e2e/ux.mjs
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';

const BASE = process.env.BASE_URL ?? 'http://localhost:8000';
const demo = new URL('../public/demo/', import.meta.url);
const run = JSON.parse(readFileSync(new URL('run.json', demo)));
const photo = readFileSync(new URL('photo.jpg', demo));
let failed = 0;
const check = (cond, m) => { console.log(cond ? 'ok   -' : 'FAIL -', m); if (!cond) failed++; };
const ID = ['CS-261226-000A', 'CS-261226-000B'];
const full = (i) => ({ ...run, run_id: ID[i], project: `Cabinet ${i}`, photo_url: `/api/runs/${ID[i]}/photo` });
const rows = ID.map((run_id, i) => ({ run_id, parent_run_id: i ? ID[0] : null, project: `Motor control cabinet line ${i}`, created_at: '2026-12-26T09:00:00Z', counts: { FAIL: 2, UNREADABLE: 9, PASS: 12, CLOSED: 4 }, total: 27 }));
const CHECKS = ['Device presence', 'Device labels', 'Wire ferrules', 'Photo alignment', 'Wire colour'].map((name, i) => ({ id: `c${i}`, ui_key: `c${i}`, name, version: '1', requires: [], enabled: i < 4 }));

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] });
async function open({ width = 1360, runs = rows, checksFail = false, reduced = false, hash = '', busy = false } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 800 }, reducedMotion: reduced ? 'reduce' : 'no-preference' });
  page.posts = 0;
  await page.route('**/api/**', (r) => {
    const p = new URL(r.request().url()).pathname;
    if (r.request().method() === 'POST') { page.posts++; return busy ? r.fulfill({ status: 429, headers: { 'retry-after': '20' }, json: { detail: 'Other inspections are still running. Please try again in about 20 seconds.' } }) : r.fulfill({ json: full(0) }); }
    if (p.endsWith('/health')) return r.fulfill({ json: { status: 'ok', version: 't', ocr_engine: 'easyocr 1.7.2', model_hash: '' } });
    if (p.endsWith('/checks')) return checksFail ? r.fulfill({ status: 500, json: { detail: 'x' } }) : r.fulfill({ json: { checks: CHECKS, profiles: [] } });
    if (p.endsWith('/photo') || p.includes('/evidence/')) return r.fulfill({ body: photo, contentType: 'image/jpeg' });
    if (p.endsWith('/api/runs')) return r.fulfill({ json: { runs, total: runs.length, next_cursor: null } });
    const i = ID.findIndex((x) => p.endsWith(x));
    return i < 0 ? r.fulfill({ status: 404, json: { detail: 'Unknown run' } }) : r.fulfill({ json: full(i) });
  });
  await page.goto(BASE + '/' + hash);
  await page.waitForSelector('main .card');
  return page;
}
const soon = (page, sel) => page.waitForSelector(sel, { timeout: 3000 }).then(() => true, () => false);
const overflow = (page) => page.evaluate(() => {
  const W = document.documentElement.clientWidth;
  const out = [...document.querySelectorAll('main *, header *')].filter((e) => { const b = e.getBoundingClientRect(); return b.width && !e.closest('.bar') && (b.right > W + 1 || b.left < -1); });
  return document.documentElement.scrollWidth - W + out.length;
});

const parts = {
  async responsive() {
    for (const width of [320, 375, 768, 1024, 1440]) {
      const page = await open({ width });
      await soon(page, '.chip'); await page.waitForTimeout(400);
      let bad = await overflow(page);
      await page.click('nav >> text=History'); await soon(page, '.hist-row'); await page.waitForTimeout(400);
      bad += await overflow(page);
      const overlap = await page.evaluate(() => [...document.querySelectorAll('.hist-row')].some((r) => {
        const range = document.createRange(); range.selectNodeContents(r.firstElementChild);
        const t = [...range.getClientRects()], b = [...r.querySelectorAll('.badge')].map((e) => e.getBoundingClientRect());
        return t.some((x) => b.some((y) => x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1));
      }));
      await page.locator('.hist-row button').first().click(); await soon(page, '.tiles'); await page.waitForTimeout(700);
      await page.locator('.row-main').first().click(); await page.waitForTimeout(400);
      bad += await overflow(page);
      const head = (await page.locator('header').boundingBox()).height;
      check(bad === 0 && !overlap, `${width}px: nothing overflows or overlaps on any screen (header ${Math.round(head)}px)`);
      await page.close();
    }
  },
  async keyboard() {
    const page = await open();
    let chooser = false;
    page.on('filechooser', () => { chooser = true; });     // registered well before use: interception is switched on asynchronously
    await soon(page, '.chip');
    const pick = page.getByRole('button', { name: /Cabinet photo.*choose/i });
    let opened = false;
    if (await pick.count()) { await pick.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(400); opened = chooser; }
    check(opened, 'the photo picker opens from the keyboard');
    await page.keyboard.press('Tab');
    check(await page.evaluate(() => { const c = getComputedStyle(document.activeElement); return c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 2; }), 'keyboard focus is clearly visible');
    await page.click('nav >> text=History'); await soon(page, '.hist-row');
    await page.locator('.hist-row button').first().focus(); await page.keyboard.press('Enter'); await soon(page, '.tiles'); await page.waitForTimeout(500);
    check(await page.evaluate(() => document.activeElement !== document.body && !!document.activeElement.closest('main')), 'focus moves into the opened run instead of being lost');
    const row = page.locator('.row-main').first();
    await row.focus(); await page.keyboard.press('Enter'); await soon(page, '.evidence img');
    check(await row.getAttribute('aria-expanded') === 'true', 'a finding announces that it is expanded');
    const zoom = page.locator('.evidence button').first();
    if (await zoom.count()) { await zoom.focus(); await page.keyboard.press('Enter'); }
    const dialog = await soon(page, '[role=dialog]');
    check(dialog && await page.evaluate(() => !!document.activeElement.closest('[role=dialog]')), 'evidence opens in a dialog that takes focus');
    await page.keyboard.press('Escape'); await page.waitForSelector('[role=dialog]', { state: 'detached', timeout: 4000 }).catch(() => {});   // the closing animation takes as long as it takes
    check(await page.locator('[role=dialog]').count() === 0 && await page.evaluate(() => !!document.activeElement.closest('.evidence')), 'Escape closes it and returns focus');
    await page.close();
  },
  async empty() {
    let page = await open({ runs: [] });
    await page.click('nav >> text=History'); await soon(page, 'text=No runs yet');
    await page.click('main button:has-text("Start an inspection")', { timeout: 2000 }).catch(() => {});
    check(await soon(page, '.drop'), 'an empty history leads to a new inspection');
    await page.close();
    page = await open({ checksFail: true });
    check(await soon(page, 'text=could not be loaded'), 'a failed checks list says so instead of staying blank');
    await page.close();
    page = await open();
    await soon(page, '.chip');
    for (let i = 0; i < 4; i++) await page.locator('.chip').nth(i).click();
    await page.locator('.drop input[type=file]').first().setInputFiles({ name: 'p.jpg', mimeType: 'image/jpeg', buffer: photo });
    await page.click('button:has-text("Run inspection")'); await page.waitForTimeout(500);
    check(page.posts === 0, 'with every check unticked, nothing runs');
    await page.close();
  },
  async startup() {
    const page = await open();
    let asked = 0;
    await page.route('**/api/health', (r) => r.fulfill({ json: { status: 'ok', version: 't', ocr_engine: ++asked > 1 ? 'easyocr 1.7.2' : null, model_hash: '' } }));
    await page.reload();
    const warned = await soon(page, '.health.warn');
    const recovered = await page.waitForSelector('.health.ok', { timeout: 9000 }).then(() => true, () => false);
    check(warned && recovered && await page.locator('.notice').count() === 0, 'a page opened before the text reader was ready corrects itself');
    await page.setViewportSize({ width: 1520, height: 786 });       // a 1080p laptop at 125 %
    const b = await page.locator('button:has-text("Run inspection")').boundingBox();
    check(b.y + b.height <= 786, 'Run inspection is on screen without scrolling');
    await page.close();
  },
  async honest() {
    const page = await open();
    const show = async (results) => {
      await page.route('**/api/runs/' + ID[0], (r) => r.fulfill({ json: { ...full(0), results } }));
      await page.goto('about:blank'); await page.goto(`${BASE}/#/runs/${ID[0]}`); await soon(page, '.verdict-line');
      return page.locator('.verdict-line').textContent();
    };
    const as = (...v) => run.results.slice(0, v.length).map((r, i) => ({ ...r, verdict: v[i] }));
    check(/^Nothing was checked/.test(await show(as('NOT_AUTOMATED', 'NOT_AUTOMATED'))), 'a run that checked nothing never says "no faults"');
    check(/^2 of 3 items could not be read/.test(await show(as('UNREADABLE', 'UNREADABLE', 'PASS'))), 'unread items lead the headline');
    check(/^1 fault found/.test(await show(as('FAIL', 'PASS', 'UNREADABLE'))) && /^All 2 items/.test(await show(as('PASS', 'PASS', 'NOT_AUTOMATED'))), 'faults and clean results are named as such');
    await page.close();
  },
  async busy() {
    const page = await open({ busy: true });
    await soon(page, '.chip');
    await page.locator('.drop input[type=file]').first().setInputFiles({ name: 'p.jpg', mimeType: 'image/jpeg', buffer: photo });
    await page.click('button:has-text("Run inspection")');
    check(await soon(page, '.toast.err:has-text("try again in about 20 seconds")') && await page.locator('.file-chip').count() === 1 && await page.locator('button:has-text("Run inspection")').isEnabled(),
      'when the queue is full the user is told, keeps their files and can retry');
    await page.close();
  },
  async twice() {
    for (const name of ['Try a sample cabinet', 'Run inspection']) {
      const page = await open();
      await page.route('**/api/samples', async (r) => { await new Promise((s) => setTimeout(s, 100)); return r.fulfill({ json: { samples: ['set1'] } }); });
      await soon(page, '.chip'); await page.waitForTimeout(300);
      await page.locator('.drop input[type=file]').first().setInputFiles({ name: 'p.jpg', mimeType: 'image/jpeg', buffer: photo });
      await page.dblclick(`button:has-text("${name}")`); await page.waitForTimeout(700);
      check(page.posts === 1, `double-clicking "${name}" starts one inspection (${page.posts})`);
      await page.close();
    }
  },
  async mapping() {
    const page = await open();
    const field = (n) => page.locator('.drop', { hasText: n }).locator('input[type=file]');
    const csv = (name, head) => ({ name, mimeType: 'text/csv', buffer: Buffer.from(head) });
    const preview = (kind, col) => ({ kind, headers: [col], source: 'auto', confidence: 0.4, needs_confirmation: true, fields: [{ name: 'label', required: true, header: col }], sample: [] });
    await page.route('**/api/lists/preview', async (r) => {
      const body = r.request().postData() ?? '';
      const slow = body.includes('slow.csv');
      if (slow) await new Promise((s) => setTimeout(s, 700));
      return r.fulfill({ json: preview(body.includes('label_list') ? 'label_list' : 'wire_list', slow ? 'OldColumn' : 'NewColumn') });
    });
    await field('Label list').setInputFiles(csv('a.csv', 'x')); await soon(page, '.mapping');
    await page.click('button:has-text("Confirm mapping")'); await soon(page, '.mapping.done');
    await field('Wire list').setInputFiles(csv('b.csv', 'x')); await page.waitForFunction(() => document.querySelectorAll('.mapping').length === 2); await page.waitForTimeout(200);
    check(await page.locator('.mapping.done').count() === 1, 'adding a second list keeps the first one confirmed');
    await field('Label list').setInputFiles(csv('slow.csv', 'x')); await page.waitForTimeout(100);
    await field('Label list').setInputFiles(csv('new.csv', 'x')); await page.waitForTimeout(1100);
    check((await page.locator('.mapping').first().textContent()).includes('NewColumn') && await page.locator('text=OldColumn').count() === 0, 'a slow answer for a replaced file is ignored');
    await page.close();
  },
  async history() {
    let page = await open();
    await page.click('nav >> text=History'); await soon(page, '.hist-row');
    await page.locator('.hist-row button').nth(0).click(); await soon(page, 'h2:has-text("Cabinet 0")');
    await page.click('nav >> text=History'); await soon(page, '.hist-row');
    await page.locator('.hist-row button').nth(1).click(); await soon(page, 'h2:has-text("Cabinet 1")');
    await page.goBack(); const a = await soon(page, '.hist-row');
    await page.goBack(); const b = await soon(page, 'h2:has-text("Cabinet 0")');
    await page.goForward(); await page.goForward(); const c = await soon(page, 'h2:has-text("Cabinet 1")');
    check(a && b && c, 'Back and Forward move between history and the right runs');
    await page.reload(); check(await soon(page, 'h2:has-text("Cabinet 1")'), 'reloading a run keeps it open');
    await page.close();
    page = await open({ hash: '#/runs/CS-261226-FFFF' });
    check(await soon(page, '.toast.err') && await soon(page, '.hist-row'), 'a link to an unknown run explains itself and shows history');
    await page.close();
    const tween = {};                                  // positions strictly between start and end exist only while something slides
    for (const reduced of [false, true]) {
      page = await open({ reduced });
      await page.waitForTimeout(600);
      await page.evaluate(() => { window.__mid = 0; const f = () => { for (const e of document.querySelectorAll('main > div, .hist-row')) { const m = new DOMMatrix(getComputedStyle(e).transform); if (!Number.isInteger(m.e) || !Number.isInteger(m.f)) window.__mid++; } requestAnimationFrame(f); }; f(); });
      await page.click('nav >> text=History'); await soon(page, '.hist-row'); await page.waitForTimeout(600);
      tween[reduced] = await page.evaluate(() => window.__mid);
      await page.close();
    }
    check(tween.false > 0 && tween.true === 0, `reduced-motion: nothing slides (${tween.true} in-between frames, ${tween.false} normally)`);
  },
  async secrets() {
    const page = await open();
    const js = await page.evaluate(async () => (await Promise.all([...document.scripts].filter((s) => s.src).map((s) => fetch(s.src).then((r) => r.text())))).join('\n'));
    check(js.length > 1e5 && !/(sk-[A-Za-z0-9]{16}|AKIA[0-9A-Z]{12}|gh[pousr]_[A-Za-z0-9]{20}|AIza[\w-]{30}|-----BEGIN|POSTGRES_PASSWORD|postgresql)/.test(js) && !/sourceMappingURL/.test(js), 'the shipped script holds no credentials or source map');
    check(await page.evaluate(() => localStorage.length + sessionStorage.length + document.cookie.length) === 0, 'nothing is kept in browser storage or cookies');
    await page.close();
  },
};
const only = process.argv[2];                       // e.g. `node e2e/ux.mjs keyboard`
await Promise.all(Object.entries(parts).filter(([n]) => !only || n === only).map(([n, f]) => f().catch((e) => check(false, `${n}: ${e}`))));
await browser.close();
process.exitCode = failed ? 1 : 0;
