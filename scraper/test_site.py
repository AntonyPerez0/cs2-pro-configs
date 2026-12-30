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
from sitegen import (CS2_CONVARS, LINE_LIMIT, adaptation_notes, chunk, console_line, console_parts,  # noqa: E402
                     crosshair_section_html, full_commands, full_config_html, hltv_sections_html, json_script,
                     category_sections_html, classic_page, crosshair_sources, index_page, launch_filter, launch_section_html, load_labels, player_cfg, player_page, ranked_slug, res_key, safe_value, section_commands, with_label, with_photo, xhair_chunks)
import scrape  # noqa: E402
from scrape import KEY_RE, demojibake, image_ext  # noqa: E402

FAILS = []
N = 0


def check(name, got, want):
    global N
    N += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


# crosshair cvars of the current game (build 2000922, unchanged through 2000955);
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

# ---- the convar list is as new as the texts say, and its crosshair convars are still the converter's ----
dump = json.loads((HERE / "cs2_convars.json").read_text())
named = [int(b) for b in re.findall(r"\b2000\d{3}\b", (ROOT / "README.md").read_text(encoding="utf-8"))]
check(f"cs2_convars.json (build {dump['build']}) is not older than the newest build README names ({max(named)})",
      int(dump["build"]) >= max(named), True)
# [min, max] in build 2000922, the converter's. If a new dump differs, the "unchanged through" texts are wrong.
RGBA, ANY = [0, 255], [None, None]
check("crosshair convars have the ranges of the converter's build",
      {n: CS2_CONVARS.get(n) for n in CURRENT_XHAIR}, {
          "cl_crosshairstyle": [0, 9], "cl_crosshair_length": [0, 255], "cl_crosshair_thickness": [0, 32],
          "cl_crosshair_gap": [-3840, 3840], "cl_crosshairdot": ANY, "cl_crosshair_t": ANY,
          "cl_crosshair_drawoutline": [0, 2], "cl_crosshair_recoil": ANY,
          **{f"cl_crosshair{part}_{c}": RGBA for part in ("outline", "color") for c in "rgba"},
          "cl_crosshair_dynamic_splitdist": [0, 127], "cl_crosshair_dynamic_splitalpha_innermod": [0, 1],
          "cl_crosshair_dynamic_splitalpha_outermod": [0.3, 1], "cl_crosshair_dynamic_maxdist_splitratio": [0, 1],
          "cl_crosshair_dynamic_spread_limit": [0, 255], "cl_crosshair_sniper_width": ANY,
          "cl_ironsight_usecrosshaircolor": ANY, "cl_ironsight_dot_scale": [0.1, 2],
          "cl_crosshair_screen_height": [240, None]})
check("converted pages name the converter's build and the convar list's",
      [s for s in converted if f"CS2 build {xh['reference']['build']}, crosshair settings unchanged through {dump['build']})"
       not in (ROOT / "p" / s / "index.html").read_text(encoding="utf-8")][:5], [])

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

# ---- conversion notes are plain: no converter jargon, no sentence that stands in for every warning ----
shown = [(s, w["text"]) for g in (P, xh["classic"]) for s, p in g.items() for w in p.get("warnings", [])]
check("there are conversion notes to check", len(shown) > 0, True)
check("no conversion note is generic or shows converter jargon",
      [f"{s}: {t}" for s, t in shown if any(bad in t for bad in (
          "may not look exactly like the old crosshair", "aiming-shape", "issue #11", "search window"))][:5], [])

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
        if len(console_line(part)) > LINE_LIMIT:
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
    for value in re.findall(r'data-copy(?:-\d+)?="([^"]*)"', page):
        if len(html.unescape(value)) > LINE_LIMIT:
            page_bad.append(slug)
    cfg = (ROOT / "cfg" / f"{slug}.cfg").read_text(encoding="utf-8")
    if ([l for l in cfg.splitlines() if l and not l.startswith("//")] != full_commands(rec, P[slug])
            or f"exec {slug}" not in cfg):
        cfg_bad.append(slug)
check("every copy button on every page fits one console line", sorted(set(page_bad))[:5], [])
check("downloadable .cfg is the converted config and names its exec command", cfg_bad[:5], [])

def sample_slug(players):
    """A player whose crosshair section can be built: not everybody has a crosshair."""
    return next(s for s, p in players.items() if p.get("native"))


check("the sample player has a crosshair, even when the first one has none",
      sample_slug({"none": {"kind": "none"}, "has": {"native": True}}), "has")

# a crosshair longer than one console line gets one copy button per piece
some = sample_slug({s: P[s] for s in records})
long_xp = {**P[some], "shareCode": None, "kind": "converted", "commands": [f"cl_crosshair_dynamic_splitdist {i:020d}" for i in range(20)]}
section = crosshair_section_html(records[some], long_xp, xh["reference"])
copies = [html.unescape(v) for v in re.findall(r'data-copy(?:-\d+)?="([^"]*)"', section)]
check("long crosshair split into copy pieces that fit",
      (len(copies) > 1, all(len(c) <= LINE_LIMIT for c in copies), ";".join(copies) == ";".join(long_xp["commands"])),
      (True, True, True))

# ---- a new-format crosshair is one paste ----
# as long as the longest seen (style 7, outline on, three-digit colour and opacity values): too long with "; ", fits with ";"
WIDE = {"style": 7, "_length": 10, "_thickness": 10, "_gap": -10, "dot": 1, "_t": 0, "_drawoutline": 2,
        "outline_r": 0, "outline_g": 0, "outline_b": 0, "outline_a": 255, "_recoil": 1, **{f"color_{c}": 255 for c in "rgba"},
        "_dynamic_spread_limit": 255, "_screen_height": 1080}
wide = [f"cl_crosshair{k} {v}" for k, v in WIDE.items()] + ["cl_ironsight_usecrosshaircolor 0", "cl_ironsight_dot_scale 1.5"]
section = crosshair_section_html(records[some], {**P[some], "shareCode": None, "kind": "copied", "commands": wide, "warnings": [], "preview": None},
                                 xh["reference"])
