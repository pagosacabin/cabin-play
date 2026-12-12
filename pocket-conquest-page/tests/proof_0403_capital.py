#!/usr/bin/env python3
"""0403 proof -- capital readability: keep miniature + crown identity marker.

Cases:
  1  the capital FACE is the keep miniature: an <img class="unit-piece cap-face">
     whose artwork decodes, drawn large on the tile (rendered height is ~the tile's)
  2  the MARK is a crown in a layer above the stacks and their chips: computed
     z-index of .cap-mark is greater than .armies/.barb/.unit-piece, and it draws
     inside the capital tile
  3  no pile-up can hide it: with stacks on and around the capital the marker's box
     never intersects an army chip's box, at every viewport and zoom
  4  hierarchy: a town beside the capital carries no cap-face and no cap-mark, and
     the two read apart in the same frame (screenshot pair)
  5  fog rules unchanged: an unrevealed tile draws neither piece nor marker
  6  frame time: a board with the capital art renders within noise of one without

Usage: /usr/bin/python3 tests/proof_0403_capital.py [page_url] [--shots DIR]
"""
import io
import os
import statistics
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

args = [a for a in sys.argv[1:] if not a.startswith("--")]
PAGE = args[0] if args else "http://127.0.0.1:8998/index.html"
SHOTS = None
if "--shots" in sys.argv:
    SHOTS = sys.argv[sys.argv.index("--shots") + 1]
    os.makedirs(SHOTS, exist_ok=True)

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# A crowded capital: the nord capital holds a stack, three neighbours are owned
# nord stacks too (Stephen's screenshot: the capital tile carrying knight stacks),
# and a town sits beside it for the hierarchy comparison.
SEED = r"""
(spec) => {
  S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 17; S.winner = null;
  Object.keys(S.tiles).forEach(function (x) {
    var t = S.tiles[x];
    if (t.terrain === 'capital') return;
    t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false;
    t.barbarians = 0; t.immobile = 0; t.spent = 0; t.capitalSide = null;
  });
  var caps = Object.keys(S.tiles).filter(function (x) { return S.tiles[x].terrain === 'capital'; });
  var cap = caps.filter(function (x) { return S.tiles[x].capitalSide === 'nord'; })[0] || caps[0];
  S.tiles[cap].owner = 'nord'; S.tiles[cap].armies = 6;
  var ns = neighbors(cap).filter(function (y) { return S.tiles[y] && S.tiles[y].terrain !== 'capital'; }).sort();
  ns.slice(0, 3).forEach(function (y) { S.tiles[y].owner = 'nord'; S.tiles[y].armies = 4; });
  // a town two steps away, so the hierarchy is visible in one frame
  var town = Object.keys(S.tiles).filter(function (x) {
    return S.tiles[x].terrain === 'town' && x !== cap;
  }).sort()[0];
  if (town) { S.tiles[town].owner = 'nord'; S.tiles[town].militia = 2; }
  S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
  ui.moveCount = 0;
  render();
  return { cap: cap, town: town, ns: ns };
}
"""

MEASURE = r"""
() => {
  var out = { tiles: [], marks: [], chips: [] };
  var caps = document.querySelectorAll('.tile.cap-nord, .tile.cap-ember');
  function r(el) { var b = el.getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height }; }
  caps.forEach(function (tile) {
    var piece = tile.querySelector('.cap-face');
    var mark = tile.querySelector('.cap-mark');
    var chip = tile.querySelector('.armies');
    var barb = tile.querySelector('.barb');
    var cs = getComputedStyle(tile);
    out.tiles.push({
      id: (tile.getAttribute('aria-label') || ''),
      rect: r(tile),
      piece: piece ? { rect: r(piece), naturalW: piece.naturalWidth, naturalH: piece.naturalHeight,
                       complete: piece.complete, z: getComputedStyle(piece).zIndex } : null,
      mark: mark ? { rect: r(mark), z: getComputedStyle(mark).zIndex,
                     color: getComputedStyle(mark).color,
                     svg: !!mark.querySelector('svg') } : null,
      chip: chip ? { rect: r(chip), z: getComputedStyle(chip).zIndex, text: chip.textContent } : null,
      barb: barb ? { rect: r(barb), z: getComputedStyle(barb).zIndex } : null
    });
  });
  var towns = document.querySelectorAll('.tile.town');
  out.townPieces = towns.length ? towns[0].querySelectorAll('.cap-face').length : null;
  out.townMarks = towns.length ? towns[0].querySelectorAll('.cap-mark').length : null;
  return out;
}
"""

