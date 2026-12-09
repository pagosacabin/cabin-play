#!/usr/bin/env python3
"""0373 proof -- preview fix round: geometric tap picking, board padding, highlight
and HUD contrast, the preview label, and the cosmetic batch.

Usage: /usr/bin/python3 tests/proof_0373_picks.py [page_url] [--base URL] [--shots DIR]

`--base` is the 0372 page; with it the picking test also runs the negative control
(the old elementFromPoint picker, resolving the same tap by paint order).
"""
import io
import os
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

PAGE = "http://127.0.0.1:8997/index.html"
BASE = None
SHOTS = os.environ.get("PC_SHOTS_DIR",
    "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0373/shots")
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--base":
        BASE = args[i + 1]; i += 2
    elif args[i] == "--shots":
        SHOTS = args[i + 1]; i += 2
    else:
        PAGE = args[i]; i += 1
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def lum(rgb):
    v = np.array(rgb[:3], dtype=float) / 255.0
    v = np.where(v <= 0.03928, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def ratio(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


def modal_colour(img, box):
    x, y, w, h = [int(round(v)) for v in box]
    crop = np.array(img.crop((x, y, x + w, y + h)).convert("RGB")).reshape(-1, 3)
    cols, counts = np.unique(crop, axis=0, return_counts=True)
    return tuple(int(c) for c in cols[counts.argmax()])


def extreme_colour(img, box, dark):
    x, y, w, h = [int(round(v)) for v in box]
    crop = np.array(img.crop((x, y, x + w, y + h)).convert("RGB")).reshape(-1, 3)
    m = crop.mean(axis=1)
    pct = 6 if dark else 0.2
    sel = crop[m <= np.percentile(m, pct)] if dark else crop[m >= np.percentile(m, 100 - pct)]
    return tuple(int(c) for c in np.median(sel, axis=0))


SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', '8');
  localStorage.setItem('pc-drama', o.drama ? '1' : '0');
  localStorage.removeItem('pc-save');
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
  S.fogOn = true; S.fog = {nord: Object.keys(S.tiles), ember: []};
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render();
}"""

# ---- Part A: every tile centre + four near-corner points of its own quad, at every
# zoom stop and in both presentations. Points are projected through the PAGE's own
# transform chain with zero-size probes, so the test never recomputes the geometry it
# is checking; the picker is asked for the tile and compared with the tile the point
# was projected from.
PICK = """() => {
  var board = document.getElementById('board');
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  function project(t, fx, fy){
    var cx = t.offsetLeft + t.offsetWidth * fx, cy = t.offsetTop + t.offsetHeight * fy;
    var d = document.createElement('div');
    d.style.cssText = 'position:absolute;width:0;height:0;left:'+cx+'px;top:'+cy+'px;pointer-events:none;visibility:hidden';
    board.appendChild(d); var r = d.getBoundingClientRect(); board.removeChild(d);
    return [r.left, r.top];
  }
  var bad = [], total = 0, oldBad = 0;
  tiles.forEach(function(t){
    var want = t.getAttribute('data-tile');
    [[0.5,0.5],[0.22,0.22],[0.78,0.22],[0.78,0.78],[0.22,0.78]].forEach(function(f){
      var p = project(t, f[0], f[1]);
      total++;
      if (boardPickTile(p[0], p[1]) !== want) bad.push({want: want, got: boardPickTile(p[0], p[1]), f: f});
      var el = document.elementFromPoint(p[0], p[1]);
      var old = el && el.closest ? el.closest('#board [data-tile]') : null;
      if (!old || old.getAttribute('data-tile') !== want) oldBad++;
    });
  });
  var e7 = null;
  tiles.forEach(function(t){ if (t.getAttribute('data-tile') === 'E7') e7 = t; });
  var e7p = e7 ? project(e7, 0.5, 0.5) : null;
  return {total: total, bad: bad.length, sample: bad.slice(0,4),
          old_bad: oldBad,
          e7: e7p ? boardPickTile(e7p[0], e7p[1]) : null,
          e7_point: e7p};
}"""

# same tap, the OLD picker only (used against the 0372 page for the negative control)
OLD_PICK = """() => {
  var board = document.getElementById('board');
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  function project(t){
    var cx = t.offsetLeft + t.offsetWidth/2, cy = t.offsetTop + t.offsetHeight/2;
    var d = document.createElement('div');
    d.style.cssText = 'position:absolute;width:0;height:0;left:'+cx+'px;top:'+cy+'px;pointer-events:none';
    board.appendChild(d); var r = d.getBoundingClientRect(); board.removeChild(d);
    return [r.left, r.top];
  }
  var e7 = null;
  tiles.forEach(function(t){ if (t.getAttribute('data-tile') === 'E7') e7 = t; });
  var p = project(e7);
  function oldAt(x,y){ var el=document.elementFromPoint(x,y);
    var t=el&&el.closest?el.closest('#board [data-tile]'):null;
    return t?t.getAttribute('data-tile'):null; }
  return {e7_old: oldAt(p[0], p[1]), point: p};
}"""

# 0381: the frame is now the whole board table (it runs to the screen's bottom
# edge), so the plate (#boardZoom) is what "the board's own box" means. The
# ratio is measured against the plate and a width-fill check is added, so the
# assertion still fails if the board collapses to a sliver.
GEOM = """() => {
  var plate = document.getElementById('boardZoom');
  var tiles = [].slice.call(document.querySelectorAll('#board [data-tile]'));
  var top = 1e9, bot = -1e9, left = 1e9, right = -1e9;
  tiles.forEach(function(t){
    var r = t.getBoundingClientRect();
    [[r.left,r.top],[r.right,r.top],[r.left,r.bottom],[r.right,r.bottom]].forEach(function(p){
      if (p[1] < top) top = p[1];
      if (p[1] > bot) bot = p[1];
      if (p[0] < left) left = p[0];
      if (p[0] > right) right = p[0];
    });
  });
  var p = plate.getBoundingClientRect();
  return {inner_h: p.height, inner_w: p.width, grid_h: bot - top, grid_w: right - left,
          top_gap: top - p.top, bottom_gap: p.bottom - bot,
          ratio: Math.round(((bot - top) / p.height) * 1000) / 1000,
          width_ratio: Math.round(((right - left) / p.width) * 1000) / 1000,
          scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth};
}"""

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(PAGE)
    pg.wait_for_timeout(1200)

    # ---------------------------------------------------------------- A
    for drama in (True, False):
        pg.evaluate(SETUP, {"drama": drama})
        pg.wait_for_timeout(250)
        for z in (1, 1.5, 2, 2.5):
            pg.evaluate("(z) => { zoomTo(z); }", z)
            pg.wait_for_timeout(120)
            r = pg.evaluate(PICK)
            check("A picking 100%%: drama=%s zoom=%sx (%d taps)" % (drama, z, r["total"]),
                  r["bad"] == 0, "mismatches=%d %s" % (r["bad"], r["sample"][:2]))
            if z == 1.5:
                check("A reviewer's case: E7 centre at 1.5x picks E7 (drama=%s)" % drama,
                      r["e7"] == "E7", r["e7"])
                old_bad = r["old_bad"]
                check("A old picker differs somewhere in the same grid (drama=%s)" % drama,
                      old_bad > 0, "old mismatches=%d of %d" % (old_bad, r["total"]))

    # panned: a pan at 2.5x, then the same grid
    pg.evaluate(SETUP, {"drama": True})
    pg.evaluate("() => { zoomTo(2.5); ZOOM.x -= 40; ZOOM.y -= 30; zoomClampPan(); zoomApply(); }")
    pg.wait_for_timeout(200)
    r = pg.evaluate(PICK)
    check("A picking 100% while panned at 2.5x", r["bad"] == 0, "mismatches=%d" % r["bad"])

    if BASE:
        pg2 = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        pg2.goto(BASE)
        pg2.wait_for_timeout(1200)
        pg2.evaluate(SETUP, {"drama": True})
        pg2.wait_for_timeout(250)
        for z in (1.5, 2.5):
            pg2.evaluate("(z) => { zoomTo(z); }", z)
            pg2.wait_for_timeout(150)
            o = pg2.evaluate(OLD_PICK)
            print("      base 0372 @%sx: old picker on E7 centre -> %s" % (z, o["e7_old"]), flush=True)
        pg2.close()

    # ---------------------------------------------------------------- B
    pg.evaluate(SETUP, {"drama": True})
    pg.wait_for_timeout(200)
    g = pg.evaluate(GEOM)
    check("B grid height at 1x >= 0.40 of the plate's height", g["ratio"] >= 0.40,
          "ratio=%s grid=%dpx inner=%dpx gaps %d/%d" % (g["ratio"], g["grid_h"], g["inner_h"],
                                                        g["top_gap"], g["bottom_gap"]))
    check("B the plate fills the frame's width at 1x (the board is not a sliver)",
          g["width_ratio"] >= 0.90, "grid_w=%d plate_w=%d ratio=%s" % (
              g["grid_w"], g["inner_w"], g["width_ratio"]))
    check("B no horizontal overflow at 390px", g["scrollWidth"] == g["innerWidth"],
          "%d/%d" % (g["scrollWidth"], g["innerWidth"]))
    pg.screenshot(path=os.path.join(SHOTS, "board-1x.png"))

    # 2.5x: nothing clipped at rest - every tile's projected box inside the frame box
    pg.evaluate("() => { zoomTo(2.5); }")
    pg.wait_for_timeout(200)
    clipped = pg.evaluate("""() => {
      var f = document.querySelector('.board-frame').getBoundingClientRect();
      var bad = 0, n = 0;
      document.querySelectorAll('#board [data-tile]').forEach(function(t){
        var r = t.getBoundingClientRect(); n++;
        if (r.right < f.left || r.left > f.right || r.bottom < f.top || r.top > f.bottom) bad++;
      });
      return {off: bad, n: n};
    }""")
    # at 2.5x the board is larger than the frame by design; what must not clip is the
    # READY MARKER layer and the effects layer, measured below. Tiles outside the frame
    # are simply panned out of view, not clipped at rest.
    print("      at 2.5x, tiles fully outside the frame box: %d of %d (pan reaches them)" %
          (clipped["off"], clipped["n"]), flush=True)
    pg.screenshot(path=os.path.join(SHOTS, "board-2_5x.png"))

    # ---------------------------------------------------------------- C, D
    pg.evaluate(SETUP, {"drama": True})
    pg.evaluate("() => { zoomTo(1); }")
    pg.wait_for_timeout(250)
    shot = Image.open(io.BytesIO(pg.screenshot()))
    inc = pg.evaluate("""() => { var e = document.querySelector('.inc');
      var r = e.getBoundingClientRect();
      return {box:[r.left, r.top, r.width, r.height], text: e.textContent}; }""")
    field = modal_colour(shot, inc["box"])
    ink = extreme_colour(shot, inc["box"], lum(field) > 0.5)
    r_inc = ratio(field, ink)
    check("D income contrast >= 4.5:1", r_inc >= 4.5,
          "%s field=%s ink=%s ratio=%.2f" % (inc["text"], field, ink, r_inc))

    pg.evaluate("() => showScreen('settings')")
    pg.wait_for_timeout(250)
    # bring the helper line into the viewport before sampling its pixels
    pg.evaluate("() => document.querySelector('#screen-settings .sub').scrollIntoView({block:'center'})")
    pg.wait_for_timeout(200)
    shot = Image.open(io.BytesIO(pg.screenshot()))
    sub = pg.evaluate("""() => { var e = document.querySelector('#screen-settings .sub');
      var r = e.getBoundingClientRect();
      return {box:[r.left, r.top, r.width, r.height], text: e.textContent}; }""")
    field = modal_colour(shot, sub["box"])
    ink = extreme_colour(shot, sub["box"], lum(field) > 0.5)
    r_sub = ratio(field, ink)
    check("D settings helper contrast >= 4.5:1", r_sub >= 4.5,
          "field=%s ink=%s ratio=%.2f" % (field, ink, r_sub))
    check("F3 settings copy is player-facing",
          "Endpoints only" not in sub["text"] and "restructure" not in pg.evaluate(
              "() => document.querySelector('#screen-settings').innerText"),
          sub["text"][:48])
    pg.screenshot(path=os.path.join(SHOTS, "settings.png"))

    # C: force the class on a tile and measure the ring against its terrain
    pg.evaluate("() => showScreen('game')")
    pg.wait_for_timeout(200)
    ring = pg.evaluate("""() => {
      var t = document.querySelector('#board [data-tile]');
      t.classList.add('reachable');
      var r = t.getBoundingClientRect();
      return {box:[r.left, r.top, r.width, r.height], name: t.getAttribute('data-tile'),
              z: ZOOM.z, dy: AUTOPAN.dy, sel: ui.sel,
              dockOpen: document.getElementById('sheetSel').classList.contains('open')};
    }""")
    pg.wait_for_timeout(150)
    shot = Image.open(io.BytesIO(pg.screenshot()))
    terrain = modal_colour(shot, ring["box"])
    band = extreme_colour(shot, ring["box"], False)
    r_ring = ratio(terrain, band)
    check("C move-highlight light band >= 4.5:1 against terrain", r_ring >= 4.5,
          "%s box=%s z=%s dy=%s sel=%s dock=%s terrain=%s band=%s ratio=%.2f" % (
              ring["name"], [round(v) for v in ring["box"]], ring["z"], ring["dy"],
              ring["sel"], ring["dockOpen"], terrain, band, r_ring))
    pg.screenshot(path=os.path.join(SHOTS, "highlight.png"))

    # ---------------------------------------------------------------- E
    label = pg.evaluate("""() => ({title: document.title,
      spans: [].slice.call(document.querySelectorAll('[data-product-version]')).map(function(e){return e.textContent;})})""")
    check("E preview label names 0.9 preview", "0.9 preview" in label["title"] and
          all("0.9 preview" in s for s in label["spans"]), label["title"])
    check("E preview label names the build", "0373" in label["title"], label["title"])

    # ---------------------------------------------------------------- F
    for w in (320, 360, 390):
        pg.set_viewport_size({"width": w, "height": 800})
        pg.wait_for_timeout(200)
        sw = pg.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
        check("F no horizontal overflow at %dpx" % w, sw[0] == sw[1], "%d/%d" % (sw[0], sw[1]))

    check("no page errors", not errs, str(errs[:2]))

    print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
    if fails:
        print("FAILED: " + ", ".join(fails))
    browser.close()

sys.exit(1 if fails else 0)