check("a long new-format crosshair is one copy button",
      (len("; ".join(wide)) > LINE_LIMIT, re.findall(r'data-copy="([^"]*)"', section), ">Copy commands</span>" in section),
      (True, [";".join(wide)], True))
STYLE_ONLY = {"splitdist": "2", "splitalpha_innermod": "2", "splitalpha_outermod": "2",
              "maxdist_splitratio": "29", "spread_limit": "017"}
check("no paste holds a setting CS2 hides for its style",
      [f"{s}: {c}" for g in (P, xh.get("classic", {})) for s, p in g.items() for c in p.get("commands", [])
       for name, styles in STYLE_ONLY.items()
       if c.startswith(f"cl_crosshair_dynamic_{name} ") and dict(x.split(" ") for x in p["commands"])["cl_crosshairstyle"] not in styles][:5], [])

# ---- "Copy share code": only the "CS" code of the crosshair the page shows ----
def share_buttons(page):
    return re.findall(r'data-copy="([^"]*)"[^>]*>(?:(?!</button>).)*<span class="copy-t">Copy share code</span>', page)


MADE_CODE = "CS" + "aB3" * 14 + "xY"
made = {"slug": "made", "nick": "Made", "crosshair_code": MADE_CODE, "convars": {}, "tables": {}}
listed_xp = {"kind": "copied", "height": 1080, "heightSource": "config", "commands": ["cl_crosshairstyle 4"],
             "native": {"length": 2, "thickness": 1, "gap": 0}}
check("a listed crosshair with its own code has one share code button",
      share_buttons(player_page(made, {**listed_xp, "shareCode": MADE_CODE}, xh["reference"])), [MADE_CODE])
# crosshair.mjs leaves shareCode out for a code that differs from the listed crosshair or doesn't decode
check("...and none when crosshair.mjs didn't accept the code, whatever the record holds",
      share_buttons(player_page(made, listed_xp, xh["reference"])), [])

bad_share = []
for slug, rec in records.items():
    found = share_buttons((ROOT / "p" / slug / "index.html").read_text(encoding="utf-8"))
    if P[slug]["kind"] == "match":
        code = rec["match_crosshair"]["code"]
        ok = found == ([] if code.startswith("CSGO-") else [code])
    elif P[slug]["kind"] == "copied":  # a listing without a code is fine
        ok = found in ([], [rec.get("crosshair_code")])
    else:
        ok = not found
    if not ok:
        bad_share.append(f"{slug}: {found}")
check("share code buttons hold the code of the crosshair shown", bad_share[:5], [])

# ---- viewmodel_presetpos can't reset the viewmodel just pasted ----
full_vm = {"viewmodel_fov": "68", "viewmodel_offset_x": "2.5", "viewmodel_offset_y": "0", "viewmodel_offset_z": "-1.5"}
vm = {"convars": {**full_vm, "viewmodel_presetpos": "1"}}
check("presetpos is left out, with a note, when the FOV and offsets are set",
      ([c.split()[0] for c in section_commands(vm)["viewmodel"]], [n for n in adaptation_notes(vm) if "presetpos" in n]),
      (list(full_vm), ["viewmodel_presetpos left out: the FOV and offsets already set the viewmodel"]))
partial = {"viewmodel_fov": "68", "viewmodel_presetpos": "2"}
check("without the full set presetpos comes first",
      section_commands({"convars": partial})["viewmodel"], ["viewmodel_presetpos 2", "viewmodel_fov 68"])
check("...and only as preset 1 or 2",
      [(section_commands({"convars": {"viewmodel_presetpos": v}})["viewmodel"], len(adaptation_notes({"convars": {"viewmodel_presetpos": v}})))
       for v in ("3", "0", "1")], [([], 1), ([], 1), (["viewmodel_presetpos 1"], 0)])
late_preset = []
for f in list((ROOT / "cfg").rglob("*.cfg")) + list(ROOT.glob("p/*/index.html")) + list(ROOT.glob("classic/*/*/index.html")):
    if f.parent.name == "raw":  # the original files, not for pasting
        continue
    text = f.read_text(encoding="utf-8")
    lines = ([";".join(text.splitlines())] if f.suffix == ".cfg"
             else [html.unescape(v) for v in re.findall(r'data-copy="([^"]*)"', text)])
    late_preset += [str(f.relative_to(ROOT)) for line in lines if re.search(r"viewmodel_(?!presetpos).*;viewmodel_presetpos ", line)]
check("no paste or .cfg sets presetpos after another viewmodel setting", late_preset[:5], [])

# ---- launch options: nothing harmful or personal is copied ----
check("launch filter drops harmful and personal options with their arguments",
      launch_filter("-novid -insecure -untrusted -allow_third_party_softwares -netconport 19841 -language german "
                    "+exec autoexec.cfg -exec prac +autoexec +autoexec.cfg +clientport 27022 -freq 240hz -refresh 360 "
                    "+mat_queue_mode -1 +fps_max 0 -tickrate 128"),
      (["-novid", "+fps_max 0", "-tickrate 128"],
       ["-insecure", "-untrusted", "-allow_third_party_softwares", "-netconport 19841", "-language german",
        "+exec autoexec.cfg", "-exec prac", "+autoexec", "+autoexec.cfg", "+clientport 27022", "-freq 240hz",
        "-refresh 360", "+mat_queue_mode -1"]))
check("launch filter tolerates malformed lines",
      launch_filter('novid + rate 786432 -refresh -nojoy 1 -console – high -INSECURE; -freq 540-novid +fps_max "400";'),
      (["-nojoy 1", "-console", '+fps_max "400"'], ["novid", "+ rate 786432", "-refresh", "–", "high", "-INSECURE", "-freq 540-novid"]))
section = launch_section_html("-novid -allow_third_party_software -insecure", "Made")
check("launch section: the original as text, the safe part to copy, what is left out and why",
      (re.findall(r'data-copy="([^"]*)"', section), "<pre>-novid -allow_third_party_software -insecure</pre>" in section,
       "Left out of the copy: -allow_third_party_software, -insecure." in section,
       "turns Trusted mode off, which can affect your trust score" in section), (["-novid"], True, True, True))
