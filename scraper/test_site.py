#!/usr/bin/env python3
"""Checks on the generated site, valid for whatever the weekly scrape returns.

Run after crosshair.mjs and sitegen.py (CI does, before committing a data
refresh). Exit code 1 on any failure. The conversion itself is pinned on fixed
inputs by test_crosshair.mjs.
"""

import contextlib
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from sitegen import (CS2_CONVARS, LINE_LIMIT, chunk, console_parts, crosshair_section_html, full_commands,  # noqa: E402
                     json_script, player_cfg, res_key, safe_value)
import scrape  # noqa: E402
from scrape import KEY_RE, demojibake, image_ext  # noqa: E402

FAILS = []
N = 0


def check(name, got, want):
    global N
    N += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


# crosshair cvars of the current game (build 2000922, unchanged through 2000930);
# mirrors CURRENT_CVARS in crosshair.mjs
CURRENT_XHAIR = set(re.findall(r"'(cl_(?:crosshair|ironsight)\w*)'", re.search(
    r"CURRENT_CVARS = \[(.*?)\];", (HERE / "crosshair.mjs").read_text(), re.S).group(1)))

index = json.loads((ROOT / "data" / "index.json").read_text())
xh = json.loads((ROOT / "data" / "crosshair.json").read_text())
P = xh["players"]
records = {p["slug"]: json.loads((ROOT / "data" / "players" / f"{p['slug']}.json").read_text())
           for p in index["players"]}


def cmds(slug):
    return dict(c.split(" ", 1) for c in P[slug]["commands"])


# ---- converter output covers every player and uses only current cvars ----
check("every player converted", sorted(set(records) - set(P)), [])
# a player the converter can't handle gets a "can't be converted" note; only a
# broken converter (crosshair.mjs's own 10% limit) should stop the refresh
errors = sorted(s for s, p in P.items() if p.get("error"))
if errors:
    print(f"converter errors (shown on their pages as can't be converted): {errors}")
check("converter errors within crosshair.mjs's 10% limit", len(errors) <= len(P) / 10, True)
converted = [s for s, p in P.items() if p.get("kind") == "converted"]
vendored = (HERE / "vendor" / "small-indie-crosshair-company" / "VENDORED.md").read_text()
check("pinned reference commit matches the vendored copy", xh["reference"]["commit"] in vendored, True)
check("only current crosshair cvars",
      sorted({c.split(" ")[0] for p in P.values() for c in p.get("commands", [])} - CURRENT_XHAIR), [])
bad_height = []
for slug in converted:
    rec = records[slug]
    m = re.fullmatch(r"\s*\d+\s*x\s*(\d+)\s*", (rec.get("tables", {}).get("Video Settings", {}).get("Resolution") or ""))
    want = int(m.group(1)) if m and int(m.group(1)) >= 240 else 1080
    if cmds(slug).get("cl_crosshair_screen_height") != str(want) or P[slug]["commands"][-1].split(" ")[0] != "cl_crosshair_screen_height":
        bad_height.append(slug)
check("authored at the pro's own height, screen_height last", bad_height[:5], [])

# ---- conversion rules, on every converted player ----
outline_mismatch = [s for s in converted if ("cl_crosshairoutline_a" in cmds(s)) != (cmds(s).get("cl_crosshair_drawoutline", "0") != "0")]
check("outline colour set exactly when an outline is drawn", outline_mismatch[:5], [])
additive = [s for s in converted if records[s]["convars"].get("cl_crosshairusealpha") == "false"
            # the converter deliberately redraws an outline-only shape as black bars at the old 200
            and not any(w["code"] == "outline-only-as-core" for w in P[s].get("warnings", []))]
check("usealpha off -> opacity 255", sorted({cmds(s)["cl_crosshaircolor_a"] for s in additive} - {"255"}), [])
check("split-pip cvars only for style 2",
      sorted(s for s in converted if cmds(s)["cl_crosshairstyle"] != "2" and any(
          c.startswith("cl_crosshair_dynamic_split") or c.startswith("cl_crosshair_dynamic_maxdist") for c in P[s]["commands"])), [])
check("every paste sets the iron-sight dot (nothing of the visitor's own carries over)",
      sorted(s for s, p in P.items() if p.get("commands") and not {"cl_ironsight_usecrosshaircolor", "cl_ironsight_dot_scale"}
             <= {c.split(" ")[0] for c in p["commands"]})[:5], [])

