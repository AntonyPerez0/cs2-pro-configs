#!/usr/bin/env node
// Uses the built site in a real browser, the way a visitor does: find a player,
// copy commands, match the sensitivity to a DPI, on a phone and on a desktop.
//   node scraper/test_browser.mjs      (needs Playwright with Chromium)
// It relies on what the pages promise, not on their looks: #q, #sort, #res, .card,
// [data-copy], .dpi-yours and .dpi-theirs.
// Then it checks accessibility (WCAG 2.2 AA): names, structure, keyboard use, focus, live messages,
// reflow and the contrast of the colour tokens in both themes. That needs no other package.
import { execFileSync } from 'node:child_process';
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
  '.webp': 'image/webp', '.png': 'image/png', '.json': 'application/json', '.jpg': 'image/jpeg', '.woff2': 'font/woff2', '.cfg': 'text/plain' };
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
  check('a link to a ranking article is a line of text, not a second card',
    await page.$$eval('.ranks a.article', (as) => [as.length > 0, as.filter((a) => a.getBoundingClientRect().height > 48 || a.getBoundingClientRect().width > 130).length]), [true, 0]);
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
  await page.selectOption('#sort', 'recent');
  await page.fill('#q', 'niko');
  await page.keyboard.press('Enter');
  await page.waitForURL('**/p/*/');
  check('"niko" and Enter opens NiKo, not a namesake', new URL(page.url()).pathname, '/p/niko/');
  await page.getByRole('combobox', { name: 'Go to a player' }).fill('niko');
  await page.getByRole('option').first().waitFor();
  check('... and the header search has him first', await page.getByRole('option').first().getAttribute('data-path'), '/p/niko/');
  await page.goto(BASE + '/');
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
  check('a one-part config is not called part 1', (await page.locator('.part button:visible, #dpi-help').allInnerTexts())
    .map((t) => [/part \d/i.test(t), t.includes('config at my DPI')]), [[false, true], [false, false], [false, true]]);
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
  const note = await page.locator('#dpi-help').innerText();
  check(`m_yaw ${mYaw}: cm/360`, note.includes(`${cm} cm`));
  check(`m_yaw ${mYaw}: explained only when it isn't the default`, note.includes(`m_yaw ${mYaw}`), mYaw !== '0.022');
  await page.getByRole('button', { name: /^Copy sensitivity/ }).click();
  check(`m_yaw ${mYaw}: the sensitivity alone is for the default m_yaw`, await page.evaluate(() => navigator.clipboard.readText()), `sensitivity ${alone}`);
  await page.getByRole('button', { name: /at my DPI/ }).click();
  check(`m_yaw ${mYaw}: the full config keeps theirs`, await page.evaluate(() => navigator.clipboard.readText()), `m_yaw ${mYaw};sensitivity 0.8`);
  check(`m_yaw ${mYaw}: no errors`, page.problems, []);
  await page.context().close();
}

// a crosshair too long for one paste: one button that says which part it holds and moves on by itself
async function twoPastes() {
  const slug = Object.keys(converted.players).find((s) => converted.players[s].commands?.join(';').length > 500);
  const page = await open(`/p/${slug}/`);
  const button = page.locator('[data-copy-2]').first();
  const got = [];
  for (const part of ['1 of 2', '2 of 2']) {
    check(`the copy button says ${part}`, (await button.innerText()).includes(part));
    await button.click();
    got.push(await page.evaluate(() => navigator.clipboard.readText()));
    check(`copying ${part} is announced`, await page.locator('#toast').filter({ hasText: `part ${part[0]} of 2` }).waitFor({ timeout: 3000 }).then(() => true, () => false));
    await page.waitForTimeout(2000);  // the button shows "Copied" for a moment
  }
  check('both pastes together are the crosshair', got.join(';').split(';').sort(), [...converted.players[slug].commands].sort());
  await page.context().close();
}

