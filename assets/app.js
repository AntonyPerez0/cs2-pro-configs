/* copyprosta - progressive enhancement for the prerendered pages: theme switch, menu, header search,
   copy buttons, the home page's search/sort/filter, and the player page's DPI matcher.
   All console commands are built at build time by scraper/sitegen.py. */

"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];

/* localStorage throws (not just returns null) when site data is blocked;
   fall back to memory so the page still works, just without persistence */
const memory = {};
const store = {
  get(k) { try { return localStorage.getItem(k); } catch (_) { return memory[k] ?? null; } },
  set(k, v) { memory[k] = v; try { localStorage.setItem(k, v); } catch (_) { /* not persisted */ } },
};

/* "Kovač" is found by "kovac" */
const fold = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
  .replace(/[łøđıßæ]/g, (c) => ({ "ł": "l", "ø": "o", "đ": "d", "ı": "i", "ß": "ss", "æ": "ae" })[c]);

/* how well a player matches: 0 exact nick, 1 nick starts with it, 2 nick has it, 3 real name has it, -1 no */
function rank(q, nick, real) {
  if (nick === q) return 0;
  if (nick.startsWith(q)) return 1;
  if (nick.includes(q)) return 2;
  return real.includes(q) ? 3 : -1;
}

/* equal matches: players of HLTV's current lists first (names.json and the page's own lists have that order),
   then the nickname written exactly as typed */
const exactFirst = (text) => (a, b) => (b === text) - (a === text);

/* ---------------- messages: shown, and read out by screen readers ---------------- */

const toast = $("#toast");
function say(text) {
  clearTimeout(toast._t);
  toast.textContent = "";  // so the same message twice is announced twice
  requestAnimationFrame(() => {
    toast.textContent = text;
    toast.classList.add("show");
    placeToast();
  });
  toast._t = setTimeout(hush, Math.max(4000, text.length * 70));
}
const hush = () => toast.classList.remove("show");

/* at the bottom of the window, or under the header where it would cover the control in focus */
function placeToast() {
  toast.classList.remove("up");
  const on = document.activeElement;
  if (!on || on === document.body) return;
  const f = (on.matches("a.card") ? on.parentElement : on).getBoundingClientRect();
  const covered = () => {
    const t = toast.getBoundingClientRect();
    return Math.max(0, Math.min(t.right, f.right + 6) - Math.max(t.left, f.left - 6))
      * Math.max(0, Math.min(t.bottom, f.bottom + 6) - Math.max(t.top, f.top - 6));
  };
  const low = covered();
  if (!low) return;
  toast.style.setProperty("--up", `${Math.max(0, $("#top").getBoundingClientRect().bottom) + 12}px`);
  toast.classList.add("up");
  if (covered() > low) toast.classList.remove("up");
}
document.addEventListener("focusin", () => { if (toast.classList.contains("show")) placeToast(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hush(); });

/* ---------------- theme ---------------- */

const themeBtn = $("#theme");
const systemDark = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => (document.documentElement.dataset.theme || (systemDark.matches ? "dark" : "light")) === "dark";
function showTheme() {
  themeBtn.setAttribute("aria-checked", String(isDark()));
  const color = isDark() ? "#181b21" : "#ffffff";
  for (const m of $$('meta[name="theme-color"]')) m.content = color;
}
themeBtn.addEventListener("click", () => {
  const next = isDark() ? "light" : "dark";
  document.documentElement.classList.add("still");
  setTimeout(() => document.documentElement.classList.remove("still"), 100);
  document.documentElement.dataset.theme = next;
  store.set("copyprosta:theme", next);
  showTheme();
});
systemDark.addEventListener("change", showTheme);
showTheme();

/* ---------------- menu and header search ---------------- */

function disclosure(btn, panel, onOpen) {
  const set = (open) => {
    btn.setAttribute("aria-expanded", String(open));
    panel.classList.toggle("open", open);
    if (open && onOpen) onOpen();
  };
  btn.addEventListener("click", () => set(btn.getAttribute("aria-expanded") !== "true"));
  for (const el of [btn, panel]) {
    el.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || btn.getAttribute("aria-expanded") !== "true" || e.defaultPrevented) return;
      set(false);
      btn.focus();
    });
  }
  // moving on to something else closes it, so it never covers what has the focus
  document.addEventListener("focusin", (e) => { if (!panel.contains(e.target) && !btn.contains(e.target)) set(false); });
  document.addEventListener("click", (e) => { if (!panel.contains(e.target) && !btn.contains(e.target)) set(false); });
  return set;
}
const findForm = $("#find-form");
const findInput = $("#find-q");
const findList = $("#find-list");
const setMenu = disclosure($("#menu"), $("#menu-panel"));
$("#nav").addEventListener("click", (e) => { if (e.target.closest("a")) setMenu(false); });
const setFind = disclosure($("#find"), findForm, () => findInput.focus());

