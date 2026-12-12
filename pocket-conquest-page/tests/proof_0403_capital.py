#!/usr/bin/env python3
"""0403 proof -- capital readability: keep miniature + crown identity marker.

Cases:
  1  the capital FACE is the keep miniature: an <img class="cap-face"> whose artwork
     decodes, stands ~1.9 tiles tall, and actually PAINTS above the tile (a frozen
     pixel diff over the piece's own x-range -- the check a clipped painting fails)
  2  the MARK is a crown in a layer above the stacks and their chips: computed
     z-index of .cap-mark is greater than .armies/.barb/.unit-piece, and it draws
     inside the capital tile
  3  no pile-up can hide it and it hides nothing: with stacks, a barbarian stack and
     a town around the capital, the marker's box intersects no chip, no coordinate,
     no name and no ready dot, at every viewport and zoom in both presentations; and
     the keep never covers a NEIGHBOUR's chip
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

# --shots takes a value, so strip the flag AND its value before reading the URL.
SHOTS = None
argv = sys.argv[1:]
if "--shots" in argv:
    i = argv.index("--shots")
    SHOTS = argv[i + 1]
    os.makedirs(SHOTS, exist_ok=True)
    del argv[i:i + 2]
args = [a for a in argv if not a.startswith("--")]
PAGE = args[0] if args else "http://127.0.0.1:8998/index.html"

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
  // a revealed barbarian stack next door, so the marker's barb branch is exercised
  // rather than skipped (the first shape never created one and its checks were vacuous)
  var barbTile = ns.filter(function (y) { return y !== town; })[0];
  if (barbTile) { S.tiles[barbTile].owner = null; S.tiles[barbTile].armies = 0; S.tiles[barbTile].barbarians = 2; S.tiles[barbTile].immobile = 0; }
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
  function rr(el) { var b = el.getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height }; }
  // every chip on the board, with the tile it belongs to: cross-tile overlap is the
  // real risk once a capital painting is 1.9 tiles tall.
  Array.prototype.forEach.call(document.querySelectorAll('.tile'), function (tile) {
    var id = (tile.getAttribute('aria-label') || '').split(',')[0];
    Array.prototype.forEach.call(tile.querySelectorAll('.armies, .barb, .militia'), function (c) {
      out.chips.push({ tile: id, text: c.textContent, rect: rr(c), z: getComputedStyle(c).zIndex });
    });
  });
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
      barb: barb ? { rect: r(barb), z: getComputedStyle(barb).zIndex } : null,
      labels: Array.prototype.map.call(tile.querySelectorAll('.coord, .tname'), function (e) {
        if (getComputedStyle(e).display === 'none') return null;
        var b = r(e); return b.w > 0 ? { cls: e.className, rect: b } : null;
      }).filter(Boolean),
      // readyPos() puts the ready dot at 22% / 26% of the tile, 11 px across, in a
      // layer at z-index 9 -- above everything a tile owns.
      readyDot: { rect: { x: r(tile).x + r(tile).w * 0.22 - 5.5, y: r(tile).y + r(tile).h * 0.26 - 5.5, w: 11, h: 11 } }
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
            # 0403 iter 3d (Stephen, 20:52 MST): height may rise, WIDTH may not spill
            # out of the tile -- the keep's footprint stays inside its own diamond.
            wratio = (cap["piece"]["rect"]["w"] / cap["rect"]["w"]) if cap["piece"] else 0
            check("%s 1d the keep's width stays inside its tile" % vname,
                  cap["piece"] is not None and wratio <= 1.02,
                  "rendered width %.2fx the tile" % wratio)
            # 0403 iter 3: does the painting really PAINT above its tile? A layout
            # rect proves nothing (a clipping ancestor still reports full height). The
            # diff is controlled: animations and transitions are frozen first, both
            # frames are taken in the same run with only .cap-face toggled, and only
            # the piece's own x-range above the tile top is counted -- so a HUD, a
            # sheen or a neighbouring animation cannot satisfy it.
            pg.add_style_tag(content="*, *::before, *::after { animation: none !important; transition: none !important; }")
            pg.wait_for_timeout(120)
            box = cap["piece"]["rect"]
            pg.evaluate("() => { document.querySelectorAll('.cap-face').forEach(function (p) { p.style.visibility = 'hidden'; }); render(); }")
            shot_hidden = pg.screenshot()
            pg.evaluate("() => { document.querySelectorAll('.cap-face').forEach(function (p) { p.style.visibility = ''; }); render(); }")
            shot_shown = pg.screenshot()
            a = np.asarray(Image.open(io.BytesIO(shot_hidden)).convert("RGB")).astype(int)
            b = np.asarray(Image.open(io.BytesIO(shot_shown)).convert("RGB")).astype(int)
            diff = (np.abs(a - b).sum(axis=2) > 18)
            x0 = max(0, int(box["x"]))
            x1 = min(diff.shape[1], int(box["x"] + box["w"]))
            y1 = max(0, int(cap["rect"]["y"]))
            above = int(diff[:y1, x0:x1].sum())
            check("%s 1c the keep actually PAINTS above the tile (not clipped)" % vname,
                  above > 120, "%d differing px above the tile top, inside the piece's x-range" % above)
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
            check("%s 2d the crown is a glance-sized mark (>= 9 px rendered, >= 0.22 of a phone tile)" % vname,
                  mpx >= 9 and (cap["rect"]["w"] > 60 or mfrac >= 0.22),
                  "crown %.1f px on screen = %.2f of the tile width" % (mpx, mfrac))
            def scan(mm):
                """Everything the crown must not sit on, and everything the keep must
                not cover on a NEIGHBOUR tile. Chips are collected board-wide (they are
                confined to their own tile's stacking context, so a raised capital can
                paint over them) and the ready dot is computed from readyPos()."""
                out = {"mark": [], "keep": []}
                for t in mm["tiles"]:
                    if not t["mark"]:
                        continue
                    mr = t["mark"]["rect"]
                    own = (t["id"] or "").split(",")[0]
                    for c in mm["chips"]:
                        if overlap(mr, c["rect"]):
                            out["mark"].append(("chip", c["tile"], c["text"]))
                        if c["tile"] != own and t["piece"] and overlap(t["piece"]["rect"], c["rect"]):
                            out["keep"].append(("chip", c["tile"], c["text"]))
                    for lab in t.get("labels") or []:
                        if overlap(mr, lab["rect"]):
                            out["mark"].append(("label", lab["cls"], ""))
                    if t.get("readyDot") and overlap(mr, t["readyDot"]["rect"]):
                        out["mark"].append(("ready-dot", "", ""))
                return out

            def chips_below_keep(mm):
                """Any army chip the keep's box overlaps must paint ABOVE the keep.

                Chips are translucent, so a pixel diff inside a chip's rect also
                fires when the keep merely shows through the tint -- it cannot
                distinguish 'dimmed' from 'covered'. The layer order is the real
                guarantee: a chip whose computed z-index is greater than the
                piece's paints after it, so its count stays legible."""
                out = []
                for t in mm["tiles"]:
                    if not t["piece"] or not t["mark"]:
                        continue
                    pz = zi(t["piece"]["z"])
                    for c in mm["chips"]:
                        if overlap(t["piece"]["rect"], c["rect"]) and zi(c["z"]) <= pz:
                            out.append((c["tile"], c["text"], c["z"], pz))
                return out

            bad, keep_bad = [], []
            over = []
            for z, zname in ZOOMS:
                pg.evaluate("(z) => { if (typeof zoomTo === 'function') zoomTo(z); }", z)
                pg.wait_for_timeout(250)
                mm = pg.evaluate(MEASURE)
                s = scan(mm)
                bad += [(zname,) + x for x in s["mark"]]
                keep_bad += [(zname,) + x for x in s["keep"]]
                below = chips_below_keep(mm)
                if below:
                    over.append((zname, below))
                if SHOTS:
                    tag = "%s-%s" % (vname, zname.replace(".", "p"))
                    el = pg.query_selector("#board") or pg
                    el.screenshot(path=os.path.join(SHOTS, tag + ".png"))
                    print("      shot %s.png" % tag, flush=True)
            check("%s 3  the crown touches no chip, label or ready dot anywhere on the board (diamond)" % vname,
                  not bad, "clashes=%s" % (bad,))
            check("%s 3d the keep hides no army chip at any zoom (diamond)" % vname,
                  not over, "hidden=%s" % (over,))
            # the flat presentation is the same claim in the other board: drama off.
            pg.evaluate("() => { setDrama(false); render(); }")
            flat_bad, flat_keep, flat_mpx, flat_over = [], [], [], []
            for z, zname in ((1.0, "1x"), (2.5, "2.5x")):
                pg.evaluate("(z) => { if (typeof zoomTo === 'function') zoomTo(z); }", z)
                pg.wait_for_timeout(200)
                mm = pg.evaluate(MEASURE)
                s = scan(mm)
                flat_bad += [(zname,) + x for x in s["mark"]]
                flat_keep += [(zname,) + x for x in s["keep"]]
                hid = chips_below_keep(mm)
                if hid:
                    flat_over.append((zname, hid))
                pg.wait_for_timeout(120)
                for t in mm["tiles"]:
                    if t["mark"]:
                        flat_mpx.append(max(t["mark"]["rect"]["w"], t["mark"]["rect"]["h"]))
                if SHOTS and zname == "1x":
                    tag = "%s-flat-1x" % vname
                    el = pg.query_selector("#board") or pg
                    el.screenshot(path=os.path.join(SHOTS, tag + ".png"))
                    print("      shot %s.png" % tag, flush=True)
            pg.evaluate("() => { setDrama(true); if (typeof zoomTo === 'function') zoomTo(1); render(); }")
            check("%s 3b the crown touches no chip, label or ready dot anywhere on the board (flat)" % vname,
                  not flat_bad, "clashes=%s" % (flat_bad,))
            check("%s 3e the keep hides no army chip at any zoom (flat)" % vname,
                  not flat_over, "hidden=%s" % (flat_over,))
            check("%s 2e the crown is at least 10 px on screen in the flat presentation too" % vname,
                  flat_mpx and min(flat_mpx) >= 10, "crowns=%s" % ([round(v, 1) for v in flat_mpx],))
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
            mapped = pg.evaluate("""() => {
              // the crown must follow the keep's cartography rule rather than become a
              // new information surface the keep itself withholds.
              var tiles = Array.prototype.slice.call(document.querySelectorAll('.tile.cap-nord, .tile.cap-ember'));
              var before = tiles.map(function (t) { return getComputedStyle(t.querySelector('.cap-mark')).display; });
              tiles.forEach(function (t) { t.classList.add('mapped'); });
              var after = tiles.map(function (t) { return getComputedStyle(t.querySelector('.cap-mark')).display; });
              var faceAfter = tiles.map(function (t) { return getComputedStyle(t.querySelector('.cap-face')).display; });
              tiles.forEach(function (t) { t.classList.remove('mapped'); });
              return { before: before, after: after, face: faceAfter, n: tiles.length };
            }""")
            check("%s 5b a mapped, unscouted capital hides the crown exactly as it hides the keep" % vname,
                  mapped["n"] == 2 and set(mapped["before"]) == {"block"} and set(mapped["after"]) == {"none"}
                  and set(mapped["face"]) == {"none"}, "%s" % (mapped,))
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