// every crosshair button on a page, clicked: it copies the whole crosshair in one paste
async function wholeCrosshair(path, wanted) {
  const page = await open(path);
  const got = await page.evaluate(async () => {
    let text;
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { text = t; } } });
    const out = [];
    for (const b of document.querySelectorAll('[data-copy]')) {
      if (!/crosshair$/.test(b.dataset.what)) continue;
      const parts = [];
      for (let i = 1; i === 1 || b.dataset[`copy-${i}`]; i++) {
        text = null;
        b.click();
        await new Promise((r) => setTimeout(r, b.dataset['copy-2'] ? 600 : 0));  // a double click is one copy
        parts.push(text);
      }
      const card = b.closest('li, main');
      const link = card.querySelector('a.card, a.row');
      out.push([link ? new URL(link.href).pathname : location.pathname, parts]);
    }
    return out;
  });
  check(`${path}: has crosshair buttons`, got.length >= wanted);
  const commands = (at) => {
    const [, kind, a, b] = at.split('/');
    return (kind === 'p' ? converted.players[a] : converted.classic[`${a}/${b}`])?.commands.join(';');
  };
  // one paste, except the few that don't fit one console line
  const whole = ([at, parts]) => (commands(at).length <= 500 ? parts.length === 1 && parts[0] === commands(at)
    : parts.length === 2 && parts.join(';').split(';').sort().join(';') === commands(at).split(';').sort().join(';'));
  check(`${path}: each crosshair button copies the whole crosshair, at once where it fits a console line`, got.filter((g) => !whole(g)).map(([at]) => at).slice(0, 3), []);
  check(`${path}: no errors`, page.problems, []);
  await page.context().close();
}

// the share code and the launch options say what was copied and what to do with it
async function extras() {
  const slug = index.find((p) => converted.players[p.slug].shareCode && json(`data/players/${p.slug}.json`).launch_options?.includes('-novid')).slug;
  const page = await open(`/p/${slug}/`);
  const read = () => page.evaluate(() => navigator.clipboard.readText());
  const said = (text) => page.locator('#toast').filter({ hasText: text }).waitFor({ timeout: 3000 }).then(() => true, () => false);
  await page.getByRole('button', { name: /^Copy share code/ }).click();
  check('Copy share code copies the code', await read(), converted.players[slug].shareCode);
  check('... and says where it goes', await said('Share code copied'));
  await page.getByRole('button', { name: /^Copy launch options/ }).click();
  check('Copy launch options copies some', (await read()).includes('-novid'));
  check('... and says where they go', await said('Paste them in Steam'));
  check(`/p/${slug}/: no errors`, page.problems, []);
  await page.context().close();
}

