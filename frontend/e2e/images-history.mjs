// Images and history paging in a real browser, against mocked API responses (deterministic; the backend is never written to).
//   BASE_URL=http://localhost:8000 node e2e/images-history.mjs
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';

const BASE = process.env.BASE_URL ?? 'http://localhost:8000';
const demo = new URL('../public/demo/', import.meta.url);
const run = JSON.parse(readFileSync(new URL('run.json', demo)));
const photo = readFileSync(new URL('photo.jpg', demo));
let failed = 0;
const check = (cond, m) => { console.log(cond ? 'ok   -' : 'FAIL -', m); if (!cond) failed++; };

const id = (i) => `CS-261226-${i.toString(16).toUpperCase().padStart(4, '0')}`;
Object.assign(run, { run_id: id(59), photo_url: `/api/runs/${id(59)}/photo` });
run.perception.photo_size = [1200, 900];
const all = Array.from({ length: 60 }, (_, k) => ({ run_id: id(59 - k), project: `Cabinet ${59 - k}`, created_at: '2026-12-26T09:00:00+00:00', counts: { PASS: 3 }, total: 3 }));

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] });
async function open({ photoMs = 0, broken = false, failPage2 = false } = {}) {
  const page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
  const seen = { evidence: 0, pages: 0 };
  await page.addInitScript(() => {
    window.__cls = 0;
    new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) window.__cls += e.value; })).observe({ type: 'layout-shift', buffered: true });
  });
  await page.route('**/api/**', async (r) => {
    const u = new URL(r.request().url());
    if (u.pathname.endsWith('/health')) return r.fulfill({ json: { status: 'ok', version: 't', ocr_engine: 'mock', model_hash: '' } });
    if (u.pathname.endsWith('/checks')) return r.fulfill({ json: { checks: [], profiles: [] } });
    if (u.pathname.endsWith('/photo')) { await new Promise((s) => setTimeout(s, photoMs)); return broken ? r.fulfill({ status: 404 }) : r.fulfill({ body: photo, contentType: 'image/jpeg' }); }
    if (u.pathname.includes('/evidence/')) { seen.evidence++; return broken ? r.fulfill({ status: 404 }) : r.fulfill({ body: photo, contentType: 'image/jpeg' }); }
    if (u.pathname.endsWith('/api/runs')) {
      seen.pages++;
      const b = u.searchParams.get('before');
      if (b && failPage2) return r.fulfill({ status: 500, json: { detail: 'database is busy' } });
      await new Promise((s) => setTimeout(s, b ? 300 : 0));
      const from = b ? all.findIndex((x) => x.run_id === b) + 1 : 0;
      const runs = all.slice(from, from + 25);
      return r.fulfill({ json: { runs, total: all.length, next_cursor: from + 25 < all.length ? runs.at(-1).run_id : null } });
    }
    return r.fulfill({ json: run });
  });
  await page.goto(BASE);
  await page.click('nav >> text=History');
  await page.waitForSelector('.hist-row');
  return { page, seen };
}
const openRun = (page) => page.locator('.hist-row button').first().click();

try {
  {
    const { page, seen } = await open();
    const rows = page.locator('.hist-row');
    check(await rows.count() === 25 && await page.locator('text=Showing 25 of 60 runs').isVisible(), 'history shows the first page and the total');
    const before = seen.pages;
    await page.locator('button:has-text("Load older runs")').dblclick();
    await page.waitForFunction(() => document.querySelectorAll('.hist-row').length === 50);
    check(seen.pages === before + 1, 'double-click loads the next page once');
    await page.click('button:has-text("Load older runs")');
    await page.waitForFunction(() => document.querySelectorAll('.hist-row').length === 60);
    const names = await page.locator('.hist-row b').allTextContents();
    check(new Set(names).size === 60, 'all 60 runs listed, none repeated');
    check(await page.locator('.hist-more').count() === 0, 'no button after the last page');
    await page.close();
  }
  {
    const { page } = await open({ failPage2: true });
    await page.click('button:has-text("Load older runs")');
    await page.waitForSelector('.toast.err');
    check(await page.locator('.hist-row').count() === 25 && await page.locator('button:has-text("Load older runs")').isEnabled(), 'a failed page keeps the list and can be retried');
    await page.close();
  }
  {
    const { page, seen } = await open({ photoMs: 1500 });
    await openRun(page);
    const img = page.locator('.stage img');
    await img.waitFor({ state: 'attached' });
    await page.waitForTimeout(700);
    const h0 = (await page.locator('.stage').boundingBox()).height;
    const cls0 = await page.evaluate(() => window.__cls);
    await page.waitForFunction(() => document.querySelector('.stage img').naturalWidth > 0);
    await page.waitForTimeout(300);
    const h1 = (await page.locator('.stage').boundingBox()).height;
    check(h0 > 200 && Math.abs(h1 - h0) < 1, `photo space is reserved while it loads (${Math.round(h0)}px -> ${Math.round(h1)}px)`);
    check(await page.evaluate(() => window.__cls) - cls0 < 0.01, 'photo arriving causes no layout shift');
    check(await img.getAttribute('fetchpriority') === 'high' && !(await img.getAttribute('loading')), 'main photo is prioritised, not lazy');
    check(seen.evidence === 0, 'no evidence image is fetched before a finding is opened');
    await page.locator('.row-main').first().click();
    await page.waitForSelector('.evidence img');
    check(seen.evidence >= 1 && seen.evidence <= 2, `opening one finding fetches only its evidence (${seen.evidence})`);
    check(/^Photo evidence for .+/.test(await page.locator('.evidence img').last().getAttribute('alt')), 'evidence alt text names the item');
    await page.close();
  }
  {
    const { page } = await open({ broken: true });
    await openRun(page);
    await page.waitForSelector('.stage .img-fail');
    check((await page.locator('.stage .img-fail').textContent()).includes('could not be loaded'), 'a broken photo shows a message');
    await page.locator('.row-main').first().click();
    await page.waitForSelector('.evidence .img-fail');
    check(true, 'a broken evidence image shows a message');
    await page.close();
  }
} catch (e) { check(false, String(e)); }
await browser.close();
process.exitCode = failed ? 1 : 0;
