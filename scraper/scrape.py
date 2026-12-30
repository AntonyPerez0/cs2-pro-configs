#!/usr/bin/env python3
"""
Scrape CS2 pro settings from settings.gg, and the crosshair of each pro's newest
match from procrosshairs.com, into a static JSON/cfg dataset for the
cs2-pro-configs website.

Outputs (repo root):
  data/index.json            - player list for the grid/search
  data/players/<slug>.json   - full record per player
  data/avatars/<slug>.<ext>  - player avatar (extension from the image bytes)
  cfg/raw/<slug>.cfg         - full autoexec.cfg (verbatim from settings.gg, pre-patch or new format;
                               sitegen.py writes the converted cfg/<slug>.cfg)

Usage:
  python3 scrape.py [--limit N] [--workers 6] [--delay 0.12]
"""

import argparse
import io
import json
import math
import random
import re
import shutil
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://settings.gg"
MATCHES = "https://procrosshairs.com"
# Pros settings.gg has no profile for (curated by hand): only their match crosshair is known. The slug is
# the one of their page here. Once settings.gg lists one of them, its profile is used instead, on that page.
MATCH_ONLY = [
    {"slug": "niko", "nick": "NiKo", "real_name": "Nikola Kovač", "steamid64": "76561198041683378"},
]
UA = (
    "cs2-pro-configs/1.0 (+https://github.com/AntonyPerez0/cs2-pro-configs; "
    "public settings aggregator, python-requests)"
)

ROOT = Path(__file__).resolve().parent.parent

session_local = threading.local()


def get_session() -> requests.Session:
    if not hasattr(session_local, "s"):
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "Accept-Language": "en"})
        session_local.s = s
    return session_local.s


class RateLimiter:
    """Global min-interval limiter with jitter, shared across threads."""

    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            wait = self._next - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            self._next = max(now, self._next) + self.min_interval


limiter = RateLimiter(0.12)


def fetch(url: str, tries: int = 4, timeout: int = 30) -> requests.Response:
    last_exc = None
    for attempt in range(1, tries + 1):
        limiter.wait()
        try:
            r = get_session().get(url, timeout=timeout)
        except requests.RequestException as e:
            last_exc = e
            time.sleep(2 * attempt)
            continue
        if r.status_code == 200:
            # requests falls back to Latin-1 for text/html without a charset,
            # which turned "Nový" into "NovÃ½"; the site serves UTF-8
            if "charset" not in r.headers.get("content-type", "").lower():
                r.encoding = "utf-8"
            return r
        if r.status_code in (429, 502, 503):
            time.sleep(4 * attempt + random.random() * 2)
            continue
        if r.status_code in (403, 501) and "cloudflare" in r.headers.get("server", "").lower():
            # possible challenge - back off hard, retry slowly
            time.sleep(10 * attempt)
            continue
        if r.status_code == 404:
            return r
        last_exc = requests.RequestException(f"HTTP {r.status_code}")
        time.sleep(2 * attempt)
    raise last_exc or requests.RequestException("fetch failed")


# --------------------------------------------------------------------------
# index page -> player list
# --------------------------------------------------------------------------

def get_player_list():
    r = fetch(f"{BASE}/players")
    soup = BeautifulSoup(r.text, "lxml")
    players = []
    seen = set()
    for a in soup.find_all("a", href=re.compile(r"^/players/[a-z0-9_-]+$")):
        slug = a["href"].rsplit("/", 1)[1]
        if slug in seen:
            continue
        seen.add(slug)
        nick = a.find("h2")
        img = a.find("img")
        players.append(
            {
                "slug": slug,
                "nick": demojibake(nick.get_text(strip=True)) if nick else slug,
                "avatar_url": img["src"] if img and img.has_attr("src") else None,
            }
        )
    return players


# --------------------------------------------------------------------------
# profile page parsing
# --------------------------------------------------------------------------

def demojibake(s):
    """UTF-8 text that was decoded as Latin-1 ("NovÃ½") back to what it was
    ("Nový"). Anything else, real Latin-1 text like "é" included, is returned
    unchanged: it isn't valid UTF-8 once encoded back."""
    if not s:
        return s
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