# ---- every shown crosshair command is within CS2's range ----
def in_range(cmd):
    name, v = cmd.split(" ")
    lo, hi = CS2_CONVARS[name]
    return (lo is None or float(v) >= lo) and (hi is None or float(v) <= hi)


check("every crosshair command is within CS2's range",
      [f"{s}: {c}" for g in (P, xh.get("classic", {})) for s, p in g.items() for c in p.get("commands", []) if not in_range(c)][:5], [])

# ---- the page and the .cfg say where the crosshair comes from ----
SAYS = {"match": "used in a match on ", "copied": "listed by settings.gg", "converted": "onverted from the old crosshair"}
UNTRUE = ("as-is", "may not be what", "Converted from", "Valve published no conversion formula", "Crosshair conversion by")
bad_source = []
for slug, p in P.items():
    if p["kind"] not in SAYS:
        continue
    rec = records[slug]
    page = (ROOT / "p" / slug / "index.html").read_text(encoding="utf-8")
    cfg = (ROOT / "cfg" / f"{slug}.cfg").read_text(encoding="utf-8")
    says = SAYS[p["kind"]]
    if p["kind"] == "match":
        t = rec["match_crosshair"]["time"]
        says += f"{int(t[8:10])} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(t[5:7]) - 1]} {t[:4]}"
        url = f"https://procrosshairs.com/player/{rec['steamid64']}/{slug}"
        if rec.get("steamid64") and (f'<a href="{url}" target="_blank" rel="noopener">{says}</a>' not in page or url not in cfg):
            bad_source.append(f"{slug}: no link")
        bad_source += [f"{slug}: {u}" for u in UNTRUE if u in page]
        # an interim code is decoded after another project's work, and has no iron-sight dot settings
        interim = rec["match_crosshair"]["code"].startswith("CSGO-")
        decoder = "patriqcs/cursed-crosshair-generator" if interim else "sebastianspicker/small-indie-crosshair-company"
        if f'decoded with <a href="https://github.com/{decoder}"' not in page or ("since this share code doesn't hold it" in page) != interim:
            bad_source.append(f"{slug}: decoder credit or iron-sight note")
    elif SAYS["match"] in page + cfg:
        bad_source.append(f"{slug}: claims a match")
    if says not in page or says not in cfg:
        bad_source.append(f"{slug}: {says}")
check("page and .cfg name the crosshair's source", bad_source[:5], [])

# ---- console line limit: every part and copy string fits ----
too_long = []
for slug, rec in records.items():
    for label, part in console_parts(rec, P[slug]):
        if len("; ".join(part)) > LINE_LIMIT:
            too_long.append((slug, label))
check("every full-config part fits one console line", too_long[:5], [])
check("chunk splits at the limit", [len(c) for c in chunk(["x" * 200] * 5)], [2, 2, 1])
try:
    chunk(["x" * (LINE_LIMIT + 1)])
    check("an over-long single command is an error", False, True)
except ValueError:
    check("an over-long single command is an error", True, True)

page_bad, cfg_bad = [], []
for slug, rec in records.items():
    page = (ROOT / "p" / slug / "index.html").read_text(encoding="utf-8")
    for value in re.findall(r'data-copy="([^"]*)"', page):
        if len(html.unescape(value)) > LINE_LIMIT:
            page_bad.append(slug)
    cfg = (ROOT / "cfg" / f"{slug}.cfg").read_text(encoding="utf-8")
    if ([l for l in cfg.splitlines() if l and not l.startswith("//")] != full_commands(rec, P[slug])
            or f"exec {slug}" not in cfg):
        cfg_bad.append(slug)
check("every copy button on every page fits one console line", sorted(set(page_bad))[:5], [])
check("downloadable .cfg is the converted config and names its exec command", cfg_bad[:5], [])

# a crosshair longer than one console line gets one copy button per piece
some = next(iter(records))
long_xp = {**P[some], "kind": "converted", "commands": [f"cl_crosshair_dynamic_splitdist {i:020d}" for i in range(20)]}
section = crosshair_section_html(records[some], long_xp, xh["reference"])
copies = [html.unescape(v) for v in re.findall(r'data-copy="([^"]*)"', section)]
check("long crosshair split into copy pieces that fit",
      (len(copies) > 1, all(len(c) <= LINE_LIMIT for c in copies), "; ".join(copies) == "; ".join(long_xp["commands"])),
      (True, True, True))