section = launch_section_html("-freq 240 +exec autoexec", "Made")
check("launch section: no button when nothing is left", ("data-copy" in section, "Nothing here to copy" in section), (False, True))
NEVER = re.compile(r"(^| )([-+](insecure|untrusted|allow_third_party_software|netconport|language|exec|autoexec|clientport|freq|refresh))", re.I)
bad_launch, dead = [], []
for f in ROOT.rglob("index.html"):
    if "node_modules" in f.parts:
        continue
    text = f.read_text(encoding="utf-8")
    part = re.search(r'<h2 id="launch-title">Launch options.*?</section>', text, re.S)
    bad_launch += [str(f.relative_to(ROOT)) for v in re.findall(r'data-copy="([^"]*)"', part.group(0) if part else "")
                   if NEVER.search(html.unescape(v))]
    if 'data-copy=""' in text or re.search(r"<pre>\s*</pre>", text):
        dead.append(str(f.relative_to(ROOT)))
check("no page copies a harmful or personal launch option", bad_launch[:5], [])
check("no page has an empty copy button or command box", dead[:5], [])

# ---- a crosshair that can't be converted leaves no empty part ----
check("no commands, no crosshair line", xhair_chunks([]), [])
blocked_rec = {"slug": "x", "convars": {"sensitivity": "2"}}
one = console_parts(blocked_rec, {"kind": "blocked"})
section = full_config_html(one, "/cfg/x.cfg", "x")
check("one part left: counted and worded as one",
      (len(one), "1 part<" in section, ">Copy config</span>" in section, "part 1" in section.lower().replace("1 part<", ""), "next part" in section),
      (1, True, True, False, False))
check("no parts, no full config section", full_config_html([], "/cfg/x.cfg", "x"), "")

check("names are not mis-decoded UTF-8 (\"NovÃ½\")",
      [p["slug"] for p in index["players"] for k in ("nick", "real_name") if p.get(k) and demojibake(p[k]) != p[k]][:5], [])
check("demojibake keeps real Latin-1 text", [demojibake("Tim Ångström"), demojibake("NovÃ½")], ["Tim Ångström", "Nový"])

def note_spare_photos(free_photos, players):
    """settings.gg can add an avatar for a pro with a free photo, any week. Their own avatar is
    shown then (with_photo), so the spare photo is only worth a note."""
    for p in players:
        if p["slug"] in free_photos and p.get("avatar"):
            print(f"note: {p['slug']} has a settings.gg avatar now; their data/photos.json entry is unused")


fails, out = len(FAILS), io.StringIO()
with contextlib.redirect_stdout(out):
    note_spare_photos({"a": {}, "b": {}}, [{"slug": "a", "avatar": "data/avatars/a.webp"}, {"slug": "b", "avatar": None}])
check("a settings.gg avatar for a pro with a free photo is a note, and theirs is shown",
      (len(FAILS) - fails, "note: a has" in out.getvalue(), "note: b" in out.getvalue(),
       with_photo({"slug": "a", "avatar": "own"}, {"a": {"src": "data/avatars/sized.json"}})["avatar"]),
      (0, True, False, "own"))

# ---- classic section (20 players for each of 2011-2015 and lineups), when present ----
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
            check(f"classic {y['year']}: ranks 1..20", ranks, list(range(1, 21)))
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
            for value in re.findall(r'data-copy(?:-\d+)?="([^"]*)"', page_html):
                if len(html.unescape(value)) > LINE_LIMIT:
                    bad_copy.append(key)
            rec = classic_rec(y, p, by_slug)
            cfg = (ROOT / "cfg" / "classic" / f"{rec['slug']}.cfg").read_text(encoding="utf-8")
            if cfg != classic_cfg(rec, XC[key], y, p):
                bad_cfg.append(key)
    check("classic: every config converted, dated, sourced and paged", missing[:5], [])
    # /classic/ shows a card for everyone: linked to the page when there is a config, and saying so when there is none
    index_html = (ROOT / "classic" / "index.html").read_text(encoding="utf-8")
    bad_card = []
    for y in classic["years"]:
        section = index_html.split(f'id="y{gkey(y)}"')[1].split("</section>")[0]
        cards = re.findall(r'<li>(?:<a|<div) class="card".*?</li>', section, re.S)
        if len(cards) != len(y["players"]):
            bad_card.append(f"{gkey(y)}: {len(cards)} cards")
        for p, card in zip(sorted(y["players"], key=lambda p: p.get("rank", 0)), cards):
            shown = f'href="/classic/{classic_key(y, p)}/"' if p.get("config") else "No CS:GO config documented"
            if f">{html.escape(p['nick'])}</span>" not in card or shown not in card:
                bad_card.append(classic_key(y, p))
    check("classic: a card for every player, linked when there is a config", bad_card[:5], [])
    teaser = (ROOT / "index.html").read_text(encoding="utf-8").split('class="teaser browse"')[1].split("</section>")[0]
    check("classic: the texts say 20 players a year, not 10",
          [("20 top players" in t, bool(re.search(r"top 10", t, re.I))) for t in (index_html.split("<main")[1].split('<section class="year-sec"')[0], teaser)],
          [(True, False)] * 2)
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
    note_spare_photos(free_photos, index["players"])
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

# ---- eDPI is rounded as app.js rounds it, everywhere it is calculated or stored ----
check("eDPI: rounded to the nearest, halves up, not cut off",
      [scrape.round_edpi("400", "2.3"), scrape.round_edpi(400, "2.29"), scrape.round_edpi("5", "0.5")], [920, 916, 3])
made = {"slug": "made", "nick": "Made", "tables": {"Mouse": {"DPI": "400", "Mouse Sensitivity": "2.3"}},
        "convars": {"sensitivity": "2.3", "m_yaw": "0.0165"}}
check("eDPI: the scraper stores it rounded, and nothing without a DPI", [scrape.edpi(made), scrape.edpi({})], [920, None])
check("eDPI: stored for every player within 0.5 of DPI x sensitivity",
      [p["slug"] for p in index["players"] if p["edpi"] is not None
       and abs(p["edpi"] - float(p["dpi"]) * float(p["sens"])) > 0.5][:5], [])
