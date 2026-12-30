#!/usr/bin/env python3
"""
Static site generator for cs2-pro-configs.

Prerenders the whole site to plain HTML so search engines (and users
without JS) see full content:
  index.html          - search, HLTV rankings, prerendered player grid
  p/<slug>/index.html - one static page per player (clean URLs)
  cfg/<slug>.cfg      - the converted config as an exec-able file
  assets/names.json   - names for the header search
  player.html         - redirect stub for legacy ?p= links
  sitemap.xml, robots.txt, 404.html

Run AFTER scrape.py and crosshair.mjs (reads data/*.json, cfg/raw/*.cfg).
Canonical origin: https://copyprosta.com
"""

import colorsys
import hashlib
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from scrape import round_edpi

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://copyprosta.com"
MATCHES = "https://procrosshairs.com"

# CS2 still ships the Source tokenizer, which rejects a console line longer than
# 510 characters ("...overflows the tokenizer buffer.. Skipping!"), so every
# console copy string is kept at or under this, with a margin
LINE_LIMIT = 500

# convars a CS2 config can set, with [min, max], from the game's convar dump
# (scraper/tools/cs2_convars.py). Anything else - removed, renamed, cheat-protected
# or never a CS2 convar (cl_drawhud, cl_radar_size, cl_mouselook, setting.defaultres,
# m_rawinput, ...) - is left out of every paste. The cl_crosshair* convars are
# replaced as a whole by the crosshair commands from crosshair.mjs.
_CS2 = json.loads((Path(__file__).resolve().parent / "cs2_convars.json").read_text())
CS2_CONVARS = _CS2["convars"]
CS2_CHEAT = set(_CS2.get("cheat", []))
# CS:GO names CS2 renamed (old configs)
RENAMED = {"zoom_sensitivity_ratio_mouse": "zoom_sensitivity_ratio",
           # 1 = show the alive count instead of avatars, in both games
           "cl_hud_playercount_showcount": "cl_teamcounter_playercount_instead_of_avatars"}
# CS:GO cl_righthand 1 (right hand) is CS2 cl_prefer_lefthanded 0
INVERTED = {"cl_righthand": "cl_prefer_lefthanded"}

BUCKETS = [
    ("crosshair", "Crosshair", "cl_crosshair_*", lambda n: n.startswith("cl_crosshair")),
    ("mouse", "Mouse & Sensitivity", "sensitivity",
     lambda n: n.startswith(("sensitivity", "zoom_sensitivity", "m_yaw", "m_pitch", "m_customaccel"))),
    ("viewmodel", "Viewmodel", "viewmodel_*", lambda n: n.startswith("viewmodel")),
    ("radar", "Radar", "cl_radar_*",
     lambda n: n.startswith("cl_radar_") or n == "cl_hud_radar_scale"),
    ("hud", "HUD", "hud_*",
     lambda n: n.startswith(("hud_", "safezone", "cl_hud_")) or n.startswith((
         "cl_drawhud", "cl_showfps", "cl_teammate_colors_show",
         "cl_show_clan_in_death_notice", "cl_allow_animated_avatars",
         "cl_teamcounter_playercount_instead_of_avatars"))),
    ("misc", "Performance & Other", "misc", None),
]

# the full config as console lines: crosshair, then mouse/viewmodel/radar, then HUD/misc
PART_GROUPS = [
    ("Crosshair", ("crosshair",)),
    ("Mouse, viewmodel & radar", ("mouse", "viewmodel", "radar")),
    ("HUD & other", ("hud", "misc")),
]


def asset_url(name: str) -> str:
    """/assets/<name>?v=<content hash>: a deploy that changes the file changes the URL, so
    browsers never pair new pages with a cached older app.js or style.css."""
    digest = hashlib.sha256((ROOT / "assets" / name).read_bytes()).hexdigest()[:10]
    return f"/assets/{name}?v={digest}"