check("names are not mis-decoded UTF-8 (\"NovÃ½\")",
      [p["slug"] for p in index["players"] for k in ("nick", "real_name") if p.get(k) and demojibake(p[k]) != p[k]][:5], [])
check("demojibake keeps real Latin-1 text", [demojibake("Tim Ångström"), demojibake("NovÃ½")], ["Tim Ångström", "Nový"])

# ---- classic section (top 10 of 2011-2015 and lineups), when present ----
classic_path = ROOT / "data" / "classic.json"
if classic_path.exists():
    from sitegen import classic_cfg, classic_key, classic_rec, gkey, is_roster  # noqa: E402
    classic = json.loads(classic_path.read_text())
    by_slug = {p["slug"]: p for p in index["players"]}
    XC = xh.get("classic", {})
    missing, bad_copy, bad_cfg, bad_link = [], [], [], []
    for y in classic["years"]:
        if is_roster(y):
            # a lineup: five players per team, each with a team, and what the page shows
            teams = {}
            for p in y["players"]:
                if not p.get("standing"):  # players who had left by then are extra
                    teams[p.get("team")] = teams.get(p.get("team"), 0) + 1
            check(f"classic {gkey(y)}: five players per team", sorted(teams.values()), [5] * len(teams))
            check(f"classic {gkey(y)}: lineup fields", [k for k in ("title", "when", "target", "label", "key")
                                                        if not y.get(k)], [])
        else:
            ranks = sorted(p["rank"] for p in y["players"])
            check(f"classic {y['year']}: ranks 1..n" + (" with n = 10 for HLTV lists" if y["ranking"].startswith("HLTV") else ""),
                  ranks, list(range(1, (10 if y["ranking"].startswith("HLTV") else len(ranks)) + 1)))
        for p in y["players"]:
            if p.get("current_slug") and p["current_slug"] not in by_slug:
                # settings.gg dropped the player: the page just loses the link
                print(f"note: classic {y['year']}/{p['id']}: current player {p['current_slug']} is gone")
            if not p.get("config"):
                continue
            key = classic_key(y, p)
            if key not in XC:
                missing.append(key)
                continue
            for field in ("date", "date_basis", "sources", "confidence"):
                if not p["config"].get(field):
                    missing.append(f"{key}:{field}")
            page = ROOT / "classic" / gkey(y) / p["id"] / "index.html"
            if not page.exists():
                missing.append(f"{key}:page")
                continue
            page_html = page.read_text(encoding="utf-8")
            bad_link += [f"{key}->{s}" for s in re.findall(r'href="/p/([^/"]+)/"', page_html) if s not in by_slug]
            for value in re.findall(r'data-copy="([^"]*)"', page_html):
                if len(html.unescape(value)) > LINE_LIMIT:
                    bad_copy.append(key)
            rec = classic_rec(y, p, by_slug)
            cfg = (ROOT / "cfg" / "classic" / f"{rec['slug']}.cfg").read_text(encoding="utf-8")
            if cfg != classic_cfg(rec, XC[key], y, p):
                bad_cfg.append(key)
    check("classic: every config converted, dated, sourced and paged", missing[:5], [])
    check("classic: copy buttons fit one console line", sorted(set(bad_copy))[:5], [])
    check("classic: .cfg files are current", bad_cfg[:5], [])
    check("classic: links to current players resolve", bad_link[:5], [])
    check("classic: convar values are numbers", [f"{classic_key(y, p)}:{k}" for y in classic["years"] for p in y["players"]
          if p.get("config") for k, v in p["config"]["convars"].items() if not re.fullmatch(r"-?\d+(\.\d+)?", str(v))][:5], [])
    check("classic: crosshair configs set a colour (no 2026 default fills in)",
          [classic_key(y, p) for y in classic["years"] for p in y["players"] if p.get("config")
           and "cl_crosshairsize" in p["config"]["convars"] and "cl_crosshaircolor" not in p["config"]["convars"]], [])
    urls = [u for y in classic["years"] for u in y["sources"]] + [
        u for y in classic["years"] for p in y["players"] if p.get("config")
        for u in p["config"]["sources"] + [v for pv in p["config"].get("provenance", []) for v in pv["sources"]]]
    check("classic: sources are bare URLs", [u for u in urls if not re.fullmatch(r"https?://[^\s()<>\"]+", u)][:3], [])
    # photos: freely licensed (Commons or Flickr), credited, and present as files; current pros' too (data/photos.json)
    FREE = re.compile(r"^(CC0|Public domain|CC BY(-SA)? [1-4]\.0( [A-Za-z-]+)?)$")
    PAGE = re.compile(r"^https://(commons\.wikimedia\.org/wiki/File:|www\.flickr\.com/photos/[^/]+/\d+/?$)")
    bad_photo = []
    free_photos = json.loads((ROOT / "data" / "photos.json").read_text(encoding="utf-8"))["players"]
    every = [(classic_key(y, p), p.get("photo")) for y in classic["years"] for p in y["players"]] + list(free_photos.items())
    for tag, ph in every:
        if not ph:
            continue
        if not (ROOT / ph.get("src", "")).is_file():
            bad_photo.append(f"{tag}: no file {ph.get('src')}")
        if not PAGE.match(str(ph.get("page", ""))):
            bad_photo.append(f"{tag}: page")
        if not FREE.match(str(ph.get("license", ""))):
            bad_photo.append(f"{tag}: licence {ph.get('license')}")
        if ph.get("license", "").startswith("CC") and not str(ph.get("license_url", "")).startswith("https://creativecommons.org/"):
            bad_photo.append(f"{tag}: licence link")
        if not ph.get("author") or (ph.get("date") and not re.match(r"^\d{4}", str(ph["date"]))):
            bad_photo.append(f"{tag}: author/date")
    check("free photos (current pros without an avatar) don't shadow a settings.gg avatar",
          [s for s in free_photos if any(q["slug"] == s and q.get("avatar") for q in json.loads((ROOT / "data" / "index.json").read_text(encoding="utf-8"))["players"])], [])
    check("photos are free, credited and present", bad_photo[:5], [])
    pastes = [c for k, x in XC.items() for c in x.get("commands", [])]
    check("classic: only current crosshair cvars", sorted({c.split(" ")[0] for c in pastes} - CURRENT_XHAIR), [])