// the front page once HLTV has announced places 1 to 10 of the new year, made up here: the real one is still counting down
async function newTop10(width) {
  const section = execFileSync('python3', ['-c', `
import json, sys
sys.path.insert(0, "scraper")
import sitegen as g
load = lambda p: json.load(open(p, encoding="utf-8"))
last, new = load("data/top10.json"), load("data/top20.json")
new["players"] = [{**t, "hltv": new["sourceUrl"], "asOf": "2027-01-09"} for t in last["players"]]
print(g.hltv_sections_html(last, new, load("data/index.json")["players"], load("data/crosshair.json")["players"]))`], { cwd: ROOT, encoding: 'utf8' });
  const page = await open('/404.html', { viewport: { width, height: 800 } });
  await page.route(`${BASE}/`, async (route) => {
    const body = (await (await route.fetch()).text()).replace(/(<div class="ranks browse">).*?(<section class="teaser)/s, (_, a, b) => `${a}${section}</div>${b}`);
    await route.fulfill({ body, contentType: TYPES['.html'] });
  });
  await page.goto(`${BASE}/`);
  check(`new top 10 at ${width}px: it alone, under the id the menu links to`,
    await page.$$eval('.ranks > section', (ss) => ss.map((s) => [s.id, s.querySelectorAll('li').length])), [['top10', 10]]);
  check(`new top 10 at ${width}px: takes the whole width, nothing wider than the screen`, await page.evaluate(() => {
    const [panel, box] = ['.ranks > section', '.ranks'].map((q) => document.querySelector(q).getBoundingClientRect().width);
    return [Math.round(box - panel), document.documentElement.scrollWidth - document.documentElement.clientWidth];
  }), [0, 0]);
  check(`new top 10 at ${width}px: each article link says whose`, await page.$$eval('.ranks a.article', (as) => new Set(as.map((a) => a.textContent)).size), 10);
  check(`new top 10 at ${width}px: no errors`, page.problems, []);
  await page.context().close();
}

async function header() {
  const page = await open('/p/donk/', { colorScheme: 'light' });
  const theme = page.getByRole('switch', { name: 'Dark mode' });
  check('the theme follows the system', await theme.getAttribute('aria-checked'), 'false');
  const light = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await theme.click();
  await page.reload();
  check('a chosen theme is remembered', [await theme.getAttribute('aria-checked'), await page.evaluate(() => getComputedStyle(document.body).backgroundColor) !== light], ['true', true]);
  await page.getByRole('combobox', { name: 'Go to a player' }).fill('zywoo');
  await page.getByRole('option').first().waitFor();
  await page.keyboard.press('Enter');
  await page.waitForURL('**/p/zywoo/');
  check('the header search opens the first match', new URL(page.url()).pathname, '/p/zywoo/');
  await page.goto(BASE + '/');
  await page.fill('#q', 'donk');
  await page.keyboard.press('Enter');
  await page.waitForURL('**/p/donk/');
  await page.goto(BASE + '/?res=1920x1080');
  await page.fill('#q', 'donk');
  await page.getByRole('button', { name: 'Clear the resolution filter' }).click();
  check('an empty result offers to clear the filter', (await visibleSlugs(page))[0], 'donk');
  check('header: no errors', page.problems, []);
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
  for (const more of await page.locator('#crosshair .part summary').all()) await more.click();
  const text = await page.locator('main').innerText();
  check('without JavaScript a player page still shows the crosshair commands', converted.players.donk.commands.filter((c) => !text.includes(c)), []);
  check('without JavaScript no dead controls are shown', await page.locator('button:visible, input:visible, select:visible').count(), 0);
  await page.context().close();
  for (const path of PAGES) {
    const narrow = await open(path, { javaScriptEnabled: false, viewport: { width: 320, height: 640 } });
    check(`${path} at 320px without JavaScript: no sideways scrolling`, await narrow.locator('html').evaluate((h) => h.scrollWidth), 320);
    await narrow.context().close();
  }
}

/* ---- accessibility ---- */

// what a screen reader and a speech input user get from a page
async function names([path, width]) {
  const page = await open(path, { viewport: { width, height: 800 } });
  await page.addStyleTag({ content: '#grid > li { content-visibility: visible !important }' });
  await page.$$eval('details', (ds) => ds.forEach((d) => { d.open = true; }));
  const cdp = await page.context().newCDPSession(page);
  const nodes = (await cdp.send('Accessibility.getFullAXTree')).nodes.filter((x) => !x.ignored)
    .map((x) => ({ role: x.role?.value, name: (x.name?.value || '').replace(/\s+/g, ' ').trim(), level: x.properties?.find((p) => p.name === 'level')?.value.value }));
  const of = (...roles) => nodes.filter((x) => roles.includes(x.role));
  const at = `${path} at ${width}px`;
  check(`${at}: every control and picture has a name`, of('button', 'link', 'searchbox', 'textbox', 'combobox', 'spinbutton', 'checkbox', 'switch', 'DisclosureTriangle', 'img')
    .filter((x) => !x.name).map((x) => x.role), []);
  const buttons = of('button').map((x) => x.name);
  check(`${at}: no two buttons have the same name`, buttons.filter((x, i) => buttons.indexOf(x) !== i && !(path === '/' && /'s crosshair$/.test(x))).slice(0, 3), []);
  check(`${at}: one banner, main, contentinfo and h1`, [of('banner').length, of('main').length, of('contentinfo').length, of('heading').filter((h) => h.level === 1).length], [1, 1, 1, 1]);
  const levels = of('heading').map((h) => h.level);
  check(`${at}: no heading level is skipped`, levels.filter((l, i) => i && l > levels[i - 1] + 1), []);
  check(`${at}: language and title`, await page.evaluate(() => [document.documentElement.lang, document.title.length > 10]), ['en', true]);
  // 2.5.3: the words you see are in the name in one piece
  check(`${at}: visible labels are part of the names`, await page.$$eval('button, a, summary', (els) => els.filter((e) => e.offsetParent).filter((e) => {
    const texts = (skip) => {
      const out = [];
      const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) {
        const p = walk.currentNode.parentElement;
        if (!p.getClientRects().length || p.closest('[aria-hidden="true"]') || (skip && p.closest('.sr-only'))) continue;
        out.push(walk.currentNode.data);
      }
      return out.join(' ').replace(/\s+/g, ' ').trim();
    };
    return !texts(false).includes(texts(true));
  }).slice(0, 3).map((e) => e.textContent.trim())), []);
  // 2.5.8: 24 by 24 px, or an inline link in a sentence
  check(`${at}: buttons and fields are at least 44px high`, await page.$$eval('main button, main input, main select, main summary, header button, header input', (els) => els
    .filter((e) => e.offsetParent && getComputedStyle(e).visibility === 'visible' && e.getBoundingClientRect().height < 43.9).slice(0, 3).map((e) => e.outerHTML.slice(0, 80))), []);
  await page.context().close();
}

// Tab through a page both ways: the control in focus is never fully covered, and it has a ring
async function focusSeen([path, width, height, steps]) {
  const page = await open(path, { viewport: { width, height } });
  const bad = [];
  const look = () => page.evaluate(() => {
    const e = document.activeElement;
    if (e === document.body) return null;
    const box = (e.matches('a.card') ? e.parentElement : e).getBoundingClientRect();
    const top = document.querySelector('.top');
    const cover = top.contains(e) || e.matches('.skip-link') || getComputedStyle(top).position !== 'sticky' ? 0 : top.getBoundingClientRect().bottom;
    const ring = getComputedStyle(e).outlineStyle !== 'none' || getComputedStyle(e, '::after').outlineStyle !== 'none';
    return box.top >= cover - 1 && box.top < innerHeight && ring ? null : `${e.tagName}.${e.className} ${e.textContent.trim().slice(0, 30)} at ${Math.round(box.top)}`;
  });
  for (const key of ['Tab', 'Shift+Tab']) {
    for (let i = 0; i < steps; i++) {
      await page.keyboard.press(key);
      const wrong = await look();
      if (wrong) bad.push(`${key} ${i}: ${wrong}`);
    }
  }
  check(`${path} at ${width}x${height}: focus is visible and not under the header`, bad.slice(0, 3), []);
  await page.context().close();
}

async function menuKeys(width) {
  const page = await open('/p/donk/', { viewport: { width, height: 740 } });
  await page.focus('#menu');
  await page.keyboard.press('Enter');
  await page.keyboard.press('Tab');
  check(`menu at ${width}px: Tab goes from the button to the first link, and it stays open`,
    await page.evaluate(() => [document.activeElement === document.querySelector('#nav a'), document.querySelector('#menu').ariaExpanded]), [true, 'true']);
  await page.keyboard.press('Escape');
  check(`menu at ${width}px: Escape closes it and goes back to the button`,
    await page.evaluate(() => [document.activeElement.id, document.activeElement.ariaExpanded]), ['menu', 'false']);
  await page.context().close();
}

async function messages() {
  const page = await open('/', { viewport: { width: 360, height: 740 } });
  const live = (sel) => page.$eval(sel, (e) => e.closest('[role="status"], [role="alert"], [aria-live]') !== null);
  check('messages and result counts are in live regions', [await live('#toast'), await live('#result-count')], [true, true]);
  check('a phone gets 60 players at first', (await visibleSlugs(page)).length, 60);
  await page.getByRole('button', { name: 'Show more players' }).click();
  check('... then more, with the focus on the first new one', [(await visibleSlugs(page)).length, await page.evaluate(() => document.activeElement.matches('#grid li:nth-child(61) .card'))], [120, true]);
  // the message must not cover the button that was just pressed (2.4.11)
  const button = page.locator('#grid [data-copy]').first();
  await button.evaluate((b) => { b.focus({ preventScroll: true }); scrollBy(0, b.getBoundingClientRect().bottom - innerHeight + 30); });
  await page.keyboard.press('Enter');
  await page.locator('#toast.show').waitFor();
  check('a message does not cover the control in focus', await page.evaluate(() => {
    const [a, b] = [document.activeElement, document.querySelector('#toast')].map((e) => e.getBoundingClientRect());
    return a.bottom <= b.top || b.bottom <= a.top;
  }));
  await page.keyboard.press('Escape');
  check('Escape hides a message', await page.locator('#toast.show').count(), 0);
  await page.fill('#q', 'zzzz');
  await page.waitForTimeout(400);
  check('the reason for an empty result is read out', /^0 players\. No players match “zzzz”/.test(await page.locator('#result-count').textContent()));
  await page.goto(BASE + '/p/donk/');
  const dpiField = page.getByRole('spinbutton', { name: 'Your mouse DPI' });
  await dpiField.fill('1625');
  check('any whole DPI is accepted while typing', await dpiField.getAttribute('aria-invalid'), 'false');
  await dpiField.fill('20');
  await dpiField.blur();
  check('a wrong DPI is explained in words', [await dpiField.getAttribute('aria-invalid'), await page.getByRole('alert').innerText()], ['true', 'Enter your DPI as a number of 50 or more, such as 800.']);
  await page.context().close();
}

// names in the ranking stay in one piece, whatever the width
async function ranking(width) {
  const page = await open('/', { viewport: { width, height: 800 } });
  check(`rankings at ${width}px: places and names are on one line`, await page.$$eval('.ranks .place, .ranks b', (els) => els
    .filter((e) => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].filter((x) => x.width > 1).map((x) => Math.round(x.top))).size > 1 || e.scrollWidth > e.parentElement.clientWidth + 1; })
    .map((e) => e.textContent)), []);
  await page.context().close();
}

async function yearLinks(width) {
  const page = await open('/classic/', { viewport: { width, height: 844 } });
  const bad = [];
  for (const link of await page.locator('.years a').all()) {
    await link.click();
    await page.waitForTimeout(150);
    const [top, cover] = await page.evaluate(() => {
      const bars = [...document.querySelectorAll('.top, .years')].filter((e) => getComputedStyle(e).position === 'sticky');
      return [document.querySelector(`${location.hash} h2`).getBoundingClientRect().top, Math.max(...bars.map((e) => e.getBoundingClientRect().bottom))];
    });
    if (top < cover || top > cover + 120) bad.push(`${await link.innerText()}: heading at ${Math.round(top)}, covered to ${Math.round(cover)}`);
    if (width > 1000) check(`${await link.innerText()} is marked as the year being read`, await link.evaluate((a) => a.classList.contains('here')));
    await page.evaluate(() => scrollTo(0, 0));
  }
  check(`classic at ${width}px: every year link shows its heading`, bad, []);
  await page.context().close();
}

// the colours of style.css, in both themes, however the theme was chosen
async function contrast() {
  const NAMES = ['bg', 'surface', 'sunken', 'text', 'muted', 'line', 'control', 'accent', 'accent-hover', 'accent-edge', 'on-accent', 'accent-soft', 'link', 'photo', 'tile', 'error'];
  const lum = (hex) => hex.match(/\w\w/g).map((h) => parseInt(h, 16) / 255).map((c) => (c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4))
    .reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0);
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => m - n); return (y + .05) / (x + .05); };
  const seen = {};
  for (const [system, chosen] of [['light', null], ['dark', null], ['dark', 'light'], ['light', 'dark']]) {
    const page = await open('/404.html', { colorScheme: system });
    if (chosen) await page.evaluate((t) => { document.documentElement.dataset.theme = t; }, chosen);
    const c = await page.evaluate((ns) => { const cs = getComputedStyle(document.documentElement); return Object.fromEntries(ns.map((n) => [n, cs.getPropertyValue(`--${n}`).trim()])); }, NAMES);
    const theme = chosen || system;
    if (seen[theme]) check(`${theme}: the same colours by system setting and by the switch`, c, seen[theme]);
    else {
      seen[theme] = c;
      const need = (least, fronts, backs) => check(`${theme}: ${fronts} on ${backs} at least ${least}:1`,
        fronts.flatMap((f) => backs.map((b) => [f, b, ratio(c[f], c[b])])).filter(([, , r]) => r < least).map(([f, b, r]) => `${f} on ${b} ${r.toFixed(2)}`), []);
      need(4.5, ['text', 'muted', 'link', 'error'], ['bg', 'surface', 'sunken']);
      need(4.5, ['text', 'link'], ['accent-soft']);
      need(4.5, ['on-accent'], ['accent', 'accent-hover']);
      need(3, ['control', 'link', 'accent-edge'], ['bg', 'surface', 'sunken']);
      need(3, ['accent'], ['bg', 'surface']);
    }
    await page.context().close();
  }
}

