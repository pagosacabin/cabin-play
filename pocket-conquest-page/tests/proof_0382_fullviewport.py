#!/usr/bin/env python3
"""0382 proof -- board-first full-viewport layout: the board runs to every edge
and the action bar is zero-opacity, so the buttons float on the board.

Criteria (task 0382):
  1  board-frame.bottom and gband.bottom >= innerHeight - 2 at every viewport,
     with nothing selected and with a stack selected
  2  .gbar computed background fully transparent, no backdrop-filter, and the bar
     rect overlaps the frame (bar.top < frame.bottom)
  3  collapsed dock: no opaque strip (alpha 0 or display:none) with nothing
     selected; the open dock keeps its 0380 panel contrast (ratio stated)
  4  at 1x every tile clears the bar rect and the HUD rect on 6x5/7x7/8x8
     (min clearance reported); zoomed, pan reaches a tile under the bar strip
  5  0373 geometric hit-testing on the new geometry, including a tap between bar
     buttons landing on the board tile beneath
  6  existing suites green (run separately; see run_regressions_0382.sh) and the
     live 0.8 page md5 unchanged
  7  screenshots staged at each viewport: 1x nothing selected, and a stack
     selected with the dock open

Usage: /usr/bin/python3 tests/proof_0382_fullviewport.py [page_url] [--shots DIR]
Exit 0 only when every check passes.
"""
import io
import os
import sys