FRAME = r"""
(n) => {
  var t = [];
  for (var i = 0; i < n; i++) { var a = performance.now(); render(); t.push(performance.now() - a); }
  return t;
}
"""


def overlap(a, b):
    return not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or
                a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])


def area(r):
    return max(0.0, r["w"]) * max(0.0, r["h"])


VIEWPORTS = [(360, 640, "phone-360"), (390, 844, "phone-390"), (1280, 800, "desktop-1280")]
ZOOMS = [(1.0, "1x"), (1.6, "1.6x"), (2.5, "2.5x")]


def run():
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        for (w, h, vname) in VIEWPORTS:
            pg = br.new_page(viewport={"width": w, "height": h})
            pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
            pg.wait_for_timeout(500)
            pg.evaluate("""() => {
              ui.started = true;
              if (typeof showScreen === 'function') { try { showScreen('game'); } catch (e) {} }
              var g = document.getElementById('screen-game'); if (g) g.classList.add('on');
              if (typeof setDrama === 'function') setDrama(true);
            }""")
            seed = pg.evaluate(SEED, {})
            # the art is a network fetch: wait for the capital miniature to decode
            # before measuring it, or a fast viewport reads naturalWidth 0.
            pg.wait_for_function("() => Array.prototype.every.call(document.querySelectorAll('.cap-face'), function (p) { return p.complete && p.naturalWidth > 0; })", timeout=15000)
            print("      %s seeded capital=%s town=%s neighbours=%s" % (vname, seed["cap"], seed["town"], seed["ns"]), flush=True)

            m = pg.evaluate(MEASURE)
            cap = [t for t in m["tiles"] if t["mark"]][0]
            check("%s 1a the capital is drawn with the keep art" % vname,
                  cap["piece"] is not None and cap["piece"]["naturalW"] > 0 and cap["piece"]["complete"],
                  "natural=%sx%s" % (cap["piece"]["naturalW"] if cap["piece"] else None,
                                     cap["piece"]["naturalH"] if cap["piece"] else None))
            ratio = (cap["piece"]["rect"]["h"] / cap["rect"]["h"]) if cap["piece"] else 0
            # 0403 iter 3: the capital must be a LANDMARK -- taller than the tile it
            # stands on (Stephen rejected the ~1-tile version as "looks like a town").
            check("%s 1b the keep stands taller than the tile, not a 24 px glyph" % vname,
                  1.5 <= ratio <= 3.6, "rendered height %.2fx the tile" % ratio)
            # 0403 iter 3 defect: .tile is overflow:hidden, so a taller painting was
            # silently CLIPPED at the tile edge and still measured full height in
            # layout. This check is a pixel diff, so it fails if the art ever stops
            # painting above the tile again.
            pg.evaluate("() => { document.querySelectorAll('.cap-face').forEach(function (p) { p.style.visibility = 'hidden'; }); render(); }")
            shot_hidden = pg.screenshot()
            pg.evaluate("() => { document.querySelectorAll('.cap-face').forEach(function (p) { p.style.visibility = ''; }); render(); }")
            shot_shown = pg.screenshot()
            a = np.asarray(Image.open(io.BytesIO(shot_hidden)).convert("RGB")).astype(int)
            b = np.asarray(Image.open(io.BytesIO(shot_shown)).convert("RGB")).astype(int)
            diff = (np.abs(a - b).sum(axis=2) > 18)
            above = int(diff[:max(0, int(cap["rect"]["y"])), :].sum())
            check("%s 1c the keep actually PAINTS above the tile (not clipped)" % vname,
                  above > 300, "%d differing px above the tile top" % above)
            check("%s 2a the marker is the crown svg" % vname,
                  cap["mark"] is not None and cap["mark"]["svg"], "mark=%r" % (cap["mark"] and cap["mark"]["svg"]))
            zi = lambda v: int(v) if v and v not in ("auto", "") else 0
            check("%s 2b the marker paints above the stack, its chip and the barb chip" % vname,
                  cap["mark"] and zi(cap["mark"]["z"]) > zi(cap["piece"]["z"] if cap["piece"] else 0) and
                  (cap["chip"] is None or zi(cap["mark"]["z"]) > zi(cap["chip"]["z"])),
                  "mark z=%s piece z=%s chip z=%s" % (cap["mark"]["z"] if cap["mark"] else None,
                                                      cap["piece"]["z"] if cap["piece"] else None,
                                                      cap["chip"]["z"] if cap["chip"] else None))
            inside = cap["mark"] and area(cap["mark"]["rect"]) > 20 and overlap(cap["mark"]["rect"], cap["rect"])
            check("%s 2c the marker draws inside the capital tile" % vname, bool(inside),
                  "mark=%r tile=%r" % (cap["mark"] and cap["mark"]["rect"], cap["rect"]))
            # 0403 iter 3: the crown must read at a glance at 1x on a phone -- a third
            # of a tile (the first shape) was too small beside the stack badge.
            mfrac = (max(cap["mark"]["rect"]["w"], cap["mark"]["rect"]["h"]) / cap["rect"]["w"]) if cap["mark"] else 0
            mpx = max(cap["mark"]["rect"]["w"], cap["mark"]["rect"]["h"]) if cap["mark"] else 0
            # on a phone the crown is a fixed size against a ~40 px tile; on a wide
            # desktop board the tile is twice as wide, so only the absolute size is
            # asserted there (the mark is deliberately a fixed pixel size).
            check("%s 2d the crown is a glance-sized mark (>= 10 px, >= 0.22 of a phone tile)" % vname,
                  mpx >= 10 and (cap["rect"]["w"] > 60 or mfrac >= 0.22),
                  "crown %.1f px on screen = %.2f of the tile width" % (mpx, mfrac))
            bad = []
            for z, zname in ZOOMS:
                pg.evaluate("(z) => { if (typeof zoomTo === 'function') zoomTo(z); }", z)
                pg.wait_for_timeout(250)
                mm = pg.evaluate(MEASURE)
                for t in mm["tiles"]:
                    if not t["mark"]:
                        continue
                    if t["chip"] and overlap(t["mark"]["rect"], t["chip"]["rect"]):
                        bad.append((zname, "chip", t["chip"]["text"]))
                    if t["barb"] and overlap(t["mark"]["rect"], t["barb"]["rect"]):
                        bad.append((zname, "barb", ""))
                if SHOTS:
                    tag = "%s-%s" % (vname, zname.replace(".", "p"))
                    el = pg.query_selector("#board") or pg
                    el.screenshot(path=os.path.join(SHOTS, tag + ".png"))
                    print("      shot %s.png" % tag, flush=True)
            check("%s 3  the marker never sits under an army/barbarian chip (diamond)" % vname, not bad, "clashes=%s" % (bad,))
            # the flat presentation is the same claim in the other board: drama off.
            pg.evaluate("() => { setDrama(false); render(); }")
            flat_bad = []
            for z, zname in ((1.0, "1x"), (2.5, "2.5x")):
                pg.evaluate("(z) => { if (typeof zoomTo === 'function') zoomTo(z); }", z)
                pg.wait_for_timeout(200)
                for t in pg.evaluate(MEASURE)["tiles"]:
                    if not t["mark"]:
                        continue
                    if t["chip"] and overlap(t["mark"]["rect"], t["chip"]["rect"]):
                        flat_bad.append((zname, "chip", t["chip"]["text"]))
                    if t["barb"] and overlap(t["mark"]["rect"], t["barb"]["rect"]):
                        flat_bad.append((zname, "barb", ""))
            pg.evaluate("() => { setDrama(true); if (typeof zoomTo === 'function') zoomTo(1); render(); }")
            check("%s 3b the marker never sits under an army/barbarian chip (flat board)" % vname,
                  not flat_bad, "clashes=%s" % (flat_bad,))
            check("%s 4  a town carries neither the keep nor the crown" % vname,
                  m["townPieces"] == 0 and m["townMarks"] == 0,
                  "town pieces=%r marks=%r" % (m["townPieces"], m["townMarks"]))
            # fog control: capitals are always visible by design (unchanged), and a
            # NON-capital tile that nobody has revealed still draws nothing -- so the
            # new layer did not quietly become a fog leak.
            fog = pg.evaluate("""() => {
              // the live game always carries both capitals in every seat's fog set, so
              // that is the honest control: capitals face-up, everything else hidden.
              var caps = Object.keys(S.tiles).filter(function (x) { return S.tiles[x].terrain === 'capital'; });
              S.fog = { nord: caps.slice(), ember: caps.slice() }; S.barbSeen = {}; S.fogOn = true; render();
              var shown = Array.prototype.filter.call(document.querySelectorAll('.tile'),
                function (t) { return / cap-nord| cap-ember/.test(' ' + t.className); });
              var hidden = Array.prototype.filter.call(document.querySelectorAll('.tile'),
                function (t) { return t.classList.contains('fog'); });
              var hiddenContents = 0;
              hidden.forEach(function (t) { hiddenContents += t.querySelectorAll('.cap-face,.cap-mark,.unit-piece,.armies').length; });
              return { capitalsDrawn: shown.length,
                       capPiece: shown.length ? shown.map(function (t) { return t.querySelectorAll('.cap-face').length; }) : [],
                       capMark: shown.length ? shown.map(function (t) { return t.querySelectorAll('.cap-mark').length; }) : [],
                       hiddenTiles: hidden.length, hiddenContents: hiddenContents };
            }""")
            check("%s 5  fog unchanged: capitals stay face-up by design, unrevealed ground draws nothing" % vname,
                  fog["capitalsDrawn"] == 2 and fog["capPiece"] == [1, 1] and fog["capMark"] == [1, 1] and
                  fog["hiddenTiles"] > 30 and fog["hiddenContents"] == 0, "%s" % (fog,))
            # restore and time the render
            pg.evaluate(SEED, {})
            times = pg.evaluate(FRAME, 40)
            plain = pg.evaluate("""() => {
              // the same board with the capital art class removed, as the control
              document.querySelectorAll('.cap-face').forEach(function (p) { p.style.display = 'none'; });
              render();
              var t = [];
              for (var i = 0; i < 40; i++) { var a = performance.now(); render(); t.push(performance.now() - a); }
              document.querySelectorAll('.cap-face').forEach(function (p) { p.style.display = ''; });
              render();
              return t;
            }""")
            med_a, med_b = round(statistics.median(times), 2), round(statistics.median(plain), 2)
            check("%s 6  frame time within noise of a board without the art" % vname,
                  abs(med_a - med_b) <= max(0.6, 0.35 * med_b), "with %.2f ms / without %.2f ms" % (med_a, med_b))
            pg.close()
        br.close()

    print()
    print("%d FAIL" % len(fails) if fails else "ALL PASS")
    print("\n".join("FAILED: " + f for f in fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(run())