# a share code of the crosshair system since Sept 22, 2026; the older "CSGO-" ones no longer import
CROSSHAIR_RE = re.compile(r"(?<![A-Za-z0-9_-])CS[A-Za-z0-9]{44}(?![A-Za-z0-9_-])")
STEAMID_RE = re.compile(r"procrosshairs\.com/player/(\d+)/")
CONVAR_LINE_RE = re.compile(r'^"([^"]+)"\s*"([^"]*)"\s*$')
# convar keys only: "say hi;bind mouse1 quit" "1" parses but is not a convar -
# such keys join the ";"-joined paste block and would run as commands
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def parse_profile(html: str, slug: str) -> dict:
    soup = BeautifulSoup(html, "lxml")

    rec = {"slug": slug}
    h1 = soup.find("h1")
    rec["nick"] = demojibake(h1.get_text(strip=True)) if h1 else slug

    rec["real_name"] = None
    hdr = h1.find_parent("div") if h1 else None
    if hdr:
        d = hdr.find("div", class_=re.compile(r"text-zinc-500"))
        if d:
            rec["real_name"] = demojibake(d.get_text(strip=True))

    m = CROSSHAIR_RE.search(html)
    rec["crosshair_code"] = m.group(0) if m else None

    m = STEAMID_RE.search(html)
    rec["steamid64"] = m.group(1) if m else None

    # launch options: find heading then sibling paragraph
    rec["launch_options"] = None
    for h3 in soup.find_all("h3"):
        if h3.get_text(strip=True).lower() == "launch options":
            p = h3.find_next("p")
            if p:
                txt = p.get_text(strip=True)
                rec["launch_options"] = None if txt == "-" else txt
            break

    # tables (mouse / video settings / advanced video)
    rec["tables"] = {}
    for table in soup.find_all("table"):
        cap = table.find("caption")
        if not cap:
            continue
        name = cap.get_text(strip=True)
        rows = {}
        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) >= 2:
                k = tds[0].get_text(strip=True)
                v = tds[1].get_text(strip=True)
                if k:
                    rows[k] = v
        if rows:
            rec["tables"][name] = rows

    return rec


# --------------------------------------------------------------------------
# config zip parsing
# --------------------------------------------------------------------------