const slugs = ['donk', 'ropz', index.find((p) => converted.players[p.slug].kind === 'converted').slug];
// one page at a time: every page of a browser shares one clipboard
async function allCopies() {
  for (const s of slugs) await copies(`/p/${s}/`, converted.players[s].commands);
  await copies(`/classic/${first}/`, converted.classic[first].commands);
  await yaw('0.0165', '86.6', '0.6');
  await yaw('0.022', '64.9', '0.8');
  await twoPastes();
  await extras();
}
const crosshairs = (group) => Object.values(group).filter((x) => x.commands?.length).length;
await Promise.all([home(), header(), dpi(), noScript(), allCopies(),
  wholeCrosshair('/', crosshairs(converted.players)), wholeCrosshair('/classic/', crosshairs(converted.classic)),
  wholeCrosshair('/p/donk/', 2), wholeCrosshair(`/classic/${first}/`, 2),
  eachOf([360, 1360], newTop10),
  eachOf(PAGES.flatMap((p) => [[p, 320], [p, 360], [p, 768], [p, 1100], [p, 1360]]), layout)]);
await Promise.all([
  eachOf(PAGES.flatMap((p) => [[p, 360], [p, 1280]]), names),
  eachOf([['/', 1280, 800, 60], ['/', 360, 740, 60], ['/p/donk/', 360, 740, 50], ['/p/donk/', 640, 512, 50], ['/classic/', 1280, 800, 50]], focusSeen),
  eachOf([360, 800], menuKeys), messages(), contrast(),
  eachOf([320, 360, 700, 768, 1089, 1150, 1200, 1280, 1360], ranking), eachOf([390, 1360], yearLinks)]);
await browser.close();
server.close();

if (fails.length) {
  console.log(`${fails.length} failure(s) of ${n} checks:`);
  for (const f of fails) console.log('  FAIL', f);
  process.exit(1);
}
console.log(`all ${n} checks passed`);
