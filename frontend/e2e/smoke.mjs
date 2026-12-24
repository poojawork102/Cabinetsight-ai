// End-to-end smoke test against a running CabinetSight (API + built UI).
//   BASE_URL=http://localhost:8000 node e2e/smoke.mjs
// Checks the golden path (sample run -> findings -> evidence -> history), the demo-free results, and NFR-07/08:
// every request the page makes must stay on the same origin (no CDN, fonts or telemetry).
import { chromium } from 'playwright';

const BASE = process.env.BASE_URL ?? 'http://localhost:8000';
const fail = (m) => { console.error('E2E FAIL:', m); process.exitCode = 1; };
const ok = (m) => console.log('ok  -', m);

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
const errors = [];
const external = [];
page.on('pageerror', (e) => errors.push(e.message));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
page.on('request', (r) => { const u = new URL(r.url()); if (!r.url().startsWith('data:') && !r.url().startsWith('blob:') && u.origin !== new URL(BASE).origin) external.push(r.url()); });

try {
  await page.goto(BASE, { waitUntil: 'networkidle' });
  await page.waitForSelector('text=online', { timeout: 30000 });
  ok('UI loads and backend reports online');

  const chips = await page.locator('.chip').count();
  chips >= 4 ? ok(`checks listed from the backend registry (${chips})`) : fail(`expected >=4 check chips, got ${chips}`);

  await page.click('text=Try a sample cabinet');
  await page.waitForSelector('.tiles', { timeout: 180000 });
  ok('sample inspection completes and results render');

  const markers = await page.locator('.mk').count();
  markers > 0 ? ok(`${markers} evidence markers drawn on the photo`) : fail('no markers on photo');

  const fails = await page.locator('.row.FAIL').count();
  const passes = await page.locator('.row.PASS').count();
  passes > 0 ? ok(`verdict rows present (${passes} pass, ${fails} fail)`) : fail('no PASS rows rendered');

  await page.locator('.row-main').first().click();
  await page.waitForSelector('.row-detail', { timeout: 5000 });
  ok('selecting a finding expands its reason');

  const x = await page.request.get(`${BASE}/api/runs`);
  const runs = (await x.json()).runs;
  runs.length ? ok('run is stored in history') : fail('history empty');
  const id = runs[0].run_id;
  for (const [path, type] of [['report.xlsx', 'spreadsheet'], ['report.pdf', 'pdf'], ['annotated', 'image']]) {
    const r = await page.request.get(`${BASE}/api/runs/${id}/${path}`);
    r.ok() && (r.headers()['content-type'] || '').includes(type) ? ok(`${path} downloads`) : fail(`${path} failed (${r.status()})`);
  }

  await page.click('nav >> text=History');
  await page.waitForSelector('.hist-row', { timeout: 10000 });
  ok('history view lists the run');

  // FR-15: weak column mapping must be confirmed by the user before the run can start
  await page.click('nav >> text=New inspection');
  await page.waitForSelector('.drop');
  const labelInput = page.locator('.drop', { hasText: 'Label list' }).locator('input[type=file]');
  await labelInput.setInputFiles({ name: 'odd.csv', mimeType: 'text/csv', buffer: Buffer.from('Thingy,Tag nr,Remarks\nbreaker,CB41,x\n') });
  await page.waitForSelector('.mapping', { timeout: 15000 });
  (await page.locator('button:has-text("Confirm columns to run")').isDisabled()) ? ok('weak mapping blocks the run until confirmed (FR-15)') : fail('run not blocked by unconfirmed mapping');
  await page.click('button:has-text("Confirm mapping")');
  await page.waitForSelector('button:has-text("Run inspection"):not([disabled])', { timeout: 5000 });
  ok('confirming the mapping re-enables the run');

  // FR-82: backend unreachable -> visibly labelled replay demo
  const offline = await browser.newPage();
  await offline.route('**/api/**', (r) => r.abort());
  await offline.goto(BASE);
  await offline.click('text=Replay demo', { timeout: 15000 });
  await offline.waitForSelector('text=DEMO DATA', { timeout: 5000 });
  ok('offline replay demo is visibly labelled DEMO DATA (FR-82)');

  external.length === 0 ? ok('no off-origin requests (offline-safe, no telemetry)') : fail('off-origin requests: ' + external.join(', '));
  errors.length === 0 ? ok('no console or page errors') : fail('errors: ' + errors.join(' | '));
} catch (e) {
  fail(String(e));
} finally {
  await browser.close();
}