made_classic = {"id": "made", "nick": "Made", "rank": 1, "config": {"mouse": {"DPI": "400"}}}
pages = {"mouse note": category_sections_html(made),
         "player page": player_page(made, {}, xh["reference"]),
         "classic page": classic_page({"year": 2011, "short": "HLTV 2011", "ranking": "HLTV", "players": [made_classic]},
                                      made_classic, made, {}, xh["reference"], {})}
check("eDPI: pages show it rounded", [k for k, v in pages.items() if "920" not in v or "919" in v], [])
check("the DPI matcher is told the pro's m_yaw",
      [json.loads(re.search(r'id="player-data">(.*?)</script>', pages[k], re.S).group(1))["m_yaw"]
       for k in ("player page", "classic page")], ["0.0165"] * 2)

# ---- visitors are told how to turn on the console: once, before anything they can paste ----
def console_hints(text):
    """How often the text names the setting, and whether it gives the whole path and the key."""
    plain = " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())
    return (plain.count("Developer Console"),
            "off by default: turn it on in Settings → Game → Enable Developer Console → Yes" in plain,
            "key below Esc" in plain)


no_hint = []
for f in [*(ROOT / "p").glob("*/index.html"), *(ROOT / "classic").glob("*/*/index.html")]:
    page = f.read_text(encoding="utf-8")
    # in the summary at the top, with the first copy button
    top = page.partition('<section class="get"')[2].partition("</section>")[0]
    if console_hints(page) != (1, True, True) or console_hints(top) != (1, True, True):
        no_hint.append(str(f.parent.relative_to(ROOT)))
check("every player and classic page says how to turn on the console, once, by the first copy button",
      sorted(no_hint)[:5], [])
home_page = (ROOT / "index.html").read_text(encoding="utf-8")
home_steps = home_page.partition('<ol class="steps">')[2].partition("</ol>")[0]
check("home steps say how to turn on the console, once", (console_hints(home_page), console_hints(home_steps)),
      ((1, True, True),) * 2)
check("README says how to turn on the console, once",
      console_hints((ROOT / "README.md").read_text(encoding="utf-8")), (1, True, True))
longest = max(len("; ".join(full_commands(rec, P[slug]))) for slug, rec in records.items())
stated = [int(n.replace(",", "")) for n in re.findall(r"up to (?:about )?([\d,]+) characters",
                                                      (ROOT / "README.md").read_text(encoding="utf-8"))]
check(f"README ('Why parts') gives the longest full config's length, now {longest}, within 50 (it says {stated})",
      [abs(n - longest) <= 50 for n in stated], [True])

# only a crosshair that doesn't fit one paste is offered in two, and every one that doesn't is
wrong = []
for slug in records:
    page = (ROOT / "p" / slug / "index.html").read_text(encoding="utf-8")
    top = page.partition('<section class="get"')[2].partition("</section>")[0]
    two = len(xhair_chunks(P[slug].get("commands") or [])) > 1
    if (("Too long for one paste" in top, '<span class="copy-n">1 of 2</span>' in top) != (two, two)):
        wrong.append(slug)
check("a page says its crosshair needs two pastes only when it does", wrong[:5], [])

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
def zipped(cfg):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("autoexec.cfg", cfg)
    return b.getvalue()


cfg_zip = io.BytesIO(zipped('"sensitivity" "1.5"\n'))


class Reply:
    headers = {"content-type": "text/html; charset=utf-8"}

    def __init__(self, text="", status=200, content=b""):
        self.text, self.status_code, self.content = text, status, content


def run_scraper(pages, last, budget=60, settings_down=(), match_only=(), prev_count=None, files=None,
                args=(), profiles=None, configs=None, avatars=None, left=None):
    """scrape.py's main() for the players in `pages` (their procrosshairs.com reply or exception), with
    `last` as last week's match crosshairs, `match_only` as MATCH_ONLY and `prev_count` as last week's
    player count. settings.gg lists every page whose slug isn't a match-only one's. `files` (path: text or
    bytes) exist before the run, and `left` (a dict) gets every file there afterwards. `profiles` and
    `configs` replace a player's profile HTML and autoexec.cfg, `avatars` maps a slug to (avatar URL, image
    bytes, or None when the download fails). Returns (written records, output, match page requests,
    settings.gg requests)."""
    profiles, configs, avatars = profiles or {}, configs or {}, avatars or {}
    asked, settings_asked = [], []
    unlisted = {p["slug"] for p in match_only}

    class Session:
        def get(self, url, timeout):
            path = url.split("/", 3)[3]
            if url.startswith("https://procrosshairs.com/"):
                asked.append((path, timeout))
                reply = pages[path.split("/")[2]]
                if isinstance(reply, Exception):
                    raise reply
                return reply
            if url.startswith("https://img.test/"):
                image = next(b for u, b in avatars.values() if u == url)
                return Reply(status=404) if image is None else Reply(content=image)
            slug = path.split("/")[-1]
            settings_asked.append((path, timeout))
            if path == "players":
                return Reply("".join(
                    f'<a href="/players/{s}"><h2>{s}</h2>' + (f'<img src="{avatars[s][0]}">' if s in avatars else "") + "</a>"
                    for s in pages if s not in unlisted))
            if slug in settings_down:
                return Reply(status=500)
            if path.startswith("api/download/"):
                return Reply(content=zipped(configs[slug]) if slug in configs else cfg_zip.getvalue())
            if slug in profiles:
                return Reply(profiles[slug])
            return Reply(f'<h1>{slug}</h1><a href="https://procrosshairs.com/player/76{list(pages).index(slug)}/{slug}">x</a>')

    class Clock:
        """time without waiting: sleeping moves the clock, like a request does."""
        now = 1000.0
        strftime, gmtime = scrape.time.strftime, scrape.time.gmtime

        def monotonic(self):
            return self.now

        def sleep(self, s):
            self.now += s

    saved = {k: getattr(scrape, k) for k in ("ROOT", "get_session", "time", "limiter", "MATCH_BUDGET", "MATCH_ONLY")}
    argv, out = sys.argv, io.StringIO()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "data" / "players").mkdir(parents=True)
        for path, content in (files or {}).items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(content if isinstance(content, bytes) else content.encode())
        for slug, m in last.items():
            (root / "data" / "players" / f"{slug}.json").write_text(json.dumps(
                {"slug": slug, "nick": "last week", "steamid64": f"76{list(pages).index(slug)}", "convars": {}, "match_crosshair": m}))
        if prev_count is not None:
            (root / "data" / "index.json").write_text(json.dumps({"meta": {"count": prev_count}}))
        try:
            scrape.MATCH_ONLY = list(match_only)
            scrape.ROOT, scrape.get_session, scrape.time, scrape.MATCH_BUDGET = root, Session, Clock(), budget
            sys.argv = ["scrape.py", "--workers", "1", *args]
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
        if left is not None:
            left.update({f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob("*") if f.is_file()})
        written = {f.stem: json.loads(f.read_text()) for f in (root / "data" / "players").glob("*.json")}
        if "exit" not in out.getvalue():
            index = json.loads((root / "data" / "index.json").read_text())
            check("scraper: the index and the count have the same players", index["meta"]["count"], len(index["players"]))
            check("scraper: meta has the day it ran", index["meta"].get("date"), index["meta"]["generated"].split("T")[0])
            check("scraper: data/meta.json is the index's", json.loads((root / "data" / "meta.json").read_text()), index["meta"])
            written = {p["slug"]: written[p["slug"]] for p in index["players"]}  # in the index's order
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