let names;  // [path, nick, more, folded nick, folded more, place among HLTV's listed players], loaded when first needed
function loadNames() {
  names ??= fetch(document.body.dataset.names).then((r) => r.json())
    .then((rows) => rows.map(([path, nick, more, listed], i) => [path, nick, more, fold(nick), fold(more), listed ? i : rows.length]))
    .catch(() => { names = undefined; return []; });
  return names;
}
async function findNames(text, limit) {
  const q = fold(text.trim());
  if (!q) return [];
  const exact = exactFirst(text.trim());
  const hits = [];
  for (const row of await loadNames()) {
    const r = rank(q, row[3], row[4]);
    if (r >= 0) hits.push([r, row]);
  }
  return hits.sort(([r, a], [s, b]) => r - s || a[5] - b[5] || exact(a[1], b[1])).slice(0, limit).map((h) => h[1]);
}

/* the header search: a combobox that goes to a player's page */
(function headerSearch() {
  let active = -1;
  const options = () => $$('[role="option"]', findList);
  const close = () => {
    findList.hidden = true;
    active = -1;
    findInput.setAttribute("aria-expanded", "false");
    findInput.removeAttribute("aria-activedescendant");
  };
  const mark = (i) => {
    active = i;
    options().forEach((o, n) => o.setAttribute("aria-selected", String(n === i)));
    if (i < 0) findInput.removeAttribute("aria-activedescendant");
    else {
      findInput.setAttribute("aria-activedescendant", `find-${i}`);
      options()[i].scrollIntoView({ block: "nearest" });
    }
  };
  async function update() {
    const text = findInput.value;
    const rows = await findNames(text, 8);
    if (text !== findInput.value) return;  // typed on meanwhile
    findList.replaceChildren(...rows.map(([path, nick, more], i) => {
      const li = document.createElement("li");
      li.id = `find-${i}`;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", "false");
      li.dataset.path = path;
      const b = document.createElement("b");
      b.textContent = nick;
      const sub = document.createElement("span");
      sub.className = "sub";
      sub.textContent = more;
      li.append(b, " ", sub);
      return li;
    }));
    active = -1;
    findInput.removeAttribute("aria-activedescendant");
    findList.hidden = !rows.length;
    findInput.setAttribute("aria-expanded", String(rows.length > 0));
    if (!rows.length && text.trim()) say(`No player matches “${text.trim()}”.`);
  }
  const go = (li) => { if (li) location.href = li.dataset.path; };
  findInput.addEventListener("focus", loadNames, { once: true });
  findInput.addEventListener("input", update);
  findInput.addEventListener("keydown", (e) => {
    const n = options().length;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (findList.hidden || !n) return;
      e.preventDefault();
      mark(e.key === "ArrowDown" ? (active + 1) % n : (active <= 0 ? n : active) - 1);
    } else if (e.key === "Escape" && !findList.hidden) {
      e.preventDefault();
      close();
    }
  });
  findInput.addEventListener("blur", close);
  findList.addEventListener("mousedown", (e) => e.preventDefault());  // keep the focus in the field
  findList.addEventListener("click", (e) => go(e.target.closest('[role="option"]')));
  findForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    await update();
    go(options()[Math.max(active, 0)]);
  });
})();