# ---- every profile with a sensitivity gets the DPI matcher (a DPI, documented or assumed) ----
no_matcher = []
for f in list((ROOT / "p").glob("*/index.html")) + list((ROOT / "classic").glob("*/*/index.html")):
    m = re.search(r'<script type="application/json" id="player-data">(.*?)</script>', f.read_text(encoding="utf-8"), re.S)
    pd = json.loads(m.group(1)) if m else {}
    if pd.get("sens") and not (re.sub(r"\D", "", str(pd.get("dpi") or "")) or pd.get("dpi_assumed")):
        no_matcher.append(str(f.parent.relative_to(ROOT)))
    if pd.get("sens") and 'id="dpi-slot"' not in f.read_text(encoding="utf-8"):
        no_matcher.append(str(f.parent.relative_to(ROOT)) + " (no slot)")
check("every profile with a sensitivity has the DPI matcher", no_matcher[:5], [])

# ---- every page loads the current app.js / style.css (hash-versioned URLs, so no cached old copy) ----
want = {n: hashlib.sha256((ROOT / "assets" / n).read_bytes()).hexdigest()[:10] for n in ("app.js", "style.css")}
stale = []
for f in [ROOT / "index.html", ROOT / "404.html", *(ROOT / "p").glob("*/index.html"), *(ROOT / "classic").rglob("index.html")]:
    for name, v in re.findall(r'/assets/(app\.js|style\.css)(?:\?v=(\w+))?"', f.read_text(encoding="utf-8")):
        if v != want[name]:
            stale.append(f"{f.relative_to(ROOT)}: {name}?v={v}")
check("pages load the current app.js and style.css", stale[:5], [])

# ---- sitemap: every URL is a real page, and every page is listed ----
locs = re.findall(r"<loc>https://[^/]+(/[^<]*)</loc>", (ROOT / "sitemap.xml").read_text(encoding="utf-8"))
check("sitemap URLs resolve to pages", [u for u in locs if not (ROOT / u.lstrip("/") / "index.html").is_file()
                                        and not (ROOT / u.lstrip("/")).is_file()][:5], [])
pages = {"/" + str(f.parent.relative_to(ROOT)) + "/" for f in list((ROOT / "classic").glob("*/*/index.html")) + list((ROOT / "p").glob("*/index.html"))}
check("every player and classic page is in the sitemap", sorted(pages - set(locs))[:5], [])