# ---- scraper: the share code settings.gg lists ----
MADE_CODE = "CS" + "aB3" * 14 + "xY"
for what, text, want in (
        ("a new-format code", f"<p>{MADE_CODE}</p>", MADE_CODE),
        ("a quoted one", f'<a data-code="{MADE_CODE}">x</a>', MADE_CODE),
        ("an interim or old CSGO- code", f"<p>{OLD_CODE}</p>", None),
        ("43 characters after CS", f"<p>{MADE_CODE[:-1]}</p>", None),
        ("45 characters after CS", f"<p>{MADE_CODE}z</p>", None),
        *((f"a code inside a longer token ({c!r} before)", f"<p>{c}{MADE_CODE}</p>", None) for c in "a_-"),
        *((f"a code inside a longer token ({c!r} after)", f"<p>{MADE_CODE}{c}</p>", None) for c in "_-"),
        ("no code", "<p>-</p>", None)):
    check(f"scraper: the crosshair code from a profile with {what}",
          scrape.parse_profile(f"<h1>x</h1>{text}", "x")["crosshair_code"], want)

# ---- players settings.gg has no profile for (MATCH_ONLY) ----
NIKO = {"slug": "niko", "nick": "NiKo", "real_name": "Nikola Kovač", "steamid64": "76561198041683378"}
check("scraper: NiKo is on the curated list", NIKO in scrape.MATCH_ONLY, True)
written, out, asked, settings_asked = run_scraper({"niko": good, "good": good}, {}, match_only=[NIKO])
check("scraper: a match-only player gets the match crosshair and no invented settings, after settings.gg's players",
      (list(written), written["niko"]), (["good", "niko"], {**NIKO, "match_only": True, "match_crosshair": NEWEST}))
check("scraper: ...is asked for by steamid64, and never from settings.gg",
      (("player/76561198041683378/niko", 10) in asked, [a for a in settings_asked if "niko" in a[0]]), (True, []))
written, out, *_ = run_scraper({"niko": broken["down"], "good": good}, {}, match_only=[NIKO])
check("scraper: a match-only player without any match crosshair is left out", (list(written), "exit" in out), (["good"], False))
check("scraper: a match-only player keeps the last known match crosshair",
      run_scraper({"niko": broken["down"], "good": good}, {"niko": LAST}, match_only=[NIKO])[0]["niko"]["match_crosshair"], LAST)
# listed by settings.gg after all: under another slug (the fake profile's steamid64 is 760), or the same one
check("scraper: settings.gg's profile wins over the curated entry, by steamid64",
      list(run_scraper({"kovac": good, "niko": good}, {}, match_only=[{**NIKO, "steamid64": "760"}])[0]), ["niko"])
real_list = scrape.get_player_list
try:
    scrape.get_player_list = lambda: [{"slug": "niko", "nick": "NiKo", "avatar_url": None}]
    written = run_scraper({"niko": good}, {}, match_only=[NIKO])[0]
    unread = run_scraper({"niko": good}, {}, settings_down=("niko",), match_only=[NIKO])[0]
finally:
    scrape.get_player_list = real_list
check("scraper: ...and by slug", (list(written), written["niko"].get("match_only"), written["niko"]["convars"]),
      (["niko"], None, {"sensitivity": "1.5"}))
check("scraper: ...even when that profile can't be read: he isn't published as match-only", unread, {})
# last week 11 players, 10 of them from settings.gg: 9 is 90% of those, 8 isn't
for listed, stops in ((9, False), (8, True)):
    out = run_scraper({**{f"p{i}": good for i in range(listed)}, "niko": good}, {}, match_only=[NIKO], prev_count=11)[1]
    check(f"scraper: {listed} players listed after 10 last run {'stops' if stops else 'goes on'}",
          ("aborting" in out, "exit 1" in out), (stops, stops))

# ---- a full run deletes the files of players settings.gg no longer lists ----
def player_files(slug):
    return [f"p/{slug}/index.html", f"cfg/{slug}.cfg", f"cfg/raw/{slug}.cfg", f"data/players/{slug}.json",
            f"data/avatars/{slug}.webp", f"data/avatars/{slug}.png", f"data/avatars/{slug}.jpg"]


KEPT = ["data/avatars/free/left.webp", "data/avatars/classic/left.webp", "data/avatars/sized.json", "cfg/classic/left.cfg"]
there = {f: "{}" for s in ("left", "stays", "down", "niko") for f in player_files(s)} | dict.fromkeys(KEPT, "{}")
pages = {"stays": good, "down": good}
left = {}
out = run_scraper(pages, {}, files=there, left=left, settings_down=("down",), match_only=[NIKO])[1]
check("scraper: a player who left loses every file, and is named in the log",
      ([f for f in player_files("left") if f in left], "removed players no longer listed: left\n" in out), ([], True))
