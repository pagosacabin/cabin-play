#!/usr/bin/env python3
"""0346 proof -- no horizontal overflow at phone widths, late-game board.

Renders the page's own code headless (Playwright/Chromium), installs a late-game
position through newState()/render(), and measures every screen at 360x740,
390x844 and 412x915:

  * document.documentElement.scrollWidth <= window.innerWidth  (no page scroll)
  * every element that paints outside the viewport is listed; decorative
    children clipped by an overflow:hidden ancestor are noted separately
  * the 7 board columns are measured: every tile sits inside its track, no two
    tiles on a row overlap, and the last column is inside the plate
  * the tech bar's two sides must not exceed the bar's content box
  * screenshots: game screen at each width, full page at 412

Usage: /usr/bin/python3 proof_0346_layout.py <index.html> <out-dir> [label]
Runs against any revision of the page, so the same harness produces the before
and after evidence.
"""
import hashlib
import json
import os
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

PAGE_FILE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "index.html")
OUT_DIR = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else "out_0346")
LABEL = sys.argv[3] if len(sys.argv) > 3 else "run"
PORT = int(os.environ.get("PC_0346_PORT", "8996"))
os.makedirs(OUT_DIR, exist_ok=True)

fails = []
checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# A late game, deterministic: 7x7, both sides own 4-5 techs, most tiles owned,
# stacks out, two towns taken, no fog so the whole board is on screen.
LATE = r"""
() => {
  var shape = V11_SHAPE;
  S = newState(fixedLayout(shape));
  S.fogOn = false; S.fog = null; S.fogSnap = null;
  S.techs.nord = ["siege", "logistics", "cartography", "fortification", "banking"];
  S.techs.ember = ["siege", "logistics", "cartography", "fortification"];
  S.map.nord = []; S.map.ember = [];
  var i = 0;
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    i++;
    if (t.terrain === "capital") { t.armies = t.capitalSide === "ember" ? 5 : 4; return; }
    if (t.terrain === "town") { t.owner = (i % 2 ? "nord" : "ember"); t.armies = 3; t.militia = 2; return; }
    if (i % 3 === 0) { t.owner = "nord"; t.armies = 2; }
    else if (i % 3 === 1) { t.owner = "ember"; t.armies = 1; }
  });
  S.ply = 41; S.turn = "nord"; S.gold = { nord: 14, ember: 11 };
  S.log = [];
}
"""

MEASURE = r"""
function measure() {
  var vw = window.innerWidth;
  var de = document.documentElement;
  var out = { vw: vw, scrollWidth: de.scrollWidth, bodyScroll: document.body.scrollWidth,
              offenders: [], clipped: [] };
  var all = document.querySelectorAll("body *");
  for (var i = 0; i < all.length; i++) {
    var el = all[i];
    var r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    var cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") continue;
    if (r.right <= vw + 0.5 && r.left >= -0.5) continue;
    // Does an ancestor clip it? Then it cannot widen the page.
    var clipped = false, p = el.parentElement;
    while (p && p !== document.body) {
      var pcs = getComputedStyle(p);
      if (pcs.overflowX !== "visible" || pcs.overflowY !== "visible") { clipped = true; break; }
      p = p.parentElement;
    }
    var rec = { tag: el.tagName.toLowerCase(), id: el.id || "",
                cls: (el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className) || "",
                left: Math.round(r.left * 10) / 10, right: Math.round(r.right * 10) / 10,
                w: Math.round(r.width * 10) / 10 };
    (clipped ? out.clipped : out.offenders).push(rec);
  }
  return out;
}
"""

BOARD = r"""
function boardGeom() {
  var b = document.getElementById("board");
  if (!b) return null;
  var br = b.getBoundingClientRect();
  var tiles = Array.prototype.slice.call(b.children).map(function (t) {
    var r = t.getBoundingClientRect();
    return { left: Math.round(r.left * 10) / 10, right: Math.round(r.right * 10) / 10,
             w: Math.round(r.width * 10) / 10 };
  });
  var cols = parseInt(getComputedStyle(b).gridTemplateColumns.split(" ").length, 10);
  var over = tiles.filter(function (t) { return t.right > br.right + 0.5 || t.left < br.left - 0.5; }).length;
  // Row-overlap: consecutive tiles in a row must not cross each other.
  var overlaps = 0;
  for (var i = 1; i < tiles.length; i++) {
    if (i % cols !== 0 && tiles[i].left < tiles[i - 1].right - 0.2) overlaps++;
  }
  var tech = document.querySelector(".techbar");
  var techOver = 0, techW = 0;
  if (tech) {
    var tr = tech.getBoundingClientRect();
    techW = Math.round(tr.width * 10) / 10;
    var sides = tech.querySelectorAll(".tside");
    for (var s = 0; s < sides.length; s++) {
      var sr = sides[s].getBoundingClientRect();
      if (sr.right > tr.right + 0.5) techOver++;
    }
  }
  return { boardScrollWidth: b.scrollWidth, boardClientWidth: b.clientWidth,
           boardRight: Math.round(br.right * 10) / 10,
           maxTileRight: Math.max.apply(null, tiles.map(function (t) { return t.right; })),
           minTileLeft: Math.min.apply(null, tiles.map(function (t) { return t.left; })),
           tileWidth: tiles[0] ? tiles[0].w : null, cols: cols,
           tilesOutside: over, tileRowOverlaps: overlaps,
           techbarWidth: techW, techSidesOutside: techOver };
}
"""