def json_script(obj) -> str:
    # </script> inside a JSON string would break out of the script tag
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def esc(s) -> str:
    return (str(s if s is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


FAVICON = "/assets/favicon.svg"
SITE = "CS2 Pro Configs"


# Colours, the theme and the class "js" are set before the first paint: a saved theme never flashes
# the other one, and controls that need JavaScript stay hidden when it doesn't run.
HEAD_SCRIPT = ("(function(d){d.className='js';try{var t=localStorage.getItem('copyprosta:theme');"
               "if(t==='dark'||t==='light')d.dataset.theme=t}catch(e){}})(document.documentElement)")

# the site's mark: a static crosshair
MARK = ('<svg class="mark" viewBox="0 0 32 32" width="32" height="32" aria-hidden="true" focusable="false">'
        '<rect width="32" height="32" rx="8"/><path d="M14 6h4v7h-4zM14 19h4v7h-4zM6 14h7v4H6zM19 14h7v4h-7z"/></svg>')

ICONS = {
    "copy": '<rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M5.5 15A1.5 1.5 0 0 1 4 13.5V6a2 2 0 0 1 2-2h7.5A1.5 1.5 0 0 1 15 5.500"/>',
    "check": '<path d="m5 12.500 4.500 4.500L19 7.500"/>',
    "search": '<circle cx="11" cy="11" r="6.500"/><path d="m20 20-4.200-4.200"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "sun": '<circle cx="12" cy="12" r="3.500" fill="currentColor"/><path d="M12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.300 5.300l1.400 1.400M17.300 17.300l1.400 1.400M18.700 5.300l-1.400 1.400M6.700 17.300l-1.400 1.400"/>',
    "moon": '<path d="M20 14.200A8 8 0 0 1 9.800 4a8 8 0 1 0 10.200 10.200Z"/>',
    "download": '<path d="M12 4v11M7.500 10.500 12 15l4.500-4.500M5 19.500h14"/>',
}
ICON_SPRITE = ('<svg class="sprite" width="0" height="0" aria-hidden="true" focusable="false">'
               + "".join(f'<symbol id="i-{k}" viewBox="0 0 24 24">{v}</symbol>' for k, v in ICONS.items()) + "</svg>")


def icon(name: str) -> str:
    return f'<svg class="i" aria-hidden="true"><use href="#i-{name}"/></svg>'


def human_date(date) -> str:
    """"2014-06-12" -> "12 Jun 2014", "2014-04" -> "Apr 2014"; anything else as it is."""
    m = re.fullmatch(r"(\d{4})-(\d\d)(?:-(\d\d))?", str(date or ""))
    if not m:
        return str(date or "undated")
    y, mon, day = m.groups()
    return (f"{int(day)} " if day else "") + f"{datetime(int(y), int(mon), 1):%b} {y}"


def page_html(*, title, desc, path, main, page="plain", head="", ld=None, current="", foot="", tail="", indexable=True) -> str:
    """The shell every page shares: head, header with navigation and search, footer.
    path is the canonical path ("" for a page without one); current is the navigation entry this page is."""
    def nav(href, text, key):
        here = ' aria-current="page"' if current == key else ""
        return f'<li><a href="{href}"{here}>{text}</a></li>'
    canonical = f'\n  <link rel="canonical" href="{BASE}{esc(path)}">' if path else ""
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  {f'<meta name="description" content="{esc(desc)}">' if desc else ""}{canonical}{"" if indexable else '<meta name="robots" content="noindex">'}
  <meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">
  <meta name="theme-color" content="#181b21" media="(prefers-color-scheme: dark)">
  {head}
  <link rel="icon" href="{FAVICON}" type="image/svg+xml">
  <link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">
  <link rel="preload" href="/assets/fonts/schibsted-grotesk-latin.woff2" as="font" type="font/woff2" crossorigin>
  <script>{HEAD_SCRIPT}</script>
  <link rel="stylesheet" href="{asset_url('style.css')}">
  {f'<script type="application/ld+json">{json_script(ld)}</script>' if ld else ""}
</head>
<body data-page="{page}" data-names="{asset_url('names.json')}">
  {ICON_SPRITE}
  <a class="skip-link" href="#main">Skip to content</a>
  <header class="top" id="top">
    <div class="wrap top-in">
      <a class="logo" href="/">{MARK}<span>copyprosta</span></a>
      <button type="button" class="icon-btn find-btn needs-js" id="find" aria-expanded="false" aria-controls="find-form"><span class="sr-only">Search</span>{icon("search")}{icon("close")}</button>
      <form class="find needs-js" id="find-form" role="search" action="/" aria-label="All pages">
        <label class="sr-only" for="find-q">Go to a player</label>
        {icon("search")}
        <input id="find-q" name="q" type="search" placeholder="Go to a player" autocomplete="off" autocapitalize="off" spellcheck="false" role="combobox" aria-expanded="false" aria-autocomplete="list" aria-controls="find-list">
        <ul class="find-list" id="find-list" role="listbox" aria-label="Players" hidden></ul>
      </form>
      <button type="button" class="icon-btn menu-btn needs-js" id="menu" aria-expanded="false" aria-controls="menu-panel"><span class="sr-only">Menu</span>{icon("menu")}{icon("close")}</button>
      <div class="menu" id="menu-panel">
        <nav class="nav" id="nav" aria-label="Main">
          <ul>
            {nav("/#players", "Players", "players")}
            {nav("/#top10", "Top 10", "top10")}
            {nav("/classic/", "Classic", "classic")}
            {nav("/#how", "How to paste", "how")}
          </ul>
        </nav>
        <button type="button" class="theme needs-js" id="theme" role="switch" aria-checked="false"><span class="theme-label">Dark mode</span><span class="theme-track" aria-hidden="true"><span class="theme-thumb">{icon("sun")}{icon("moon")}</span></span></button>
      </div>
    </div>
  </header>

  <main class="wrap" id="main" tabindex="-1">
{main}
  </main>

  <footer class="foot" id="foot">
    <div class="wrap">
      {foot}
      <div class="foot-cols">
        <div class="foot-about">
          <a class="logo" href="/">{MARK}<span>copyprosta</span></a>
          <p>CS2 pros' settings as console commands you can copy and paste. An unofficial fan-made tool, not affiliated with Valve, HLTV, settings.gg, procrosshairs.com or any player. CS2 and Counter-Strike are trademarks of Valve.</p>
        </div>
        <nav aria-labelledby="foot-site"><h2 id="foot-site">Site</h2>
          <ul><li><a href="/#players">All players</a></li><li><a href="/#top10">HLTV Top 10</a></li><li><a href="/classic/">Classic configs</a></li><li><a href="/#how">How to paste</a></li></ul></nav>
        <nav aria-labelledby="foot-data"><h2 id="foot-data">Data and code</h2>
          <ul><li><a href="https://settings.gg/players" target="_blank" rel="noopener">settings.gg</a></li><li><a href="{MATCHES}" target="_blank" rel="noopener">procrosshairs.com</a></li><li><a href="https://github.com/AntonyPerez0/cs2-pro-configs" target="_blank" rel="noopener">Source on GitHub</a></li></ul></nav>
      </div>
      <div class="foot-end">
        <label class="check needs-js"><input type="checkbox" id="slash" checked> Keyboard shortcut: <kbd>/</kbd> to search</label>
        <a href="#top">Back to top</a>
      </div>
    </div>
  </footer>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>
  {tail}<script src="{asset_url('app.js')}"></script>
</body>
</html>
'''


def social_head(*, title, desc, path, image, kind="website", card="summary", tw_desc="", twitter=True) -> str:
    """Open Graph and Twitter tags. card=None: none for Twitter; twitter=False: only the card type."""
    return "\n  ".join([
        f'<meta property="og:site_name" content="{SITE}">',
        f'<meta property="og:title" content="{esc(title)}">',
        f'<meta property="og:description" content="{esc(desc)}">',
        f'<meta property="og:type" content="{kind}">',
        f'<meta property="og:url" content="{BASE}{esc(path)}">',
        f'<meta property="og:image" content="{image}">',
        *([f'<meta name="twitter:card" content="{card}">'] if card else []),
        *([f'<meta name="twitter:title" content="{esc(title)}">',
           f'<meta name="twitter:description" content="{esc(tw_desc or desc)}">',
           f'<meta name="twitter:image" content="{image}">'] if twitter else [])])


def section(sid: str, title: str, body: str, action: str = "", tag: str = "") -> str:
    """A titled panel; action is what sits at the right of its heading."""
    count = f' <span class="tag">{esc(tag)}</span>' if tag else ""
    return f'''<section class="sec" id="{sid}" aria-labelledby="{sid}-title">
      <div class="sec-head"><h2 id="{sid}-title">{esc(title)}{count}</h2>{action}</div>
      {body}
    </section>'''


def copy_button(pieces, visible: str, who: str = "", what: str = "", cls: str = "btn", ico: bool = True, done: str = "") -> str:
    """One copy button. Its accessible name is the visible label and then `who`, read out but not shown (", donk"):
    the label stays in one piece, so saying what you see works with speech input (WCAG 2.5.3). `what` is the
    thing copied as the message about it names it; `done` is the whole message where what to
    do next isn't the console. When the commands need more than one paste (one console line
    is 510 characters at most), the button says which one it copies and moves on to the next after each click (app.js)."""
    lines = [p if isinstance(p, str) else console_line(p) for p in pieces]
    more = "".join(f' data-copy-{i}="{esc(t)}"' for i, t in enumerate(lines[1:], 2))
    part = f' <span class="copy-n">1 of {len(lines)}</span>' if len(lines) > 1 else ""
    message = f' data-done="{esc(done)}"' if done else ""
    return (f'<button type="button" class="{cls} copy" data-copy="{esc(lines[0])}"{more} data-what="{esc(what)}"{message}>'
            + (icon("copy") if ico else "") + f'<span class="copy-t">{visible}</span>{part}'
            + (f'<span class="sr-only">{who}</span>' if who else "") + "</button>")


def list_copy_button(xp, nick: str, year="") -> str:
    """The copy button in a list of players. On a phone it is only "Copy", so the words that go from
    the label (.w) are read out after the name instead (.n)."""
    year = f" {year}" if year else ""
    return copy_button(xhair_chunks(crosshair_commands(xp)), 'Copy<span class="w"> crosshair</span>',
                       f', {esc(nick)}<span class="n">&#39;s</span>{year}<span class="n"> crosshair</span>',
                       f"{nick}'s{year} crosshair", "btn btn-2", ico=False)


def steps_html(first=True) -> str:
    """What to do in the game. A page says how to turn on the console once: here where `first`, else by its
    first copy button (CONSOLE_HINT)."""
    console = f"<b>Turn on the console once.</b> {CONSOLE_HINT}" if first else "<b>Turn on the console once</b>, as said by the first copy button."
    return f'''<ol class="steps">
        <li>{console}</li>
        <li><b>Copy</b> a crosshair or {"the full config (in a few short parts)" if first else "config here"}.</li>
        <li><b>Press <kbd>~</kbd></b> in CS2, paste, press Enter.</li>
      </ol>'''


# said before anything can be pasted
CONSOLE_HINT = ("The CS2 console is off by default: turn it on in <b>Settings → Game → Enable Developer "
                "Console → Yes</b>. <b>~</b> is the key below Esc.")


def safe_value(v):
    """Value as it goes into a ;-joined console line, or None to drop it.
    Anything containing ; quotes or newlines would inject extra commands.
    Booleans become 1/0, which every convar accepts."""
    s = str(v).strip()
    if not s or any(c in s for c in ';"\n\r'):
        return None
    low = s.lower()
    if low == "true":
        return "1"
    if low == "false":
        return "0"
    return s


def bucket_convars(convars):
    out = {key: [] for key, *_ in BUCKETS}
    for k, v in (convars or {}).items():
        placed = False
        for key, _title, _tag, test in BUCKETS:
            if key == "misc":
                continue
            if test(k):
                out[key].append((k, v))
                placed = True
                break
        if not placed:
            out["misc"].append((k, v))
    return out


def cs2_command(k, v):
    """(command, note) for one config convar as CS2 accepts it: renamed where CS2
    renamed it, clamped to CS2's range, or (None, note) when CS2 has no such convar
    or the value is unsafe. note is None when nothing changed."""
    sv = safe_value(v)
    if sv is None:
        return None, None
    name = RENAMED.get(k, k)
    note = f"{k} is called {name} in CS2" if name != k else None
    if k in INVERTED and sv in ("0", "1"):
        name, sv = INVERTED[k], "1" if sv == "0" else "0"
        note = f"{k} {v} is {name} {sv} in CS2 (the value is inverted)"
    if name not in CS2_CONVARS:
        if name in CS2_CHEAT:
            return None, f"{k} is cheat-protected in CS2, left out"
        if k.startswith("setting."):  # CS2's own video settings, saved by the game, not set by a config
            return None, f"{k} is a video setting, set in Settings → Video (see Video settings), left out"
        return None, f"{k} doesn't exist in CS2, left out"
    lo, hi = CS2_CONVARS[name]
    try:
        x = float(sv)
    except ValueError:
        if lo is not None or hi is not None:  # a numeric convar given e.g. "null"
            return None, f"{k} {v} isn't a valid value, left out"
        return f"{name} {sv}", note
    clamped = max(lo, x) if lo is not None else x
    clamped = min(hi, clamped) if hi is not None else clamped
    if clamped != x:
        sv = f"{clamped:g}"
        note = f"{k} {v} is outside CS2's range, set to {sv}"
    return f"{name} {sv}", note


# what viewmodel_presetpos would otherwise set on top of, or instead of
VIEWMODEL_VALUES = ("viewmodel_fov", "viewmodel_offset_x", "viewmodel_offset_y", "viewmodel_offset_z")


def viewmodel_preset(convars):
    """(command, note) for viewmodel_presetpos. A preset sets the FOV and offsets, so it is left
    out when the config sets all of them itself; otherwise it goes before them. CS2 has presets
    1 and 2 only (CS:GO numbered them differently), so no other value is pasted."""
    convars = convars or {}
    v = convars.get("viewmodel_presetpos")
    if v is None:
        return None, None
    if all(k in convars and cs2_command(k, convars[k])[0] for k in VIEWMODEL_VALUES):
        return None, "viewmodel_presetpos left out: the FOV and offsets already set the viewmodel"
    if safe_value(v) not in ("1", "2"):
        return None, f"viewmodel_presetpos {v} left out: CS2 only has presets 1 and 2"
    return f"viewmodel_presetpos {safe_value(v)}", None


def section_commands(rec) -> dict:
    """Console commands per non-crosshair bucket (the crosshair comes from the
    converter, see crosshair_commands)."""
    buckets = bucket_convars(rec.get("convars"))
    out = {}
    for key, *_ in BUCKETS:
        if key == "crosshair":
            continue
        out[key] = []
        for k, v in buckets[key]:
            if k == "viewmodel_presetpos":
                continue
            cmd, _note = cs2_command(k, v)
            if cmd is not None and not shadowed(k, rec.get("convars")):
                out[key].append(cmd)
    preset, _note = viewmodel_preset(rec.get("convars"))
    if preset:
        out["viewmodel"].insert(0, preset)
    return out


def shadowed(k, convars) -> bool:
    """An old name whose CS2 name the config also sets: the CS2 one wins."""
    new = RENAMED.get(k) or INVERTED.get(k)
    return bool(new) and new in (convars or {})


def adaptation_notes(rec) -> list:
    """What cs2_command changed in a config (renamed, clamped, left out)."""
    notes = []
    convars = rec.get("convars") or {}
    for k, v in convars.items():
        if k == "viewmodel_presetpos":
            notes.append(viewmodel_preset(convars)[1])
        elif not k.startswith("cl_crosshair") and k != "cl_fixedcrosshairgap":  # crosshair: the converter's
            notes.append(f"{k} left out: the config also sets its CS2 name" if shadowed(k, convars)
                         else cs2_command(k, v)[1])
    return [n for n in notes if n]


def kind_of(xp) -> str:
    """"match" (the newest match's share code), "converted" from settings.gg's pre-patch settings,
    "copied" (settings.gg lists the new format) or "blocked"."""
    return (xp or {}).get("kind") or ("converted" if (xp or {}).get("commands") else "blocked")


def history_url(rec) -> str:
    """The player's procrosshairs.com page, where the match crosshairs come from."""
    return f"{MATCHES}/player/{rec['steamid64']}/{rec['slug']}"


def match_day(rec) -> str:
    """Day (UTC) of the newest match crosshair, e.g. "11 Dec 2026"."""
    d = datetime.strptime(rec["match_crosshair"]["time"], "%Y-%m-%dT%H:%M:%SZ")
    return f"{d.day} {d:%b %Y}"


def interim_code(rec) -> bool:
    """Whether a shown match crosshair is an interim "CSGO-" code (Sept 23-29, 2026), decoded by crosshair.mjs itself."""
    return rec["match_crosshair"]["code"].startswith("CSGO-")


def crosshair_commands(xp) -> list:
    """Crosshair commands, or [] when the converter refused the input."""
    return list(xp.get("commands") or []) if xp else []


def console_line(cmds) -> str:
    """Commands as the one line a copy button pastes. No space after ";": the console doesn't need
    it, and with it the longest new-format crosshairs don't fit one line."""
    return ";".join(cmds)


def chunk(cmds, limit=LINE_LIMIT) -> list:
    """Split commands into groups whose console_line is at most `limit` characters."""
    out, cur = [], []
    for c in cmds:
        if len(c) > limit:
            raise ValueError(f"console command longer than {limit} characters: {c[:60]}...")
        if cur and len(console_line(cur + [c])) > limit:
            out.append(cur)
            cur = []
        cur.append(c)
    if cur:
        out.append(cur)
    return out


# a crosshair's sizes, and the screen height they were authored at (set last: CS2 resets
# it whenever a size changes)
XHAIR_SIZE = ("cl_crosshair_length ", "cl_crosshair_thickness ", "cl_crosshair_gap ", "cl_crosshair_screen_height ")


def xhair_chunks(cmds, limit=LINE_LIMIT) -> list:
    """A crosshair paste as console lines. When it needs more than one, the sizes and the
    screen height share the last line, so no line sets sizes without their height."""
    if not cmds:
        return []
    if len(console_line(cmds)) <= limit:
        return [list(cmds)]
    size = [c for c in cmds if c.startswith(XHAIR_SIZE)]
    parts = chunk([c for c in cmds if not c.startswith(XHAIR_SIZE)], limit)
    if len(console_line(parts[-1] + size)) <= limit:
        parts[-1] = parts[-1] + size
    else:
        parts.append(size)
    return parts


def console_parts(rec, xp) -> list:
    """The full config as [(label, commands)], every part one console line of at
    most LINE_LIMIT characters."""
    sections = section_commands(rec)
    parts = []
    for label, keys in PART_GROUPS:
        cmds = crosshair_commands(xp) if keys == ("crosshair",) else [c for k in keys for c in sections[k]]
        pieces = xhair_chunks(cmds) if keys == ("crosshair",) else chunk(cmds)
        for i, piece in enumerate(pieces):
            parts.append((label + (f" ({i + 1}/{len(pieces)})" if len(pieces) > 1 else ""), piece))
    return parts


def full_commands(rec, xp) -> list:
    """Every console command in paste order (crosshair first)."""
    return [c for _, cmds in console_parts(rec, xp) for c in cmds]


def player_cfg(rec, xp) -> str:
    """The converted config as an exec-able .cfg file, one command per line."""
    slug = rec["slug"]
    nick = rec.get("nick") or slug
    kind = kind_of(xp)
    if kind == "match":
        about = [f"// Crosshair: used in a match on {match_day(rec)}" + (f", {history_url(rec)}" if rec.get("steamid64") else ""),
                 "// No other current settings are published by our sources." if rec.get("match_only")
                 else "// Other settings: listed by settings.gg."]
    elif kind == "converted":
        about = ["// Settings listed by settings.gg; the crosshair is converted from the old crosshair",
                 "// to the Sept 2026 crosshair system (community reconstruction)."]
    elif kind == "copied":
        about = ["// Settings and crosshair listed by settings.gg; the crosshair is already in the",
                 "// format CS2 uses since the Sept 2026 update."]
    else:
        about = ["// From the settings settings.gg lists for this player. The crosshair couldn't",
                 "// be converted automatically and is not included."]
    head = [f"// {nick} - CS2 config from {BASE}/p/{slug}/", *about,
            f"// Save as Counter-Strike Global Offensive/game/csgo/cfg/{slug}.cfg, then run: exec {slug}", ""]
    return "\n".join(head + full_commands(rec, xp)) + "\n"


def cmd_pre(cmds) -> str:
    """<pre> of a command line, one inline-block span per command so wrapping
    falls between commands, never inside one. Its text is one "; "-separated
    line; the copy buttons leave the spaces out (console_line)."""
    cmds = list(cmds)
    spans = [f"<span>{esc(c)}{';' if i < len(cmds) - 1 else ''}</span>" for i, c in enumerate(cmds)]
    return "<pre>" + " ".join(spans) + "</pre>"


def cmd_block(cmds) -> str:
    return f'<div class="cmd">{cmd_pre(cmds)}</div>'


def parts_html(rows) -> str:
    """Pastes to do in order, each with its button and its commands folded away: [(title, buttons, commands)]."""
    return '<ol class="parts">' + "".join(f'''<li class="part">
          <div class="part-head"><h3>{esc(title)}</h3>{buttons}</div>
          <details class="more"><summary>Show {len(cmds)} command{"s" if len(cmds) != 1 else ""}<span class="sr-only">: {esc(title)}</span></summary>{cmd_block(cmds)}</details>
        </li>''' for title, buttons, cmds in rows) + "</ol>"


def res_key(r: str):
    """Sort key for "1280x960"-style labels: width, then height."""
    w, _, h = r.partition("x")
    return (int(w) if w.isdigit() else 0, int(h) if h.isdigit() else 0)


# Avatars shown at 72 CSS px (player grid, top 10, classic index) are served from
# resized copies at 1x and 2x, so a 72 px slot doesn't download a 200-256 px original:
# data/avatars/<w>/<path under data/avatars>. They're rebuilt when their original
# changes (data/avatars/sized.json records each original's hash) and committed with
# the rest of the generated site.
AVATAR_DIR = ROOT / "data" / "avatars"
AVATAR_SIZES = (72, 144)
SIZED_MANIFEST = AVATAR_DIR / "sized.json"
_sized_old: dict = {}  # original path -> hash, from the last build
_sized_new: dict = {}  # this build's
_file_digests: dict = {}  # repo-relative path -> content hash, this build
_resized: set = set()  # resized copies already (re)made this build


def file_digest(path: str) -> str:
    """sha256 of a repo file's bytes, first 16 hex digits (the value sized.json records)."""
    if path not in _file_digests:
        _file_digests[path] = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()[:16]
    return _file_digests[path]


# Avatar paths aren't content-hashed and the weekly refresh can replace an image in
# place, so every avatar URL in the generated HTML carries ?v=<hash of the file it
# points at>. The URL changes exactly when the image does, which makes a long cache safe.
AVATAR_VERSION_LEN = 8


def versioned(path: str) -> str:
    """`path` with a ?v= content-hash query, or unchanged when the file isn't there."""
    if not (ROOT / path).is_file():
        return path
    return f"{path}?v={file_digest(path)[:AVATAR_VERSION_LEN]}"


def _load_sized_manifest() -> None:
    try:
        _sized_old.update(json.loads(SIZED_MANIFEST.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        pass


def sized_avatar(path: str, width: int):
    """Path of `path` resized to `width` px (made if missing or stale), or None when the
    original isn't larger, isn't under data/avatars/ or can't be resized here."""
    src = ROOT / path
    try:
        rel = src.relative_to(AVATAR_DIR)
    except ValueError:
        return None
    if not src.is_file():
        return None
    out = AVATAR_DIR / str(width) / rel
    digest = file_digest(path)
    if out not in _resized and (not out.is_file() or _sized_old.get(path) != digest):
        try:
            from PIL import Image  # Pillow, see requirements.txt
        except ImportError:
            return None
        with Image.open(src) as im:
            if im.width <= width:
                return None
            im = im.convert("RGBA" if "A" in im.getbands() or im.mode == "P" else "RGB")
            out.parent.mkdir(parents=True, exist_ok=True)
            im.resize((width, round(im.height * width / im.width)), Image.LANCZOS).save(
                out, "WEBP", quality=82, method=6)
            _file_digests.pop(out.relative_to(ROOT).as_posix(), None)
        _resized.add(out)  # once per build, however many pages show it
    _sized_new[path] = digest
    return out.relative_to(ROOT).as_posix()


def finish_sized_avatars() -> None:
    """Write the manifest and drop resized copies no page uses any more."""
    if not _sized_new:
        return
    keep = {AVATAR_DIR / str(w) / Path(p).relative_to("data/avatars") for p in _sized_new for w in AVATAR_SIZES}
    for w in AVATAR_SIZES:
        for f in (AVATAR_DIR / str(w)).rglob("*"):
            if f.is_file() and f not in keep:
                f.unlink()
    write_if_changed(SIZED_MANIFEST, json.dumps(dict(sorted(_sized_new.items())), indent=1) + "\n")


def avatar_img(path: str, size: int, lazy: bool = False, alt: str = "") -> str:
    src, srcset = path, ""
    if size <= AVATAR_SIZES[0]:
        x1, x2 = (sized_avatar(path, w) for w in AVATAR_SIZES)
        if x1:
            src = x1
            srcset = f' srcset="/{esc(versioned(x1))} 1x, /{esc(versioned(x2 or path))} 2x"'
    return (f'<img class="avatar" src="/{esc(versioned(src))}"{srcset} alt="{esc(alt)}" width="{size}" height="{size}"'
            + (' loading="lazy" decoding="async"' if lazy else "") + ">")


def face(nick: str, path, size: int, lazy: bool = True) -> str:
    """A player's picture in a list: decorative, because the name follows it."""
    return avatar_img(path, size, lazy=lazy) if path else letter_div(nick, size)


def letter_div(nick: str, size: int = 72) -> str:
    """Stand-in for a missing photo. The name is always written next to it, so it says nothing itself."""
    return f'<span class="avatar avatar-letter s{size}" aria-hidden="true">{esc((nick or "?")[:1].upper())}</span>'


CATEGORY_TITLES = {"mouse": "Mouse and sensitivity", "viewmodel": "Viewmodel", "radar": "Radar", "hud": "HUD", "misc": "Other settings"}


def category_sections_html(rec) -> str:
    sections = section_commands(rec)
    nick = rec.get("nick") or rec["slug"]
    mouse = (rec.get("tables") or {}).get("Mouse", {})
    parts = []
    for key, title in CATEGORY_TITLES.items():
        if not sections[key]:
            continue
        short = {"mouse": "mouse settings", "viewmodel": "viewmodel", "radar": "radar", "hud": "HUD", "misc": "other settings"}[key]
        button = copy_button(chunk(sections[key]), "Copy " + short, f", {esc(nick)}", f"{nick}'s {short}", "btn btn-2")
        body = cmd_block(sections[key])
        if key == "mouse":
            bits = []
            if mouse.get("DPI"):
                bits.append(f"{esc(mouse['DPI'])} DPI")
            if mouse.get("Polling rate"):
                bits.append(f"{esc(mouse['Polling rate'])} polling rate")
            sens = (rec.get("convars") or {}).get("sensitivity")
            edpi = ""
            if mouse.get("DPI") and sens:
                try:
                    edpi = f" That is eDPI {round_edpi(mouse['DPI'], sens)}."
                except ValueError:
                    pass
            if bits:
                body += (f'\n      <p class="note">{esc(nick)} uses {" and ".join(bits)}. {edpi} Set DPI and polling rate in your '
                         "mouse software, not in the game.</p>")
            hint = rec.get("dpi_hint")
            if hint and not mouse.get("DPI"):
                body += (f'\n      <p class="note">Their DPI isn\'t documented with this sensitivity. The matcher below '
                         f'assumes <b>{esc(hint["dpi"])} DPI</b>, from <a href="{esc(hint["source"])}" target="_blank" '
                         f'rel="noopener nofollow">their setup.gg profile</a> ({esc(human_date(hint["date"]))}, where they used '
                         f'sensitivity {esc(hint["sens"])}); change it if you know better.</p>')
            body += '\n      <div id="dpi-slot"></div>'
        if key == "misc":
            body += '\n      <p class="note">FPS caps, gamma and gameplay options from this player\'s config.</p>'
        parts.append(section(key, title, body, button))
    return "\n    ".join(parts)


def scaling_mode(video) -> str:
    """settings.gg's key is "Scaling mode"; the classic configs' is "Scaling Mode"."""
    return video.get("Scaling mode") or video.get("Scaling Mode") or ""


def video_tables_html(rec):
    tables = rec.get("tables") or {}
    groups = [("Display", tables.get("Video Settings", {})), ("Advanced video", tables.get("Advanced Video", {}))]
    if not any(d for _, d in groups):
        return ""
    inner = "".join(
        f'<table class="set"><caption>{name}</caption><thead class="sr-only"><tr><th scope="col">Setting</th><th scope="col">Value</th></tr></thead><tbody>'
        + "".join(f'<tr><th scope="row">{esc(k)}</th><td>{esc(v)}</td></tr>' for k, v in d.items()) + "</tbody></table>"
        for name, d in groups if d)
    return section("video", "Video settings", f'''<p class="note">CS2 doesn't take these from the console. Set them by hand in Settings, Video.</p>
      <div class="tables">{inner}</div>
      <p class="note">For a stretched picture, also set scaling in your graphics driver.</p>''')


# Launch options a visitor must not get from someone else's line: they block VAC servers
# (-insecure), turn Trusted mode off, open a console port, or are the pro's own language,
# config file, network port or monitor refresh rate
TRUSTED_OFF = ("-untrusted", "-allow_third_party_software")  # the latter also misspelt "...softwares"
NEVER_COPY = {"-insecure", "-untrusted", "-netconport", "-language", "+clientport", "-clientport", "-freq", "-refresh",
              "+exec", "-exec", "+autoexec", "-autoexec", "+autoexec.cfg", "-autoexec.cfg"}


def launch_filter(line: str):
    """(kept, left_out) options of a Steam launch options line, each with its argument. Kept are
    -options not in NEVER_COPY and +convars CS2 has, with a numeric argument if any. Everything
    else is left out, stray words included."""
    groups = []
    for token in re.split(r"[\s;]+", line):
        if re.match(r"[-+](?![\d.])", token) or (token and not groups):
            groups.append([token])
        elif token:
            groups[-1].append(token)
    kept, left_out = [], []
    for name, *args in groups:
        low = name.lower()
        ok = (re.fullmatch(r"[-+][a-z_][\w.]*", low) and low not in NEVER_COPY
              and not low.startswith(TRUSTED_OFF) and (low[0] == "-" or low[1:] in CS2_CONVARS))
        if ok:
            value = args[:1] if args and re.fullmatch(r'"?-?\d+(\.\d+)?"?', args[0]) else []
            kept.append(" ".join([name, *value]))
            args = args[len(value):]
            left_out += args
        else:
            left_out.append(" ".join([name, *args]))
    return kept, left_out


def launch_section_html(launch, nick: str) -> str:
    """The pro's launch options as they are, with a copy button for what is safe to copy."""
    if not launch:
        return ""
    kept, left_out = launch_filter(launch)
    button = (copy_button([" ".join(kept)], "Copy launch options", f", {esc(nick)}", f"{nick}'s launch options", "btn btn-2",
                          done="Launch options copied. Paste them in Steam.") if kept else "")
    notes = ""
    if left_out:
        notes = f'\n      <p class="note">{"Left out of the copy" if kept else "Nothing here to copy"}: {esc(", ".join(left_out))}.'
        trusted = [n for n in TRUSTED_OFF if any(o.lower().startswith(n) for o in left_out)]
        if trusted:
            notes += (f' {" and ".join(trusted)} {"turns" if len(trusted) == 1 else "turn"} Trusted mode off, '
                      "which can affect your trust score.")
        notes += "</p>"
    paste = ('\n      <p class="note">In Steam, right-click Counter-Strike 2, Properties, Launch Options, and paste.</p>'
             if kept else "")
    return section("launch", "Launch options", f'<div class="cmd"><pre>{esc(launch)}</pre></div>{notes}{paste}', button)


def adapted_section_html(rec) -> str:
    """What changed to make the config work in CS2, so a value that differs from
    the original (a clamp, a rename, an inversion) is never silent."""
    notes = adaptation_notes(rec)
    if not notes:
        return ""
    items = "".join(f"<li>{esc(n)}</li>" for n in notes)
    return section("adapted", "Adapted for CS2", f'''<p class="note">{len(notes)} setting{"s" if len(notes) != 1 else ""} in this config had to be renamed, changed or left out to work in the current game.</p>
      <details class="more"><summary>Show what changed</summary><ul class="list">{items}</ul></details>''')


def _cell(v: float) -> int:
    # the converter's raster convention: a rect edge at v covers cells from ceil(v - 0.5)
    return math.ceil(v - 0.5)


# Preview tiles are 48 px (lists), 96 px and 144 px (player pages), so a picture of 24, 36 or 72
# game pixels is drawn at a whole number of screen pixels per game pixel. 24 fits nearly every crosshair, which
# keeps previews comparable: the same scale for all but the largest.
XHAIR_FRAMES = (24, 36, 72, 144)


def xhair_svg(preview: dict, height: int, aria: str):
    """Inline-SVG preview of the crosshair: the pixel rectangles the converter's renderer model draws at the
    pro's resolution. Ships in the HTML, so it renders without JavaScript. Returns (svg, label)."""
    def cells(rects):
        out = []
        for x, y, w, h in rects:
            x0, y0 = _cell(x), _cell(y)
            out.append((x0, y0, _cell(x + w) - x0, _cell(y + h) - y0))
        return [r for r in out if r[2] > 0 and r[3] > 0]

    fill, outline = cells(preview["fill"]), cells(preview["outline"])
    extent = max([max(-x, x + w, -y, y + h) for x, y, w, h in fill + outline] or [4])
    size = next((s for s in XHAIR_FRAMES if s >= 2 * (extent + 1)), 2 * (extent + 1))
    label = f"Enlarged preview, as drawn at {height}p."

    def rgba(c):
        return f"rgba({c[0]},{c[1]},{c[2]},{c[3] / 255:.3f})" if c[3] < 255 else f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"

    def path(rects):
        # one path, so overlapping rects are filled once (no doubled alpha)
        return "".join(f"M{x} {y}h{w}v{h}h{-w}z" for x, y, w, h in rects)

    parts = [f'<svg class="xhair-svg" width="72" height="72" viewBox="{-size // 2} {-size // 2} {size} {size}" '
             f'shape-rendering="crispEdges" role="img" aria-label="{esc(aria)}">']
    if outline and preview.get("outlineRgba"):
        parts.append(f'<path fill="{rgba(preview["outlineRgba"])}" d="{path(outline)}"/>')
    if fill:
        parts.append(f'<path fill="{rgba(preview["rgba"])}" d="{path(fill)}"/>')
    parts.append("</svg>")
    return "".join(parts), label


# CS2's own names for the crosshair styles (the game's settings menu, build 2000922)
XHAIR_STYLES = {0: "Dynamic Cross", 1: "Dynamic Circle", 2: "Dynamic Cross (Classic)", 3: "Static Circle", 4: "Static Cross",
                5: "Dynamic Cross (Legacy/Shot Feedback)", 6: "Dot Only", 7: "Dynamic Quadrant", 8: "Static Square", 9: "Static Quadrant"}


def color_word(r: int, g: int, b: int) -> str:
    """A plain name for a crosshair colour, for people who can't see the preview."""
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if v < .15:
        return "black"
    if s < .15:
        return "white" if v > .85 else "grey"
    h *= 360
    name = next(n for limit, n in ((15, "red"), (45, "orange"), (68, "yellow"), (85, "yellow-green"), (150, "green"),
                                   (172, "mint green"), (200, "cyan"), (255, "blue"), (290, "purple"), (345, "pink"), (361, "red")) if h < limit)
    return ("dark " if v < .5 else "pale " if s < .4 else "") + name


def xhair_values(xp) -> dict:
    return dict(c.split(" ", 1) for c in crosshair_commands(xp))


def xhair_facts(xp) -> list:
    """The crosshair in words: [(name, value)]."""
    v = xhair_values(xp)
    num = lambda k: int(float(v.get(k) or 0))
    rgb = [num(f"cl_crosshaircolor_{c}") for c in "rgb"]
    opacity = round(num("cl_crosshaircolor_a") / 255 * 100)
    n = xp["native"]
    return [("Style", XHAIR_STYLES.get(num("cl_crosshairstyle"), "")),
            ("Colour", f"{color_word(*rgb).capitalize()} ({rgb[0]}, {rgb[1]}, {rgb[2]})" + (f", {opacity}% opaque" if opacity < 100 else "")),
            ("Length", f"{n['length']} px"), ("Thickness", f"{n['thickness']} px"),
            ("Gap", f"{v.get('cl_crosshair_gap', n['gap'])} px"),
            ("Outline", {0: "None", 1: "Full", 2: "Half"}.get(num("cl_crosshair_drawoutline"), "None")),
            ("Centre dot", "Yes" if num("cl_crosshairdot") else "No"),
            ("Made at", f"{xp['height']}p")]


def xhair_aria(xp) -> str:
    """"Small yellow static cross, no outline, no dot"."""
    f, v, n = dict(xhair_facts(xp)), xhair_values(xp), xp["native"]
    reach = n["length"] + max(n["gap"], 0)
    size = "Tiny" if reach <= 3 else "Small" if reach <= 6 else "Medium" if reach <= 10 else "Large"
    a = int(float(v.get("cl_crosshaircolor_a") or 255))
    outline = {"None": "no outline", "Full": "outlined", "Half": "half outlined"}[f["Outline"]]
    style = f["Style"].lower().replace(" (legacy/shot feedback)", "").replace(" (classic)", "")
    if style == "dot only":
        return f"{color_word(*(int(float(v[f'cl_crosshaircolor_{c}'])) for c in 'rgb')).capitalize()} dot, {outline}"
    return (f"{size} {'see-through ' if a < 180 else ''}{f['Colour'].split(' (')[0].lower()} {style}, {outline}, "
            + ("centre dot" if f["Centre dot"] == "Yes" else "no dot"))


def luminance(rgb) -> float:
    """WCAG relative luminance of an (r, g, b) colour, 0-255 each."""
    lin = [c / 255 / 12.92 if c / 255 <= .04045 else ((c / 255 + .055) / 1.055) ** 2.4 for c in rgb]
    return .2126 * lin[0] + .7152 * lin[1] + .0722 * lin[2]


# what is behind the previews (style.css: --tile of both themes, .xh-dark, .xh-light)
TILES = {"": [(0x4a, 0x50, 0x5b), (0x3d, 0x43, 0x4e)], " xh-dark": [(0x14, 0x17, 0x1c)], " xh-light": [(0xe6, 0xe9, 0xef)]}


def tile_class(preview: dict) -> str:
    """The first tile this crosshair stands out from by 3:1: the usual grey, a dark one, a light one."""
    r, g, b, a = preview["rgba"]
    a /= 255
    def contrast(tile):
        x, y = sorted((luminance(tile), luminance([c * a + t * (1 - a) for c, t in zip((r, g, b), tile)])))
        return (y + .05) / (x + .05)
    least = {name: min(map(contrast, tiles)) for name, tiles in TILES.items()}
    return next((name for name, c in least.items() if c >= 3), max(least, key=least.get))


def xhair_tile(xp) -> str:
    """The preview on its grey tile, or the reason there is none."""
    if not (xp or {}).get("commands"):
        return '<span class="xh xh-none">No crosshair</span>'
    if not xp.get("preview"):
        return f'<span class="xh xh-none">No preview<span class="sr-only">: {esc(xhair_aria(xp))}</span></span>'
    return f'<span class="xh{tile_class(xp["preview"])}">{xhair_svg(xp["preview"], xp["height"], xhair_aria(xp))[0]}</span>'


def xhair_source(rec, xp, classic_game="") -> str:
    """Where the crosshair comes from, in a few words."""
    kind = kind_of(xp)
    if classic_game:
        return f"Converted from {classic_game}"
    if kind == "match":
        return f"Used in a match on {match_day(rec)}"
    return "Listed by settings.gg" if kind == "copied" else "Converted from their old crosshair"


def crosshair_section_html(rec, xp, reference, source_note=None) -> str:
    nick = rec.get("nick") or rec["slug"]
    history = (f' See their <a href="{esc(history_url(rec))}" '
               f'target="_blank" rel="noopener">crosshair history</a>.' if rec.get("steamid64") else "")
    ref_link = (f'<a href="{esc(reference["url"])}" target="_blank" rel="noopener">{esc(reference["name"])}</a> '
                f'v{esc(reference["version"])}, model {esc(reference["model"])}, CS2 build {esc(reference["build"])}, '
                f'crosshair settings unchanged through {esc(_CS2["build"])}')
    cmds = crosshair_commands(xp)
    if not cmds:
        why = " ".join((xp or {}).get("blockers") or []) or (xp or {}).get("error") or "no data"
        return section("crosshair", "Crosshair", f'''<p class="callout">This crosshair can't be converted automatically: {esc(why)}</p>
      <p class="note">Converter: {ref_link}.</p>''')

    height = xp["height"]
    authored = {
        "resolution": f"Made at {height}p, {esc(nick)}'s resolution",
        "config": f"Made at {height}p, as their config says",
        "code": f"Made at {height}p, as its share code says",
        "crosshair-source": f"Made at {height}p, the resolution the crosshair's source lists",
    }.get(xp.get("heightSource"), f"Made at {height}p (their resolution isn't listed)")
    kind = kind_of(xp)
    community = (f"<p>Valve published no conversion formula. This uses a community reconstruction ({ref_link}); for Static Cross "
                 f"at 1080p and 960p it agrees with the rule crosshairrestore.com measured from in-game screenshots (CS2 builds "
                 f"before Sept 30), and nothing else has been checked against captures.</p>")
    more = [f"<p>{authored}. CS2 rescales it to your resolution.</p>"]
    if source_note:
        lead = source_note
        more.append(community)
    elif kind == "match":
        used = f"used in a match on {match_day(rec)}"
        if rec.get("steamid64"):
            used = f'<a href="{esc(history_url(rec))}" target="_blank" rel="noopener">{used}</a>'
        lead = f"The crosshair {esc(nick)} {used}, the newest one we have from procrosshairs.com."
    elif kind == "copied":
        lead = (f"{esc(nick)}'s crosshair as listed by settings.gg. It is in the format CS2 uses since the Sept 22, 2026 "
                "update, so it's copied as-is.")
    else:
        lead = (f"Converted from the old crosshair settings.gg lists for {esc(nick)}. Many pros rebuilt their crosshair after the "
                f"Sept 22, 2026 update, so this may not be what {esc(nick)} uses now.{history}")
        more.append(community)
    # the paste sets every setting that shapes this crosshair (crosshair.mjs complete())
    more.append("<p>The paste sets every setting that shapes this crosshair, including the "
                "iron-sight dot" + (" (CS2's defaults where their config has no value)" if kind != "match"
                                    else " (CS2's defaults, since this share code doesn't hold it)" if interim_code(rec) else "")
                + ", so nothing from your current crosshair carries over.</p>")
    if xp.get("warnings"):
        more.append(f'<ul class="list" aria-label="Notes about this conversion">'
                    + "".join(f"<li>{esc(w['text'])}</li>" for w in xp["warnings"]) + "</ul>")
    pieces, whose = xhair_chunks(cmds), f"{nick}'s"
    facts = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in xhair_facts(xp))
    if len(pieces) == 1:
        blocks = parts_html([("Crosshair commands", copy_button(pieces, "Copy commands", f", {esc(whose)} crosshair", f"{whose} crosshair", "btn btn-2"), cmds)])
    else:
        blocks = (f'<p class="note">CS2\'s console takes at most 510 characters at a time, so this crosshair needs {len(pieces)} pastes, in this order.</p>'
                  + parts_html([(f"Paste {i} of {len(pieces)}",
                                 copy_button([p], f"Copy paste {i}", f" of {esc(whose)} crosshair", f"paste {i} of {whose} crosshair", "btn btn-2"), p)
                                for i, p in enumerate(pieces, 1)]))
    share = ""
    if xp.get("shareCode"):  # set by crosshair.mjs only when it is the code of this very crosshair
        share = copy_button([xp["shareCode"]], "Copy share code", f", {esc(nick)}", f"{whose} share code", "btn btn-2",
                            done="Share code copied. In CS2, import it in the crosshair settings.")
    summary = "About this crosshair" if kind == "match" and not source_note else "How it was converted"
    return section("crosshair", "Crosshair", f'''<p>{lead}</p>
      <dl class="facts">{facts}</dl>
      {blocks}
      <details class="more"><summary>{summary}</summary>{"".join(more)}</details>''', share)


def fact_strip(items) -> str:
    """The key numbers under the name."""
    items = [(k, v) for k, v in items if v]
    if not items:
        return ""
    return '<dl class="strip">' + "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in items) + "</dl>"


def video_facts(video) -> list:
    low = {k.lower(): v for k, v in video.items()}
    return [("Resolution", low.get("resolution")),
            ("Picture", " ".join(x for x in (low.get("aspect ratio"), (low.get("scaling mode") or "").lower()) if x))]


def profile_main(*, crumbs, photo, nick, year="", sub, links, strip, xp, source, actions, intro, sections) -> str:
    """What a current and a classic player page share: a summary with the crosshair and its copy button, then the
    sections with a list of them at the side. sections: [(id, short name, html)], empty html left out."""
    sections = [s for s in sections if s[2]]
    toc = "".join(f'<li><a href="#{i}">{esc(name)}</a></li>' for i, name, _ in sections if name)
    cmds = crosshair_commands(xp)
    pieces = xhair_chunks(cmds)
    label = xhair_svg(xp["preview"], xp["height"], "")[1] if cmds and xp.get("preview") else ""
    hint = f'<p class="note console-hint">{CONSOLE_HINT}</p>'
    if cmds:
        copy = copy_button(pieces, "Copy crosshair", f", {esc(nick)}", f"{nick}'s crosshair", "btn btn-big")
        if len(pieces) > 1:
            copy += (f'\n          <p class="note needs-js" id="get-next">Too long for one paste: CS2\'s console takes 510 characters at a time. Copy and paste part 1, '
                     f'then come back for part {" and ".join(str(i) for i in range(2, len(pieces) + 1))}.</p>')
        panel = f'''<section class="get" aria-labelledby="get-title">
        <h2 class="sr-only" id="get-title">{esc(nick)}'s crosshair</h2>
        <div class="get-pic">{xhair_tile(xp)}</div>
        <div class="get-do">
          <p class="get-src">{esc(source)}</p>
          <p class="note">{esc(xhair_aria(xp))}.{f" {esc(label)}" if label else ""}</p>
          {copy}
          {hint}
          <noscript><p class="note">The copy buttons need JavaScript. <a href="#crosshair">The commands</a> are on this page to copy by hand.</p></noscript>
        </div>
      </section>'''
    else:
        panel = f'''<section class="get" aria-labelledby="get-title">
        <h2 class="sr-only" id="get-title">{esc(nick)}'s crosshair</h2>
        <div class="get-none"><p class="get-src">No crosshair to copy</p><p class="note">This one can't be converted to the current game. <a href="#crosshair">Why</a></p>{hint}</div>
      </section>'''
    return f'''    {breadcrumb_html(crumbs)}
    <div class="sum">
      <div class="who">
        {photo}
        <div>
          <h1>{esc(nick)}{f' <span class="year">{esc(year)}</span>' if year else ""}</h1>
          {sub}
          {f'<ul class="links">{"".join(f"<li>{x}</li>" for x in links)}</ul>' if links else ""}
        </div>
      </div>
      {panel}
      <div class="sum-more">
        {strip}
        {f'<div class="actions">{actions}</div>' if actions else ""}
      </div>
    </div>
    {intro}
    <nav class="toc-m" aria-label="On this page"><details class="more"><summary>On this page</summary><ul>{toc}</ul></details></nav>
    <div class="body">
      <nav class="toc" aria-labelledby="toc-title"><h2 id="toc-title">On this page</h2><ul>{toc}</ul></nav>
      <div class="secs">
    {chr(10).join("    " + h for _, _, h in sections)}
      </div>
    </div>'''


def player_page(rec: dict, xp: dict, reference: dict, hltv_places=(), classic_entries=(), related=()) -> str:
    slug = rec["slug"]
    nick = rec.get("nick") or slug
    real = rec.get("real_name") or ""
    cv = rec.get("convars") or {}
    mouse = (rec.get("tables") or {}).get("Mouse", {})
    video = (rec.get("tables") or {}).get("Video Settings", {})

    parts = console_parts(rec, xp)

    dpi = mouse.get("DPI", "")
    sens = cv.get("sensitivity", "")
    try:
        edpi = round_edpi(dpi, sens)
    except (TypeError, ValueError):
        edpi = None

    res = video.get("Resolution", "")
    kind = kind_of(xp)
    xh_phrase = {"converted": "converted crosshair", "copied": "crosshair", "match": "crosshair"}.get(kind)
    desc = (f"{nick}'s CS2 settings as console commands: " + (xh_phrase or "sensitivity")
            + (f", {dpi} DPI x {sens} sens ({edpi} eDPI)" if edpi else "")
            + (f", {res} {scaling_mode(video)}".rstrip() if res else "")
            + ", viewmodel, HUD and radar.")

    avatar_url = f"{BASE}/{versioned(rec['avatar'])}" if rec.get("avatar") else f"{BASE}/assets/og-default.png"
    og_desc = (f"{nick}'s CS2 " + ({"converted": "crosshair (converted to the new system), sensitivity",
                                     "copied": "crosshair, sensitivity", "match": "crosshair, sensitivity"}.get(kind, "sensitivity"))
               + (f" ({edpi} eDPI)" if edpi else "") + ", viewmodel, HUD and radar as copy-paste console commands.")
    title, og_title = f"{nick} CS2 Settings, Crosshair & Sensitivity", f"{nick} — CS2 Settings & Config Commands"
    # a player settings.gg has no profile for (MATCH_ONLY in scrape.py): the page offers the crosshair and nothing else
    match_only = rec.get("match_only")
    if match_only:
        title, og_title = f"{nick} CS2 Crosshair", f"{nick} — CS2 Crosshair"
        desc = og_desc = f"{nick}'s CS2 crosshair from a match, as copy-paste console commands."

    # only what app.js's DPI matcher reads
    embed = json_script({"dpi": dpi, "sens": sens, "m_yaw": cv.get("m_yaw"), "parts": [cmds for _, cmds in parts]})

    raw_cfg = ""
    raw_path = ROOT / "cfg" / "raw" / f"{slug}.cfg"
    if raw_path.exists():
        raw_cfg = raw_path.read_text(encoding="utf-8", errors="replace")

    standings = "".join(f'<span class="badge">HLTV #{rank} of {year}</span> ' for year, rank in hltv_places)
    other = rec.get("not")
    sub = ((f'<p class="real">{esc(real)}</p>' if real else "")
           + (f'<p class="real">Not <a href="/p/{esc(other["slug"])}/">{esc(other["name"])}</a></p>' if other else "")
           + (f'<p class="stand">{standings.strip()}</p>' if standings else ""))

    links = []
    if rec.get("steamid64"):
        links.append(f'<a href="https://steamcommunity.com/profiles/{esc(rec["steamid64"])}" target="_blank" rel="noopener">Steam profile</a>')
    if not match_only:
        links.append(f'<a href="https://settings.gg/players/{esc(rec.get("source_slug", slug))}" target="_blank" rel="noopener">settings.gg</a>')
    if rec.get("steamid64"):
        links.append(f'<a href="{esc(history_url(rec))}" target="_blank" rel="noopener">Crosshair history</a>')
    for key, cid, stood in classic_entries:
        links.append(f'<a href="/classic/{esc(key)}/{esc(cid)}/">Classic: {esc(stood)}</a>')

    ph = rec.get("photo")
    alt = (f"{nick}" + (f" at {ph['event']}" if ph.get("event") else "") + (f", {ph['date']}" if ph.get("date") else "")) if ph else f"Portrait of {nick}"
    photo = avatar_img(rec["avatar"], 128, alt=alt) if rec.get("avatar") else letter_div(nick, 128)
    crosshair_credit = (
        f'Crosshair from <a href="{MATCHES}" target="_blank" rel="noopener">procrosshairs.com</a>, decoded with' if kind == "match"
        else "Crosshair conversion by")
    decoder = ({"name": "cursed-crosshair-generator", "url": "https://github.com/patriqcs/cursed-crosshair-generator"}
               if kind == "match" and interim_code(rec) else reference)
    settings_credit = "" if match_only else 'Settings data from <a href="https://settings.gg/players" target="_blank" rel="noopener">settings.gg</a>. '
    credits = (f'<p>{settings_credit}{crosshair_credit} <a href="{esc(decoder["url"])}" target="_blank" rel="noopener">{esc(decoder["name"])}</a> (MIT).</p>'
               + (f'<p>Photo: {photo_credit_html(ph)}.</p>' if ph else ""))

    raw_html = ""
    if raw_cfg:
        raw_is_new = xp["listedNew"] if kind == "match" else kind == "copied"
        about = ("The autoexec.cfg exactly as settings.gg serves it. The commands and .cfg above leave out the settings that don't work in CS2."
                 if raw_is_new else
                 "The autoexec.cfg exactly as settings.gg serves it, in the format from before the Sept 22, 2026 update. Its crosshair settings no longer work in CS2, so don't run it: use the commands or .cfg above.")
        raw_html = section("original", "Original autoexec.cfg", f'''<p class="note">{about}</p>
      <details class="more"><summary>Show the original file</summary>{cmd_block_raw(raw_cfg)}</details>''',
                           f'<a class="btn btn-2" href="/cfg/raw/{esc(slug)}.cfg" download="{esc(slug)}-original.cfg">{icon("download")}Download original</a>',
                           "settings.gg" if raw_is_new else "pre-patch")

    launch_html = launch_section_html(rec.get("launch_options"), nick)

    entity = {
        "@type": "Person",
        "name": nick,
        "alternateName": real,
        "jobTitle": "CS2 professional player",
        "identifier": rec.get("steamid64"),
        "url": f"{BASE}/p/{slug}/",
    }
    crumbs = [("All players", f"{BASE}/"), (nick, f"{BASE}/p/{slug}/")]
    person = {
        "@context": "https://schema.org",
        "@type": "ProfilePage",
        "mainEntity": {k: v for k, v in entity.items() if v},  # no nulls in structured data
        "breadcrumb": breadcrumb_ld(crumbs),
    }
    download = f'<a class="btn btn-2" href="/cfg/{esc(slug)}.cfg" download="{esc(slug)}.cfg">{icon("download")}Download .cfg</a>'
    if match_only:
        only = (f'<p id="match-only">No other current settings for {esc(nick)} are published by our sources '
                 "(settings.gg and procrosshairs.com), so this page has only a match crosshair.</p>")
        full, actions = "", download
    else:
        only = ""
        full = full_config_html(parts, f"/cfg/{slug}.cfg", slug)
        actions = (f'<a class="btn btn-2" href="#full-config">See full config</a>' if parts else "") + download
    categories = category_sections_html(rec)
    main = profile_main(
        crumbs=crumbs, photo=photo, nick=nick, sub=sub, links=links, xp=xp, source=xhair_source(rec, xp),
        strip=only or fact_strip([("eDPI", edpi), ("DPI", dpi), ("Sensitivity", sens), ("Polling rate", mouse.get("Polling rate")), *video_facts(video)]),
        actions=actions, intro="",
        sections=[("crosshair", "Crosshair", crosshair_section_html(rec, xp, reference)),
                  ("how", "How to paste", section("how", "How to paste it in CS2", steps_html(first=False))),
                  ("full-config", "Full config", full),
                  *category_toc(rec), ("", "", categories),
                  ("adapted", "Adapted for CS2", adapted_section_html(rec)),
                  ("launch", "Launch options", launch_html),
                  ("video", "Video settings", video_tables_html(rec)),
                  ("original", "Original file", raw_html),
                  ("related", "More players", related_players_html(rec, related))])
    return page_html(
        title=title, desc=desc, path=f"/p/{slug}/", page="player-static", ld=person, main=main,
        head=social_head(title=og_title, desc=og_desc, path=f"/p/{slug}/", image=avatar_url, kind="profile"),
        foot=f'<div class="credits"><h2>Sources for this page</h2>{credits}</div>',
        tail=f'<script type="application/json" id="player-data">{embed}</script>\n  ')


def category_toc(rec) -> list:
    """Side-list entries for the sections category_sections_html makes."""
    sections = section_commands(rec)
    return [(k, title, " ") for k, title in CATEGORY_TITLES.items() if sections[k]]


def breadcrumb_html(crumbs) -> str:
    """Visible breadcrumb trail: [(name, absolute url)], the last one is this page."""
    items = [f'<li><a href="{esc(u.removeprefix(BASE))}">{esc(n)}</a></li>' for n, u in crumbs[:-1]]
    items.append(f'<li aria-current="page">{esc(crumbs[-1][0])}</li>')
    return f'<nav class="crumbs" aria-label="Breadcrumb"><ol>{"".join(items)}</ol></nav>'


def breadcrumb_ld(crumbs) -> dict:
    """BreadcrumbList of the crumbs that are pages of their own (not #anchors)."""
    pages = [(n, u) for n, u in crumbs if "#" not in u]
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": n, "item": u} for i, (n, u) in enumerate(pages, 1)]}


RELATED_COUNT = 8


def related_by_edpi(players) -> dict:
    """slug -> (True, the RELATED_COUNT other players with the closest eDPI), or
    for a player without one (False, their neighbours in A-Z order). Only what each player's
    own data says, so the links move only when the data does. Ties (many pros share
    an eDPI of 800 or 1000) are broken by a stable hash of the pair rather than by
    name, so the links spread over the tied players instead of all going to the
    first ones in A-Z order."""
    def tie(a, b):
        return hashlib.sha256(f"{a}|{b}".encode()).hexdigest()
    out = {}
    with_edpi = sorted((p for p in players if p.get("edpi") is not None), key=lambda p: (p["edpi"], p["slug"]))
    by_name = sorted(players, key=lambda p: ((p.get("nick") or p["slug"]).lower(), p["slug"]))
    for p in players:
        if p.get("edpi") is not None:
            others = [q for q in with_edpi if q["slug"] != p["slug"]]
            near = sorted(others, key=lambda q: (abs(q["edpi"] - p["edpi"]), tie(p["slug"], q["slug"])))[:RELATED_COUNT]
            out[p["slug"]] = (True, sorted(near, key=lambda q: (q["edpi"], q["slug"])))
        else:
            i = by_name.index(p)
            lo = max(0, min(i - RELATED_COUNT // 2, len(by_name) - RELATED_COUNT - 1))
            out[p["slug"]] = (False, [q for q in by_name[lo:lo + RELATED_COUNT + 1] if q["slug"] != p["slug"]][:RELATED_COUNT])
    return out


def related_players_html(rec, related) -> str:
    """related: (by_edpi, players) from related_by_edpi."""
    nick = rec.get("nick") or rec["slug"]
    by_edpi, related = related or (False, [])
    if not related:
        return ""
    items = "".join(
        f'<li><a href="/p/{esc(q["slug"])}/">{face(q.get("nick") or q["slug"], q.get("avatar"), 48)}<span><b>{esc(q.get("nick") or q["slug"])}</b>'
        + (f' <span class="sub">{q["edpi"]} eDPI</span>' if by_edpi else "") + "</span></a></li>" for q in related)
    more = ['<a href="/#players">all players</a>', '<a href="/#top10">the HLTV Top 10</a>', '<a href="/classic/">the classic configs</a>']
    return section("related", "Pros with a similar eDPI" if by_edpi else "More players",
                   (f'<p class="note">Closest to {esc(nick)}\'s eDPI (DPI times sensitivity).</p>' if by_edpi else "")
                   + f'''<ul class="mini">{items}</ul>
      <p class="note">Or see {", ".join(more[:-1])} and {more[-1]}.</p>''')


def full_config_html(parts, cfg_href: str, cfg_name: str) -> str:
    if not parts:
        return ""
    one = len(parts) == 1
    how = ("Everything on this page in 1 paste: press <kbd>~</kbd> in CS2, paste it, press Enter." if one else
           "The CS2 console can reject a pasted line longer than 510 characters, so the full config comes in parts: "
           "press <kbd>~</kbd> in CS2, paste part 1, press Enter, then do the same with the next part.")
    rows = parts_html([(label if one else f"Part {i}: {label}", f'<span class="mydpi-slot" data-part="{i - 1}"></span>'
                        + copy_button([cmds], "Copy config" if one else f"Copy part {i}", "" if one else " of the full config",
                                      "the full config" if one else f"part {i} of the full config", "btn btn-2"), cmds)
                       for i, (label, cmds) in enumerate(parts, 1)])
    return section("full-config", "Full config", f'''<p>{how}</p>
      {rows}
      <details class="more"><summary>Use the .cfg file, and what was changed</summary>
        <p>Save the .cfg in <code>Counter-Strike Global Offensive/game/csgo/cfg/</code> and run <code>exec {esc(cfg_name)}</code> in the console. It holds the same commands.</p>
        <p>Settings CS2 renamed are renamed, values outside CS2's range are set to the nearest one it accepts, and settings CS2 doesn't have or that are cheat-protected are left out.</p>
      </details>''', f'<a class="btn btn-2" href="{esc(cfg_href)}" download="{esc(cfg_name)}.cfg">{icon("download")}Download .cfg</a>',
                   f"{len(parts)} part{'' if one else 's'}")


def cmd_block_raw(text: str) -> str:
    """A config file as it is. A long one scrolls in its box, which the keyboard can then reach."""
    scrolls = text.count("\n") > 8
    box = 'class="cmd cmd-file" tabindex="0" role="group" aria-label="Config file, scrollable"' if scrolls else 'class="cmd"'
    return f'<div {box}><pre>{esc(text)}</pre></div>'


# ---------------- classic: 20 players for each of 2011-2015, and famous lineups ----------------
# A group in classic.json is a year's ranking (players have a rank) or, with
# "kind": "roster", teams' lineups at a point in time ("when", e.g. January 2015).

def gkey(y) -> str:
    """A group's URL segment and anchor: the year, or its own key."""
    return str(y.get("key") or y["year"])


def is_roster(y) -> bool:
    return y.get("kind") == "roster"


def glabel(y) -> str:
    """Short name for chips and headings: "2013", "C9 & iBP · Jan 2015"."""
    return y.get("label") or str(y["year"])


def standing(y, p) -> str:
    """Where the player stood: "#3 HLTV Top 20 of 2013", "Cloud9, January 2015", or a
    player's own "standing" in a lineup they had left ("iBUYPOWER until November 2014")."""
    if is_roster(y):
        return p.get("standing") or f"{p.get('team')}, {y.get('when')}"
    return f"#{p['rank']} {y['short']}"


def in_lineup(y, p) -> bool:
    """A lineup group can also list a player who had left by then (own "standing")."""
    return is_roster(y) and not p.get("standing")


CS2_RELEASE = "2023-09-27"


def config_game(c) -> str:
    """What a classic config's settings are from: CS:GO, or CS2 before the Sept 2026
    crosshair update for a source dated after CS2 replaced CS:GO."""
    w = c.get("window") or []
    start = w[0] if len(w) == 2 else str(c.get("date") or "")
    return "pre-update CS2" if start >= CS2_RELEASE else "CS:GO"


def classic_key(y, p) -> str:
    return f"{gkey(y)}/{p['id']}"


def classic_rec(y, p, players_by_slug) -> dict:
    """A classic entry's dated config in the record shape the page helpers read."""
    c = p["config"]
    rec = {"slug": f"{p['id']}-{gkey(y)}", "nick": p["nick"], "real_name": p.get("real_name") or "",
           "dpi_hint": c.get("dpi_hint"),
           "convars": c.get("convars") or {},
           "tables": {"Mouse": c.get("mouse") or {}, "Video Settings": c.get("video") or {}}}
    current = players_by_slug.get(p.get("current_slug") or "")
    if p.get("photo"):
        rec["avatar"] = p["photo"]["src"]  # a photo from that time, see photo_credit_html
    elif current and current.get("avatar"):
        rec["avatar"] = current["avatar"]
    return rec


def photo_alt(p) -> str:
    ph = p.get("photo") or {}
    return f"{p['nick']}" + (f" at {ph['event']}" if ph.get("event") else "") + (f", {ph['date']}" if ph.get("date") else "")


def photo_credit_html(ph) -> str:
    """CC attribution: what, when, who, licence (linked), where (the Commons or Flickr page)."""
    lic = (f'<a href="{esc(ph["license_url"])}" target="_blank" rel="noopener nofollow">{esc(ph["license"])}</a>'
           if ph.get("license_url") else esc(ph.get("license") or ""))
    what = esc(ph.get("event") or "Photo")
    return (f'<a href="{esc(ph["page"])}" target="_blank" rel="noopener nofollow">{what}</a> · {esc(human_date(ph.get("date")))}'
            f' · by {esc(ph.get("author") or "unknown")} · {lic} · via {esc(ph.get("via") or "Wikimedia Commons")} · cropped')


def load_photos() -> dict:
    """slug -> a freely licensed photo (data/photos.json) for players settings.gg has no avatar for."""
    try:
        return json.loads((ROOT / "data" / "photos.json").read_text(encoding="utf-8"))["players"]
    except FileNotFoundError:
        return {}


def with_photo(p: dict, photos: dict) -> dict:
    """The record with the free photo as its avatar when it has none of its own."""
    ph = photos.get(p.get("slug"))
    if p.get("avatar") or not ph or not (ROOT / ph["src"]).exists():
        return p
    return {**p, "avatar": ph["src"], "photo": ph}


def load_labels() -> dict:
    """slug -> the hand-kept label (data/labels.json) of a player easily taken for another."""
    return json.loads((ROOT / "data" / "labels.json").read_text(encoding="utf-8"))["players"]


def with_label(p: dict, labels: dict) -> dict:
    """The record under its hand-kept nick, with who the player is not, when it has a label."""
    return {**p, **labels.get(p["slug"], {})}


def classic_cfg(rec, xp, year_obj, p) -> str:
    c = p["config"]
    head = [
        f"// {p['nick']} - {standing(year_obj, p)}, {config_game(c)} config from {c['date']}",
        f"// {BASE}/classic/{gkey(year_obj)}/{p['id']}/",
        *(["// Converted for CS2: crosshair converted to the Sept 2026 crosshair system (community",
            "// reconstruction); convars CS2 renamed are renamed, ones it no longer has are left out."]
          if crosshair_commands(xp) else
          ["// Converted for CS2 (its crosshair can't be converted, see the page): convars CS2",
           "// renamed are renamed, ones it no longer has are left out."]
          if any(k.startswith("cl_crosshair") for k in c.get("convars") or {}) else
          ["// Converted for CS2 (no crosshair in this config): convars CS2 renamed are renamed,",
           "// ones it no longer has are left out."]),
        f"// Save as Counter-Strike Global Offensive/game/csgo/cfg/{rec['slug']}.cfg, then run: exec {rec['slug']}",
        "",
    ]
    return "\n".join(head + full_commands(rec, xp)) + "\n"


def source_name(url: str) -> str:
    """What a source link is, from its address: "NEO/config.cfg", "revision 123770", "article on No. 1"."""
    path = unquote(re.sub(r"^https?://[^/]+/?", "", url))
    last = path.rstrip("/").split("/")[-1]
    if m := re.search(r"oldid=(\d+)", url):
        return f"revision {m.group(1)}"
    if m := re.search(r"/commit/([0-9a-f]{7})", url):
        return f"commit {m.group(1)}"
    if "/blob/" in path:
        return "/".join(path.split("/")[-2:])
    if m := re.search(r"top-20-players-of-\d+-(.+)$", last):
        place = re.search(r"-(\d+)$", m.group(1))
        return f"article on No. {place.group(1)}" if place else m.group(1).replace("-", " ")
    words = re.sub(r"^\d+-", "", last).replace("-", " ")
    return (words if len(words) <= 40 else words[:40].rsplit(" ", 1)[0] + "...").capitalize()


def source_links(urls) -> str:
    """Links grouped by site: the site's name for one link, "hltv.org: introduction, article on No. 1" for several."""
    hosts = {}
    for u in urls or []:
        hosts.setdefault(re.sub(r"^https?://(www\.)?", "", u).split("/")[0] or u, []).append(u)
    link = lambda u, text: f'<a href="{esc(u)}" target="_blank" rel="noopener nofollow">{esc(text)}</a>'
    out = []
    for host, us in hosts.items():
        if len(us) == 1:
            out.append(link(us[0], host))
            continue
        names = [source_name(u) for u in us]
        names = [f"{n} ({i})" if names.count(n) > 1 else n for i, n in enumerate(names, 1)]
        out.append(f"{esc(host)}: " + ", ".join(map(link, us, names)))
    return "; ".join(out)


def classic_date_note(y, c, converted=None) -> str:
    """converted: whether the crosshair converted (None: the config has crosshair settings)."""
    year = y["year"]
    date = str(c.get("date") or "")
    shown = esc(human_date(date))
    cy = int(date[:4]) if date[:4].isdigit() else None
    if cy is None:
        return "undated"
    if converted is None:
        converted = any(k.startswith("cl_crosshair") for k in c.get("convars") or {})
    closest = " that can be converted" if converted else ""
    if is_roster(y):
        # does the config's date, or its window (whose end is exclusive), reach into the lineup's month?
        t = y.get("target") or ""
        w = c.get("window")
        if t and (date.startswith(t) or (w and len(w) == 2 and w[0] <= f"{t}-31" and w[1] > f"{t}-01")):
            return f"from {shown}, the time of this lineup"
        return f"from {shown}, the closest to {esc(y.get('when'))} we found{closest}"
    if cy == year:
        return f"from {shown}, the year of the ranking"
    return f"from {shown}, the closest to {year} we found{closest}"


def classic_other_dates(c) -> str:
    """", with the sensitivity from 2014-07 and the DPI and resolution from 2016-12"
    for the parts that come from a config with another date than the main one."""
    by_date = {}
    for pv in c.get("provenance") or []:
        if pv.get("date") and pv["date"] != c.get("date"):
            name = pv["what"].split(",")[0].split(" (")[0]
            by_date.setdefault(pv["date"], []).append(name if name.isupper() else name.lower())
    if not by_date:
        return ""
    return ", with " + " and ".join(f"the {' and '.join(names)} from {esc(human_date(d))}" for d, names in by_date.items())


def classic_page(year_obj, p, rec, xp, reference, players_by_slug, groups=()) -> str:
    year = year_obj["year"]
    key, label, roster = gkey(year_obj), glabel(year_obj), is_roster(year_obj)
    c = p["config"]
    nick = p["nick"]
    real = p.get("real_name") or ""
    path = f"/classic/{key}/{p['id']}/"
    url = f"{BASE}{path}"
    parts = console_parts(rec, xp)
    xh_cmds = crosshair_commands(xp)
    mouse = c.get("mouse") or {}
    video = c.get("video") or {}
    dpi = mouse.get("DPI", "")
    sens = rec["convars"].get("sensitivity", "")
    try:
        edpi = round_edpi(dpi, sens)
    except (TypeError, ValueError):
        edpi = None
    hint = c.get("dpi_hint") if not dpi else None
    embed = json_script({"dpi": dpi, "sens": sens, "m_yaw": rec["convars"].get("m_yaw"),
                         "parts": [cmds for _, cmds in parts],
                         **({"dpi_assumed": hint["dpi"]} if hint else {})})
    current = players_by_slug.get(p.get("current_slug") or "")
    game = config_game(c)

    stood = [standing(year_obj, p) if roster else f"No. {p['rank']} in {year_obj['short'] if not year_obj['short'][:1].isdigit() else 'the ' + year_obj['short'] + ' list'}"]
    if p.get("prize"):
        stood.append(f"{p['prize']} in 2012")
    if p.get("team") and not roster:
        stood.append(p["team"])
    sub = (f'<p class="real">{esc(real)}</p>' if real else "") + f'<p class="stand">{esc(", ".join(stood))}</p>'
    links = [f'<a href="/classic/#y{key}">' + ("Both lineups" if roster else f"All of {year}") + "</a>"]
    if current:
        links.append(f'<a href="/p/{esc(current["slug"])}/">Current settings</a>')

    era = (f"{esc(nick)} played CS 1.6 in {year}, so these are their {game} settings "
           if p.get("game") == "CS 1.6" else f"These are {esc(nick)}'s {game} settings ")
    when = classic_date_note(year_obj, c, kind_of(xp) in ("converted", "copied"))
    if roster and not in_lineup(year_obj, p):
        intro = f"{esc(p['standing'])}." + (f" {esc(p['lineup_note'])}" if p.get("lineup_note") else "")
    elif roster:
        mates = [q["nick"] for q in year_obj["players"]
                 if q.get("team") == p.get("team") and q["id"] != p["id"] and in_lineup(year_obj, q)]
        team_note = (year_obj.get("team_notes") or {}).get(p.get("team"))
        intro = (f"{esc(p.get('team'))} in {esc(year_obj.get('when'))}" + (f" ({esc(team_note)})" if team_note else "")
                 + (f", with {esc(', '.join(mates[:-1]))} and {esc(mates[-1])}" if len(mates) > 1 else "") + ".")
    else:
        intro = ""
    source_note = (f'Converted from {esc(game)} to the crosshair system CS2 has since the Sept 22, 2026 update. '
                   '<a href="#sources">Where these settings come from</a>')
    prov_items = "".join(
        f'''<li><b>{esc(pv["what"])}</b><br>From {esc(human_date(pv["date"]))}, {esc(pv["confidence"])} confidence. Source: {source_links(pv.get("sources"))}
          <details class="more"><summary>How the date is known<span class="sr-only">: {esc(pv["what"])}</span></summary><p>{esc(pv["date_basis"])}</p></details></li>'''
        for pv in c.get("provenance") or [])
    if hint:
        prov_items += (f'<li><b>DPI (assumed)</b><br>From {esc(human_date(hint["date"]))}. Source: {source_links([hint["source"]])}'
                       f'<details class="more"><summary>Why it is assumed</summary><p>No source lists a DPI with this '
                       f'sensitivity, so the DPI matcher assumes the {esc(hint["dpi"])} DPI of their setup.gg profile, '
                       f'which lists sensitivity {esc(hint["sens"])}; change it on the page if you know better.</p></details></li>')
    if p.get("photo"):
        prov_items += f'<li><b>Photo</b><br>{photo_credit_html(p["photo"])}</li>'
    sources_html = section("sources", "Where these settings come from", f'''<ul class="prov">{prov_items}</ul>
      <p class="note">{"No source lists a DPI with this sensitivity, so the DPI matcher's DPI is assumed (see above)." if hint else "DPI is only taken from a source that lists the same sensitivity, so the eDPI matches the sensitivity shown."} The other parts can come from configs of different dates, as listed.</p>''') if prov_items else ""
    confidence = c.get("confidence") or "medium"
    original = "\n".join(f"{k} {v}" for k, v in (c.get("convars") or {}).items())
    all_sources = list(dict.fromkeys(u for pv in c.get("provenance") or [] for u in pv.get("sources") or [])) or c.get("sources")
    original_html = section("original", "Original config", f'''<p class="note">The settings as documented ({source_links(all_sources)}), before converting. Several of them don't exist in CS2, so use the commands above.</p>
      <details class="more"><summary>Show the documented {esc(game)} settings</summary>{cmd_block_raw(original)}</details>''') if original else ""
    cfg_href = f"/cfg/classic/{rec['slug']}.cfg"
    title = (f"{nick} {'CS:GO ' if game == 'CS:GO' else ''}Config for CS2 ({standing(year_obj, p)})" if roster else
             f"{nick} {year} CS:GO Config for CS2 (#{p['rank']} {year_obj['short']})")
    has = (["converted crosshair"] if xh_cmds else []) + (
        [f"{dpi} DPI x {sens} sens ({edpi} eDPI)"] if edpi else [f"sensitivity {sens}"] if sens else []) + (
        ["viewmodel"] if section_commands(rec).get("viewmodel") else [])
    # "and more" only when the config has commands beyond the ones named
    named = len(xh_cmds) + (1 if sens else 0) + len(section_commands(rec).get("viewmodel") or [])
    more = len(full_commands(rec, xp)) > named
    desc = (f"{nick}'s {game} settings from {c.get('date')} ({standing(year_obj, p)}) "
            + ("for CS2: " + ", ".join(has) + (" and more." if more else ".") if has else "converted for CS2."))
    photo = (avatar_img(rec["avatar"], 128, alt=photo_alt(p) if p.get("photo") else f"Portrait of {nick}") if rec.get("avatar")
             else letter_div(nick, 128))
    image = f"{BASE}/{versioned(rec['avatar'])}" if rec.get("avatar") else f"{BASE}/assets/og-default.png"
    crumbs = [("All players", f"{BASE}/"), ("Classic", f"{BASE}/classic/"),
              (label, f"{BASE}/classic/#y{key}"), (nick, url)]
    entity = {
        "@type": "Person",
        "name": nick,
        "alternateName": real,
        "jobTitle": "Counter-Strike professional player",
        # the person's own page on this site when they're a current pro, else this one
        "url": f"{BASE}/p/{current['slug']}/" if current else url,
    }
    ld = {
        "@context": "https://schema.org",
        "@type": "ProfilePage",
        "name": title,
        "url": url,
        "mainEntity": {k: v for k, v in entity.items() if v},
        "breadcrumb": breadcrumb_ld(crumbs),
    }
    about = (f'<div class="callout"><p>{intro + " " if intro else ""}{era}{when}{classic_other_dates(c)}. Source confidence: <b>{esc(confidence)}</b>.</p>'
             + (f'<details class="more"><summary>Notes about this config</summary><p>{esc(c["notes"])}</p></details>' if c.get("notes") else "") + "</div>")
    main = profile_main(
        crumbs=crumbs, photo=photo, nick=nick, year=year_obj.get("h1") or str(year), sub=sub, links=links, xp=xp,
        source=xhair_source(rec, xp, game),
        strip=fact_strip([("Config from", human_date(c.get("date"))), ("eDPI", edpi), ("DPI", dpi), ("Sensitivity", sens), *video_facts(video)]),
        actions=(f'<a class="btn btn-2" href="#full-config">See full config</a>'
                 f'<a class="btn btn-2" href="{cfg_href}" download="{esc(rec["slug"])}.cfg">{icon("download")}Download .cfg</a>'),
        intro=about,
        sections=[("crosshair", "Crosshair", crosshair_section_html(rec, xp, reference, source_note=source_note)),
                  ("how", "How to paste", section("how", "How to paste it in CS2", steps_html(first=False))),
                  ("full-config", "Full config", full_config_html(parts, cfg_href, rec["slug"])),
                  *category_toc(rec), ("", "", category_sections_html(rec)),
                  ("adapted", "Adapted for CS2", adapted_section_html(rec)),
                  ("video", "Video settings", video_tables_html(rec)),
                  ("sources", "Sources", sources_html),
                  ("original", "Original config", original_html),
                  ("related", f"More from {glabel(year_obj)}", classic_related_html(year_obj, p, players_by_slug, groups))])
    return page_html(
        title=title, desc=desc, path=path, page="player-static", ld=ld, main=main,
        head=social_head(title=f'{nick} {year_obj.get("when") if roster else year} — classic CS:GO config for CS2', desc=desc, path=path, image=image, kind="article", twitter=False),
        foot=(f'<div class="credits"><h2>Sources for this page</h2><p>{"Lineups" if roster else "Rankings"}: {esc(year_obj["ranking"])} ({source_links(year_obj.get("sources"))}). '
              f'Crosshair conversion by <a href="{esc(reference["url"])}" target="_blank" rel="noopener">{esc(reference["name"])}</a> (MIT).</p></div>'),
        tail=f'<script type="application/json" id="player-data">{embed}</script>\n  ')


def classic_href(y, p, players_by_slug):
    """Where a classic entry links: its own page, its current player's page when it has no
    config, or None."""
    if p.get("config"):
        return f"/classic/{gkey(y)}/{p['id']}/"
    current = players_by_slug.get(p.get("current_slug") or "")
    return f"/p/{current['slug']}/" if current else None


def classic_related_html(year_obj, p, players_by_slug, groups=()) -> str:
    """The rest of the same ranking or lineup, and the other years."""
    roster = is_roster(year_obj)
    items = []
    for q in year_obj["players"]:
        href = classic_href(year_obj, q, players_by_slug)
        if q["id"] == p["id"] or not href:
            continue
        sub = (year_obj.get("badges") or {}).get(q.get("team"), q.get("team") or "") if roster else f"No. {q['rank']}"
        items.append(f'<li><a href="{href}">{face(q["nick"], classic_face(q, players_by_slug), 48)}<span><b>{esc(q["nick"])}</b> <span class="sub">{esc(sub)}</span></span></a></li>')
    others = [f'<a href="/classic/#y{gkey(y)}">{esc(glabel(y))}</a>' for y in groups if gkey(y) != gkey(year_obj)]
    if not items and not others:
        return ""
    return section("related", f"More from {glabel(year_obj)}",
                   (f'<ul class="mini">{"".join(items)}</ul>' if items else "")
                   + (f'<p class="note">Other years: {", ".join(others)}.</p>' if others else "")
                   + '<p class="note">Or see <a href="/classic/">all classic configs</a> and <a href="/">all current players</a>.</p>')


def classic_face(p, players_by_slug):
    """The picture of a classic entry: a photo from that time, else the current portrait, else None."""
    if p.get("photo"):
        return p["photo"]["src"]
    return (players_by_slug.get(p.get("current_slug") or "") or {}).get("avatar")


def classic_index_page(classic, players_by_slug, crosshairs) -> str:
    sections = []
    for y in classic["years"]:
        roster, key = is_roster(y), gkey(y)
        cards = {}  # one grid per team for a lineup group, one for a ranking
        for p in y["players"]:
            c = p.get("config")
            href = classic_href(y, p, players_by_slug)
            xp = crosshairs.get(classic_key(y, p)) if c else None
            when = human_date(c.get("date")) if c else ""
            stats = f'<span class="stats">Config<span class="w"> from</span> {esc(when)}</span>' if c else ""
            rank = "" if roster else f'<span class="rank">{p["rank"]}</span> '
            inner = (f'{rank}{face(p["nick"], classic_face(p, players_by_slug), 72)}<span class="card-who"><span class="nick">{esc(p["nick"])}</span> '
                     f'<span class="real">{esc(p.get("standing") or p.get("team") or "")}</span> {stats}</span>')
            if xp and crosshair_commands(xp):
                tile = xhair_tile(xp)
                button = list_copy_button(xp, p["nick"], human_date(y["target"]) if roster else y["year"])
            else:
                tile, button = "", f'<p class="card-none">{"No crosshair to copy" if c else "No CS:GO config documented" + (", see their current settings" if href else "")}</p>'
            body = f'<a class="card" href="{href}">{inner}{tile}</a>{button}' if href else f'<div class="card">{inner}</div>{button}'
            cards.setdefault(p.get("team") if roster else "", []).append(f"<li>{body}</li>")
        grids = "".join((f'<h3>{esc(team)}</h3>' if team else "") + f'<{"ul" if roster else "ol"} class="grid">{"".join(items)}</{"ul" if roster else "ol"}>'
                        for team, items in cards.items())
        sections.append(f'''    <section class="year-sec" id="y{key}" aria-labelledby="y{key}-title">
      <div class="year-head">
        <h2 id="y{key}-title">{esc(y.get("title") or y["year"])}</h2>
        <p>{esc(y["when"] if roster else y["ranking"])}. <span class="note">Source: {source_links(y.get("sources"))}</span></p>
        {f'<details class="more"><summary>About this {"lineup" if roster else "list"}<span class="sr-only">: {esc(glabel(y))}</span></summary><p>{esc(y["note"])}</p></details>' if y.get("note") else ""}
      </div>
      {grids}
    </section>''')
    years = [y["year"] for y in classic["years"] if not is_roster(y)]
    span = f"{min(years)}–{max(years)}"
    jump = "".join(f'<li><a href="#y{gkey(y)}">{esc(glabel(y).replace(" · Jan 2015", ""))}</a></li>' for y in classic["years"])
    lineups = [f"{y['title']} in {y['when']}" for y in classic["years"] if is_roster(y)]
    plus = f", plus {' and '.join(lineups)}" if lineups else ""
    desc = f"20 top players of each year {span} (2012 by prize money){plus}, with their CS:GO settings as CS2 console commands."
    entries = [(f"{p['nick']} ({standing(y, p)})", f"{BASE}/classic/{gkey(y)}/{p['id']}/")
               for y in classic["years"] for p in y["players"] if p.get("config")]
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"Classic CS:GO pro configs {span}, converted for CS2",
        "url": f"{BASE}/classic/",
        "breadcrumb": breadcrumb_ld([("All players", f"{BASE}/"), ("Classic", f"{BASE}/classic/")]),
        "mainEntity": {"@type": "ItemList", "numberOfItems": len(entries), "itemListElement": [
            {"@type": "ListItem", "position": i, "name": n, "url": u} for i, (n, u) in enumerate(entries, 1)]},
    }
    main = f'''    <div class="page-head">
      <h1>Classic configs, {min(years)} to {max(years)}</h1>
      <p class="lead">20 top players of each year from {span} (2012 by prize money){esc(plus)}, with their CS:GO settings converted for CS2. Players with no documented config are listed without one.</p>
      <details class="more"><summary>How these configs were dated and converted</summary>
        <p>Each config is dated and sourced. When nothing from the exact time is documented, or it can't be converted, the closest one is used and its date shown.</p>
        <p>{esc(classic.get("about") or "")}</p>
        <p>Crosshair conversion is a community reconstruction: only Static Cross at 1080p and 960p is checked against third-party in-game captures.</p>
      </details>
    </div>
    <nav class="years" aria-label="Years"><ul>{jump}</ul></nav>
{chr(10).join(sections)}
    {classic_photo_credits_html(classic)}'''
    return page_html(
        title=f"Classic CS:GO Pro Configs {span} for CS2 — Yearly Top 20s", desc=desc, path="/classic/", ld=ld, main=main, current="classic",
        head=social_head(title=f"Classic pro configs {span}, converted for CS2", desc=desc, path="/classic/", image=f"{BASE}/assets/og-default.png",
                         card=None, twitter=False))


def classic_photo_credits_html(classic) -> str:
    """Attribution for every photo the cards above use (each page also credits its own)."""
    seen, items = set(), []
    for y in classic["years"]:
        for p in y["players"]:
            ph = p.get("photo")
            if ph and (p["nick"], ph["page"]) not in seen:
                seen.add((p["nick"], ph["page"]))
                items.append(f"<li><b>{esc(p['nick'])}</b>: {photo_credit_html(ph)}</li>")
    if not items:
        return ""
    return section("photo-credits", "Photo credits", f'''<p class="note">Freely licensed photos from Wikimedia Commons and Flickr, cropped to fit; the photo closest to each entry's time is used.</p>
      <details class="more"><summary>Show all {len(items)} credits</summary><ul class="list">{"".join(items)}</ul></details>''')


def classic_teaser_html(classic) -> str:
    if not classic:
        return ""
    years = [y["year"] for y in classic["years"] if not is_roster(y)]
    span = f"{min(years)}–{max(years)}"
    links = "".join(f'<li><a href="/classic/#y{gkey(y)}">{esc(glabel(y).replace(" · Jan 2015", ""))}</a></li>' for y in classic["years"])
    lineups = [f"{y['title']} in {y['when']}" for y in classic["years"] if is_roster(y)]
    plus = f", plus {' and '.join(lineups)}," if lineups else ","
    return f'''<section class="teaser browse" aria-labelledby="classic-title">
      <div><h2 id="classic-title">Classic configs</h2>
      <p>20 top players of each year from {span} (2012 by prize money){esc(plus)} their CS:GO settings converted for CS2.</p></div>
      <ul class="year-links">{links}</ul>
    </section>'''


# crosshair kind -> where it comes from, in the hero and, shorter, in the descriptions
CROSSHAIR_SOURCES = {
    "match": ("used in a match, from procrosshairs.com", "from matches"),
    "copied": ("copied as listed by settings.gg", "listed"),
    "converted": ("converted to the new system from old ones listed by settings.gg", "converted"),
    "blocked": ("that can't be converted", "unavailable"),
}


def crosshair_sources(players, crosshairs):
    """(long, short) counts of the players' crosshairs by where they come from."""
    counts = Counter(kind_of(crosshairs[p["slug"]]) for p in players)
    return tuple("; ".join(f"{counts[kind]} {words[i]}" for kind, words in CROSSHAIR_SOURCES.items() if counts[kind])
                 for i in (0, 1))


def player_card(p, xp) -> str:
    slug, nick = p["slug"], p.get("nick") or p["slug"]
    speed = f'{p["edpi"]} eDPI' if p.get("edpi") is not None else f'Sensitivity {p["sens"]}' if p.get("sens") else ""
    res = esc(p.get("res") or "")
    stats = (f'{esc(speed)}<span class="w">, {res}</span>' if speed and res else esc(speed) or res) or "Crosshair only"
    cmds = crosshair_commands(xp)
    button = (list_copy_button(xp, nick) if cmds else
              '<p class="card-none">No crosshair to copy</p>')
    return (f'<li><a class="card" href="/p/{esc(slug)}/" data-slug="{esc(slug)}" data-edpi="{p.get("edpi") if p.get("edpi") is not None else ""}" '
            f'data-sens="{esc(p.get("sens") or "")}" data-res="{esc(p.get("res") or "")}">'
            f'{face(nick, p.get("avatar"), 72)}<span class="card-who"><span class="nick">{esc(nick)}</span> <span class="real">{esc(p.get("real_name") or "")}</span> '
            f'<span class="stats">{stats}</span></span>{xhair_tile(xp)}</a>{button}</li>')


def index_page(players, top10_data, checked, crosshairs, classic=None, top20_data=None) -> str:
    count = len(players)
    sources, sources_short = crosshair_sources(players, crosshairs)
    d = datetime.strptime(checked, "%Y-%m-%d")
    cards = "\n".join(player_card(p, crosshairs[p["slug"]]) for p in players)
    ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "CS2 Pro Configs",
        "alternateName": "copyprosta.com",
        "url": BASE + "/",
        "potentialAction": {
            "@type": "SearchAction",
            "target": {"@type": "EntryPoint", "urlTemplate": BASE + "/?q={search_term_string}"},
            "query-input": "required name=search_term_string",
        },
    }

    options = "".join(f'<option value="{esc(r)}">{esc(r)}</option>' for r in sorted({p["res"] for p in players if p.get("res")}, key=res_key))
    main = f'''    <div class="hero">
      <div class="hero-main">
        <h1>Copy a CS2 pro's crosshair and settings</h1>
        <p class="lead">Find one of {count} pros, copy their crosshair or full config, and paste it in your console. Crosshairs: {sources}.</p>
        <form class="hero-search needs-js" id="search" role="search" action="/" aria-label="Players">
          <label for="q">Find a player</label>
          <div class="field">{icon("search")}<input id="q" name="q" type="search" placeholder="Nickname or real name" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" aria-describedby="q-help"></div>
          <p class="help" id="q-help">Results update as you type. Press Enter to open the first one.</p>
        </form>
        <noscript><p class="callout">Search needs JavaScript. Every player is listed below, so your browser's Find works too.</p></noscript>
      </div>
      <section class="how browse" id="how" aria-labelledby="how-title">
        <h2 id="how-title">How to paste it in CS2</h2>
        {steps_html()}
      </section>
    </div>

    <div class="ranks browse">
    {hltv_sections_html(top10_data, top20_data, players, crosshairs)}
    </div>
    {classic_teaser_html(classic)}

    <section class="players" id="players" aria-labelledby="players-title">
      <div class="bar">
        <div class="bar-title"><h2 id="players-title">All players</h2><p id="result-count" role="status">{count} players</p></div>
        <div class="filters needs-js">
          <div id="sort-box"><label for="sort">Sort by</label>
          <select id="sort">
            <option value="recent">Featured</option>
            <option value="edpi-desc">eDPI, high to low</option>
            <option value="edpi-asc">eDPI, low to high</option>
            <option value="sens-desc">Sensitivity, high to low</option>
            <option value="sens-asc">Sensitivity, low to high</option>
            <option value="name">Name, A to Z</option>
          </select></div>
          <div><label for="res">Resolution</label>
          <select id="res"><option value="">Any</option>{options}</select></div>
        </div>
      </div>
      <a class="skip-list" href="#foot">Skip the list of players</a>
      <div class="empty" id="empty" hidden></div>
      <ul class="grid" id="grid">
{cards}
      </ul>
    </section>'''
    return page_html(
        title=f"CS2 Pro Configs — {count} Pro Settings to Copy & Paste",
        desc=f"{count} CS2 pros' settings as console commands. Crosshairs: {sources_short}. Plus sensitivity, viewmodel, HUD and radar.",
        path="/", page="index", ld=ld, main=main,
        head=social_head(title="CS2 Pro Configs — Pro Player Settings as Console Commands",
                         desc=f"Full CS2 settings from {count} pro players as ready-to-paste console commands. Crosshairs: {sources_short}.",
                         path="/", image=f"{BASE}/assets/og-default.png", card="summary_large_image",
                         tw_desc=f"Copy any pro's CS2 config as console commands. Crosshairs: {sources_short}. Plus sensitivity, viewmodel, HUD, radar."),
        foot=(f'<div class="credits"><h2>About the data</h2><p>Checked {d.day} {d:%B %Y} · Data source: <a href="https://settings.gg/players" target="_blank" rel="noopener">settings.gg</a> '
              f'(community-generated pro configs) and <a href="{MATCHES}" target="_blank" rel="noopener">procrosshairs.com</a> (crosshairs used in matches).</p></div>'))


def ranked_slug(t) -> str:
    """The page slug of a ranked player: the lower-cased nick unless the entry names another."""
    return t.get("slug") or t["nick"].lower()


def ranking_section_html(title_id, title, subtitle, source_url, entries, note, players, crosshairs=None,
                         articles=False, source="source: HLTV") -> str:
    """One panel of ranked players. With crosshairs, a top 10 with copy buttons; without, the narrow countdown
    list. articles: each entry's "hltv" is its article, linked in the row."""
    by_slug = {p["slug"]: p for p in players}
    wide = crosshairs is not None
    rows = []
    for t in entries:
        slug = ranked_slug(t)
        p = by_slug.get(slug)
        href = f"/p/{esc(slug)}/" if p else esc(t["hltv"])
        xp = crosshairs.get(slug) if wide else None
        article = (f'<a class="article" href="{esc(t["hltv"])}" target="_blank" rel="noopener">HLTV article<span class="sr-only">, {esc(t["nick"])}</span></a>'
                   if articles else "")
        rows.append(f'<li data-rank="{t["rank"]}"><a class="row" href="{href}"><span class="place">{t["rank"]}</span> '
                    f'{face(t["nick"], p and p.get("avatar"), 48 if wide else 32, lazy=False)}<span class="row-who"><b>{esc(t["nick"])}</b> <span class="sub">{esc(t.get("team") or "")}</span></span>'
                    f'{xhair_tile(xp) if crosshair_commands(xp) else ""}</a>'
                    + (copy_button(xhair_chunks(crosshair_commands(xp)), "Copy", f", {esc(t['nick'])}'s crosshair", f"{t['nick']}'s crosshair", "btn btn-2", ico=False)
                       if wide and crosshair_commands(xp) else "") + article + "</li>")
    tag, side, small = ("ol", "", "") if wide else ("ol", " panel-side", " rows-s")
    link = f'<a href="{esc(source_url)}" target="_blank" rel="noopener">{source}</a>'
    return f'''<section class="panel{side}" id="{title_id.removesuffix("-title")}" aria-labelledby="{title_id}">
      <div class="panel-head"><h2 id="{title_id}">{esc(title)}</h2>
      <p class="note">{esc(subtitle)} · {link}</p></div>
      <{tag} class="rows{small}">{"".join(rows)}</{tag}>
      <p class="note">{esc(note)}</p>
    </section>'''


def hltv_sections_html(top10_data, top20_data, players, crosshairs) -> str:
    """The countdown of the year being revealed above last year's top 10. Once places 1-10 of
    the new year are all in, its top 10 alone. #top10-title is always on a complete top 10."""
    new = sorted(top20_data["players"], key=lambda t: t["rank"]) if top20_data else []
    as_of = max((t["asOf"] for t in new), default="")
    first10 = [t for t in new if t["rank"] <= 10]
    if len(first10) == 10:
        year = top20_data["year"]
        return ranking_section_html(
            "top10-title", f"HLTV Top 10 of {year}", f"HLTV Top 20 Players of {year} · as of {as_of}",
            top20_data["sourceUrl"], first10,
            f"HLTV's official player ranking for {year}: the first 10 of its year-end Top 20.", players, crosshairs, articles=True)
    sections = []
    if top10_data:
        sections.append(ranking_section_html(
            "top10-title", f"HLTV Top 10 of {top10_data['year']}",
            f"{top10_data['listName']} · as of {top10_data['asOf']}",
            top10_data["sourceUrl"], top10_data["players"], top10_data["note"], players, crosshairs))
    if new:
        sections.append(ranking_section_html(
            "top20-title", f"HLTV Top 20 of {top20_data['year']}", f"countdown · as of {as_of}",
            top20_data["sourceUrl"], sorted(new, key=lambda t: -t["rank"]), top20_data["note"], players, articles=True))
    return "\n    ".join(sections)


def not_found_page() -> str:
    return page_html(title="Page not found — CS2 Pro Configs", desc="", path="", indexable=False, main='''    <div class="page-head missing">
      <h1>Page not found</h1>
      <p class="lead">There is no page at this address. The player may have been renamed or removed.</p>
      <p class="actions"><a class="btn" href="/#players">See all players</a><a class="btn btn-2" href="/classic/">Classic configs</a></p>
    </div>''')


def redirect_stub() -> str:
    return '''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Redirecting… — CS2 Pro Configs</title>
  <meta name="robots" content="noindex">
  <meta http-equiv="refresh" content="0;url=/">
  <link rel="canonical" href="/">
</head>
<body>
  <p>This page moved to a cleaner address. <a href="/">Go to all pro configs</a>.</p>
  <script>
    var p = new URLSearchParams(location.search).get("p");
    location.replace(p ? "/p/" + encodeURIComponent(p) + "/" : "/");
  </script>
</body>
</html>
'''


def names_json(players, classic, listed=()) -> str:
    """What the header search looks through: [path, nick, real name or where a classic entry stood].
    Equal matches keep this order, and the players of HLTV's current lists (listed: slugs) come first, marked with a 1."""
    first = {slug: i for i, slug in enumerate(listed)}
    players = sorted(players, key=lambda p: first.get(p["slug"], len(first)))
    rows = [[f"/p/{p['slug']}/", p.get("nick") or p["slug"], p.get("real_name") or "", *([1] if p["slug"] in first else [])] for p in players]
    rows += [[f"/classic/{gkey(y)}/{p['id']}/", p["nick"], f"{p.get('real_name') or ''}, classic {y.get('when') or y['year']}".lstrip(", ")]
             for y in (classic or {}).get("years", []) for p in y["players"] if p.get("config")]
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + "\n"


def sitemap_xml(entries) -> str:
    """entries: (url, lastmod, priority) tuples."""
    urls = [f"<url><loc>{esc(u)}</loc><lastmod>{m}</lastmod><priority>{pr}</priority></url>"
            for u, m, pr in entries]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(urls) + "\n</urlset>\n")


def previous_lastmods() -> dict:
    try:
        text = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    return dict(re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", text))


def write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.write_text(text, encoding="utf-8")
    return True


def robots_txt() -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {BASE}/sitemap.xml\n"


def main() -> None:
    _load_sized_manifest()
    index = json.loads((ROOT / "data" / "index.json").read_text(encoding="utf-8"))
    photos = load_photos()
    labels = load_labels()
    players = [with_label(with_photo(p, photos), labels) for p in index["players"]]
    checked = json.loads((ROOT / "data" / "meta.json").read_text(encoding="utf-8"))["date"]

    try:
        top10_data = json.loads((ROOT / "data" / "top10.json").read_text(encoding="utf-8"))
    except Exception:
        top10_data = None
    top20_data = json.loads((ROOT / "data" / "top20.json").read_text(encoding="utf-8"))
    hltv_places = {}  # slug -> [(year, rank)], newest first
    for data in (top20_data, top10_data):
        for t in (data or {}).get("players", []):
            hltv_places.setdefault(ranked_slug(t), []).append((data["year"], t["rank"]))

    # converted crosshairs, written by `node scraper/crosshair.mjs` after scrape.py
    crosshair = json.loads((ROOT / "data" / "crosshair.json").read_text(encoding="utf-8"))
    missing = [p["slug"] for p in players if p["slug"] not in crosshair["players"]]
    if missing:
        raise SystemExit(f"data/crosshair.json lacks {len(missing)} player(s) ({', '.join(missing[:5])}): "
                         "run node scraper/crosshair.mjs first")

    # sitemap lastmod moves only when a page's HTML actually changes, so
    # crawlers aren't told all 600+ pages changed on every weekly refresh
    today = datetime.now(timezone.utc).date().isoformat()
    prev = previous_lastmods()
    entries = []

    def emit(path: Path, html: str, url: str, priority: str) -> None:
        changed = write_if_changed(path, html)
        entries.append((url, today if changed or url not in prev else prev[url], priority))

    try:
        classic = json.loads((ROOT / "data" / "classic.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        classic = None

    # current player -> their classic entries, for links from /p/<slug>/
    classic_of = {}
    for y in (classic or {}).get("years", []):
        for p in y["players"]:
            if p.get("config") and p.get("current_slug"):
                classic_of.setdefault(p["current_slug"], []).append((gkey(y), p["id"], standing(y, p)))

    write_if_changed(ROOT / "assets" / "names.json", names_json(players, classic, [ranked_slug(t) for d in (top10_data, top20_data) if d for t in d["players"]]))  # before the pages: they carry its hash
    emit(ROOT / "index.html", index_page(players, top10_data, checked, crosshair["players"], classic, top20_data), f"{BASE}/", "1.0")
    print("index.html")

    related = related_by_edpi(players)
    n = 0
    for p in players:
        slug = p["slug"]
        f = ROOT / "data" / "players" / f"{slug}.json"
        if not f.exists():
            continue
        rec = with_label(with_photo(json.loads(f.read_text(encoding="utf-8")), photos), labels)
        xp = crosshair["players"][slug]
        d = ROOT / "p" / slug
        d.mkdir(parents=True, exist_ok=True)
        emit(d / "index.html", player_page(rec, xp, crosshair["reference"], hltv_places.get(slug, ()), classic_of.get(slug, ()),
                         related.get(slug, ())),
             f"{BASE}/p/{slug}/", "0.8")
        write_if_changed(ROOT / "cfg" / f"{slug}.cfg", player_cfg(rec, xp))
        n += 1
    print(f"p/ pages and cfg/ files: {n}")

    if classic:
        players_by_slug = {p["slug"]: p for p in players}
        (ROOT / "classic").mkdir(exist_ok=True)
        (ROOT / "cfg" / "classic").mkdir(parents=True, exist_ok=True)
        emit(ROOT / "classic" / "index.html", classic_index_page(classic, players_by_slug, crosshair.get("classic", {})), f"{BASE}/classic/", "0.9")
        m = 0
        for y in classic["years"]:
            for p in y["players"]:
                if not p.get("config"):
                    continue
                xp = crosshair.get("classic", {}).get(classic_key(y, p))
                if xp is None:
                    raise SystemExit(f"data/crosshair.json lacks classic {classic_key(y, p)}: "
                                     "run node scraper/crosshair.mjs first")
                rec = classic_rec(y, p, players_by_slug)
                d = ROOT / "classic" / gkey(y) / p["id"]
                d.mkdir(parents=True, exist_ok=True)
                emit(d / "index.html", classic_page(y, p, rec, xp, crosshair["reference"], players_by_slug, classic["years"]),
                     f"{BASE}/classic/{gkey(y)}/{p['id']}/", "0.7")
                write_if_changed(ROOT / "cfg" / "classic" / f"{rec['slug']}.cfg", classic_cfg(rec, xp, y, p))
                m += 1
        print(f"classic pages: {m}")

    write_if_changed(ROOT / "player.html", redirect_stub())
    write_if_changed(ROOT / "404.html", not_found_page())
    write_if_changed(ROOT / "sitemap.xml", sitemap_xml(entries))
    write_if_changed(ROOT / "robots.txt", robots_txt())
    finish_sized_avatars()
    print("sitemap.xml robots.txt 404.html player.html")


if __name__ == "__main__":
    main()