check("scraper: ...a failed profile, a curated player and the free and classic photos are kept",
      [f for f in [*player_files("down"), *player_files("niko"), *KEPT] if f not in left], [])
left = {}
run_scraper(pages, {}, files=there, left=left, args=("--limit", "1"))
check("scraper: --limit deletes nothing", [f for f in there if f not in left], [])
left = {}
out = run_scraper({"stays": good}, {}, files=there, left=left, prev_count=10)[1]
check("scraper: a run that stops deletes nothing", ("exit 1" in out, [f for f in there if f not in left]), (True, []))

# ---- a curated player settings.gg lists under another slug keeps their page ----
CURATED = {**NIKO, "steamid64": "760"}  # the fake profile's
left = {}
written = run_scraper({"kovac": good, "niko": good}, {}, match_only=[CURATED], left=left,
                      files={f: "{}" for f in player_files("niko")})[0]
check("scraper: ...with settings.gg's settings, remembering its slug there",
      (written["niko"]["source_slug"], written["niko"]["convars"], "cfg/raw/niko.cfg" in left, "p/niko/index.html" in left),
      ("kovac", {"sensitivity": "1.5"}, True, True))
others = [f"o{i}" for i in range(8)]
again = run_scraper({"kovac": good, "niko": good, **dict.fromkeys(others, good)}, {}, match_only=[CURATED],
                    settings_down=("kovac",), files={"data/players/niko.json": json.dumps(written["niko"])})[0]
check("scraper: ...and keeps them when that profile can't be read",
      (list(again), again["niko"].get("source_slug"), again["niko"].get("convars")),
      (["niko", *others], "kovac", {"sensitivity": "1.5"}))
slug = next(s for s, r in records.items() if not r.get("match_only"))
page = player_page({**records[slug], "source_slug": "other-slug"}, P[slug], xh["reference"])
check("...and their page links to their settings.gg profile", 'href="https://settings.gg/players/other-slug"' in page, True)


# ---- a field that goes missing stops the run before anything is written ----
def profile(i, without=None):
    tables = "".join(
        f"<table><caption>{caption}</caption>"
        + "".join(f"<tr><td>{'Renamed' if without == k else k}</td><td>{v}</td></tr>" for k, v in rows.items()) + "</table>"
        for caption, rows in (("Mouse", {"DPI": "400", "Mouse Sensitivity": "2"}), ("Video Settings", {"Resolution": "1280x960"})))
    steam = "" if without == "steamid64" else f'<a href="https://procrosshairs.com/player/76{i}/x">x</a>'
    return f"<h1>p{i}</h1>{steam}{tables}"


ten = {f"p{i}": good for i in range(10)}
XHAIR_CFG = '"cl_crosshairsize" "2"\n'
full = run_scraper(ten, {}, profiles={f"p{i}": profile(i) for i in range(10)}, configs=dict.fromkeys(ten, XHAIR_CFG))[0]
previous = {f"data/players/{s}.json": json.dumps(r) for s, r in full.items()}
# a curated player has none of these fields and doesn't count
previous["data/players/niko.json"] = json.dumps({**NIKO, "match_only": True})


def run_without(field, n, **kw):
    left = {}
    out = run_scraper(ten, {}, files=previous, left=left, match_only=[NIKO],
                      profiles={f"p{i}": profile(i, field if i < n else None) for i in range(10)},
                      configs={f"p{i}": '"sensitivity" "1"\n' if field == "crosshair" and i < n else XHAIR_CFG
                               for i in range(10)}, **kw)[1]
    return out, all(left.get(f) == v.encode() for f, v in previous.items()) and "data/index.json" not in left


for field, name in (("DPI", "DPI"), ("Mouse Sensitivity", "sensitivity"), ("Resolution", "resolution"),
                    ("steamid64", "steamid64"), ("crosshair", "crosshair convars")):
    out, untouched = run_without(field, 2)
    check(f"scraper: {name} missing for 2 of 10 players stops the run, nothing written",
          (f"fields went missing - aborting: {name}: 8 players, 10 last run\n" in out, "exit 1" in out, untouched),
          (True, True, True))
    check(f"scraper: {name} missing for 1 of 10 goes on", "exit" in run_without(field, 1)[0], False)
check("scraper: --limit compares no fields", "aborting" in run_without("DPI", 10, args=("--limit", "10"))[0], False)

written = run_scraper({"a": good, "b": good}, {"a": LAST}, configs={"a": "// empty\n", "b": "// empty\n"})[0]
check("scraper: a config without convars keeps last week's record, and adds no new player",
      (list(written), written["a"]["nick"]), (["a"], "last week"))

# ---- a changed avatar is downloaded again ----
WEBP, PNG = b"RIFF\x00\x00\x00\x00WEBPVP8 new", b"\x89PNG\r\n\x1a\nnew"
OLD_URL, NEW_URL = "https://img.test/old", "https://img.test/new"


def avatar_run(url, image, old_url=OLD_URL, listed=True):
    left = {}
    record = {"slug": "a", "nick": "a", "steamid64": "760", "convars": {}, "avatar_url": old_url}
    written = run_scraper({"a": good}, {}, left=left, avatars={"a": (url, image)} if listed else {},
                          files={"data/players/a.json": json.dumps(record), "data/avatars/a.webp": b"old"})[0]["a"]
    images = {f.rsplit("/", 1)[1]: b for f, b in left.items() if f.startswith("data/avatars/")}
    return images, written.get("avatar"), written["avatar_url"]


check("scraper: a new avatar URL replaces the file", avatar_run(NEW_URL, WEBP),
      ({"a.webp": WEBP}, "data/avatars/a.webp", NEW_URL))
check("scraper: ...and removes the old one when the type changed", avatar_run(NEW_URL, PNG),
      ({"a.png": PNG}, "data/avatars/a.png", NEW_URL))
for why, image in (("fails", None), ("isn't an image", b"<html>")):
    check(f"scraper: a download that {why} keeps the old file and URL", avatar_run(NEW_URL, image),
          ({"a.webp": b"old"}, "data/avatars/a.webp", OLD_URL))