/* "/" goes to the search. A single-key shortcut can get in the way of speech input, so the footer turns it off */
const slash = $("#slash");
slash.checked = store.get("copyprosta:slash") !== "off";
slash.addEventListener("change", () => store.set("copyprosta:slash", slash.checked ? "on" : "off"));
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || !slash.checked || e.ctrlKey || e.metaKey || e.altKey) return;
  if (document.activeElement.closest('input:not([type="checkbox"]), textarea, select')) return;
  e.preventDefault();
  const main = $("#q");
  if (main && findForm.classList.contains("off")) main.focus();
  else if (getComputedStyle(findForm).display === "none") setFind(true);
  else findInput.focus();
});

/* ---------------- copying ---------------- */

function legacyCopy(text) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  return ok;
}

async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (_) { /* fall through */ }
  return legacyCopy(text);
}

const label = (btn) => $(".copy-t", btn);

/* One delegated listener handles every copy button, including ones created or given their data-copy value
   later (the DPI matcher). A button whose commands need several pastes has data-copy, data-copy-2, ... and
   goes to the next one after each copy; it says which one it holds. */
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-copy]");
  if (!btn || !btn.dataset.copy || btn._busy) return;
  btn._busy = true;
  setTimeout(() => { btn._busy = false; }, 500);  // a double click is one copy, not two parts

  btn._parts ??= [btn.dataset.copy, ...Object.keys(btn.dataset).filter((k) => /^copy-\d+$/.test(k))
    .sort((a, b) => a.slice(5) - b.slice(5)).map((k) => btn.dataset[k])];
  const many = btn._parts.length;
  const at = btn._at || 0;
  const what = btn.dataset.what;
  const was = document.activeElement;
  const ok = await copyText(btn.dataset.copy);
  if (was && was !== document.activeElement && was !== document.body) was.focus();  // the fallback takes the focus
  if (!ok) {
    say("Your browser blocked copying. On the player's page, open “Show commands”, select them and copy them by hand.");
    return;
  }
  if (btn.dataset.done) say(btn.dataset.done);
  else if (many === 1) say(`Copied ${what}. In CS2, press ~, paste, press Enter.`);
  else if (at + 1 < many) say(`Copied part ${at + 1} of ${many} of ${what}. Paste it in CS2 and press Enter, then copy part ${at + 2}.`);
  else say(`Copied part ${many} of ${many} of ${what}. Paste it in CS2 and press Enter. That was the last part.`);

  if (many > 1) {
    btn._at = (at + 1) % many;
    btn.dataset.copy = btn._parts[btn._at];
    const next = $("#get-next");
    if (next && btn.closest(".get")) {
      next.textContent = btn._at ? `Part ${at + 1} copied. Paste it in CS2 and press Enter, then copy part ${at + 2}.`
        : `Part ${many} copied. Paste it in CS2 and press Enter. That was the last part.`;
    }
  }
  // "Copied" for a moment, without the button changing its width; then what it does next
  if (!btn.classList.contains("copied")) btn.style.minWidth = `${btn.getBoundingClientRect().width}px`;
  btn._label ??= label(btn).innerHTML;
  label(btn).textContent = "Copied";
  btn.classList.remove("next");
  btn.classList.add("copied");
  $("use", btn)?.setAttribute("href", "#i-check");
  clearTimeout(btn._t);
  btn._t = setTimeout(() => restLabel(btn), 1800);
});

/* back to the button's own label, or to "Copy part 2 of 2" when more pastes follow */
function restLabel(btn) {
  if (!btn.classList.contains("copied")) return;
  clearTimeout(btn._t);
  const next = Boolean(btn._at);
  if (next) label(btn).textContent = "Copy part"; else label(btn).innerHTML = btn._label;
  btn.style.minWidth = "";
  btn.classList.remove("copied");
  btn.classList.toggle("next", next);
  $("use", btn)?.setAttribute("href", "#i-copy");
  const n = $(".copy-n", btn);
  if (n) n.textContent = `${(btn._at || 0) + 1} of ${btn._parts.length}`;
}

