#!/usr/bin/env node
// Draws the site's PNGs: assets/og-default.png (social preview), assets/apple-touch-icon.png and
// media/banner.png (README). Run it only when the look changes, with Playwright and Chromium installed:
//   node scraper/tools/brand_images.mjs
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('../..', import.meta.url));
const { chromium } = createRequire(import.meta.url)('playwright');
const data = (path, type) => `data:${type};base64,${readFileSync(ROOT + path).toString('base64')}`;
const font = data('assets/fonts/schibsted-grotesk-latin.woff2', 'font/woff2');
const cross = 'M14 6h4v7h-4zM14 19h4v7h-4zM6 14h7v4H6zM19 14h7v4h-7z';
const mark = (size, r = 8) => `<svg width="${size}" height="${size}" viewBox="0 0 32 32"><rect width="32" height="32" rx="${r}" fill="#1f53e0"/><path fill="#fff" d="${cross}"/></svg>`;
const page = (w, h, body) => `<!doctype html><style>
@font-face { font-family: S; src: url(${font}); font-weight: 400 800 }
* { box-sizing: border-box; margin: 0 }
body { width: ${w}px; height: ${h}px; background: #fff; color: #14171c; font: 400 32px/1.4 S; overflow: hidden }
.b { display: grid; grid-template-columns: 1fr auto; align-items: center; height: 100%; padding: 0 80px; border-bottom: 12px solid #1f53e0 }
.l { display: flex; align-items: center; gap: 18px; font-size: 40px; font-weight: 750; letter-spacing: -.025em }
h1 { margin-top: 44px; font-size: 76px; line-height: 1.06; font-weight: 750; letter-spacing: -.025em }
p { margin-top: 28px; color: #555c69 }
.t { display: grid; place-items: center; border-radius: 28px; background: #4a505b }
</style>${body}`;
// a preview tile with a small static cross, like the ones on the site
const tile = (size, color) => `<div class="t" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}" viewBox="-12 -12 24 24" shape-rendering="crispEdges"><path fill="${color}" d="M-1 -7h2v4h-2zM-1 3h2v4h-2zM-7 -1h4v2h-4zM3 -1h4v2h-4z"/></svg></div>`;

const browser = await chromium.launch();
async function draw(file, w, h, html) {
  const p = await browser.newPage({ viewport: { width: w, height: h } });
  await p.setContent(html);
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: ROOT + file });
  await p.close();
}
await draw('assets/og-default.png', 1200, 630, page(1200, 630, `<div class="b"><div><div class="l">${mark(60)}copyprosta</div>
  <h1>Copy a CS2 pro's<br>crosshair and<br>settings</h1><p>Find a player, copy, paste in the console.</p></div>${tile(312, '#00e5a0')}</div>`));
await draw('media/banner.png', 1280, 360, page(1280, 360, `<div class="b"><div><div class="l">${mark(48)}copyprosta</div>
  <h1 style="margin-top:24px;font-size:56px">Copy a CS2 pro's crosshair<br>and settings</h1></div>${tile(216, '#00e5a0')}</div>`));
await draw('assets/apple-touch-icon.png', 180, 180, `<style>body{margin:0}</style>${mark(180, 0)}`);
await browser.close();