check("scraper: the same URL isn't downloaded again", avatar_run(OLD_URL, WEBP)[0], {"a.webp": b"old"})
check("scraper: no URL keeps the file", avatar_run(None, None, listed=False),
      ({"a.webp": b"old"}, "data/avatars/a.webp", None))
left = {}
written = run_scraper({"a": good}, {}, avatars={"a": (NEW_URL, PNG)}, left=left)[0]
check("scraper: a new player's avatar is downloaded", (written["a"]["avatar"], left.get("data/avatars/a.png")),
      ("data/avatars/a.png", PNG))

known = {r.get("steamid64") for r in records.values()}
check("every match-only player is in the data", [p["slug"] for p in scrape.MATCH_ONLY
                                                 if p["slug"] not in records and p["steamid64"] not in known], [])
home = (ROOT / "index.html").read_text(encoding="utf-8")
bad_only = []
for slug, rec in records.items():
    page = (ROOT / "p" / slug / "index.html").read_text(encoding="utf-8")
    cfg = (ROOT / "cfg" / f"{slug}.cfg").read_text(encoding="utf-8")
    only = bool(rec.get("match_only"))
    if (f"No other current settings for {html.escape(rec['nick'])} are published by our sources" in page) != only:
        bad_only.append(f"{slug}: note")
    if not only:
        continue
    if rec.get("convars") or rec.get("tables"):
        bad_only.append(f"{slug}: has other settings")
    # nothing on the page offers, links to or credits settings that aren't there
    bad_only += [f"{slug}: {t}" for t in ("Full config", "settings.gg/players/", "Settings data from", "Sensitivity") if t in page]
    if "listed by settings.gg" in cfg:
        bad_only.append(f"{slug}: .cfg credits settings.gg")
    card = re.search(rf'<a class="card" href="/p/{slug}/".*?</a>', home, re.S)
    drawn = re.search(r'<svg class="xhair-svg".*?</svg>', page, re.S)
    if not card or (drawn and drawn.group(0) not in card.group(0)):
        bad_only.append(f"{slug}: card without the page's crosshair")
check("match-only players: an honest page, and a card with the crosshair", bad_only[:5], [])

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

# ---- HLTV rankings: official lists kept by hand ----
top10 = json.loads((ROOT / "data" / "top10.json").read_text())
top20 = json.loads((ROOT / "data" / "top20.json").read_text())
front = (ROOT / "index.html").read_text(encoding="utf-8")
for data, last in ((top10, 10), (top20, 20)):
    year, ranks = data["year"], [t["rank"] for t in data["players"]]
    check(f"HLTV {year}: places are unique and within 1-{last}",
          (len(set(ranks)) == len(ranks), [r for r in ranks if r not in range(1, last + 1)]), (True, []))
    check(f"HLTV {year}: every entry has a nick, a team and an HLTV link",
          [t["rank"] for t in data["players"]
           if not (t.get("nick") and t.get("team") and str(t.get("hltv")).startswith("https://www.hltv.org/"))], [])
    check(f"HLTV {year}: nobody is niko-danish, another player than NiKo",
          [t["rank"] for t in data["players"] if ranked_slug(t) == "niko-danish"], [])
    for t in data["players"]:
        if ranked_slug(t) not in records:  # they left settings.gg: not a reason to block the refresh
            print(f"note: HLTV #{t['rank']} of {year}, {t['nick']}, has no page here; the card links to HLTV")
places = {}
for data in (top20, top10):
    for t in data["players"]:
        places.setdefault(ranked_slug(t), []).append(f"HLTV #{t['rank']} of {data['year']}")
check("player pages carry each HLTV place with its year, and no other",
      [s for s in records if re.findall(r"HLTV #\d+[^<]*", (ROOT / "p" / s / "index.html").read_text(encoding="utf-8"))
       != places.get(s, [])][:5], [])
check("the front page has a top 10 for the /#top10-title links", front.count('id="top10-title"'), 1)
check("the weekly job does not write the ranking",
      ((HERE / "top10.py").exists(),
       "top10.py" in (ROOT / ".github" / "workflows" / "update-data.yml").read_text()), (False, False))
uses = re.findall(r"^[ \t-]*uses:[ \t]*[\"']?([^\s#\"']+)",
                  (ROOT / ".github" / "workflows" / "update-data.yml").read_text(), re.M)
# v7 runs on node24; GitHub flags older majors that run on Node 20
check("the weekly job pins every action to major 7 or newer",
      (bool(uses), [u for u in uses if not ((m := re.search(r"@v(\d+)(?:\.\d+)*$", u)) and int(m[1]) >= 7)]),
      (True, []))


def made_up(*ranks):
    return {"year": 2031, "sourceUrl": "https://www.hltv.org/news/1/intro", "note": "More places are to come.",
            "players": [{"rank": r, "nick": f"Made{r}", "team": f"Team{r}", "asOf": f"2031-12-{31 - r:02d}",
                         "hltv": f"https://www.hltv.org/news/{r}/made-{r}"} for r in ranks]}


last_year = {**made_up(*range(1, 11)), "year": 2030, "listName": "List of 2030", "asOf": "2031-01-10", "note": "Old list."}
here = [{"slug": "made12"}]


def shown(section):
    return [int(r) for r in re.findall(r'data-rank="(\d+)"', section)]


# part way: every place but 1st is in, so 2nd to 10th alone don't make a top 10
part = hltv_sections_html(last_year, made_up(12, *range(2, 11)), here, {})
previous, _, countdown = part.partition("</section>")
check("countdown beside last year's complete top 10", (re.findall(r"<h2 id=\"([\w-]+)\">([^<]+)", part), shown(countdown), shown(previous)),
      ([("top10-title", "HLTV Top 10 of 2030"), ("top20-title", "HLTV Top 20 of 2031")], [12, *range(10, 1, -1)], list(range(1, 11))))
check("countdown: the newest as-of date, the note, team and article of each place",
      [x in countdown for x in ("as of 2031-12-29", "More places are to come.", ">Team12<",
                                'href="https://www.hltv.org/news/12/made-12" target="_blank"')], [True] * 4)
check("countdown: a player with a page links to it, one without to the article",
      ('<a class="row" href="/p/made12/"' in countdown, '<a class="row" href="https://www.hltv.org/news/2/made-2"' in countdown,
       "/p/made2/" in countdown), (True, True, False))