function newCopyButton(cls) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = `btn ${cls} copy`;
  btn.hidden = true;
  btn.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-copy"/></svg><span class="copy-t"></span>';
  return btn;
}
function setCopy(btn, text, commands) {
  restLabel(btn);
  btn._parts = btn._label = undefined;
  btn.dataset.what = text.replace(/^Copy /, "");
  btn.hidden = !commands;
  btn.dataset.copy = commands || "";
  label(btn).textContent = text;
}

/* ---------------- home page: search, sort and filter the prerendered cards ---------------- */

function runIndex() {
  const grid = $("#grid");
  const count = $("#result-count");
  const input = $("#q");
  const sortSel = $("#sort");
  const resSel = $("#res");
  const empty = $("#empty");
  const items = $$(".card", grid).map((card, i) => ({  // prerendered = recently updated order
    card, i, li: card.parentElement, nick: fold($(".nick", card).textContent),
    real: `${fold($(".real", card).textContent)} ${card.dataset.slug}`,
    name: $(".nick", card).textContent,
    edpi: parseFloat(card.dataset.edpi) || 0, sens: parseFloat(card.dataset.sens) || 0, res: card.dataset.res,
  }));
  const listed = $$(".ranks a.row").map((a) => a.pathname);
  for (const it of items) {
    const at = listed.indexOf(it.card.pathname);
    it.first = at < 0 ? listed.length : at;
  }
  const state = { q: "", sort: "recent", res: "" };

  // on a phone the list would be 600 rows long, so it comes 60 at a time (searching looks through all of them)
  const PAGE = 60;
  const phone = matchMedia("(max-width: 40rem)");
  let limit = PAGE;
  const more = document.createElement("div");
  more.className = "show-more";
  more.innerHTML = '<button type="button" class="btn btn-2">Show more players</button><p class="note"></p>';
  $("button", more).addEventListener("click", () => {
    const shown = limit;
    limit += PAGE;
    apply();
    $(".card", $$("li", grid).filter((li) => !li.hidden)[shown])?.focus();
  });
  grid.after(more);
  const SORTS = {
    "recent": (a, b) => a.i - b.i,
    // players without a value go last either way
    "edpi-desc": (a, b) => b.edpi - a.edpi,
    "edpi-asc": (a, b) => (a.edpi || Infinity) - (b.edpi || Infinity) || a.i - b.i,
    "sens-desc": (a, b) => b.sens - a.sens,
    "sens-asc": (a, b) => (a.sens || Infinity) - (b.sens || Infinity) || a.i - b.i,
    "name": (a, b) => a.nick.localeCompare(b.nick),
  };
  const players = (n) => `${n} player${n === 1 ? "" : "s"}`;
  let order = items.map((it) => it.i).join();

  function apply() {
    const text = state.q.trim();
    const q = fold(text);
    const exact = exactFirst(text);
    // the best match first while searching, unless another order was asked for
    const by = SORTS[state.sort];
    for (const it of items) it.rank = q ? rank(q, it.nick, it.real) : 0;
    const sorted = [...items].sort(q && state.sort === "recent"
      ? (a, b) => a.rank - b.rank || a.first - b.first || exact(a.name, b.name) || by(a, b) : by);
    const key = sorted.map((it) => it.i).join();
    if (key !== order) {
      grid.append(...sorted.map((it) => it.li));
      order = key;
    }
    const most = phone.matches ? limit : Infinity;
    let visible = 0;
    let withoutRes = 0;
    for (const it of sorted) {
      const show = it.rank >= 0 && (!state.res || it.res === state.res);
      if (it.rank >= 0) withoutRes++;
      if (show) visible++;
      it.li.hidden = !show || visible > most;
    }
    more.hidden = visible <= most;
    $("p", more).textContent = `Showing ${most} of ${visible}`;
    // searching puts the results right under the search field
    document.body.classList.toggle("searching", Boolean(q));
    sortSel.options[0].textContent = q ? "Best match" : "Featured";
    $("#sort-box").hidden = Boolean(q) && visible < 3 && state.sort === "recent";
    $("#players-title").textContent = q ? "Matching players" : "All players";
    clearTimeout(count._t);
    count._t = setTimeout(() => {  // one announcement, not one per key
      count.textContent = players(visible);
      if (visible) return;
      const why = document.createElement("span");  // the reason is on the page too, so this is only read out
      why.className = "sr-only";
      why.textContent = `. ${noMatch()} ${state.res && withoutRes ? "Clear the resolution filter to see players at other resolutions." : "Clear the search below."}`;
      count.append(why);
    }, 250);
    explain(visible, withoutRes);
  }
  const noMatch = () => `No players match “${state.q.trim()}”${state.res ? ` at ${state.res}` : ""}.`;

  function explain(visible, withoutRes) {
    empty.hidden = visible !== 0;
    if (visible) return;
    const line = (text) => { const p = document.createElement("p"); p.textContent = text; return p; };
    const actions = document.createElement("p");
    actions.className = "actions";
    const act = (text, clear, cls = "btn btn-2") => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = cls;
      b.textContent = text;
      b.addEventListener("click", () => { clear(); change(); input.focus(); });
      actions.append(b);
    };
    const noQuery = () => { state.q = input.value = ""; };
    const noRes = () => { state.res = resSel.value = ""; };
    const lines = [line(noMatch())];
    if (state.res && withoutRes) {
      lines.push(line(`${withoutRes === 1 ? "One player matches" : `${withoutRes} players match`} at another resolution.`));
      act("Clear the resolution filter", noRes, "btn");
    } else {
      lines.push(line("Check the spelling, or search for the nickname only. Not every pro has published settings."));
    }
    act(state.res ? "Clear search and filter" : "Clear search", () => { noQuery(); noRes(); });
    const classic = document.createElement("p");
    empty.replaceChildren(...lines, classic, actions);
    const asked = state.q;
    findNames(asked, 40).then((rows) => {
      const found = rows.filter((r) => r[0].startsWith("/classic/")).slice(0, 5);
      if (asked !== state.q || !found.length) return;
      classic.append("In the classic configs: ");
      found.forEach(([path, nick, more], i) => {
        const a = document.createElement("a");
        a.href = path;
        a.textContent = `${nick}, ${more.replace(/^.*classic /, "")}`;
        classic.append(i ? "; " : "", a);
      });
    });
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (state.q) params.set("q", state.q);
    if (state.res) params.set("res", state.res);
    if (state.sort !== "recent") params.set("sort", state.sort);
    const qs = params.toString();
    history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
  }

  const change = () => { limit = PAGE; syncUrl(); apply(); };
  phone.addEventListener("change", apply);
  input.addEventListener("input", () => {
    state.q = input.value;
    change();
    // on a phone the keyboard covers the results: bring the field to the top
    const view = window.visualViewport ? window.visualViewport.height : innerHeight;
    if (state.q && $(".bar").getBoundingClientRect().bottom + 60 > view) $("#search").scrollIntoView({ block: "start" });
  });
  $("#search").addEventListener("submit", (e) => {
    e.preventDefault();
    const first = state.q.trim() && items.map((it) => it.li).filter((li) => !li.hidden)
      .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))[0];
    if (first) location.href = $(".card", first).href;
  });
  sortSel.addEventListener("change", () => { state.sort = sortSel.value; change(); });
  resSel.addEventListener("change", () => { state.res = resSel.value; change(); });

  // the header's search stands in for this one when it has scrolled away, but doesn't vanish while in use
  const find = $("#find");
  let inView = true;
  const swap = () => {
    const used = findForm.contains(document.activeElement) || document.activeElement === find;
    for (const el of [findForm, find]) el.classList.toggle("off", inView && !used);
  };
  swap();
  for (const el of [findForm, find]) el.addEventListener("focusout", () => setTimeout(swap));
  new IntersectionObserver(([en]) => { inView = en.isIntersecting; swap(); }, { rootMargin: "-64px 0px 0px" }).observe(input);

  // restore from the URL (?q= is the SearchAction sitelink target); ignore values the selects don't offer
  const params = new URLSearchParams(location.search);
  if (params.get("q")) { state.q = params.get("q"); input.value = state.q; }
  const res = params.get("res");
  if (res && [...resSel.options].some((o) => o.value === res)) { state.res = res; resSel.value = res; }
  const sort = params.get("sort");
  if (sort && Object.hasOwn(SORTS, sort)) { state.sort = sort; sortSel.value = sort; }
  if (state.q || state.res || state.sort !== "recent" || phone.matches) apply();
  else more.hidden = true;
}