# ---- head markup: titles and descriptions short enough to show in full, valid JSON-LD ----
TITLE_MAX, DESC_MAX = 65, 165
long_head, bad_ld, few_links = [], [], []
for f in [ROOT / "index.html", *(ROOT / "p").glob("*/index.html"), *(ROOT / "classic").rglob("index.html")]:
    page = f.read_text(encoding="utf-8")
    rel = f.parent.relative_to(ROOT).as_posix()
    where = "" if rel == "." else "/" + rel
    title = html.unescape(re.search(r"<title>(.*?)</title>", page, re.S).group(1))
    desc = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', page).group(1))
    if len(title) > TITLE_MAX or len(desc) > DESC_MAX:
        long_head.append(f"{where}: title {len(title)}, description {len(desc)}")
    lds = re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
    try:
        types = [json.loads(s)["@type"] for s in lds]
    except (ValueError, KeyError):
        types = None
    if not types:
        bad_ld.append(where)
    # player and classic pages link on to other pages, not only home and their .cfg files
    if f.parent != ROOT and f.parent != ROOT / "classic":
        internal = set(re.findall(r'href="(/(?:p|classic)/[^"#]+/)"', page)) - {where + "/"}
        if len(internal) < 3:
            few_links.append(where)
check(f"titles <= {TITLE_MAX} and descriptions <= {DESC_MAX} characters", long_head[:5], [])
check("every indexable page has JSON-LD that parses", bad_ld[:5], [])
check("player and classic pages link to related pages", few_links[:5], [])

# ---- 72 px avatars come in 1x/2x resized copies that exist and have the right size ----
from PIL import Image  # noqa: E402
bad_avatar = []
home = (ROOT / "index.html").read_text(encoding="utf-8") + (ROOT / "classic" / "index.html").read_text(encoding="utf-8")
imgs = re.findall(r'<img class="avatar" src="/([^"]+)"(?: srcset="([^"]*)")?[^>]*width="72"', home)
for src, srcset in imgs:
    if not srcset:
        bad_avatar.append(f"{src}: no srcset")
        continue
    for url, want_w in zip((u.split()[0].lstrip("/").split("?")[0] for u in srcset.split(", ")), (72, 144)):
        if not (ROOT / url).is_file():
            bad_avatar.append(f"{url}: missing")
        elif url.startswith("data/avatars/") and url.split("/")[2].isdigit():
            with Image.open(ROOT / url) as im:
                if im.width != want_w:
                    bad_avatar.append(f"{url}: {im.width} px wide")
check("72 px avatars are served from resized 1x/2x copies", (len(imgs) > 100, bad_avatar[:5]), (True, []))

# ---- every avatar URL carries ?v=<hash of that file>, so it can be cached for a year ----
# (paths aren't content-hashed and the weekly refresh can replace an image in place)
unversioned, n_avatar_urls = [], 0
for f in [ROOT / "index.html", *sorted((ROOT / "p").glob("*/index.html")), *sorted((ROOT / "classic").rglob("index.html"))]:
    for url in re.findall(r'(?:https://[^/"]+)?/(data/avatars/[^"\s,]+)', f.read_text(encoding="utf-8")):
        n_avatar_urls += 1
        path, _, query = url.partition("?")
        want = "v=" + hashlib.sha256((ROOT / path).read_bytes()).hexdigest()[:8] if (ROOT / path).is_file() else None
        if query != want:
            unversioned.append(f"{f.relative_to(ROOT)}: {url} (want ?{want})")
check("avatar URLs carry a content-hash ?v= that matches the file", (n_avatar_urls > 1000, unversioned[:5]), (True, []))

# ---- scraper: the newest match crosshair, on a fake network ----
def match_page(rows, export="PlayerCrosshairs"):
    """A procrosshairs.com player page as Astro serves it. An Ellipsis is a value without content: [0]."""
    def enc(v):
        if v is ...:
            return [0]
        if isinstance(v, list):
            return [1, [enc(i) for i in v]]
        return [0, {k: enc(i) for k, i in v.items()} if isinstance(v, dict) else v]
    props = enc({"steamId": "1", "initial": ..., "dehydratedState": {"queries": [
        {"state": {"data": None}}, {"state": {"data": {"pages": [{"data": rows[:1]}, {"data": rows[1:]}]}}}]}})[1]
    return (f'<html><body><astro-island component-export="Header" props="{{}}"></astro-island><astro-island uid="x" '
            f'component-export="{export}" props="{html.escape(json.dumps(props))}"></astro-island></body></html>')