done = hltv_sections_html(last_year, made_up(12, *range(1, 11)), here, {})
check("places 1-10 all in: the new top 10 by itself, under the id other pages link to",
      (re.findall(r"<h2 id=\"([\w-]+)\">([^<]+)", done), shown(done)), ([("top10-title", "HLTV Top 10 of 2031")], list(range(1, 11))))
check("places 1-10 all in: nothing says more are to come",
      [w for w in ("to come", "countdown", "revealed", "Old list") if w in done], [])
check("nothing announced yet: last year's list alone", shown(hltv_sections_html(last_year, made_up(), here, {})), list(range(1, 11)))

# ---- niko-danish is not NiKo: the hand-kept label goes over whatever the scraper wrote ----
def label_places(page, home):
    """The nick in the page's h1, title and descriptions, and in the home grid's card; and the 'Not ...' line."""
    card = home.partition('<a class="card" href="/p/niko-danish/"')[2].partition("</a>")[0]
    return ([bool(re.search(p, page)) for p in (
                r"<h1>niko \(Danish\)</h1>", r"<title>niko \(Danish\) CS2 ",
                r'<meta name="description" content="niko \(Danish\)&#39;s CS2 ')],
            '<span class="nick">niko (Danish)</span>' in card,
            '<p class="real">Not <a href="/p/niko/">NiKo (Nikola Kovač)</a></p>' in page)


scraped = {"slug": "niko-danish", "nick": "niko", "real_name": "Nikolaj Kristensen"}  # as scrape.py writes it
labelled = with_label(scraped, load_labels())
check("niko-danish: labelled on the page and the card after a scrape",
      label_places(player_page(labelled, {"kind": "blocked"}, xh["reference"]),
                   index_page([labelled], None, "2031-01-05", {"niko-danish": {"kind": "blocked"}})),
      ([True] * 3, True, True))
if "niko-danish" in records:  # they may leave settings.gg: not a reason to block the refresh
    check("niko-danish: labelled on the generated page and home page",
          label_places((ROOT / "p" / "niko-danish" / "index.html").read_text(encoding="utf-8"), front),
          ([True] * 3, True, True))
check("a player without a label keeps their record", with_label(NIKO, load_labels()), NIKO)
check("only a labelled page says who the player is not",
      '<p class="real">Not ' in player_page(NIKO, {"kind": "blocked"}, xh["reference"]), False)

# ---- the home page, footer and player pages state the data truthfully ----
front = (ROOT / "index.html").read_text(encoding="utf-8")
check("home: the full config's parts are not numbered", ("(in a few short parts)" in front, "2–3 parts" in front), (True, False))
check("home: the default sort is called Featured", re.findall(r'<option value="recent">([^<]*)', front), ["Featured"])
day = json.loads((ROOT / "data" / "meta.json").read_text())["date"]
y, m, d = (int(x) for x in day.split("-"))
month = ("January February March April May June July August September October November December").split()[m - 1]
check("footer: the day the data was checked, from meta.json",
      (re.findall(r"<p>(Checked [^·<]*) ·", front), "Data refreshed" in front), ([f"Checked {d} {month} {y}"], False))
check("no page points at resolution launch options that may not be there",
      [str(f.relative_to(ROOT)) for f in (ROOT / "p").glob("*/index.html")
       if "resolution launch options" in f.read_text(encoding="utf-8")][:5], [])

no_mode = []
for slug, rec in records.items():
    mode = rec.get("tables", {}).get("Video Settings", {}).get("Scaling mode")
    if not mode:
        continue
    page = (ROOT / "p" / slug / "index.html").read_text(encoding="utf-8")
    desc = re.search(r'<meta name="description" content="([^"]*)"', page).group(1)
    res = rec["tables"]["Video Settings"].get("Resolution")
    picture = " ".join(x for x in (rec["tables"]["Video Settings"].get("Aspect Ratio"), mode.lower()) if x)
    if f"<dt>Picture</dt><dd>{html.escape(picture)}</dd>" not in page or (res and f"{res} {mode}" not in desc):
        no_mode.append(slug)
check("scaling mode is in the facts and the description", no_mode[:5], [])
for key in ("Scaling mode", "Scaling Mode"):
    page = player_page({"slug": "made", "tables": {"Video Settings": {"Resolution": "1280x960", key: "Stretched"}}},
                       {"kind": "blocked"}, xh["reference"])
    check(f"the key {key!r} is read", ("<dt>Picture</dt><dd>stretched</dd>" in page, "1280x960 Stretched," in page), (True, True))

made = [{"slug": k, "nick": k} for k in ("match", "copied", "converted", "blocked")]
made_xp = {k: {"kind": k} for k in ("match", "copied", "converted", "blocked")}
check("crosshair sources are counted by kind",
      crosshair_sources([*made, made[0]], made_xp)[1], "2 from matches; 1 listed; 1 converted; 1 unavailable")
check("a source nobody has is left out", crosshair_sources(made[:1], made_xp),
      ("1 used in a match, from procrosshairs.com", "1 from matches"))
home = index_page([{"slug": s["slug"], "nick": s["slug"]} for s in made], None, "2031-01-05", made_xp)
check("home: the date has no leading zero", "<p>Checked 5 January 2031 ·" in home, True)
long, short = crosshair_sources(index["players"], P)
heads = re.findall(r'name="(?:twitter:)?description" content="([^"]*)"|property="og:description" content="([^"]*)"', front)
check("home: hero and every description say where the crosshairs come from",
      (long in " ".join(front.partition('<div class="hero">')[2].partition('<ol class="steps">')[0].split()),
       [short in "".join(h) for h in heads], "new system)" in front, "with each crosshair" in front),
      (True, [True] * 3, False, False))
# the longest the description can get, with every source and far more players than now
all_kinds = index_page([{"slug": k, "nick": k} for k in made_xp] * 999, None, day, made_xp)
check("home: the description fits with every source",
      len(html.unescape(re.search(r'<meta name="description" content="([^"]*)"', all_kinds).group(1))) <= 165, True)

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