ROUTES = ["intro", "play", "settings", "docs", "game"]
WIDTHS = [(360, 740), (390, 844), (412, 915)]  # Galaxy A35 portrait, iPhone 14, Pixel-class
BASE = "http://127.0.0.1:%d/%s" % (PORT, os.path.basename(PAGE_FILE))

srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                       cwd=os.path.dirname(PAGE_FILE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.2)
summary = {"page": PAGE_FILE, "page_md5": hashlib.md5(open(PAGE_FILE, "rb").read()).hexdigest(),
           "label": LABEL, "widths": {}}
try:
    with sync_playwright() as p:
        br = p.chromium.launch()
        for (w, h) in WIDTHS:
            ctx = br.new_context(viewport={"width": w, "height": h}, device_scale_factor=2)
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(BASE + "#/game", wait_until="load")
            pg.wait_for_timeout(500)
            pg.evaluate(LATE)
            rec = {"screens": {}}
            for route in ROUTES:
                pg.evaluate("(r) => { location.hash = '#/' + r; }", route)
                pg.wait_for_timeout(250)
                m = pg.evaluate("(() => { %s\n return measure(); })()" % MEASURE)
                rec["screens"][route] = m
                check("%s %s: no page horizontal scroll" % (LABEL, route + "@%d" % w),
                      m["scrollWidth"] <= m["vw"], "scrollWidth=%s innerWidth=%s" % (m["scrollWidth"], m["vw"]))
                check("%s %s: nothing paints past the viewport" % (LABEL, route + "@%d" % w),
                      len(m["offenders"]) == 0, json.dumps(m["offenders"][:4]))
            g = pg.evaluate("(() => { %s\n return boardGeom(); })()" % BOARD)
            rec["board"] = g
            check("%s game@%d: all 7 columns inside the plate" % (LABEL, w),
                  g["tilesOutside"] == 0, "tilesOutside=%s boardRight=%s maxTileRight=%s" %
                  (g["tilesOutside"], g["boardRight"], g["maxTileRight"]))
            check("%s game@%d: no overlapping tiles" % (LABEL, w), g["tileRowOverlaps"] == 0,
                  "overlaps=%s" % g["tileRowOverlaps"])
            check("%s game@%d: tech sides inside the bar" % (LABEL, w), g["techSidesOutside"] == 0,
                  "techbarWidth=%s sidesOutside=%s" % (g["techbarWidth"], g["techSidesOutside"]))
            check("%s game@%d: no page errors" % (LABEL, w), len(errors) == 0, "; ".join(errors[:3]))
            pg.evaluate("() => { location.hash = '#/game'; }")
            pg.wait_for_timeout(300)
            name = "game-%s-%dx%d.png" % (LABEL, w, h)
            pg.screenshot(path=os.path.join(OUT_DIR, name))
            if w == 412:
                pg.screenshot(path=os.path.join(OUT_DIR, "game-%s-412-full.png" % LABEL), full_page=True)
            rec["screenshots"] = name
            summary["widths"][str(w)] = rec
            ctx.close()
        br.close()
finally:
    srv.terminate()

summary["checks"] = [{"name": n, "ok": ok, "detail": d} for (n, ok, d) in checks]
summary["fails"] = fails
with open(os.path.join(OUT_DIR, "proof_0346_%s.json" % LABEL), "w") as f:
    json.dump(summary, f, indent=1)
print("\n%s: %d checks, %d FAIL: %s" % (LABEL, len(checks), len(fails), ", ".join(fails) or "none"))
print("page_md5", summary["page_md5"])
sys.exit(1 if fails else 0)