def match_row(code, ms, match_id="2400792", faceit=None):
    return {"crosshair_code": code, "created_at": ms, "match_id": match_id, "faceit_match_id": faceit, "maps": ["nuke"]}


NEW_CODE, OLD_CODE = "CSGNEeqn4GjWExbuYBxJPx5DsYYqONGV7S3jWGvCB6zeGG", "CSGO-b57wT-uvT3A-LJdaE-uSduy-f8KvM"
NEWEST = {"code": NEW_CODE, "time": "2026-12-11T15:04:04Z", "match_id": "2400792"}
LAST = {"code": OLD_CODE, "time": "2026-01-02T03:04:05Z", "match_id": "1"}
cfg_zip = io.BytesIO()
with zipfile.ZipFile(cfg_zip, "w") as z:
    z.writestr("autoexec.cfg", '"sensitivity" "1.5"\n')


class Reply:
    headers = {"content-type": "text/html; charset=utf-8"}

    def __init__(self, text="", status=200, content=b""):
        self.text, self.status_code, self.content = text, status, content


def run_scraper(pages, last, budget=60, settings_down=()):
    """scrape.py's main() for the players in `pages` (their procrosshairs.com reply or exception), with
    `last` as last week's match crosshairs. Returns (written records, output, match page requests,
    settings.gg requests)."""
    asked, settings_asked = [], []

    class Session:
        def get(self, url, timeout):
            path = url.split("/", 3)[3]
            if url.startswith("https://procrosshairs.com/"):
                asked.append((path, timeout))
                reply = pages[path.split("/")[2]]
                if isinstance(reply, Exception):
                    raise reply
                return reply
            slug = path.split("/")[-1]
            settings_asked.append((path, timeout))
            if path == "players":
                return Reply("".join(f'<a href="/players/{s}"><h2>{s}</h2></a>' for s in pages))
            if slug in settings_down:
                return Reply(status=500)
            if path.startswith("api/download/"):
                return Reply(content=cfg_zip.getvalue())
            return Reply(f'<h1>{slug}</h1><a href="https://procrosshairs.com/player/76{list(pages).index(slug)}/{slug}">x</a>')

    class Clock:
        """time without waiting: sleeping moves the clock, like a request does."""
        now = 1000.0
        strftime, gmtime = scrape.time.strftime, scrape.time.gmtime

        def monotonic(self):
            return self.now

        def sleep(self, s):
            self.now += s

    saved = {k: getattr(scrape, k) for k in ("ROOT", "get_session", "time", "limiter", "MATCH_BUDGET")}
    argv, out = sys.argv, io.StringIO()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "data" / "players").mkdir(parents=True)
        for slug, m in last.items():
            (root / "data" / "players" / f"{slug}.json").write_text(json.dumps(
                {"slug": slug, "nick": "last week", "steamid64": f"76{list(pages).index(slug)}", "convars": {}, "match_crosshair": m}))
        try:
            scrape.ROOT, scrape.get_session, scrape.time, scrape.MATCH_BUDGET = root, Session, Clock(), budget
            sys.argv = ["scrape.py", "--workers", "1"]
            with contextlib.redirect_stdout(out):
                try:
                    scrape.main()
                except SystemExit as e:
                    if e.code:
                        print(f"exit {e.code}")
        finally:
            sys.argv = argv
            for k, v in saved.items():
                setattr(scrape, k, v)
        written = {f.stem: json.loads(f.read_text()) for f in (root / "data" / "players").glob("*.json")}
    return written, out.getvalue(), asked, settings_asked


good = Reply(match_page([match_row(OLD_CODE, "1790548496000"), match_row(NEW_CODE, "1797001444666"), match_row("CSold", "1796566589333")]))
broken = {
    "down": scrape.requests.ConnectionError("no route"),
    "gone": Reply(good.text, status=404),
    "renamed": Reply(match_page([match_row(NEW_CODE, "1797001444666")], export="Crosshairs")),
    "reshaped": Reply(match_page([{"code": NEW_CODE, "created_at": "1797001444666"}])),
    "notcode": Reply(match_page([match_row("x; quit", "1797001444666")])),
    "empty": Reply(match_page([])),
}
written, out, asked, settings_asked = run_scraper(
    {"good": good, "faceit": Reply(match_page([match_row(NEW_CODE, "1797001444666", None, "53")])), **broken, "new": broken["down"]},
    {s: LAST for s in ("good", *broken)}, settings_down=("gone",))
