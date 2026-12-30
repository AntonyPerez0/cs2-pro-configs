#!/usr/bin/env node
// Uses the built site in a real browser, the way a visitor does: find a player,
// copy commands, match the sensitivity to a DPI, on a phone and on a desktop.
//   node scraper/test_browser.mjs      (needs Playwright with Chromium)
// It relies on what the pages promise, not on their looks: #q, #sort, #res, .card,
// [data-copy], .dpi-yours and .dpi-theirs.
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const { chromium } = createRequire(import.meta.url)('playwright');
const json = (p) => JSON.parse(readFileSync(join(ROOT, p), 'utf8'));
const index = json('data/index.json').players;
const converted = json('data/crosshair.json');
const classic = json('data/classic.json');

let n = 0;
const fails = [];
const check = (name, got, want = true) => {
  n++;
  if (JSON.stringify(got) !== JSON.stringify(want)) fails.push(`${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
};

const TYPES = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml',
  '.webp': 'image/webp', '.png': 'image/png', '.jpg': 'image/jpeg', '.woff2': 'font/woff2', '.cfg': 'text/plain' };
const server = createServer((req, res) => {
  let file = join(ROOT, normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)));
  if (existsSync(file) && statSync(file).isDirectory()) file = join(file, 'index.html');
  if (!existsSync(file)) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const BASE = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch();

async function open(path, opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 }, ...opts });
  if (opts.javaScriptEnabled !== false) await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  const page = await ctx.newPage();
  page.problems = [];
  page.on('pageerror', (e) => page.problems.push(`error: ${e.message}`));
  page.on('console', (m) => m.type() === 'error' && page.problems.push(`console: ${m.text()}`));
  page.on('request', (r) => !r.url().startsWith(BASE) && !r.url().startsWith('data:') && page.problems.push(`third party: ${r.url()}`));
  page.on('response', (r) => r.status() >= 400 && page.problems.push(`${r.status()}: ${r.url()}`));
  await page.goto(BASE + path);
  return page;
}
const visibleSlugs = (page) => page.$$eval('.card[data-slug]', (cs) => cs.filter((c) => c.offsetParent).map((c) => c.dataset.slug));
const eachOf = (items, f) => Promise.all(items.map(f));

async function home() {
  const page = await open('/');
  check('home lists every player', (await visibleSlugs(page)).length, index.length);
  check('a link under a ranking card is a line of text, not a second card',
    await page.$$eval('.top10-card .top10-note a', (as) => as.filter((a) => a.getBoundingClientRect().height > 30).length), 0);
  await page.keyboard.press('/');
  await page.keyboard.type('donk');
  const hits = await visibleSlugs(page);
  check('"/" focuses the search, and typing filters by name', [hits.includes('donk'), hits.length < 10], [true, true]);
  check('a search is in the URL', new URL(page.url()).searchParams.get('q'), 'donk');
  await page.reload();
  check('a searched URL can be shared', await visibleSlugs(page), hits);
  await page.fill('#q', 'no such player');
  check('no match shows no cards but a message', [(await visibleSlugs(page)).length, await page.getByText(/no players match/i).isVisible()], [0, true]);
  await page.fill('#q', '');
  await page.selectOption('#sort', 'edpi-desc');
  const edpi = await page.$$eval('.card', (cs) => cs.map((c) => parseFloat(c.dataset.edpi) || 0));
  check('sorts by eDPI', edpi.every((v, i) => !i || edpi[i - 1] >= v));
  await page.selectOption('#res', '1280x960');
  check('filters by resolution', (await visibleSlugs(page)).length, index.filter((p) => p.res === '1280x960').length);
  await page.selectOption('#res', '');
  await page.fill('#q', 'zywoo');
  await page.locator('.card[data-slug="zywoo"]').click();
  check('a card opens the player', new URL(page.url()).pathname, '/p/zywoo/');
  check('home: no errors', page.problems, []);
  await page.context().close();
}

async function copies(path, commands) {
  const page = await open(path);
  const copied = [];
  for (const b of await page.locator('[data-copy]').all()) {
    if (!(await b.isVisible())) continue;
    const want = await b.getAttribute('data-copy');
    await b.click();
    copied.push(want);
    check(`${path}: a copy button copies its commands`, await page.evaluate(() => navigator.clipboard.readText()), want);
  }
  const all = new Set(copied.flatMap((c) => c.split(';')));
  check(`${path}: every crosshair command can be copied`, commands.filter((c) => !all.has(c)), []);
  check(`${path}: every copy fits a console line`, copied.filter((c) => c.length > 510), []);
  check(`${path}: no errors`, page.problems, []);
  await page.context().close();
}

async function dpi() {
  const page = await open('/p/donk/');
  const { tables: { Mouse }, convars } = json('data/players/donk.json');
  const own = parseInt(Mouse.DPI, 10) * parseFloat(Mouse['Mouse Sensitivity']) / 1600;
  const want = parseFloat((own * (parseFloat(convars.m_yaw || '0.022') / 0.022)).toFixed(4));
  const field = page.locator('.dpi-yours');
  await field.fill('1600');
  const values = () => page.$$eval('[data-copy]', (bs) => bs.filter((b) => b.offsetParent).map((b) => b.dataset.copy));
  check('DPI matcher gives the sensitivity for my DPI', (await values()).includes(`sensitivity ${want}`));
  check('and rewrites it in the full config', (await values()).some((c) => c.includes(';') && c.split(';').includes(`sensitivity ${parseFloat(own.toFixed(4))}`)));
  await page.goto(BASE + '/p/zywoo/');
  check('my DPI is remembered on the next player', await page.locator('.dpi-yours').inputValue(), '1600');
  await page.locator('.dpi-yours').fill('');
  check('no DPI, no matched sensitivity', (await values()).filter((c) => /^sensitivity [\d.]+$/.test(c)).length <= 1);
  // Delpan's crosshair can't be converted and there is nothing else to split: one part
  await page.goto(BASE + '/classic/2011/delpan/');
  await page.locator('.dpi-yours').fill('1600');
  check('a one-part config is not called part 1', (await page.locator('.part button:visible, .dpi-note').allInnerTexts())
    .map((t) => [/part \d/i.test(t), t.includes('config at my DPI')]), [[false, false], [false, true], [false, true]]);
  check('DPI: no errors', page.problems, []);
  await page.context().close();
}

// made-up settings in place of a real page's, so no pro has to keep a non-default m_yaw
async function yaw(mYaw, cm, alone) {
  const page = await open('/404.html');
  const data = { dpi: '400', sens: '1.6', m_yaw: mYaw, parts: [[`m_yaw ${mYaw}`, 'sensitivity 1.6']] };
  await page.route('**/p/donk/', async (route) => {
    const body = (await (await route.fetch()).text()).replace(/(id="player-data">).*?(<\/script>)/s,
      (_, a, b) => a + JSON.stringify(data) + b);
    await route.fulfill({ body, contentType: TYPES['.html'] });
  });
  await page.goto(`${BASE}/p/donk/`);
  await page.locator('.dpi-yours').fill('800');
  const note = await page.locator('.dpi-note').innerText();
  check(`m_yaw ${mYaw}: cm/360`, note.includes(`${cm} cm`));
  check(`m_yaw ${mYaw}: explained only when it isn't the default`, note.includes(`m_yaw ${mYaw}`), mYaw !== '0.022');
  await page.getByRole('button', { name: /^Copy sensitivity/ }).click();
  check(`m_yaw ${mYaw}: the sensitivity alone is for the default m_yaw`, await page.evaluate(() => navigator.clipboard.readText()), `sensitivity ${alone}`);
  await page.getByRole('button', { name: /at my DPI/ }).click();
  check(`m_yaw ${mYaw}: the full config keeps theirs`, await page.evaluate(() => navigator.clipboard.readText()), `m_yaw ${mYaw};sensitivity 0.8`);
  check(`m_yaw ${mYaw}: no errors`, page.problems, []);
  await page.context().close();
}

const first = classic.years.flatMap((y) => y.players.filter((p) => p.config).map((p) => `${y.key || y.year}/${p.id}`))[0];
const PAGES = ['/', '/p/donk/', '/p/ropz/', '/classic/', `/classic/${first}/`, '/404.html'];

async function layout([path, width]) {
  const page = await open(path, { viewport: { width, height: 844 } });
  check(`${path} at ${width}px: nothing wider than the screen`, await page.evaluate(() => {
    const w = document.documentElement.clientWidth;
    const scrolls = (e) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (/auto|scroll|hidden|clip/.test(getComputedStyle(p).overflowX)) return true; return false; };
    return [...document.body.querySelectorAll('*')].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.right > w + 1 && !scrolls(e) && getComputedStyle(e).visibility !== 'hidden'; })
      .slice(0, 3).map((e) => `${e.tagName}.${e.className}`);
  }), []);
  check(`${path} at ${width}px: no broken image`, await page.$$eval('img', (is) => is.filter((i) => i.complete && !i.naturalWidth).map((i) => i.src)), []);
  check(`${path} at ${width}px: no errors`, page.problems, []);
  await page.context().close();
}

async function noScript() {
  const page = await open('/p/donk/', { javaScriptEnabled: false });
  const text = await page.locator('main').innerText();
  check('without JavaScript a player page still shows the crosshair commands', converted.players.donk.commands.filter((c) => !text.includes(c)), []);
  await page.context().close();
}

const slugs = ['donk', 'ropz', index.find((p) => converted.players[p.slug].kind === 'converted').slug];
// one page at a time: every page of a browser shares one clipboard
async function allCopies() {
  for (const s of slugs) await copies(`/p/${s}/`, converted.players[s].commands);
  await copies(`/classic/${first}/`, converted.classic[first].commands);
  await yaw('0.0165', '86.6', '0.6');
  await yaw('0.022', '64.9', '0.8');
}
await Promise.all([home(), dpi(), noScript(), allCopies(),
  eachOf(PAGES.flatMap((p) => [[p, 360], [p, 768], [p, 1360]]), layout)]);
await browser.close();
server.close();

if (fails.length) {
  console.log(`${fails.length} failure(s) of ${n} checks:`);
  for (const f of fails) console.log('  FAIL', f);
  process.exit(1);
}
console.log(`all ${n} checks passed`);