def parse_config_zip(content: bytes) -> dict:
    """Return {convar: value} from the autoexec.cfg inside config.zip."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        name = next(n for n in z.namelist() if n.endswith(".cfg"))
        text = z.read(name).decode("utf-8", errors="replace")
    convars = {}
    for line in text.splitlines():
        line = line.strip()
        m = CONVAR_LINE_RE.match(line)
        if m and KEY_RE.match(m.group(1)):
            convars[m.group(1)] = m.group(2)
    return convars, text


# --------------------------------------------------------------------------
# scrape one player
# --------------------------------------------------------------------------

def scrape_player(entry: dict) -> dict:
    slug = entry["slug"]
    rec = dict(entry)

    pr = fetch(f"{BASE}/players/{slug}")
    if pr.status_code != 200:
        raise RuntimeError(f"profile HTTP {pr.status_code}")
    rec.update(parse_profile(pr.text, slug))

    # a missing or unreadable config fails the player, so main() keeps last
    # week's record instead of replacing it with an empty one
    cr = fetch(f"{BASE}/api/download/{slug}")
    if cr.status_code != 200:
        raise RuntimeError(f"config HTTP {cr.status_code}")
    try:
        convars, raw_cfg = parse_config_zip(cr.content)
    except Exception as e:
        raise RuntimeError(f"config unreadable: {e}") from e
    if not convars:
        raise RuntimeError("config has no convars")
    rec["convars"] = convars
    rec["raw_cfg"] = raw_cfg

    return rec


AVATAR_EXTS = ("webp", "png", "jpg")


def image_ext(b: bytes):
    """File extension matching the image bytes (settings.gg serves WebP), so
    the file is served with the right Content-Type. None if not an image."""
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    return None


def avatar_file(slug: str):
    for ext in AVATAR_EXTS:
        p = ROOT / "data" / "avatars" / f"{slug}.{ext}"
        if p.exists():
            return p
    return None


def update_avatar(rec: dict):
    """Download the player's avatar when there is none yet or settings.gg's URL for it changed. A
    failed download keeps the old file and URL, so the next run tries again."""
    slug, url = rec["slug"], rec.get("avatar_url")
    old_url = (previous_record(slug) or {}).get("avatar_url")
    existing = avatar_file(slug)
    if url and (not existing or url != old_url):
        try:
            ar = fetch(url)
            ext = image_ext(ar.content) if ar.status_code == 200 else None
            if not ext:
                raise ValueError("not an image")
            path = ROOT / "data" / "avatars" / f"{slug}.{ext}"
            path.write_bytes(ar.content)
            if existing and existing != path:
                existing.unlink()
            existing = path
        except Exception:
            if existing:
                rec["avatar_url"] = old_url
    if existing:
        rec["avatar"] = existing.relative_to(ROOT).as_posix()


def previous_record(slug: str):
    """Last committed record for a player, used when this run's scrape of
    them fails, so a transient error doesn't drop them from the site."""
    try:
        return json.loads((ROOT / "data" / "players" / f"{slug}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------
# what a full run checks and cleans up
# --------------------------------------------------------------------------

FIELDS = {
    "DPI": lambda r: r.get("tables", {}).get("Mouse", {}).get("DPI"),
    "sensitivity": lambda r: r.get("tables", {}).get("Mouse", {}).get("Mouse Sensitivity"),
    "resolution": lambda r: r.get("tables", {}).get("Video Settings", {}).get("Resolution"),
    "steamid64": lambda r: r.get("steamid64"),
    "crosshair convars": lambda r: any(k.startswith("cl_crosshair") for k in r.get("convars", {})),
}


def lost_fields(records: list) -> list:
    """The FIELDS that over 10% fewer players have than last run: settings.gg renamed or dropped
    something. Match-only players never had them."""
    before = [previous_record(f.stem) for f in (ROOT / "data" / "players").glob("*.json")]
    lost = []
    for name, has in FIELDS.items():
        was, now = (sum(bool(has(r)) for r in group if r and not r.get("match_only")) for group in (before, records))
        if now < was * 0.9:
            lost.append(f"{name}: {now} players, {was} last run")
    return lost


def remove_departed(keep: set):
    """Delete the page and files of every player whose slug isn't in `keep`."""
    patterns = ["p/*", "cfg/*.cfg", "cfg/raw/*.cfg", "data/players/*.json"]
    patterns += [f"data/avatars/*.{ext}" for ext in AVATAR_EXTS]
    gone = set()
    for path in [path for pattern in patterns for path in ROOT.glob(pattern)]:
        if path.stem not in keep:
            gone.add(path.stem)
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    if gone:
        print(f"      removed players no longer listed: {', '.join(sorted(gone))}")


# --------------------------------------------------------------------------
# newest match crosshair (procrosshairs.com)
# --------------------------------------------------------------------------

# Seconds in which match pages are requested. A normal run needs about 75 (one request per 0.12 s).
# A page asked for last can take 26 more (two tries of 10 s, pauses of 2 and 4 s): 2 minutes in all.
MATCH_BUDGET = 94
MATCH_CODE_RE = re.compile(r"CS[A-Za-z0-9-]+")


def astro_value(v):
    """Astro's serialized props: every value is [type, value], type 1 an array; [type] alone is undefined."""
    if len(v) == 1:
        return None
    kind, x = v
    if kind == 1:
        return [astro_value(i) for i in x]
    return {k: astro_value(i) for k, i in x.items()} if isinstance(x, dict) else x


def match_records(html: str) -> list:
    """The per-match crosshair records on a procrosshairs.com player page."""
    el = BeautifulSoup(html, "lxml").find(attrs={"component-export": "PlayerCrosshairs"})
    if el is None:
        raise ValueError("no PlayerCrosshairs element on the page")
    props = astro_value([0, json.loads(el["props"])])
    return [r for q in props["dehydratedState"]["queries"]
            for page in (q["state"]["data"] or {}).get("pages", []) for r in page["data"]]


def newest_match(records: list) -> dict:
    """The newest record as stored in data/players/<slug>.json. Raises when it isn't as expected."""
    if not records:
        raise ValueError("no match crosshairs listed")
    r = max(records, key=lambda r: int(r["created_at"]))
    if not MATCH_CODE_RE.fullmatch(r["crosshair_code"]):
        raise ValueError(f"not a crosshair code: {r['crosshair_code']!r}")
    when = datetime.fromtimestamp(int(r["created_at"]) / 1000, timezone.utc)
    return {
        "code": r["crosshair_code"],
        "time": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # a FACEIT match has no HLTV-style match id, only its own
        "match_id": r["match_id"] or f"faceit:{r['faceit_match_id']}",
    }


def add_match_crosshairs(results: list, workers: int):
    """Set match_crosshair on every record. A page that fails, changed or isn't reached in time
    keeps the last known one and is logged; it never fails the player."""
    deadline = time.monotonic() + MATCH_BUDGET

    def update(rec):
        try:
            if time.monotonic() >= deadline:
                raise RuntimeError("out of time")
            r = fetch(f"{MATCHES}/player/{rec['steamid64']}/{rec['slug']}", tries=2, timeout=10)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            rec["match_crosshair"] = newest_match(match_records(r.text))
        except Exception as e:
            last = (previous_record(rec["slug"]) or {}).get("match_crosshair")
            if last:
                rec["match_crosshair"] = last
            return f"{rec['slug']}: {type(e).__name__}: {e} ({'kept the last known' if last else 'none known'})"

    # random order, so when time runs out it isn't the same players every week
    with ThreadPoolExecutor(max_workers=workers) as ex:
        errors = [e for e in ex.map(update, random.sample(results, len(results))) if e]
    print(f"      match crosshairs: {len(results) - len(errors)} read, {len(errors)} failed")
    for e in errors[:20]:
        print(f"        {e}")


def round_edpi(dpi, sens) -> int:
    """DPI x sensitivity, rounded as app.js's Math.round does. Cutting it off instead shows
    400 x 2.3 (919.999... as a float) as 919."""
    return math.floor(float(dpi) * float(sens) + 0.5)


def edpi(rec: dict):
    mouse = rec.get("tables", {}).get("Mouse", {})
    dpi = mouse.get("DPI")
    sens = mouse.get("Mouse Sensitivity")
    try:
        return round_edpi(dpi, sens)
    except (TypeError, ValueError):
        return None


def res_label(rec: dict) -> str | None:
    v = rec.get("tables", {}).get("Video Settings", {}).get("Resolution")
    if v and "x" in v and v.split("x")[0].strip().isdigit():
        return v
    cv = rec.get("convars", {})
    w, h = cv.get("setting.defaultres"), cv.get("setting.defaultresheight")
    if w and h and str(w).strip().isdigit() and str(h).strip().isdigit():
        return f"{w}x{h}"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="scrape only first N players")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--delay", type=float, default=0.12, help="min seconds between requests")
    args = ap.parse_args()

    global limiter
    limiter = RateLimiter(args.delay)

    print("[1/3] fetching player index ...", flush=True)
    players = get_player_list()
    print(f"      {len(players)} players found", flush=True)
    if args.limit:
        players = players[: args.limit]
    else:
        # a markup change on settings.gg can silently return a fraction of
        # the list; refuse to overwrite the dataset with it
        # (MATCH_ONLY players are in the last count but never in the list)
        try:
            prev_count = json.loads((ROOT / "data" / "index.json").read_text())["meta"]["count"] - len(MATCH_ONLY)
        except (OSError, ValueError, KeyError):
            prev_count = 0
        if len(players) < prev_count * 0.9:
            print(f"      only {len(players)} players vs {prev_count} last run - aborting", flush=True)
            sys.exit(1)

    results, failures = {}, []
    done = 0
    print(f"[2/3] scraping {len(players)} profiles ({args.workers} workers) ...", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(scrape_player, p): p["slug"] for p in players}
        for fut in as_completed(futs):
            slug = futs[fut]
            try:
                results[slug] = fut.result()
            except Exception as e:
                failures.append((slug, str(e)))
                # a curated player's profile is stored under their slug here, not settings.gg's
                prev = previous_record(slug) or next(
                    (r for m in MATCH_ONLY if (r := previous_record(m["slug"])) and r.get("source_slug") == slug), None)
                if prev:
                    results[slug] = prev  # its cfg/raw/<slug>.cfg is left as-is
            done += 1
            if done % 25 == 0 or done == len(players):
                print(f"      {done}/{len(players)} done ({len(failures)} failed)", flush=True)

    # source order (settings.gg lists most recently updated first) - this is
    # the site's "Featured" sort; completion order is random
    fresh = set(results) - {slug for slug, _ in failures}
    results = [results[p["slug"]] for p in players if p["slug"] in results]
    if not args.limit and (lost := lost_fields(results)):
        print(f"      fields went missing - aborting: {'; '.join(lost)}")
        sys.exit(1)

    slugs = {p["slug"] for p in players}
    updated = [r for r in results if r["slug"] in fresh]
    # a curated player settings.gg lists under another slug keeps the page they have here
    for m in MATCH_ONLY:
        for rec in results:
            if rec.get("steamid64") == m["steamid64"] and rec["slug"] != m["slug"] and m["slug"] not in slugs:
                rec.update(slug=m["slug"], source_slug=rec["slug"])
    listed = slugs | {r.get("steamid64") for r in results}
    results += [{**p, "match_only": True} for p in MATCH_ONLY if not {p["slug"], p["steamid64"]} & listed]
    add_match_crosshairs(results, args.workers)
    # without a match crosshair there is nothing to show for a match-only player
    results = [r for r in results if r.get("match_crosshair") or not r.get("match_only")]

    (ROOT / "data" / "players").mkdir(parents=True, exist_ok=True)
    (ROOT / "cfg" / "raw").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "avatars").mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(update_avatar, updated))

    index = []
    for rec in results:
        slug = rec["slug"]
        cv = rec.get("convars") or {}
        index.append(
            {
                "slug": slug,
                "nick": rec.get("nick") or slug,
                "real_name": rec.get("real_name"),
                "crosshair_code": rec.get("crosshair_code"),
                "dpi": (rec.get("tables", {}).get("Mouse", {}).get("DPI")),
                "sens": (rec.get("tables", {}).get("Mouse", {}).get("Mouse Sensitivity")),
                "edpi": edpi(rec),
                "res": res_label(rec),
                "avatar": rec.get("avatar"),
            }
        )
        slim = {k: v for k, v in rec.items() if k != "raw_cfg"}
        (ROOT / "data" / "players" / f"{slug}.json").write_text(
            json.dumps(slim, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if rec.get("raw_cfg"):
            (ROOT / "cfg" / "raw" / f"{slug}.cfg").write_text(rec["raw_cfg"], encoding="utf-8")

    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta = {"generated": stamp, "date": stamp[:10], "source": "https://settings.gg/players", "count": len(results)}
    (ROOT / "data" / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (ROOT / "data" / "index.json").write_text(
        json.dumps({"meta": meta, "players": index}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"[3/3] wrote {len(results)} players -> data/, cfg/raw/", flush=True)
    # by the fetched list, not the results: a failed profile deletes nobody
    if not args.limit:
        remove_departed({p["slug"] for p in players} | {m["slug"] for m in MATCH_ONLY})
    if failures:
        print(f"      failures ({len(failures)}):", flush=True)
        for slug, err in failures[:20]:
            print(f"        {slug}: {err}", flush=True)
        sys.exit(1 if len(failures) > len(players) // 4 else 0)


if __name__ == "__main__":
    main()