check("scraper: the newest match's code, time (UTC) and match id are stored",
      (written["good"]["match_crosshair"], written["faceit"]["match_crosshair"]), (NEWEST, {**NEWEST, "match_id": "faceit:53"}))
check("scraper: a failed or changed page keeps the last known match crosshair",
      {s: written[s].get("match_crosshair") for s in broken}, {s: LAST for s in broken})
check("scraper: ...and still refreshes the player's other settings", {s: written[s]["convars"] for s in broken if s != "gone"},
      {s: {"sensitivity": "1.5"} for s in broken if s != "gone"})
check("scraper: a player without a last known one is written without", (written["new"]["nick"], "match_crosshair" in written["new"]), ("new", False))
check("scraper: a failure is logged with its reason and what was kept",
      [w for w in ("match crosshairs: 2 read, 7 failed\n", "down: ConnectionError: no route (kept the last known)", "gone: RuntimeError: HTTP 404 (kept",
                   "renamed: ValueError: no PlayerCrosshairs element", "reshaped: KeyError: 'crosshair_code' (kept", "notcode: ValueError: not a crosshair code: 'x; quit'",
                   "empty: ValueError: no match crosshairs listed", "new: ConnectionError: no route (none known)", "wrote 9 players") if w not in out], [])
check("scraper: match pages are asked for by steamid64 and slug, twice at most, with a short timeout",
      sorted(set(asked)) == sorted({(f"player/76{i}/{s}", 10) for i, s in enumerate(["good", "faceit", *broken, "new"])})
      and [sum(p.endswith("/" + s) for p, _ in asked) for s in ("good", "down")], [1, 2])
check("scraper: settings.gg keeps its 4 tries and 30 s timeout",
      [a for a in settings_asked if a[0] == "players/gone"], [("players/gone", 30)] * 4)
many = {f"p{i:02}": broken["down"] for i in range(25)}
written, out, asked, _ = run_scraper(many, {s: LAST for s in many}, budget=20)
check("scraper: when match pages take too long the rest keep theirs, unasked, and the log stays short",
      (len(written), {json.dumps(r["match_crosshair"]) for r in written.values()}, len(asked), "0 read, 25 failed" in out,
       out.count("(kept the last known)"), "exit" in out), (25, {json.dumps(LAST)}, 8, True, 20, False))
check("scraper: no match page is asked for once the time is up", run_scraper(many, {}, budget=0)[2], [])
# after the budget, one page's two 10 s tries and the pauses of 2 and 4 s
check("scraper: an outage of procrosshairs.com adds 2 minutes at most", scrape.MATCH_BUDGET + 2 * 10 + 2 + 4 <= 120, True)

# ---- hardening helpers ----
s = json_script({"v": "a</script>b"})
check("json escapes </", "</script>" not in s, True)
check("escaped json parses identical", json.loads(s)["v"], "a</script>b")
check("key regex: convar ok, command string rejected",
      (bool(KEY_RE.match("sensitivity")), bool(KEY_RE.match("setting.defaultres")),
       bool(KEY_RE.match("say hi;bind mouse1 quit")), bool(KEY_RE.match(""))),
      (True, True, False, False))
check("safe_value drops injection, normalizes bools",
      (safe_value("7; quit"), safe_value('a"b'), safe_value("true"), safe_value("0.3")), (None, None, "1", "0.3"))
check("avatar type sniffing",
      (image_ext(b"RIFF\x00\x00\x00\x00WEBPVP8 "), image_ext(b"\x89PNG\r\n\x1a\n...."),
       image_ext(b"\xff\xd8\xff\xe0"), image_ext(b"<html>")),
      ("webp", "png", "jpg", None))
check("resolution options sort by width then height",
      sorted(["1920x1080", "1280x960", "1280x720", "1280x1024", "800x600"], key=res_key),
      ["800x600", "1280x720", "1280x960", "1280x1024", "1920x1080"])

# ---- committed crosshair data matches the vendored converter ----
if shutil.which("node"):
    r = subprocess.run(["node", str(HERE / "crosshair.mjs"), "--check"], capture_output=True, text=True)
    check("data/crosshair.json is up to date", r.returncode, 0)

if FAILS:
    print(f"{len(FAILS)} failure(s) of {N} checks:")
    for f in FAILS:
        print("  FAIL", f)
    sys.exit(1)
print(f"all {N} checks passed")