/* ---------------- player pages: sensitivity for the visitor's own DPI ----------------
   Content is prerendered; this adds the matcher and the "at my DPI" button of the full config,
   from the embedded #player-data JSON. */

const DPI_KEY = "cs2pros:your-dpi";

/* CS2's m_yaw unless a config changes it: degrees turned per mouse count at sensitivity 1 */
const DEFAULT_YAW = 0.022;

/* cm per 360° turn: 2.54 cm per inch * 360 / (m_yaw * eDPI) */
function cmPer360(edpi, yaw) {
  return 914.4 / (yaw * edpi);
}

/* the pro's effective sensitivity (or null if their page lacks DPI/sens) */
function proEdpi(dpi, sens, mYaw) {
  const dpiPro = parseInt(String(dpi || "").replace(/[^\d]/g, ""), 10);
  const sensPro = parseFloat(sens);
  if (!Number.isFinite(dpiPro) || dpiPro <= 0 || !Number.isFinite(sensPro) || sensPro <= 0) return null;
  const edpi = dpiPro * sensPro;
  const yaw = parseFloat(mYaw) > 0 ? parseFloat(mYaw) : DEFAULT_YAW;
  return { edpi, yaw, cm: cmPer360(edpi, yaw) };
}

/* the sensitivity that turns like the pro on your DPI, for the m_yaw you will play with */
function sensForDpi(base, yourDpi, yourYaw = DEFAULT_YAW) {
  if (!base || !Number.isFinite(yourDpi) || yourDpi < 50) return null;
  return parseFloat((base.edpi * (base.yaw / yourYaw) / yourDpi).toFixed(4));
}

