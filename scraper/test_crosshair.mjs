#!/usr/bin/env node
/*
 * Crosshair conversion checks on fixed inputs (scraper/test_crosshair_fixtures.json:
 * real pros' pre-patch settings), so they don't depend on the weekly scrape.
 *
 * The anchors are pros whose post-patch crosshair is known from demo-derived
 * share codes (procrosshairs.com, Oct 3-11 2026; xiELO, YEKINDAR and FalleN also on
 * xhair.pro, Oct 5. xhair.pro's donk and w0nderful "CS" codes are its own conversions
 * of their legacy codes, so they are not used). The other checks pin rules
 * established from CS2's current convar dump and patch notes. Exit 1 on failure.
 */

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ALPHABET, VERSION_3_EXAMPLES } from './vendor/small-indie-crosshair-company/lib/settings/sharecode.js';
import { classicRecord, convertPlayer, CURRENT_CVARS, plainWarning } from './crosshair.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const FIX = JSON.parse(readFileSync(join(HERE, 'test_crosshair_fixtures.json'), 'utf8'));
const fails = [];
let n = 0;
const check = (name, got, want) => {
  n++;
  if (JSON.stringify(got) !== JSON.stringify(want)) fails.push(`${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
};
const rec = (slug, over = {}) => ({
  slug,
  convars: { ...FIX[slug].convars, ...over },
  tables: FIX[slug].resolution ? { 'Video Settings': { Resolution: FIX[slug].resolution } } : {},
});
const conv = (r) => {
  const out = convertPlayer(r);
  return { ...out, cv: Object.fromEntries((out.commands ?? []).map((c) => c.split(' '))) };
};
const geo = (o) => [o.cv.cl_crosshair_length, o.cv.cl_crosshair_thickness, o.cv.cl_crosshair_gap].map(Number);

// ---- anchors: published post-patch crosshairs ----
for (const slug of ['donk', 'xielo', 'yekindar', 'w0nderful']) check(`${slug}: old 1/1/-4 family -> published 2/2/1`, geo(conv(rec(slug))), [2, 2, 1]);
// KSCERATO's settings.gg crosshair is the same family, but after the update he plays a Static Quadrant (style 9):
// this pins the rule only (xhair.pro's 2/2/1 code for him is xiELO's, from the same match)
check('kscerato: settings.gg 1/1/-4 -> 2/2/1 (rule, not his published crosshair)', geo(conv(rec('kscerato'))), [2, 2, 1]);
const at = (slug, res) => conv({ ...rec(slug), tables: { 'Video Settings': { Resolution: res } } });
check('yekindar at the 1050p his post-patch code records -> published 2/2/1', geo(at('yekindar', '1680x1050')), [2, 2, 1]);
check('w0nderful at the 1024p his post-patch code records -> published 2/2/1', geo(at('w0nderful', '1280x1024')), [2, 2, 1]);
const donk = conv(rec('donk'));
check('donk authored at his 960p', [donk.height, donk.cv.cl_crosshair_screen_height], [960, '960']);
check('donk: alpha slider off -> opacity 255 (published)', donk.cv.cl_crosshaircolor_a, '255');
const fallen = conv(rec('fallen'));
check('fallen: crossed arms -> published 3/2/0', geo(fallen), [3, 2, 0]);
check('fallen: outline width 0 -> off (published)', fallen.cv.cl_crosshair_drawoutline, '0');

// ---- rules ----
check('outline width 0.5 -> half outline', conv(rec('aidkit')).cv.cl_crosshair_drawoutline, '2');
const awzek = conv(rec('awzek'));
check('full outline sets the outline colour (black, old additive 200)',
  ['r', 'g', 'b', 'a'].map((c) => awzek.cv[`cl_crosshairoutline_${c}`]), ['0', '0', '0', '200']);
check('no outline -> no outline colour', 'cl_crosshairoutline_a' in donk.cv, false);
check('old style 5 keeps its family', conv(rec('fino')).cv.cl_crosshairstyle, '5');
const hades = conv(rec('hades'));
// a style-2 crosshair with arms (KSCERATO's settings as style 2: 1/1/-4 at 960, static 2/2/1)
const s2 = (over = {}) => conv(rec('kscerato', { cl_crosshairstyle: '2', ...over }));
check('old style 2 keeps its family', s2().cv.cl_crosshairstyle, '2');
check('style 2: the gap is an offset from the weapon spread (static gap minus 4, may be negative)',
  [geo(s2()), s2().native.gap], [[2, 2, -3], -3]);
check('...and the preview keeps the at-rest static shape', s2().preview.fill.map(([x, y, w, h]) => [w, h]), conv(rec('kscerato')).preview.fill.map(([x, y, w, h]) => [w, h]));
check('a dot-only style 2 never moved, so it stays a Static Cross', [hades.cv.cl_crosshairstyle, hades.cv.cl_crosshairdot, 'cl_crosshair_dynamic_splitdist' in hades.cv], ['4', '1', false]);
check('old style 3 never split: CS2 style 2 without a split', ['maxdist_splitratio', 'splitalpha_innermod', 'splitalpha_outermod']
  .map((k) => s2({ cl_crosshairstyle: '3' }).cv[`cl_crosshair_dynamic_${k}`]), ['1', '0', '1']);
check('split-pip cvars only for style 2', Object.keys(donk.cv).filter((k) => k.startsWith('cl_crosshair_dynamic_')), []);
check('weapon gap warns', hades.warnings.some((w) => w.code === 'weapon-gap-dropped'), true);
const nivera = conv(rec('nivera'));
check('colour index 7 is not a preset: the old default green, with a warning',
  [nivera.cv.cl_crosshaircolor_r, nivera.cv.cl_crosshaircolor_g, nivera.cv.cl_crosshaircolor_b, nivera.warnings.some((w) => w.code === 'color-index-default')],
  ['50', '250', '50', true]);
check('no page says the old game may have drawn it 1 px smaller (it rounded, ties to even)',
  Object.keys(FIX).filter((k) => k !== '_about').filter((sl) => conv(rec(sl)).warnings.some((w) => w.code === 'legacy-rounding-disagreement')), []);
const jame = conv(rec('jame'));
check('size-0 dot design drawn with short arms, dot on', [Number(jame.cv.cl_crosshair_length) > 0, jame.cv.cl_crosshairdot], [true, '1']);
check('no invented dot', conv(rec('perx')).cv.cl_crosshairdot, '0');
check('injection in a style-2 split value is dropped (CS2 default used instead)',
  s2({ cl_crosshair_dynamic_splitdist: '7; quit' }).cv.cl_crosshair_dynamic_splitdist, '3');
check('no command carries a ";" or other non-number value', s2({ cl_crosshair_dynamic_splitdist: '7; quit' })
  .commands.filter((c) => !/^[a-z_]+ -?\d+(\.\d+)?$/.test(c)), []);

// ---- a paste fully defines the crosshair: nothing of the visitor's own carries over ----
const donkX = conv(rec('donk'));
check('iron-sight dot always set (CS2 defaults when the config has none)',
  [donkX.cv.cl_ironsight_usecrosshaircolor, donkX.cv.cl_ironsight_dot_scale], ['0', '1']);
check('a static style leaves out the split and spread cvars (no effect on it)',
  Object.keys(donkX.cv).filter((k) => k.startsWith('cl_crosshair_dynamic_')), []);
check('outline colour only with an outline', [donkX.cv.cl_crosshair_drawoutline, donkX.cv.cl_crosshairoutline_r], ['0', undefined]);
const hadesX = conv(rec('hades'));
const DYN = ['splitdist', 'splitalpha_innermod', 'splitalpha_outermod', 'maxdist_splitratio', 'spread_limit'];
check('style 2 gets the split cvars, not the spread limit (CS2 shows it for styles 0, 1 and 7 only)',
  DYN.map((k) => s2({ cl_crosshair_dynamic_splitdist: '3', cl_crosshair_dynamic_splitalpha_innermod: '0',
    cl_crosshair_dynamic_splitalpha_outermod: '1', cl_crosshair_dynamic_maxdist_splitratio: '1' }).cv[`cl_crosshair_dynamic_${k}`]),
  ['3', '0', '1', '1', undefined]);
check('split values come from the config', DYN.map((k) => conv(rec('kscerato', { cl_crosshairstyle: '2' })).cv[`cl_crosshair_dynamic_${k}`]),
  ['7', '1', '0.5', '0.3', undefined]);
check('split values are clamped to CS2\'s ranges', DYN.slice(0, 3).map((k) => s2({ cl_crosshair_dynamic_splitalpha_innermod: '0',
  cl_crosshair_dynamic_splitalpha_outermod: '0.1', cl_crosshair_dynamic_splitdist: '500' }).cv[`cl_crosshair_dynamic_${k}`]),
  ['127', '0', '0.3']);
check('screen height stays last', hadesX.commands.at(-1).startsWith('cl_crosshair_screen_height '), true);
check('only current cvars', [...new Set(Object.keys(FIX).filter((k) => k !== '_about')
  .flatMap((s) => convertPlayer(rec(s)).commands.map((c) => c.split(' ')[0])))].filter((k) => !CURRENT_CVARS.includes(k)), []);
check('screen height is the last command', donk.commands.at(-1), 'cl_crosshair_screen_height 960');
const noRes = conv({ slug: 'x', convars: FIX.donk.convars, tables: {} });
check('unknown resolution -> authored at 1080', [noRes.height, noRes.heightSource], [1080, 'default']);
check('preview: donk is four 2x2 arms around a 2px hole',
  donk.preview.fill.map(([x, y, w, h]) => [w, h]), [[2, 2], [2, 2], [2, 2], [2, 2]]);

// ---- a crosshair already in the new format is copied, not converted ----
const already = conv({ slug: 'x', convars: { cl_crosshairstyle: '4', cl_crosshair_length: '3', cl_crosshair_thickness: '1', cl_crosshair_gap: '2',
  cl_crosshairdot: 'false', cl_crosshair_drawoutline: '1', cl_crosshaircolor_a: '255', cl_crosshair_screen_height: '1440',
  cl_crosshairgap: '-2', cl_crosshaircolor_r: '128; quit' }, tables: { 'Video Settings': { Resolution: '1280x960' } } });
check('new format copied as-is', geo(already), [3, 1, 2]);
check('new format keeps its authored height', already.cv.cl_crosshair_screen_height, '1440');
check('new format drops legacy and unsafe values (an unsafe one falls back to CS2\'s default)',
  ['cl_crosshairgap' in already.cv, already.cv.cl_crosshaircolor_r], [false, '0']);
check('new format normalizes booleans', already.cv.cl_crosshairdot, '0');

check('converted entries say so', donk.kind, 'converted');
check('new-format entries are marked copied', already.kind, 'copied');
check('new-format default style (7, quad) gets no static-cross preview',
  conv({ slug: 'x', convars: { cl_crosshair_length: '3', cl_crosshair_thickness: '1', cl_crosshair_gap: '2' }, tables: {} }).preview, null);
check('new-format spread limit is kept', conv({ slug: 'x', convars: { cl_crosshairstyle: '7', cl_crosshair_length: '3',
  cl_crosshair_dynamic_spread_limit: '128' }, tables: {} }).cv.cl_crosshair_dynamic_spread_limit, '128');
// a new-format listing (it has a new-only cvar such as cl_crosshair_length)
const copied = (convars) => conv({ slug: 'x', convars: { cl_crosshair_length: '3', ...convars }, tables: {} }).cv;
check('new-format style 7 gets the spread limit (default) and no split values',
  [copied({ cl_crosshairstyle: '7' }).cl_crosshair_dynamic_spread_limit, copied({ cl_crosshairstyle: '7' }).cl_crosshair_dynamic_splitdist],
  ['255', undefined]);
check('new-format style 9 gets its quadrant size', copied({ cl_crosshairstyle: '9', cl_crosshair_dynamic_maxdist_splitratio: '0.4' })
  .cl_crosshair_dynamic_maxdist_splitratio, '0.4');
const sparse = copied({});
check('a listing that leaves out core settings gets CS2\'s defaults', ['cl_crosshairstyle', 'cl_crosshair_length', 'cl_crosshair_thickness',
  'cl_crosshair_gap', 'cl_crosshair_drawoutline', 'cl_crosshaircolor_g', 'cl_crosshairoutline_a', 'cl_crosshair_recoil'].map((k) => sparse[k]),
  ['7', '3', '2', '4', '1', '255', '255', '1']);
check('a listed outline colour is kept when the listing leaves out the outline switch (on by default)',
  copied({ cl_crosshairstyle: '4', cl_crosshairoutline_r: '255' }).cl_crosshairoutline_r, '255');
check('...and dropped when the outline is listed as off',
  copied({ cl_crosshairstyle: '4', cl_crosshair_drawoutline: '0', cl_crosshairoutline_r: '255' }).cl_crosshairoutline_r, undefined);
check('a legacy config with spread_limit still converts', geo(conv(rec('donk', { cl_crosshair_dynamic_spread_limit: '255' }))), [2, 2, 1]);
check('a listed value outside CS2\'s range is clamped', [copied({ cl_crosshair_length: '300' }).cl_crosshair_length,
  copied({ cl_crosshair_gap: '-5000' }).cl_crosshair_gap], ['255', '-3840']);
const empty = convertPlayer({ slug: 'x', convars: { sensitivity: '1' }, tables: {} });
check('no crosshair settings -> blocked, not a crash', [empty.kind, empty.blockers?.length], ['blocked', 1]);

// ---- only what CS2 shows for the style is pasted, from a listing or a share code as from a conversion ----
const SPLIT = ['splitdist', 'splitalpha_innermod', 'splitalpha_outermod'];
const hidden = (style) => [...(style === '2' ? [] : SPLIT), ...(['2', '9'].includes(style) ? [] : ['maxdist_splitratio']),
  ...(['0', '1', '7'].includes(style) ? [] : ['spread_limit'])].map((k) => `cl_crosshair_dynamic_${k}`);
const ALL_DYN = hidden('none');
const full = Object.fromEntries(ALL_DYN.map((k) => [k, '1']));
for (const style of ['0', '1', '2', '4', '5', '7', '9']) {
  check(`new-format style ${style}: listed settings CS2 hides are left out, the rest kept`,
    ALL_DYN.filter((k) => !(k in copied({ ...full, cl_crosshairstyle: style }))), hidden(style));
}

// ---- the newest match's crosshair (procrosshairs.com share codes, Dec 2026) ----
const RANGES = JSON.parse(readFileSync(join(HERE, 'cs2_convars.json'), 'utf8')).convars;
const logged = [];
const withMatch = (r, code) => {
  const real = console.error;
  console.error = (m) => logged.push(m);
  try { return conv({ ...r, match_crosshair: { code, time: '2026-12-11T15:04:04Z', match_id: '1' } }); } finally { console.error = real; }
};
// donk's: version 1 of 6 Sept, version 4 of 27 Sept and the current format of 11 Dec 2026
const OLD = 'CSGO-VeUo2-qw76k-xJeKX-izb9a-GVOAK', INTERIM = 'CSGO-b57wT-uvT3A-LJdaE-uSduy-f8KvM';
const NEW = 'CSGNEeqn4GjWExbuYBxJPx5DsYYqONGV7S3jWGvCB6zeGG';
const MATCH_COMMANDS = [
  'cl_crosshairstyle 4', 'cl_crosshair_length 2', 'cl_crosshair_thickness 2', 'cl_crosshair_gap 1',
  'cl_crosshairdot 0', 'cl_crosshair_t 0', 'cl_crosshair_drawoutline 0', 'cl_crosshair_recoil 0',
  'cl_crosshaircolor_r 255', 'cl_crosshaircolor_g 255', 'cl_crosshaircolor_b 0', 'cl_crosshaircolor_a 255',
  'cl_ironsight_usecrosshaircolor 0', 'cl_ironsight_dot_scale 1', 'cl_crosshair_screen_height 960',
];
const listed = { slug: 'x', tables: {}, convars: { cl_crosshairstyle: '4', cl_crosshair_length: '9', cl_crosshair_thickness: '9', cl_crosshair_gap: '9' } };
const m = withMatch(rec('donk'), NEW);
check('a match code of the new system beats an old settings.gg crosshair', [m.kind, m.heightSource, m.listedNew, m.warnings], ['match', 'code', false, []]);
check('...with every setting its code holds (outline colours only with an outline)', m.commands, MATCH_COMMANDS);
const m2 = withMatch(listed, NEW);
check('...and beats a new-format settings.gg crosshair, taking nothing from it', [m2.kind, m2.listedNew, m2.commands], ['match', true, MATCH_COMMANDS]);
check('an old match code (version 1) changes nothing: old settings.gg crosshair', withMatch(rec('donk'), OLD), donk);
check('...and a new-format settings.gg crosshair wins over it', withMatch(listed, OLD), conv(listed));
check('no match code changes nothing', conv({ ...rec('donk'), match_crosshair: undefined }), donk);
check('old codes are not logged', logged, []);
const damaged = `${NEW.slice(0, -1)}H`;
check('a code that does not decode is ignored', [withMatch(rec('donk'), damaged), withMatch(listed, damaged)], [donk, conv(listed)]);
check('...with a note in the log', [logged.length, logged[0]?.startsWith(`donk: match crosshair ${damaged} ignored: `)], [2, true]);
// bytes 1.. as a code: checksum over the bytes before `summed`, then base 57, least significant digit first
const digits = (tail, size, count, summed = size) => {
  const bytes = [0, ...tail, ...Array(size - 1 - tail.length).fill(0)];
  bytes[0] = bytes.slice(0, summed).reduce((a, x) => a + x, 0) % 256;
  let v = bytes.reduce((a, x) => a * 256n + BigInt(x), 0n), out = '';
  for (let i = 0; i < count; i++, v /= 57n) out += ALPHABET[Number(v % 57n)];
  return out;
};
const encode = (tail) => `CS${digits(tail, 32, 44)}`;
// codes whose fields are all at their maximum
const extremes = [[255, 127], [255, 128], [1, 0]].map((gap) => withMatch(rec('donk'),
  encode([1, 100, 0, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, ...gap, 255, 255, 255, 255, 255, 255, 255])));
check('extreme codes come out as match crosshairs within CS2\'s ranges', [extremes.map((x) => x.kind), extremes.flatMap((x) => x.commands).filter((c) => {
  const [k, v] = c.split(' ');
  const [lo, hi] = RANGES[k];
  return !/^-?\d+(\.\d+)?$/.test(v) || (lo !== null && Number(v) < lo) || (hi !== null && Number(v) > hi);
})], [['match', 'match', 'match'], []]);
check('...clamped, not dropped', ['cl_crosshairstyle', 'cl_crosshair_thickness', 'cl_crosshair_gap', 'cl_crosshair_screen_height', 'cl_ironsight_dot_scale']
  .map((k) => extremes[0].cv[k]), ['9', '32', '3840', '240', '2']);

// ---- interim codes: "CSGO-" version 3 and 4 (Sept 23-29, 2026), already the pixel system ----
const i4 = withMatch(rec('donk'), INTERIM);
check('an interim match code beats an old settings.gg crosshair', [i4.kind, i4.heightSource, i4.listedNew, i4.warnings], ['match', 'code', false, []]);
check('...with every setting its code holds that shapes it, and CS2\'s defaults for the iron-sight dot it lacks', i4.commands, [
  'cl_crosshairstyle 4', 'cl_crosshair_length 2', 'cl_crosshair_thickness 2', 'cl_crosshair_gap 0',
  'cl_crosshairdot 0', 'cl_crosshair_t 0', 'cl_crosshair_drawoutline 0', 'cl_crosshair_recoil 0',
  'cl_crosshaircolor_r 0', 'cl_crosshaircolor_g 255', 'cl_crosshaircolor_b 0', 'cl_crosshaircolor_a 255',
  'cl_ironsight_usecrosshaircolor 0', 'cl_ironsight_dot_scale 1', 'cl_crosshair_screen_height 960']);
check('...and beats a new-format settings.gg crosshair, taking nothing from it',
  [withMatch(listed, INTERIM).listedNew, withMatch(listed, INTERIM).commands], [true, i4.commands]);
// The game's own two example codes and pros' real ones (procrosshairs.com), as decoded by the reference:
// cursed-crosshair-generator fa88525, public/js/sharecode.js decode(), values in this order
const REF_ORDER = ['style', '_length', '_thickness', '_gap', 'dot', '_t', '_drawoutline', '_recoil', 'color_r', 'color_g', 'color_b', 'color_a',
  'outline_r', 'outline_g', 'outline_b', 'outline_a', '_dynamic_splitdist', '_dynamic_splitalpha_innermod', '_dynamic_splitalpha_outermod',
  '_dynamic_maxdist_splitratio', '_dynamic_spread_limit', '_screen_height'].map((k) => `cl_crosshair${k}`);
const REFERENCE_DECODES = [
  ['2000913 example', 'CSGO-frCAy-PRXin-PY8Kj-wDTUo-TWAwO', '4 255 31 0 0 0 1 0 4 8 2 0 0 0 0 0 127 0.45 0.3 1.12 0 1440'],
  ['2000921 example', 'CSGO-y9Qw8-sCzPb-jORFu-ov6L8-GwMXL', '7 11 3 5 0 0 0 1 0 255 0 255 0 0 0 255 4 0 1 1 255 1440'],
  ['jackz', 'CSGO-NNt8d-CZnXQ-rbGZC-hXT5N-n5oQD', '4 5 2 4 0 0 1 0 250 250 50 200 0 0 0 200 5 1 0.45 0.3 181 768'],
  ['chr1zn', 'CSGO-5TQDq-XeDnx-jwTmq-zytG2-6JXzE', '3 5 1 3 1 0 0 0 0 255 255 255 0 0 0 255 3 0 1 1 255 1080'],
  ['m0nesy', 'CSGO-nzyQO-UY2Ad-JqzL3-jathu-ScBbC', '8 2 2 0 1 0 0 0 0 255 246 246 0 0 0 246 3 0 1 1 227 960'],
  ['bodyy', 'CSGO-Unu7H-YP6KP-TJ3qk-PiOkY-KbbQM', '7 3 2 2 0 0 2 0 0 255 49 255 0 0 0 255 3 0 1 1 8 1024'],
  ['nicoodoz', 'CSGO-dZPpL-f5STu-Dh2BZ-AixNK-JVXGQ', '4 5 2 4 0 1 1 0 255 181 0 255 0 0 0 255 6 1 0.3 0.3 170 960'],
  ['perfecto', 'CSGO-Uci9O-RAxC4-OLXNs-Oidi6-FBNoD', '6 2 2 1 0 0 1 0 0 255 49 255 0 0 0 255 3 0 1 1 227 960'],
  ['styko', 'CSGO-iFbkf-cYhZC-a8Cc6-uDOOb-LvF7K', '5 2 2 0 1 0 1 0 0 255 186 255 0 0 0 255 7 1 0.4 0.3 255 1080'],
];
check('both of the game\'s version 3 examples are covered', Object.values(VERSION_3_EXAMPLES), REFERENCE_DECODES.slice(0, 2).map(([, code]) => code));
for (const [who, code, values] of REFERENCE_DECODES) {
  const { kind, cv } = withMatch(rec('donk'), code);
  const want = Object.fromEntries(values.split(' ').map((v, i) => [REF_ORDER[i], v]));
  if (Number(want.cl_crosshair_dynamic_maxdist_splitratio) > 1) want.cl_crosshair_dynamic_maxdist_splitratio = '1';  // CS2's maximum
  if (want.cl_crosshair_drawoutline === '0') for (const c of 'rgba') delete want[`cl_crosshairoutline_${c}`];
  for (const name of hidden(want.cl_crosshairstyle)) delete want[name];
  check(`${who}: an interim code decodes as in the reference`, [kind, REF_ORDER.map((k) => cv[k])], ['match', REF_ORDER.map((k) => want[k])]);
}
const interim = (tail) => `CSGO-${digits(tail, 18, 25, 16).match(/.{5}/g).join('-')}`;
const top = (version, ...height) => withMatch(rec('donk'), interim([version, ...Array(12).fill(255), ...height, 255, 255]));
const cvOf = (x, ks) => ks.map((k) => x.cv[`cl_crosshair${k}`]);
check('interim values outside CS2\'s ranges are clamped, and the last two bytes are not in the checksum',
  cvOf(top(4, 0, 0), ['style', '_drawoutline', '_dynamic_maxdist_splitratio', '_screen_height']),
  ['9', '2', '1', '240']);
check('a higher version is read as version 4, as the game does', top(5, 100, 5).commands, top(4, 100, 5).commands);
check('version 3 has an on/off outline', cvOf(top(3, 100, 5), ['_drawoutline', '_screen_height']), ['1', '1380']);
logged.length = 0;
const undecodable = [`${INTERIM.slice(0, -1)}N`, INTERIM.replace('b', 'l'), INTERIM.slice(0, -6), `CSGO${'-99999'.repeat(5)}`, interim([2])];
check('interim codes that do not decode are ignored', undecodable.map((c) => withMatch(rec('donk'), c)), undecodable.map(() => donk));
check('...each with a note in the log that says why', logged.map((l) => l.replace(/^donk: match crosshair CSGO-\S+ ignored: /, '')), [
  'Share code checksum mismatch.', 'Invalid share-code character: l.', 'Expected CSGO- followed by five groups of five characters.',
  'Share code overflows 18 bytes.', 'Share code version 2 is not supported.']);

// ---- share codes: offered only for the crosshair shown ----
// a made-up "CS" code: style 4, length 2, thickness 1, gap 1, green, no outline, dot, authored at 960p
const shareCode = (height = 960, length = 2) => encode([1, height & 255, height >> 8, 4 | 64, 0, 255, 0, 255,
  0, 0, 0, 255, 1, 1, 0, length, 255, 3, 0, 0, 0, 90]);
const listing = (code, over = {}) => ({ slug: 'made', crosshair_code: code, tables: {}, convars: {
  cl_crosshairstyle: '4', cl_crosshair_length: '2', cl_crosshair_thickness: '1.000000', cl_crosshair_gap: '1',
  cl_crosshairdot: 'true', cl_crosshair_t: 'false', cl_crosshair_drawoutline: '0', cl_crosshair_recoil: '0',
  cl_crosshaircolor_r: '0', cl_crosshaircolor_g: '255', cl_crosshaircolor_b: '0', cl_crosshaircolor_a: '255',
  cl_crosshair_screen_height: '960', ...over } });
const offered = (r) => convertPlayer(r).shareCode ?? null;
const own = shareCode();
check('a listed code that gives the listed crosshair is offered', [convertPlayer(listing(own)).kind, offered(listing(own))], ['copied', own]);
check('...not one of another size or screen height',
  [offered(listing(shareCode(960, 3))), offered(listing(shareCode(1080))), offered(listing(own, { cl_crosshairdot: '0' }))], [null, null, null]);
check('...not one that does not decode, an old one, or none',
  [`${own.slice(0, -1)}${own.endsWith('A') ? 'B' : 'A'}`, INTERIM, null].map((c) => offered(listing(c))), [null, null, null]);
check('a match crosshair offers its own code, never the listed one', withMatch(listing(own), shareCode(960, 3)).shareCode, shareCode(960, 3));
check('...none when it is an interim code', withMatch(listing(own), INTERIM).shareCode, undefined);
check('...none for a converted crosshair', offered({ ...rec('donk'), crosshair_code: own }), null);

// ---- classic configs: settings CS:GO gained later are off, with the right reason ----
const classicP = (date, convars = {}, extra = {}) => ({ id: 'x', config: { date, ...extra,
  convars: { cl_crosshairsize: '2', cl_crosshairgap: '-1', cl_crosshairstyle: '4', ...convars } } });
const classic = (...a) => classicRecord(2013, classicP(...a));
const codes = (r) => r.notes.map((x) => x.code);
const pick = (r, ks) => ks.map((k) => r.convars[k]);
const c2012 = classic('2012-12-13');
check('2012: outline, T and recoil off', pick(c2012, ['cl_crosshair_drawoutline', 'cl_crosshair_t', 'cl_crosshair_recoil']), ['0', '0', '0']);
check('2012: they did not exist yet', codes(c2012), ['era-features-off']);
check('2012 style 4: the gap still changed per weapon', c2012.convars.cl_crosshairgap_useweaponvalue, '1');
check('...which the converter reports', convertPlayer(c2012).warnings.some((w) => w.code === 'weapon-gap-dropped'), true);
check('...in words that fit a config without the setting', c2012.rewrite['weapon-gap-dropped']?.startsWith('Until 5 Jun 2013'), true);
check('2014 style 4: weapon gap off (not added yet)', classic('2014-04').convars.cl_crosshairgap_useweaponvalue, '0');
check('2012 style 2 says CS2 style 2 is the accurate one', codes(classic('2012-12-13', { cl_crosshairstyle: '2' })).includes('era-style-2'), true);
check('2015 style 2 has no such note', codes(classic('2015', { cl_crosshairstyle: '2' })).includes('era-style-2'), false);
check('2013 (unknown day): outline existed by May, so on by default (CS:GO\'s default)', [codes(classic('2013')),
  classic('2013').convars.cl_crosshair_drawoutline], [['era-features-off', 'era-default-outline'], '1']);
check('a CS:GO outline width below 0.1 was drawn at 0.1: the half outline', [codes(classic('2014-04', { cl_crosshair_drawoutline: '1',
  cl_crosshair_outlinethickness: '0' })).includes('outline-min'), convertPlayer(classic('2014-04', { cl_crosshair_drawoutline: '1',
  cl_crosshair_outlinethickness: '0' })).commands.includes('cl_crosshair_drawoutline 2')], [true, true]);
check('an unlisted CS:GO style (6) was drawn like style 5', [convertPlayer(classic('2014-07', { cl_crosshairstyle: '6' })).commands[0],
  codes(classic('2014-07', { cl_crosshairstyle: '6' })).includes('style-unlisted')], ['cl_crosshairstyle 5', true]);
check('the original style 2 (before 12 Feb 2014) is exported as style 5, not CS2\'s accurate style 2',
  convertPlayer(classic('2012-12-13', { cl_crosshairstyle: '2' })).commands[0], 'cl_crosshairstyle 5');
const windowed = classic('2013', {}, { window: ['2013-01-13', '2013-04-25'] });
check('a window ending on the update day predates it', classic('2014-07', {}, { window: ['2014-07-23', '2014-08-01'] })
  .notes[0].text.includes('cl_crosshairgap_useweaponvalue'), true);
check('a known window narrows the era', [windowed.convars.cl_crosshairgap_useweaponvalue, codes(windowed)], ['1', ['era-features-off']]);
check('2022: off by default, recoil cheat-protected', codes(classic('2022-04-30', { cl_crosshair_drawoutline: '1' })),
  ['era-default-off', 'era-recoil-cheat']);
check('a set value is kept', classic('2022-04-30', { cl_crosshair_drawoutline: '1' }).convars.cl_crosshair_drawoutline, '1');
check('a CS2 config keeps the parser default for recoil', classic('2024-01-01').convars.cl_crosshair_recoil, undefined);
check('alpha outside 0-255 is clamped', classic('2014', { cl_crosshairalpha: '99999' }).convars.cl_crosshairalpha, '255');
check('the crosshair converts at its own source\'s resolution', classic('2014', {}, { video: { Resolution: '1024x768' },
  crosshair_resolution: '1280x1024' }).tables['Video Settings'].Resolution, '1280x1024');

// ---- warnings: one plain sentence each, with the player's own values ----
const said = (r) => Object.fromEntries(convertPlayer(r).warnings.map((w) => [w.code, w.text]));
const odd = said(classic('2013', { cl_crosshairstyle: '5', cl_crosshairsize: '14', cl_crosshairthickness: '0', cl_crosshairgap: '-39',
  cl_crosshair_drawoutline: '1', cl_crosshair_outlinethickness: '2', cl_crosshair_t: '1', cl_crosshairgap_useweaponvalue: '1' }));
check('a crosshair with many warnings says each in plain words', odd, {
  'defaults-filled': 'Not in this config, so the pre-update game defaults are used: dot 0, alpha 200, usealpha 1, colour 5, rgb 0/255/0.',
  'legacy-style-5-gap': "At 1080p the old style 5 had a gap of -35 px at rest; this comes from the old game's code and isn't checked in game.",
  'old-shape-not-drawable': "CS2 can't draw the old crosshair exactly, because its outline was wider than 1 px or covered some of the colour, so this is the closest shape found.",
  'pixel-centering-shift': 'Bars with an odd width are centred on a different pixel in CS2, so the crosshair may appear 1 px off.',
  'appearance-refined': "The length, thickness or gap isn't the closest one to the old size, because these values together look more like the old crosshair.",
  'visible-minimum': 'The old thickness 0 still drew a thin line, so the thickness here is at least 1.',
  'crossed-arms-folded': 'The old gap was so negative that each arm ended up on the opposite side of the centre, so the gap here is worked out from where the arms ended up.',
  'inverted-t-unrepresentable': 'The old T was upside down, with its vertical arm above the bar, but CS2 draws that arm below.',
  'outline-replacement-unverified': "CS2's outline is taken to be 1 px wide on every side, which isn't checked in game yet.",
  'outline-width-reduced': "The old outline (thickness 2) was 2 px wide, but CS2's is 1 px.",
  'style-family-experimental': "This is style 5, Dynamic Cross (Legacy/Shot Feedback), which like the old style 5 rests at this gap and widens when you fire; how far it widens isn't checked in game.",
  'weapon-gap-dropped': "The old gap changed with the weapon (cl_crosshairgap_useweaponvalue 1), but CS2 has one gap, so this crosshair leaves out the weapon's part.",
});
check('the style 5 gap names style 4 only when that differed', said(rec('fino', { cl_crosshairgap: '-1' }))['legacy-style-5-gap']
  .replace(/^At \d+p /, ''), "the old style 5 had a gap of 2 px at rest, where style 4 had 3 px; this comes from the old game's code and isn't checked in game.");
check('style 2 says its gap is added to the spread', said(rec('kscerato', { cl_crosshairstyle: '2' }))['style-family-experimental']
  .startsWith("This is style 2, Dynamic Cross (Classic), which like the old one adds the gap to the weapon's spread"), true);
const outlined = (thickness, over = {}) => said(rec('kscerato', { cl_crosshair_drawoutline: '1', cl_crosshair_outlinethickness: thickness, ...over }));
check('an uneven outline keeps its thickness and widths', outlined('1.5')['outline-asymmetric-approx'],
  "The old outline (thickness 1.5) was 2 px wide on the top and left and 1 px on the bottom and right, but CS2's is 1 px on every side.");
check('additive colour keeps its opacities', outlined('1', { cl_crosshairusealpha: '0' })['additive-blend-approximated'],
  'The old game added the colour to the background at opacity 200, which never darkened it; in CS2 opacity 200 looks dimmer, ' +
  'so the colour is at 255 here and any outline at 200.');
// the converter's own wordings, for the variants the fixtures don't reach
const plain = (code, text) => plainWarning({ code, text }).text;
check('a dot-like crosshair keeps its overlaps', plain('aim-shape-preserved', 'The old visible aiming shape is a dot. The export prioritizes ' +
  'those aiming pixels (100% overlap after alignment); total appearance overlap, including outline differences, is 42%. These are model ' +
  'comparisons, not in-game validation.'), 'The visible colour of the old crosshair was just a dot, so matching the dot came first: it ' +
  'overlaps 100%, and the whole crosshair with its outline 42%.');
check('an old T through the bar keeps its lengths', plain('inverted-t-unrepresentable', "The old T's single vertical arm ran through the " +
  'horizontal bar, 33 px above and 7 px below it, which a T cannot draw. The export keeps T, so only the part below the bar is drawn.'),
  "The old T's vertical arm reached 33 px above the bar and 7 px below it, but CS2 only draws the part below.");
check('black bars for an outline-only crosshair keep their opacity', plain('outline-only-as-core', 'The old crosshair showed only outline ' +
  'strokes (size 0 with an outline) and the current game draws nothing for length 0, so the export draws those strokes as bars in the old ' +
  'outline colour (black, opacity 180) with the outline off.'), 'The old size 0 showed only the outline, but CS2 draws nothing at length 0, ' +
  'so black bars at opacity 180 replace it, with the outline off.');
check('merged arms are not called crossed arms', plain('crossed-arms-folded', 'The negative gap made the old arms cross the centre and merge ' +
  'into one solid bar per axis.').includes('met across the centre'), true);
check('an uneven old shape says why it can\'t be drawn', plain('old-shape-not-drawable', 'its visible shape is not the same mirrored left to right'),
  "CS2 can't draw the old crosshair exactly, because its left and right sides weren't the same, so this is the closest shape found.");
check('a warning without a sentence of its own keeps its text', plain('some-new-code', 'New note, 3 px.'), 'New note, 3 px.');
check('...and so does one worded in a way we don\'t know', ['legacy-style-5-gap', 'pixel-centering-shift', 'crossed-arms-folded',
  'inverted-t-unrepresentable', 'old-shape-not-drawable', 'style-family-experimental', 'aim-shape-preserved', 'outline-width-reduced']
  .filter((code) => plain(code, 'New note, 3 px.') !== 'New note, 3 px.'), []);

if (fails.length) {
  console.log(`${fails.length} failure(s) of ${n} checks:`);
  for (const f of fails) console.log('  FAIL', f);
  process.exit(1);
}
console.log(`all ${n} checks passed`);