import numpy as np
from PIL import Image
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
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0382/shots")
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
  var a = ids[0], b = ids[ids.length - 1];
  S.tiles[a].terrain = 'town'; S.tiles[a].owner = 'nord'; S.tiles[a].name = 'A';
  S.tiles[a].militia = 2; S.tiles[a].armies = 3;
  S.tiles[b].terrain = 'plains'; S.tiles[b].owner = 'nord'; S.tiles[b].armies = 1;
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false;
  ui.pendingAttack = null;
  showScreen('game'); zoomReset(); render();
  var dk = document.getElementById('sheetSel');
  if (dk.classList.contains('open')) dk.querySelector('.sh').click();
  return true;
}"""

MEASURE = """() => {
  function rect(el) { if (!el) return null; var b = el.getBoundingClientRect();
    return [Math.round(b.left * 10) / 10, Math.round(b.top * 10) / 10,
            Math.round(b.width * 10) / 10, Math.round(b.height * 10) / 10]; }
  function r2(el) { if (!el) return null; var b = el.getBoundingClientRect();
    return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; }
  var game = document.getElementById('screen-game');
  var band = document.getElementById('gameBand');
  var frame = game.querySelector('.board-frame');
  var bar = document.getElementById('gameBar');
  var hud = game.querySelector('.ghud');
  var dock = document.getElementById('sheetSel');
  var cs = getComputedStyle(bar);
  var ds = getComputedStyle(dock);
  var tiles = [].slice.call(document.querySelectorAll('#board [data-tile]')).map(function (t) {
    var b = t.getBoundingClientRect();
    return {id: t.getAttribute('data-tile'), t: b.top, b: b.bottom, l: b.left, r: b.right,
            w: Math.round(b.width * 10) / 10, h: Math.round(b.height * 10) / 10};
  });
  return {
    vw: innerWidth, vh: innerHeight, scrollW: document.documentElement.scrollWidth,
    scrollH: document.documentElement.scrollHeight, scrollY: scrollY,
    band: r2(band), frame: r2(frame), bar: r2(bar), hud: r2(hud),
    dock: r2(dock), dockDisplay: ds.display, dockBg: ds.backgroundColor + '|' + ds.backgroundImage,
    dockOpen: dock.classList.contains('open'), dockIdle: dock.classList.contains('idle'),
    plate: r2(document.getElementById('boardZoom')),
    viewport: r2(document.getElementById('boardViewport')),
    barBg: cs.backgroundColor + '|' + cs.backgroundImage, barBd: cs.backdropFilter || cs.webkitBackdropFilter,
    barPos: cs.position, barPe: cs.pointerEvents,
    buttons: [].slice.call(bar.querySelectorAll('button')).map(function (e) {
      var b = e.getBoundingClientRect();
      return {id: e.id, l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height,
              pe: getComputedStyle(e).pointerEvents};
    }),
    tiles: tiles, z: ZOOM.z
  };
}"""

PICK = """() => {
  var board = document.getElementById('board');
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  var bad = [], total = 0;
  tiles.forEach(function (t) {
    var b = t.getBoundingClientRect();
    [[0.5,0.5],[0.25,0.25],[0.75,0.25],[0.75,0.75],[0.25,0.75]].forEach(function (f) {
      var x = b.left + b.width * f[0], y = b.top + b.height * f[1];
      if (y < 0 || y > innerHeight || x < 0 || x > innerWidth) return;
      total++;
      var got = boardPickTile(x, y);
      if (got !== t.getAttribute('data-tile')) bad.push({want: t.getAttribute('data-tile'), got: got, x: Math.round(x), y: Math.round(y)});
    });
  });
  return {total: total, bad: bad.length, sample: bad.slice(0, 4)};
}"""

# widest gap between two adjacent bar buttons, vertically inside the bar strip
GAP = """() => {
  var bar = document.getElementById('gameBar').getBoundingClientRect();
  var btns = [].slice.call(document.querySelectorAll('#gameBar button')).map(function (b) { return b.getBoundingClientRect(); })
    .sort(function (a, b) { return a.left - b.left; });
  var best = null;
  for (var i = 0; i + 1 < btns.length; i++) {
    var gap = btns[i + 1].left - btns[i].right;
    if (gap > 14 && (!best || gap > best.gap)) best = {gap: gap, x: (btns[i].right + btns[i + 1].left) / 2,
      y: (bar.top + bar.bottom) / 2};
  }
  return best;
}"""

TAP = """(p) => {
  var el = document.elementFromPoint(p.x, p.y);
  var t = el && el.closest ? el.closest('#board [data-tile]') : null;
  return {tile: t ? t.getAttribute('data-tile') : null, el: el ? (el.id || el.className || el.tagName) : null};
}"""

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for (vw, vh) in VPS:
        print("\n=== %dx%d" % (vw, vh))
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, has_touch=True,
                                  is_mobile=(vw < 700), device_scale_factor=1)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(PAGE, wait_until="load")
        pg.wait_for_timeout(900)
        tag = "%dx%d" % (vw, vh)

        # ---- 1/2/4/5: nothing selected, every board size -----------------------
        for board in BOARDS:
            pg.evaluate(SETUP, {"board": board})
            pg.wait_for_timeout(320)
            m = pg.evaluate(MEASURE)
            check("%s %s: board-frame reaches the bottom edge" % (tag, board),
                  m["frame"]["b"] >= m["vh"] - 2, "frame_bottom=%.1f vh=%d" % (m["frame"]["b"], m["vh"]))
            check("%s %s: the band reaches the bottom edge" % (tag, board),
                  m["band"]["b"] >= m["vh"] - 2, "band_bottom=%.1f" % m["band"]["b"])
            # The frame spans the screen's width; on a wide window the 0381
            # readability cap (620 px) still owns the plate's width (declared).
            span = min(m["vw"], 620) - 20
            check("%s %s: board-frame spans the usable width" % (tag, board),
                  m["frame"]["w"] >= span,
                  "frame=[%.1f..%.1f] w=%.1f vw=%d" % (m["frame"]["l"], m["frame"]["r"], m["frame"]["w"], m["vw"]))
            below = [t for t in m["tiles"] if t["b"] > m["bar"]["t"] - 2]
            underhud = [t for t in m["tiles"] if t["t"] < m["hud"]["b"] - 2]
            check("%s %s: every tile clears the bar at 1x" % (tag, board), not below,
                  "below=%d %s" % (len(below), below[:2]))
            check("%s %s: every tile clears the HUD at 1x" % (tag, board), not underhud,
                  "under_hud=%d %s" % (len(underhud), underhud[:2]))
            clear_bar = min([m["bar"]["t"] - t["b"] for t in m["tiles"]]) if m["tiles"] else -1
            clear_hud = min([t["t"] - m["hud"]["b"] for t in m["tiles"]]) if m["tiles"] else -1
            print("     tiles=%d %.1fx%.1f plate=%.0fx%.0f min_clear bar=%.1f hud=%.1f" % (
                len(m["tiles"]), m["tiles"][0]["w"], m["tiles"][0]["h"],
                m["plate"]["w"], m["plate"]["h"], clear_bar, clear_hud))
            check("%s %s: no page scroll" % (tag, board),
                  m["scrollW"] <= m["vw"] and m["scrollH"] <= m["vh"] and m["scrollY"] == 0,
                  "scroll=%dx%d inner=%dx%d" % (m["scrollW"], m["scrollH"], m["vw"], m["vh"]))
            if board == "7x7":
                pick = pg.evaluate(PICK)
                check("%s %s: geometric pick resolves every visible tile point" % (tag, board),
                      pick["bad"] == 0, "%d/%d bad %s" % (pick["bad"], pick["total"], pick["sample"][:2]))

        # ---- 2: zero-opacity bar ---------------------------------------------
        m = pg.evaluate(MEASURE)
        check("%s: the bar background is fully transparent" % tag,
              m["barBg"].split("|")[0] in ("rgba(0, 0, 0, 0)", "transparent")
              and m["barBg"].split("|")[1] == "none", m["barBg"])
        check("%s: the bar has no backdrop blur" % tag, m["barBd"] in (None, "", "none"), str(m["barBd"]))
        check("%s: the bar overlaps the frame (bar top < frame bottom)" % tag,
              m["bar"]["t"] < m["frame"]["b"], "bar_top=%.1f frame_bottom=%.1f" % (m["bar"]["t"], m["frame"]["b"]))
        check("%s: the bar nav takes no pointer events, its buttons do" % tag,
              m["barPe"] == "none" and all(b["pe"] == "auto" for b in m["buttons"]),
              "nav=%s buttons=%s" % (m["barPe"], [b["pe"] for b in m["buttons"]]))
        check("%s: four bar controls, each >= 44x44" % tag,
              len(m["buttons"]) == 4 and all(b["w"] >= 44 and b["h"] >= 44 for b in m["buttons"]),
              str([(b["id"], round(b["w"]), round(b["h"])) for b in m["buttons"]]))

        # ---- 3: collapsed dock hides; open dock keeps 0380 contrast -----------
        check("%s: collapsed dock with nothing selected shows no strip" % tag,
              m["dockDisplay"] == "none" or (m["dock"]["h"] == 0),
              "display=%s rect=%s idle=%s" % (m["dockDisplay"], [m["dock"]["w"], m["dock"]["h"]], m["dockIdle"]))

        # ---- 1 again: with a stack selected ----------------------------------
        sel = pg.evaluate("""() => {
          var id = null;
          Object.keys(S.tiles).forEach(function (k) {
            if (!id && S.tiles[k].owner === 'nord' && movable(S.tiles[k]) > 0 && S.tiles[k].terrain === 'plains') id = k;
          });
          ui.sel = null; render(); onTileTap(id); render();
          return {id: id, sel: ui.sel};
        }""")
        pg.wait_for_timeout(350)
        m2 = pg.evaluate(MEASURE)
        check("%s: with a stack selected the frame still reaches the bottom edge" % tag,
              m2["frame"]["b"] >= m2["vh"] - 2, "frame_bottom=%.1f sel=%s" % (m2["frame"]["b"], sel["sel"]))
        check("%s: a selection brings the dock pill back (not idle)" % tag,
              m2["dockDisplay"] != "none" and not m2["dockIdle"],
              "display=%s idle=%s h=%.0f" % (m2["dockDisplay"], m2["dockIdle"], m2["dock"]["h"]))
        check("%s: the collapsed dock pill is translucent, not an opaque strip" % tag,
              (m2["dockBg"].split("|")[0] in ("rgba(0, 0, 0, 0)", "transparent")
               or m2["dockBg"].split("|")[0].startswith("rgba")),
              m2["dockBg"])

        # open the dock by tapping its header, then measure its contrast
        pg.evaluate("() => { var d = document.getElementById('sheetSel'); if (!d.classList.contains('open')) d.querySelector('.sh').click(); }")
        pg.wait_for_timeout(350)
        dk = pg.evaluate("""() => {
          var d = document.getElementById('sheetSel');
          var body = d.querySelector('.shbody');
          var p = body.querySelector('p') || body.querySelector('.row .lbl') || body;
          var panel = body.querySelector('.panel') || body;
          function rgb(s) { var m = s.match(/[\\d.]+/g) || []; return [ +m[0], +m[1], +m[2] ]; }
          return {open: d.classList.contains('open'), ink: getComputedStyle(p).color,
                  bg: getComputedStyle(panel).backgroundColor, fs: getComputedStyle(p).fontSize,
                  h: d.getBoundingClientRect().height, top: d.getBoundingClientRect().top};
        }""")
        rc = ratio(tuple(int(x) for x in pg.evaluate("(s) => { var m = s.match(/[0-9.]+/g); return [+m[0], +m[1], +m[2]]; }", dk["ink"])),
                   tuple(int(x) for x in pg.evaluate("(s) => { var m = s.match(/[0-9.]+/g); return [+m[0], +m[1], +m[2]]; }", dk["bg"])))
        check("%s: the open dock keeps 0380 panel contrast (>= 4.5:1)" % tag,
              dk["open"] and rc >= 4.5, "ratio=%.2f ink=%s bg=%s" % (rc, dk["ink"], dk["bg"]))
        check("%s: the open dock is an overlay over the board (frame still reaches the bottom)" % tag,
              pg.evaluate(MEASURE)["frame"]["b"] >= vh - 2, "")

        # ---- 4b: zoomed pan reaches the strip under the bar -------------------
        pg.evaluate("() => { var d = document.getElementById('sheetSel'); if (d.classList.contains('open')) d.querySelector('.sh').click(); zoomTo(2.5); ZOOM.y = 0; zoomClampPan(); zoomApply(); }")
        pg.wait_for_timeout(250)
        under = pg.evaluate("""() => { var bar = document.getElementById('gameBar').getBoundingClientRect();
          var n = 0, best = null;
          [].forEach.call(document.querySelectorAll('#board [data-tile]'), function (t) {
            var b = t.getBoundingClientRect();
            if (b.bottom > bar.top + 2) n++;
            if (!best || b.bottom > best.bottom) best = {id: t.getAttribute('data-tile'), bottom: Math.round(b.bottom)};
          });
          return {n: n, best: best, barTop: Math.round(bar.top)}; }""")
        check("%s: at 2.5x the board is behind the bar strip" % tag, under["n"] > 0, str(under))

        # ---- 5: a tap between two bar buttons lands on the tile beneath ------
        gap = pg.evaluate(GAP)
        if gap:
            hit = pg.evaluate(TAP, gap)
            check("%s: a tap between bar buttons lands on a board tile" % tag,
                  bool(hit["tile"]), "gap=%s hit=%s" % (round(gap["gap"]), hit))
            pg.touchscreen.tap(int(gap["x"]), int(gap["y"]))
            pg.wait_for_timeout(250)
            sel2 = pg.evaluate("() => ui.sel")
            check("%s: tapping between bar buttons selects the tile beneath" % tag,
                  sel2 == hit["tile"], "want=%s got=%s" % (hit["tile"], sel2))
        else:
            check("%s: a tap between bar buttons lands on a board tile" % tag, False, "no gap found")

        # ---- 7: screenshots ---------------------------------------------------
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(350)
        pg.screenshot(path=os.path.join(SHOTS, "0382-%dx%d-empty.png" % (vw, vh)))
        pg.evaluate("""() => {
          var id = null;
          Object.keys(S.tiles).forEach(function (k) {
            if (!id && S.tiles[k].owner === 'nord' && S.tiles[k].terrain === 'town') id = k;
          });
          ui.sel = null; render(); onTileTap(id); render();
          var d = document.getElementById('sheetSel');
          if (!d.classList.contains('open')) d.querySelector('.sh').click();
        }""")
        pg.wait_for_timeout(400)
        pg.screenshot(path=os.path.join(SHOTS, "0382-%dx%d-selected.png" % (vw, vh)))
        check("%s: no page errors" % tag, not errs, str(errs[:2]))
        ctx.close()
    browser.close()

print("\n%d case(s), %d failed" % (TOTAL[0], len(fails)))
if fails:
    print("FAILED: " + "; ".join(fails))
sys.exit(1 if fails else 0)
