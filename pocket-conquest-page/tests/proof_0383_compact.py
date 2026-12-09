#!/usr/bin/env python3
"""0383 proof -- compact, dark selection sheet with board auto-pan on select.

Criteria (task 0383):
  1  sheet height in the fullest state (town: build + move) <= 35% of the
     viewport at 360x640 and <= 40% at the phone viewport, before/after stated
  2  zero scrollable overflow in every selection state; every control >= 44 px
  3  auto-pan: after a selection in each board corner region (6x5 / 7x7 / 8x8)
     the selected tile's rect lies fully inside the visible band above the sheet
     (tile rect vs sheet top reported); a selection change re-pans; closing the
     sheet does not move the board
  4  panel background is dark (computed value), every text element >= 4.5:1
     (computed ratios), Build 1 is the gold primary action
  5  0382 geometry intact: frame bottom at the viewport bottom, bar background
     alpha 0, dock hidden with nothing selected; 0373 hit-testing green
  6  screenshots: town selected, stack selected, nothing selected

Usage: /usr/bin/python3 tests/proof_0383_compact.py [page_url] [--shots DIR]
Exit 0 only when every check passes.
"""
import os
import re
import sys

import numpy as np
from playwright.sync_api import sync_playwright

ARGS, FLAGS = [], {}
_argv = sys.argv[1:]
i = 0
while i < len(_argv):
    a = _argv[i]
    if a.startswith("--"):
        k, eq, v = a[2:].partition("=")
        if not eq and i + 1 < len(_argv) and not _argv[i + 1].startswith("--"):
            i += 1
            v = _argv[i]
        FLAGS[k] = v
    else:
        ARGS.append(a)
    i += 1
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8991/index.html"
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0383/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]
VPS = [(360, 640), (384, 832), (1280, 800)]
BOARDS = ["6x5", "7x7", "8x8"]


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


def parse_rgb(s):
    m = re.match(r"rgba?\(([^)]+)\)", s or "")
    if not m:
        return None
    parts = [float(x) for x in m.group(1).replace("/", " ").split(",")]
    return parts[:3] + ([parts[3]] if len(parts) > 3 else [1.0])


SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', o.board || '7x7');
  localStorage.setItem('pc-drama', 'off');
  localStorage.removeItem('pc-save');
  try { setDrama(false); } catch (e) {}
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 8;
  S.fogOn = false; S.fog = { nord: [], ember: [] };
  S.gold = { nord: 40, ember: 20 };
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
    t.acquiredPly = -1; t.capitalSide = null;
  });
  var ids = Object.keys(S.tiles).sort();
  /* the fullest state Stephen hit: a town that can build AND holds a movable stack */
  ids.forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain === 'capital') { t.terrain = 'plains'; }
  });
  S.tiles[ids[0]].terrain = 'town'; S.tiles[ids[0]].owner = 'nord';
  S.tiles[ids[0]].militia = 2; S.tiles[ids[0]].armies = 3;
  S.tiles[ids[0]].acquiredPly = -1;
  S.tiles[ids[ids.length - 1]].terrain = 'plains';
  S.tiles[ids[ids.length - 1]].owner = 'nord';
  S.tiles[ids[ids.length - 1]].armies = 2;
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false;
  ui.pendingAttack = null; ui.locked = false;
  showScreen('game'); zoomReset(); render();
  var dk = document.getElementById('sheetSel');
  if (dk.classList.contains('open')) dk.querySelector('.sh').click();
  return ids[0];
}"""

# make one tile the fullest-state selection and let the dock auto-open on it
SELECT = """(id) => {
  ui.sel = null; render();
  ui.sel = id; ui.moveCount = 99; ui.pendingAttack = null; render();
  var d = document.getElementById('sheetSel');
  if (!d.classList.contains('open')) d.querySelector('.sh').click();
  return true;
}"""

# the tile ids in the four corner regions of the current board
CORNERS = """() => {
  var ids = Object.keys(S.tiles).sort();
  var xs = ids.map(function (i) { return i.charCodeAt(0); });
  var ys = ids.map(function (i) { return parseInt(i.slice(1), 10); });
  var c0 = String.fromCharCode(Math.min.apply(null, xs)), c1 = String.fromCharCode(Math.max.apply(null, xs));
  var r0 = Math.min.apply(null, ys), r1 = Math.max.apply(null, ys);
  return [[c0, r0], [c1, r0], [c0, r1], [c1, r1]].map(function (p) { return p[0] + p[1]; });
}"""

MAKE_TOWN = """(id) => {
  var t = S.tiles[id];
  t.terrain = 'town'; t.owner = 'nord'; t.militia = 2; t.armies = 3; t.acquiredPly = -1;
  S.gold.nord = 40;
  ui.sel = null; render();
  return true;
}"""

MEASURE = """() => {
  function r(el) { if (!el) return null; var b = el.getBoundingClientRect();
    return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; }
  var game = document.getElementById('screen-game');
  var frame = game.querySelector('.board-frame');
  var bar = document.getElementById('gameBar');
  var hud = game.querySelector('.ghud');
  var dock = document.getElementById('sheetSel');
  var body = dock.querySelector('.shbody');
  var tileId = ui.sel;
  var tile = tileId ? document.querySelector('#board [data-tile="' + tileId + '"]') : null;
  var plate = document.getElementById('boardZoom');
  var ds = getComputedStyle(dock);
  return {
    vw: innerWidth, vh: innerHeight,
    scrollW: document.documentElement.scrollWidth,
    scrollH: document.documentElement.scrollHeight,
    frame: r(frame), bar: r(bar), hud: r(hud), dock: r(dock), plate: r(plate),
    tile: r(tile), tileId: tileId, sel: ui.sel,
    dockOpen: dock.classList.contains('open'),
    dockIdle: dock.classList.contains('idle'),
    dockDisplay: ds.display,
    dockBg: ds.backgroundColor + '|' + ds.backgroundImage,
    bodyScroll: body ? body.scrollHeight : 0,
    bodyClient: body ? body.clientHeight : 0,
    apdy: AUTOPAN.dy, zoom: ZOOM.z,
    barBg: getComputedStyle(bar).backgroundColor + '|' + getComputedStyle(bar).backgroundImage,
    controls: [].slice.call(dock.querySelectorAll('button')).filter(function (b) {
      return b.offsetParent !== null;
    }).map(function (b) {
      var r2 = b.getBoundingClientRect();
      return {id: b.id || b.className, w: r2.width, h: r2.height};
    })
  };
}"""

COLORS = """() => {
  function bgOf(el) {
    var n = el;
    while (n && n !== document.documentElement) {
      var c = getComputedStyle(n).backgroundImage;
      var v = getComputedStyle(n).backgroundColor;
      if (c && c !== 'none') return v === 'rgba(0, 0, 0, 0)' ? c : c + ' ' + v;
      if (v && v !== 'rgba(0, 0, 0, 0)') return v;
      n = n.parentElement;
    }
    return 'rgb(255,255,255)';
  }
  function pick(sel) {
    var el = document.querySelector(sel);
    if (!el) return null;
    var cs = getComputedStyle(el);
    return {sel: sel, color: cs.color, bg: bgOf(el), text: (el.textContent || '').trim().slice(0, 40),
            weight: cs.fontWeight};
  }
  return {
    panel: pick('#sheetSel .panel'),
    summary: pick('#sheetSel .summary'),
    where: pick('#sheetSel .summary .where'),
    note: pick('#sheetSel .note'),
    treasure: pick('#sheetSel .tre'),
    build1: pick('#sheetSel #buildBtn'),
    buildMax: pick('#sheetSel #buildMaxBtn'),
    chip: pick('#sheetSel .chip'),
    header: pick('#sheetSel .sh h2'),
    headerBox: pick('#sheetSel .sh'),
    dockBg: getComputedStyle(document.getElementById('sheetSel')).backgroundImage,
    dockBgColor: getComputedStyle(document.getElementById('sheetSel')).backgroundColor
  };
}"""

PICK = """() => {
  var board = document.getElementById('board');
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  var bad = [], total = 0;
  tiles.forEach(function (t) {
    var b = t.getBoundingClientRect();
    [[0.5,0.5],[0.25,0.25],[0.75,0.75]].forEach(function (f) {
      var x = b.left + b.width * f[0], y = b.top + b.height * f[1];
      if (y < 0 || y > innerHeight || x < 0 || x > innerWidth) return;
      var underSheet = y > document.getElementById('sheetSel').getBoundingClientRect().top;
      if (document.getElementById('sheetSel').classList.contains('open')) return;
      total++;
      var got = boardPickTile(x, y);
      if (got !== t.getAttribute('data-tile')) bad.push({want: t.getAttribute('data-tile'), got: got});
    });
  });
  return {total: total, bad: bad.length, sample: bad.slice(0, 4)};
}"""

WHITE = [255.0, 255.0, 255.0]


def eff(fg, bg):
    if fg and len(fg) > 3 and fg[3] < 1:
        return [fg[i] * fg[3] + bg[i] * (1 - fg[3]) for i in range(3)]
    return fg[:3] if fg else WHITE


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for vw, vh in VPS:
        tag = "%dx%d" % (vw, vh)
        print("\n=== " + tag)
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, has_touch=True,
                                  is_mobile=(vw < 700), device_scale_factor=1)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(PAGE, wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_timeout(1500)

        # ---- 2/4/5: nothing selected, every board size -------------------------
        for board in BOARDS:
            pg.evaluate(SETUP, {"board": board})
            pg.wait_for_timeout(300)
            m = pg.evaluate(MEASURE)
            check("%s %s: board-frame reaches the bottom edge" % (tag, board),
                  m["frame"]["b"] >= m["vh"] - 2, "frame_bottom=%.1f vh=%d" % (m["frame"]["b"], m["vh"]))
            check("%s %s: dock hidden with nothing selected" % (tag, board),
                  (m["dockDisplay"] == "none" or m["dockIdle"]) and not m["dockOpen"],
                  "display=%s idle=%s open=%s" % (m["dockDisplay"], m["dockIdle"], m["dockOpen"]))
            check("%s %s: bar still zero-opacity" % (tag, board),
                  "rgba(0, 0, 0, 0)" in m["barBg"] and "none" in m["barBg"], m["barBg"])
            p = pg.evaluate(PICK)
            check("%s %s: 0373 hit-testing green on the new geometry" % (tag, board),
                  p["bad"] == 0 and p["total"] > 20,
                  "%d samples, %d bad %s" % (p["total"], p["bad"], p["sample"]))
            pg.screenshot(path=os.path.join(SHOTS, "0383-%s-%s-empty.png" % (tag, board)))

        # ---- 1/2/4: the fullest state (town with build + move) -----------------
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(250)
        town = pg.evaluate(CORNERS)[0]
        pg.evaluate(MAKE_TOWN, town)
        pg.evaluate(SELECT, town)
        pg.wait_for_timeout(450)
        m = pg.evaluate(MEASURE)
        dock_h = m["dock"]["h"]
        pct = 100.0 * dock_h / m["vh"]
        limit = 35.0 if (vw, vh) == (360, 640) else 40.0
        check("%s fullest: sheet height %.1f%% of viewport (cap %.0f%%)" % (tag, pct, limit),
              m["dockOpen"] and pct <= limit,
              "dock h=%.1f frame h=%.1f" % (dock_h, m["frame"]["h"] if m["frame"] else -1))
        check("%s fullest: dock body has no scrollable overflow" % tag,
              m["bodyScroll"] <= m["bodyClient"], "scroll=%d client=%d" % (m["bodyScroll"], m["bodyClient"]))
        small = ["%s %.0fx%.0f" % (c["id"], c["w"], c["h"]) for c in m["controls"]
                 if c["w"] < 44 or c["h"] < 44]
        check("%s fullest: every visible control is >= 44x44" % tag, not small, "; ".join(small))
        check("%s fullest: page does not scroll" % tag,
              m["scrollH"] <= m["vh"] and m["scrollW"] <= m["vw"],
              "%dx%d vs %dx%d" % (m["scrollW"], m["scrollH"], m["vw"], m["vh"]))
        # the tile is inside the band above the open sheet
        check("%s fullest: selected tile clears the open sheet" % tag,
              m["tile"] and m["tile"]["b"] <= m["dock"]["t"] + 1 and m["tile"]["t"] >= m["hud"]["b"] - 1,
              "tile=[%.1f..%.1f] sheet_top=%.1f hud_bottom=%.1f" % (
                  m["tile"]["t"], m["tile"]["b"], m["dock"]["t"], m["hud"]["b"]))
        c = pg.evaluate(COLORS)
        panel_bg = parse_rgb(c["panel"]["bg"].split("|")[0] if c["panel"] else "")
        # the panel background may be reported as a gradient chain; judge the flat colour it names
        bg_col = None
        m2 = re.findall(r"rgba?\([^)]+\)", c["panel"]["bg"] if c["panel"] else "")
        if m2:
            bg_col = parse_rgb(m2[-1])
        check("%s fullest: panel background is dark" % tag,
              bg_col is not None and lum(bg_col) < 0.12,
              "%s -> %.3f" % (c["panel"]["bg"][:60] if c["panel"] else "none", lum(bg_col) if bg_col else -1))
        ratios = {}
        for key in ("summary", "where", "note", "treasure", "build1", "buildMax", "chip", "header"):
            e = c.get(key)
            if not e:
                continue
            fg = parse_rgb(e["color"])
            bgs = re.findall(r"rgba?\([^)]+\)", e["bg"])
            bg = parse_rgb(bgs[-1]) if bgs else WHITE
            r = ratio(eff(fg, bg), bg[:3])
            ratios[key] = (r, e["text"])
            check("%s fullest: %s text %.2f:1 >= 4.5" % (tag, key, r), r >= 4.5,
                  "%r fg=%s bg=%s" % (e["text"][:24], e["color"], e["bg"][:40]))
        # Build 1 is the gold primary: its background is the gold ramp, not the bronze one
        gold = parse_rgb(re.findall(r"rgba?\([^)]+\)", c["build1"]["bg"])[-1]) if c["build1"] else None
        bronze = parse_rgb(re.findall(r"rgba?\([^)]+\)", c["buildMax"]["bg"])[-1]) if c["buildMax"] else None
        check("%s fullest: Build 1 is visually primary (gold) and Build max bronze" % tag,
              gold is not None and bronze is not None and lum(gold) > lum(bronze) * 2.2,
              "gold L=%.3f bronze L=%.3f" % (lum(gold) if gold else -1, lum(bronze) if bronze else -1))
        pg.screenshot(path=os.path.join(SHOTS, "0383-%s-town.png" % tag))

        # ---- 3: auto-pan at every corner, every board size ---------------------
        for board in BOARDS:
            pg.evaluate(SETUP, {"board": board})
            pg.wait_for_timeout(250)
            corners = pg.evaluate(CORNERS)
            moved_from = None
            for cid in corners:
                pg.evaluate(MAKE_TOWN, cid)
                pg.evaluate(SELECT, cid)
                pg.wait_for_timeout(320)
                mm = pg.evaluate(MEASURE)
                if not mm["tile"]:
                    check("%s %s %s: tile node exists" % (tag, board, cid), False, "no node")
                    continue
                inside = (mm["tile"]["t"] >= mm["hud"]["b"] - 1 and
                          mm["tile"]["b"] <= mm["dock"]["t"] + 1)
                check("%s %s %s: selected tile fully inside the band above the sheet" % (tag, board, cid),
                      mm["dockOpen"] and inside,
                      "tile=[%.1f..%.1f] sheet_top=%.1f hud_bottom=%.1f apdy=%d" % (
                          mm["tile"]["t"], mm["tile"]["b"], mm["dock"]["t"], mm["hud"]["b"], mm["apdy"]))
                moved_from = mm
            # selection change re-pans: the last corner produced a different dy than the first
            if moved_from is not None:
                first = corners[0]
                pg.evaluate(MAKE_TOWN, first)
                pg.evaluate(SELECT, first)
                pg.wait_for_timeout(300)
                a = pg.evaluate(MEASURE)
                last = corners[-1]
                pg.evaluate(MAKE_TOWN, last)
                pg.evaluate(SELECT, last)
                pg.wait_for_timeout(300)
                b = pg.evaluate(MEASURE)
                check("%s %s: a selection change re-pans" % (tag, board),
                      a["apdy"] != b["apdy"],
                      "%s dy=%d -> %s dy=%d" % (first, a["apdy"], last, b["apdy"]))
            # closing the sheet does not move the board
            before = pg.evaluate(MEASURE)
            pg.evaluate("() => { var d = document.getElementById('sheetSel'); d.querySelector('.sh').click(); }")
            pg.wait_for_timeout(350)
            after = pg.evaluate(MEASURE)
            check("%s %s: closing the sheet does not move the board" % (tag, board),
                  abs(before["plate"]["t"] - after["plate"]["t"]) < 1.5,
                  "plate top %.1f -> %.1f" % (before["plate"]["t"], after["plate"]["t"]))
            check("%s %s: the collapsed dock is a pill and the page does not scroll" % (tag, board),
                  (not after["dockOpen"]) and after["scrollH"] <= after["vh"],
                  "open=%s scrollH=%d vh=%d" % (after["dockOpen"], after["scrollH"], after["vh"]))

        # ---- 3b: a viewport change re-pans; a manual zoom keeps its framing -----
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(250)
        pg.evaluate("() => { zoomReset(); }")
        pick = pg.evaluate("""() => {
          zoomReset(); zoomTo(2, 120, 140);
          var top = document.querySelector('#screen-game .ghud').getBoundingClientRect().bottom + 2;
          var bottom = window.innerHeight - 90;
          var out = null;
          [].slice.call(document.querySelectorAll('#board [data-tile]')).forEach(function (t) {
            if (out) return;
            var r = t.getBoundingClientRect();
            var tt = S.tiles[t.getAttribute('data-tile')];
            if (tt.terrain === 'town') return;          /* a build tile would open the sheet */
            if (r.top >= top && r.bottom <= bottom) out = t.getAttribute('data-tile');
          });
          return {id: out, dy: AUTOPAN.dy};
        }""")
        if pick["id"]:
            pg.evaluate(SELECT, pick["id"])
            pg.wait_for_timeout(350)
            mm = pg.evaluate(MEASURE)
            check("%s: a manual zoom's framing is kept when the tile is already visible" % tag,
                  mm["apdy"] == pick["dy"] and mm["tile"] is not None,
                  "tile=%s dy %d -> %d" % (pick["id"], pick["dy"], mm["apdy"]))
        else:
            check("%s: a fully visible tile exists at 2x for the framing check" % tag, False, "none")

        # a taller viewport (rotation / window resize) must re-pan the selection
        pg.evaluate("() => { zoomReset(); }")
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(250)
        bottom_corner = pg.evaluate(CORNERS)[2]
        pg.evaluate(MAKE_TOWN, bottom_corner)
        pg.evaluate(SELECT, bottom_corner)
        pg.wait_for_timeout(350)
        before = pg.evaluate(MEASURE)
        pg.set_viewport_size({"width": vw, "height": vh + 140})
        pg.wait_for_timeout(600)
        after = pg.evaluate(MEASURE)
        check("%s: a viewport change re-pans the selection into the band" % tag,
              after["tile"] is not None and after["dockOpen"] and
              after["tile"]["t"] >= after["hud"]["b"] - 1 and after["tile"]["b"] <= after["dock"]["t"] + 1,
              "tile=[%.1f..%.1f] sheet_top=%.1f dy %d -> %d" % (
                  after["tile"]["t"] if after["tile"] else -1,
                  after["tile"]["b"] if after["tile"] else -1,
                  after["dock"]["t"], before["apdy"], after["apdy"]))
        pg.set_viewport_size({"width": vw, "height": vh})
        pg.wait_for_timeout(500)

        # ---- 6: stack-selected screenshot (collapsed pill) ---------------------
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(250)
        stack = pg.evaluate("""() => {
          var id = null;
          Object.keys(S.tiles).forEach(function (k) {
            var t = S.tiles[k];
            if (!id && t.owner === 'nord' && t.terrain !== 'town' && t.armies > 0) id = k;
          });
          ui.sel = id; ui.moveCount = 1; render();
          var d = document.getElementById('sheetSel');
          if (d.classList.contains('open')) d.querySelector('.sh').click();
          return id;
        }""")
        pg.wait_for_timeout(400)
        m = pg.evaluate(MEASURE)
        check("%s stack: board moved to keep the stack above the pill" % tag,
              m["tile"] is not None and m["tile"]["b"] <= m["bar"]["t"],
              "tile bottom=%.1f bar top=%.1f dy=%d" % (
                  m["tile"]["b"] if m["tile"] else -1, m["bar"]["t"], m["apdy"]))
        pg.screenshot(path=os.path.join(SHOTS, "0383-%s-stack.png" % tag))
        pg.evaluate("() => { ui.sel = null; render(); }")
        pg.wait_for_timeout(250)

        check("%s: no page errors" % tag, not errs, str(errs[:2]))
        ctx.close()

    browser.close()

print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
if fails:
    print("FAILURES:")
    for f in fails:
        print("  " + f)
sys.exit(1 if fails else 0)