function runDpiMatcher() {
  const slot = $("#dpi-slot");
  let data;
  try {
    data = JSON.parse($("#player-data").textContent);
  } catch (_) {
    return;
  }
  /* a classic config may not document the pro's DPI: then dpi_assumed (from
     another source, shown on the page) stands in, and the visitor can change it */
  const assumed = !proEdpi(data.dpi, data.sens, data.m_yaw) && data.dpi_assumed ? String(data.dpi_assumed) : null;
  let base = proEdpi(assumed || data.dpi, data.sens, data.m_yaw);
  if (!base) return;

  const parts = Array.isArray(data.parts) ? data.parts : [];
  const sensPart = parts.findIndex((cmds) => cmds.some((c) => c.startsWith("sensitivity ")));
  const partName = parts.length === 1 ? "config" : `part ${sensPart + 1}`;
  const btnPart = newCopyButton("btn-2");
  if (sensPart >= 0) $(`.mydpi-slot[data-part="${sensPart}"]`)?.append(btnPart);
  if (!slot) return;

  const box = document.createElement("div");
  box.className = "dpi";
  box.innerHTML = `<h3>Match it to your mouse</h3>
    <div class="dpi-row">
      ${assumed ? `<label>Their DPI (assumed)
        <input type="number" min="50" inputmode="numeric" aria-invalid="false" class="dpi-theirs" aria-describedby="dpi-help dpi-error" value="${parseInt(assumed, 10)}">
      </label>` : ""}
      <label>Your mouse DPI
        <input type="number" min="50" inputmode="numeric" aria-invalid="false" class="dpi-yours" aria-describedby="dpi-help dpi-error" placeholder="e.g. 1600">
      </label>
      <p class="dpi-result"></p>
    </div>
    <p class="help error" id="dpi-error" role="alert" hidden></p>
    <p class="help" id="dpi-help"></p>
    <p class="sr-only" role="status"></p>`;
  slot.replaceWith(box);
  const yours = $(".dpi-yours", box);
  const theirs = $(".dpi-theirs", box);
  const result = $(".dpi-result", box);
  const error = $("#dpi-error", box);
  const status = $('[role="status"]', box);
  const btnSens = newCopyButton("");
  $(".dpi-row", box).append(btnSens);

  const bad = (el) => Boolean(el) && (el.validity.badInput || (el.value !== "" && !(el.valueAsNumber >= 50)));
  function update() {
    const dpi = parseInt(yours.value, 10);
    const sens = bad(yours) ? null : sensForDpi(base, dpi);
    if (sens !== null) store.set(DPI_KEY, String(dpi));
    result.replaceChildren();
    if (sens !== null) {
      const b = document.createElement("b");
      b.textContent = `sensitivity ${sens}`;
      result.append("Use\u00a0", b);
    }
    // read out once typing stops, not the values of half-typed numbers
    clearTimeout(status._t);
    status._t = setTimeout(() => { status.textContent = result.textContent; }, 600);
    setCopy(btnSens, `Copy sensitivity ${sens}`, sens === null ? "" : `sensitivity ${sens}`);
    // the full config's part comes with the pro's own m_yaw
    const own = sensForDpi(base, dpi, base?.yaw);
    setCopy(btnPart, `Copy ${partName} at my DPI (${dpi})`, sens === null || sensPart < 0 ? "" :
      parts[sensPart].map((c) => (c.startsWith("sensitivity ") ? `sensitivity ${own}` : c)).join(";"));
    $("#dpi-help", box).textContent = base ? helpText() : "";
  }
  function helpText() {
    const ownYaw = base.yaw !== DEFAULT_YAW;
    const same = ownYaw ? "Same turn distance as theirs:" : `Same speed as theirs: ${Math.round(base.edpi)} eDPI, or`;
    const yaw = ownYaw ? ` They use m_yaw ${base.yaw}: the sensitivity here is converted for the default ${DEFAULT_YAW}`
      + `${sensPart >= 0 ? ", while the Full config sets theirs and so keeps it unconverted" : ""}.` : "";
    const full = sensPart >= 0 ? ` Or use “Copy ${partName} at my DPI” in the Full config.` : "";
    return `${same} ${base.cm.toFixed(1)} cm of mouse movement for a full turn.${full}${yaw}`;
  }
  function check() {  // complain when someone leaves a field, not while they are typing in it
    for (const el of [yours, theirs]) if (el) el.setAttribute("aria-invalid", String(bad(el)));
    const wrong = bad(yours) || bad(theirs) || (theirs && !base);
    error.hidden = !wrong;
    error.textContent = wrong ? `Enter ${bad(yours) ? "your" : "their"} DPI as a number of 50 or more, such as 800.` : "";
  }
  yours.addEventListener("input", () => { update(); if (!error.hidden) check(); });
  yours.addEventListener("change", check);
  theirs?.addEventListener("input", () => {
    // a partial or invalid value ("8", "1.5", empty) turns matching off rather than computing from it
    base = theirs.valueAsNumber >= 50 ? proEdpi(String(Math.round(theirs.valueAsNumber)), data.sens, data.m_yaw) : null;
    update();
    if (!error.hidden) check();
  });
  theirs?.addEventListener("change", check);

  const saved = parseInt(store.get(DPI_KEY) || "", 10);
  if (saved >= 50) yours.value = saved;
  update();
}

/* the lists of sections ("On this page", the years) mark the one being read */
function runToc() {
  const links = new Map($$(".toc a, .years a").map((a) => [a.hash.slice(1), a]));
  const seen = new Set();
  const io = new IntersectionObserver((entries) => {
    for (const en of entries) seen[en.isIntersecting ? "add" : "delete"](en.target.id);
    const first = [...links.keys()].find((id) => seen.has(id));
    for (const [id, a] of links) {
      a.classList.toggle("here", id === first);
      if (id === first) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    }
  }, { rootMargin: `-${Math.ceil(parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop)) + 2}px 0px -55% 0px` });
  for (const id of links.keys()) { const el = document.getElementById(id); if (el) io.observe(el); }
}

/* ---------------- boot ---------------- */

const page = document.body.dataset.page;
if (page === "index") runIndex();
else if (page === "player-static") runDpiMatcher();
runToc();
