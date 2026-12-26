// Loading, error and empty states plus layout stability on slow responses, against mocked API responses.
//   BASE_URL=http://localhost:8000 node e2e/loading.mjs
import { chromium } from 'playwright';

const BASE = process.env.BASE_URL ?? 'http://localhost:8000';
let failed = 0;
const check = (cond, m) => { console.log(cond ? 'ok   -' : 'FAIL -', m); if (!cond) failed++; };
const row = (i) => ({ run_id: `CS-261226-00${10 + i}`, project: `Cabinet ${i}`, created_at: '2026-12-26T09:00:00+00:00', counts: { PASS: 3 }, total: 3 });
const CHECKS = ['Device presence', 'Device labels', 'Wire ferrules', 'Photo alignment', 'Wire colour'].map((name, i) => ({ id: `c${i}`, ui_key: `c${i}`, name, version: '1', requires: [], enabled: i < 4 }));

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] });
async function open({ width = 1360, slow = 0, runs = [row(0), row(1), row(2)], failRuns = 0, reduced = false } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, reducedMotion: reduced ? 'reduce' : 'no-preference' });
  let failures = failRuns;
  await page.addInitScript(() => {
    window.__cls = 0;
    new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) window.__cls += e.value; })).observe({ type: 'layout-shift', buffered: true });
  });
  await page.route('**/api/**', async (r) => {
    const p = new URL(r.request().url()).pathname;
    await new Promise((s) => setTimeout(s, slow));
    if (p.endsWith('/health')) return r.fulfill({ json: { status: 'ok', version: 't', ocr_engine: 'easyocr 1.7.2', model_hash: '' } });
    if (p.endsWith('/checks')) return r.fulfill({ json: { checks: CHECKS, profiles: [] } });
    if (failures-- > 0) return r.fulfill({ status: 500, json: { detail: 'database is busy' } });
    return r.fulfill({ json: { runs, total: runs.length, next_cursor: null } });
  });
  await page.goto(BASE);
  return page;
}
const history = (page) => page.click('nav >> text=History');
const cls = (page) => page.evaluate(() => window.__cls);

try {
  for (const width of [1360, 390]) {
    const page = await open({ width, slow: 700 });
    await page.waitForSelector('.chip');
    await page.waitForTimeout(500);
    const v = await cls(page);
    check(v < 0.01, `New inspection at ${width}px: CLS ${v.toFixed(4)} while the checks load`);
    await page.close();
  }
  {
    const page = await open({ slow: 1200 });
    await page.waitForSelector('.chip');
    await history(page);
    await page.waitForSelector('.skel', { timeout: 1000 }).catch(() => {});
    const skel = await page.locator('.skel').count();
    check(skel > 0 && await page.locator('[aria-busy=true]').count() === 1, 'slow history shows a skeleton, announced as busy');
    const h = skel ? (await page.locator('.skel').first().boundingBox()).height : 0;
    await page.waitForSelector('.hist-row:not(.skel)');
    const real = (await page.locator('.hist-row:not(.skel)').first().boundingBox()).height;
    check(await page.locator('.skel').count() === 0, 'content replaces the skeleton');
    check(Math.abs(real - h) <= 2, `skeleton rows match real rows (${Math.round(h)}px vs ${Math.round(real)}px)`);
    await page.close();
  }
  {
    const page = await open();
    await page.waitForSelector('.chip');
    await page.evaluate(() => { window.__skel = 0; new MutationObserver(() => { if (document.querySelector('.skel')) window.__skel++; }).observe(document.body, { childList: true, subtree: true }); });
    await history(page);
    await page.waitForSelector('.hist-row');
    check(await page.evaluate(() => window.__skel) === 0, 'a fast response never flashes a skeleton');
    await page.close();
  }
  {
    const page = await open({ failRuns: 9 });
    await history(page);
    await page.waitForSelector('.hist-error', { timeout: 3000 }).catch(() => {});
    check(await page.locator('.hist-error').count() === 1 && await page.locator('.skel').count() === 0 && await page.locator('text=No runs yet').count() === 0,
      'a failure shows an error, not an endless skeleton or "No runs yet"');
    await page.close();
  }
  {
    const page = await open({ failRuns: 1 });
    await history(page);
    await page.locator('.hist-error button').click({ timeout: 3000 }).catch(() => {});
    await page.waitForSelector('.hist-row:not(.skel)', { timeout: 3000 }).catch(() => {});
    check(await page.locator('.hist-row:not(.skel)').count() === 3 && await page.locator('.hist-error').count() === 0, 'Try again recovers');
    await page.close();
  }
  {
    const page = await open({ runs: [] });
    await history(page);
    await page.waitForSelector('text=No runs yet');
    check(await page.locator('.hist-error').count() === 0, 'an empty history shows its own message');
    await page.close();
  }
  {
    const page = await open({ slow: 1200, reduced: true });
    await page.waitForSelector('.chip');
    await history(page);
    await page.waitForSelector('.skel', { timeout: 1000 }).catch(() => {});
    const d = await page.evaluate(() => { const e = document.querySelector('.skel-bar'); return e ? parseFloat(getComputedStyle(e).animationDuration) : 9; });
    check(d < 0.01, 'reduced-motion turns the skeleton animation off');
    await page.close();
  }
} catch (e) { check(false, String(e)); }
await browser.close();
process.exitCode = failed ? 1 : 0;
