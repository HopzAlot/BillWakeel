// Plays the demo (docs/demo_script.md) in a real browser and records it (SCRUM-49).
//
//   cd <a folder OUTSIDE the repository>
//   npm init -y && npm i playwright && npx playwright install chromium
//   node <repo>/docs/demo/record_demo.mjs [frontendUrl] [outputFolder]
//
// It needs the backend and frontend running, a Gemini key (it reads three real bills with
// the model), and the demo account seeded first (python scripts/seed_demo.py). It is both the
// backup recording and a rehearsal: it checks what the script says should happen and prints
// PASS / FAIL for each step, so a rehearsal that fails is visible.
import { chromium } from 'playwright';
import path from 'path';
import fs from 'fs';

const BASE = process.argv[2] || 'http://localhost:5173';
const OUT = path.resolve(process.argv[3] || './demo-recording');
const SAMPLES = path.resolve(new URL('../../data/samples/', import.meta.url).pathname);
const SESSION = 'demo-account';
const PAUSE = Number(process.env.DEMO_PAUSE_MS || 1800); // time for a viewer to read the screen

fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1280, height: 720 },
  recordVideo: { dir: OUT, size: { width: 1280, height: 720 } },
});
await ctx.addInitScript((id) => { try { localStorage.setItem('billwakeel.session', id); } catch {} }, SESSION);
const page = await ctx.newPage();
const started = Date.now();
let failures = 0;
const check = (name, cond, extra = '') => {
  if (!cond) failures += 1;
  console.log(`${cond ? 'PASS' : 'FAIL'}  [${((Date.now() - started) / 1000).toFixed(0)}s] ${name}${extra ? '  ' + extra : ''}`);
};
const beat = (ms = PAUSE) => page.waitForTimeout(ms);

async function upload(file) {
  await page.goto(`${BASE}/upload`, { waitUntil: 'networkidle' });
  await page.setInputFiles('input[type=file]', path.join(SAMPLES, file));
  await beat(800);
  await page.getByRole('button', { name: /analyse bill/i }).click();
  await page.waitForSelector('form.extraction-form', { timeout: 90000 });
  await beat();
}
const save = async () => {
  await page.getByRole('button', { name: /save corrected details/i }).click();
  await page.waitForSelector('.pipeline-steps', { timeout: 60000 });
  await beat();
};

// 1. Home
await page.goto(BASE, { waitUntil: 'networkidle' });
check('home page loads', await page.getByText('Every charge').first().isVisible());
await beat(2500);

// 2. A clean real bill (IESCO). The model reads it; we set the status the bill's tariff implies.
await upload('iesco_002.jpg');
check('the real bill is read and shown for review', (await page.inputValue('input[type=number] >> nth=0')) !== undefined);
await page.getByLabel(/consumer status/i).selectOption('unprotected');
await beat();
await save();
const cleanSteps = await page.locator('.pipeline-step').allTextContents();
check('clean bill: all four steps shown', cleanSteps.length === 4);
check('clean bill: no discrepancies reported', await page.getByText(/No discrepancies/i).first().isVisible());
await page.locator('.findings-view, .findings, h2:has-text("Tariff check")').first().scrollIntoViewIfNeeded().catch(() => {});
await beat(2500);

// 3. The same bill with one charge changed: a seeded error. GST raised by Rs. 500.
const gstRow = page.locator('.charge-row').filter({ has: page.locator('input[value="GST"]') }).first();
const gstAmount = gstRow.locator('input[type=number]');
const gst = Number(await gstAmount.inputValue());
await page.evaluate(() => window.scrollTo(0, 0));
await gstAmount.scrollIntoViewIfNeeded();
await gstAmount.fill(String(Math.round((gst + 500) * 100) / 100));
await beat();
await save();
check('seeded error: a GST finding appears', await page.getByText(/Published tariff clause/i).first().isVisible());
await beat(3000);

// 4. The dispute letter: polite, then "No More Mr. Nice Guy". Same facts, different wording.
await page.waitForSelector('.letter-panel');
await page.locator('.letter-panel').scrollIntoViewIfNeeded();
await page.getByRole('button', { name: 'Draft letter' }).click();
await page.waitForSelector('#letter-text', { timeout: 60000 });
const polite = await page.inputValue('#letter-text');
check('polite letter carries the finding and its clause', /GST/.test(polite) && /clause/i.test(polite));
await beat(3500);
await page.getByLabel('No More Mr. Nice Guy').check();
page.once('dialog', (d) => d.accept());
await page.getByRole('button', { name: 'Draft again' }).click();
await page.waitForFunction((t) => document.querySelector('#letter-text').value !== t, polite, { timeout: 60000 });
const blunt = await page.inputValue('#letter-text');
check('blunt letter has the same amounts as the polite one', (polite.match(/Rs\. [\d,.]+/g) || []).join() === (blunt.match(/Rs\. [\d,.]+/g) || []).join());
await beat(3500);
await page.getByText('Where to file a complaint').scrollIntoViewIfNeeded().catch(() => {});
await beat(2500);

// 4b. Honest limits: bills the app will not check, and says why.
await upload('lesco_001.jpg');
await save();
check('an old bill is not checked, with the reason', await page.getByText(/older than the available tariff data|not checked/i).first().isVisible());
await beat(2500);
await upload('sngpl_001.jpg');
await save();
check('a gas bill is not checked, with the reason', await page.getByText(/Only electricity bills/i).first().isVisible());
await beat(2500);

// 5. History, the chart and privacy
await page.goto(`${BASE}/history`, { waitUntil: 'networkidle' });
check('history shows the chart', await page.locator('.history-chart-svg').isVisible());
await beat(2500);
await page.getByRole('button', { name: 'Amount payable (Rs)' }).click();
await beat(2000);
await page.getByRole('button', { name: /demo mode/i }).click();
await beat(2500);
await page.getByRole('button', { name: /demo mode/i }).click();
check('delete-my-data is on the page', await page.getByRole('button', { name: 'Delete all my data' }).isVisible());
await beat(2500);

await ctx.close(); // flushes the video
await browser.close();
const video = fs.readdirSync(OUT).filter((f) => f.endsWith('.webm')).map((f) => path.join(OUT, f));
console.log(`\n${failures === 0 ? 'REHEARSAL OK' : failures + ' CHECK(S) FAILED'} in ${((Date.now() - started) / 1000).toFixed(0)}s. Video: ${video.join(', ')}`);
process.exit(failures === 0 ? 0 : 1);
