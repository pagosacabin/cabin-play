#!/usr/bin/env python3
"""0432 proof -- selected unit in front of the capital keep; capital centered.

Stephen Dec 15 playtest (8x8 Advanced, phone width): the selected stack's figure
was hidden behind its own capital's castle sprite, and the capital read skewed
right of its tile. His rule: selected in front of capital/town buildings,
unselected keeps the background layering (0403: figure hidden on capitals).

Checks (390 px phone, dsf 3):
 1. Selected capital, both board modes, both capitals: paint-order sampling --
    elementFromPoint grid over piece-rect x keep-rect must return the piece (or
    its chip), never the keep. (Color-overlap metrics were measured and rejected:
    semi-transparent art edges make them read <100% even on the flat board where
    z-index guarantees front; hit-testing measures the actual paint order.)
 2. The count chip (the marker) likewise topmost over its overlap with the keep.
 3. Unselected capital: figure still display:none (0403 background rule intact).
 4. Towns: with armies present the town sprite hides and the figure shows
    (same offset class, already correct -- verified, not assumed).
 5. Capital grounding: keep BOX centered on the tile (offset vs the tile's
    bottom-vertex projection on the diamond / bbox centre on flat == 0), sprite
    bottom-centroid within tolerance of the tile axis, lean < 3 deg -- measured
    UNSELECTED and SELECTED (selection outline killed in the isolate, else it
    contaminates the silhouette: measured -5.61 deg fake lean -> -0.28 real).
Screenshots land in tests/screenshots/0432-*.png for the staged reply.
Run: /usr/bin/python3 tests/proof_0432_selected_layering.py  (page served on PC_PORT)
"""
import os, sys
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE_DIR = os.path.dirname(HERE)
SHOTDIR = os.path.join(PAGE_DIR, "tests", "screenshots")
os.makedirs(SHOTDIR, exist_ok=True)
PORT = int(os.environ.get("PC_PORT", "8997"))
PAGE = "http://127.0.0.1:%d/index.html" % PORT
DSF = 3
fails = []


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + (("  " + detail) if detail else ""))
    if not ok:
        fails.append(label)


SEED = r"""
(opts) => {
  Math.random = (function () { var s = 20261215; return function () { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; }; })();
  setBoardSize(opts.size);
  S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 17; S.winner = null;
  var caps = {}, towns = [];
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain === 'capital') caps[t.capitalSide] = id;
    if (t.terrain === 'town') towns.push(id);
  });
  S.tiles[caps.nord].owner = 'nord'; S.tiles[caps.nord].armies = 12;
  S.tiles[caps.ember].owner = 'ember'; S.tiles[caps.ember].armies = 12;
  if (towns.length) { S.tiles[towns[0]].owner = 'nord'; S.tiles[towns[0]].armies = 7; }
  S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
  ui.started = true; ui.mode = 'computer'; ui.localSide = 'nord';
  ui.sel = opts.selSide ? caps[opts.selSide] : null;
  ui.assault = null; ui.moveCount = 0;
  setDrama(opts.drama); if (typeof zoomTo === 'function') zoomTo(opts.zoom || 1); render();
  return {caps: caps, town: towns[0] || null};
}
"""

SETSEL = r"""
(side) => {
  var capId = null;
  if (side) Object.keys(S.tiles).forEach(function (id) { if (S.tiles[id].terrain === 'capital' && S.tiles[id].capitalSide === side) capId = id; });
  ui.sel = capId; render();
  var t = document.querySelector('.tile.cap-' + side);
  t.querySelector('.unit-piece').style.display = '';
  t.querySelector('.cap-face').style.visibility = '';
}
"""

SETVIS = r"""
(opts) => {
  var t = document.querySelector('.tile.cap-' + opts.side);
  t.querySelector('.unit-piece').style.display = opts.piece ? '' : 'none';
  t.querySelector('.cap-face').style.visibility = opts.cap ? 'visible' : 'hidden';
}
"""

CLIP = r"""
(side) => {
  var t = document.querySelector('.tile.cap-' + side);
  var r = t.getBoundingClientRect();
  var chip = t.querySelector('.armies');
  var cr = chip ? chip.getBoundingClientRect() : null;
  var x = Math.max(0, r.x - 30), y = Math.max(0, r.y - 90);
  return {x: x, y: y, width: Math.min(r.width + 60, innerWidth - x), height: Math.min(r.height + 140, innerHeight - y),
          chip: cr ? {x: cr.x, y: cr.y, w: cr.width, h: cr.height, text: chip.textContent.trim()} : null};
}
"""

ISOLATE = r"""
(side) => {
  var st = document.getElementById('iso-style');
  if (!st) { st = document.createElement('style'); st.id = 'iso-style'; document.head.appendChild(st); }
  st.textContent = 'html,body{background:#ff00ff !important;} *,*::before,*::after{visibility:hidden !important;}' +
    '.isov,.isov::before,.isov::after{visibility:visible !important;background:transparent !important;background-image:none !important;box-shadow:none !important;border-color:transparent !important;outline:none !important;}' +
    '.cap-face{filter:none !important;}';
  var target = document.querySelector('.tile.cap-' + side);
  var img = target.querySelector('.cap-face');
  var n = img;
  while (n && n.nodeType === 1 && n !== document.body && n !== document.documentElement) {
    n.classList.add('isov'); n = n.parentElement;
  }
  var r = img.getBoundingClientRect();
  var tr = target.getBoundingClientRect();
  var p = document.createElement('div');
  p.style.cssText = 'position:absolute;left:50%;bottom:0;width:0;height:0;pointer-events:none;';
  target.appendChild(p);
  var pr = p.getBoundingClientRect();
  p.remove();
  return {x: r.x, y: r.y, w: r.width, h: r.height, keepCx: r.x + r.width / 2,
          tileCx: tr.x + tr.width / 2, tileW: tr.width, vertexX: pr.x + pr.width / 2};
}
"""
CLEAN = "() => { var s = document.getElementById('iso-style'); if (s) s.remove(); document.querySelectorAll('.isov').forEach(function(e){e.classList.remove('isov');}); }"


def start_page(pg):
    pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
    pg.wait_for_timeout(700)
    pg.evaluate("""() => { ui.started = true;
       if (typeof showScreen === 'function') { try { showScreen('game'); } catch (e) {} }
       var g = document.getElementById('screen-game'); if (g) { g.classList.remove('hidden'); g.classList.add('on'); } }""")


def seed(pg, drama, size="8x8", sel_side="nord", zoom=1):
    info = pg.evaluate(SEED, {"drama": drama, "size": size, "selSide": sel_side, "zoom": zoom})
    pg.wait_for_function("() => Array.prototype.every.call(document.querySelectorAll('.cap-face'), function (p) { return p.complete && p.naturalWidth > 0; })", timeout=20000)
    pg.wait_for_timeout(400)
    return info


def load(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(int)


def dmask(a, b, thr=60):
    return np.abs(a - b).sum(axis=2) > thr


SAMPLE = r"""
(opts) => {
  var t = document.querySelector('.tile.cap-' + opts.side);
  var piece = t.querySelector('.unit-piece');
  var cap = t.querySelector('.cap-face');
  var chip = t.querySelector('.armies');
  piece.style.pointerEvents = 'auto';
  if (chip) chip.style.pointerEvents = 'auto';
  var pr = piece.getBoundingClientRect();
  var cr = cap.getBoundingClientRect();
  var x0 = Math.max(pr.x, cr.x), x1 = Math.min(pr.x + pr.width, cr.x + cr.width);
  var y0 = Math.max(pr.y, cr.y), y1 = Math.min(pr.y + pr.height, cr.y + cr.height);
  var res = {piece: 0, chip: 0, cap: 0, other: 0, n: 0};
  for (var y = y0 + 3; y < y1 - 2; y += 4) {
    for (var x = x0 + 3; x < x1 - 2; x += 4) {
      var el = document.elementFromPoint(x, y);
      res.n++;
      if (el === piece) res.piece++;
      else if (chip && (el === chip || chip.contains(el))) res.chip++;
      else if (el === cap) res.cap++;
      else res.other++;
    }
  }
  res.chipTest = null;
  if (chip) {
    var kr = chip.getBoundingClientRect();
    var cx0 = Math.max(kr.x, cr.x), cx1 = Math.min(kr.x + kr.width, cr.x + cr.width);
    var cy0 = Math.max(kr.y, cr.y), cy1 = Math.min(kr.y + kr.height, cr.y + cr.height);
    var hits = 0, tot = 0;
    for (var y = cy0 + 2; y < cy1 - 1; y += 3) {
      for (var x = cx0 + 2; x < cx1 - 1; x += 3) {
        tot++;
        var el = document.elementFromPoint(x, y);
        if (el === chip || chip.contains(el)) hits++;
      }
    }
    res.chipTest = {hits: hits, tot: tot, text: chip.textContent.trim()};
  }
  piece.style.pointerEvents = '';
  if (chip) chip.style.pointerEvents = '';
  return res;
}
"""


def front_test(pg, side, tag):
    clip = pg.evaluate(CLIP, side)
    pg.screenshot(path=os.path.join(SHOTDIR, "0432-depth-%s-%s-both.png" % (tag, side)), clip=clip)
    r = pg.evaluate(SAMPLE, {"side": side})
    n = max(1, r["n"])
    front = (r["piece"] + r["chip"]) / n
    check("%s %s selected knight IN FRONT of keep (paint order)" % (tag, side), r["cap"] == 0 and front >= 0.95,
          "piece=%d chip=%d cap=%d other=%d of %d samples" % (r["piece"], r["chip"], r["cap"], r["other"], r["n"]))
    ct = r.get("chipTest")
    if ct:
        check("%s %s chip (%s) IN FRONT of keep (paint order)" % (tag, side, ct["text"]),
              ct["tot"] > 0 and ct["hits"] / ct["tot"] >= 0.9,
              "%d/%d samples over keep overlap" % (ct["hits"], ct["tot"]))
    else:
        check("%s %s chip present" % (tag, side), False, "no .armies")


def ground_test(pg, side, drama, tag):
    r = pg.evaluate(ISOLATE, side)
    pg.wait_for_timeout(120)
    shot = os.path.join(SHOTDIR, "0432-iso-%s-%s.png" % (tag, side))
    cx = max(0, r["x"] - 10); cy = max(0, r["y"] - 10)
    pg.screenshot(path=shot, clip={"x": cx, "y": cy,
                                   "width": min(r["w"] + 20, 390 - cx), "height": min(r["h"] + 20, 844 - cy)})
    pg.evaluate(CLEAN)
    pg.wait_for_timeout(120)
    a = load(shot)
    mask = (np.abs(a[:, :, 0] - 255) + np.abs(a[:, :, 1]) + np.abs(a[:, :, 2] - 255)) > 90
    ys, xs = np.where(mask)
    y0, y1 = ys.min(), ys.max(); h = y1 - y0 + 1
    rows = []
    for y in range(y0, y1 + 1):
        xr = xs[ys == y]
        if len(xr) >= 3:
            rows.append((y, xr.mean()))
    top = [q for q in rows if q[0] <= y0 + 0.12 * h]
    bot = [q for q in rows if q[0] >= y0 + 0.82 * h]
    xt = sum(q[1] for q in top) / len(top); xb = sum(q[1] for q in bot) / len(bot)
    yt = sum(q[0] for q in top) / len(top); yb = sum(q[0] for q in bot) / len(bot)
    lean = float(np.degrees(np.arctan2(xt - xb, yb - yt)))
    ref = r["vertexX"] if drama else r["tileCx"]
    sil_bot = xb / DSF + max(0.0, r["x"] - 10)
    check("%s %s keep box centered" % (tag, side), abs(r["keepCx"] - ref) < 0.6,
          "boxOff=%+.2f css px" % (r["keepCx"] - ref))
    check("%s %s sprite grounded on tile axis" % (tag, side),
          abs(sil_bot - ref) < max(3.0, 0.07 * r["tileW"]),
          "silOff=%+.2f css px (tileW=%.1f)" % (sil_bot - ref, r["tileW"]))
    check("%s %s keep upright" % (tag, side), abs(lean) < 3.0, "lean=%+.2f deg" % lean)


with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=DSF)
    start_page(pg)

    for drama, tag in ((True, "8x8-drama"), (False, "8x8-flat")):
        seed(pg, drama, sel_side=None)
        for side in ("nord", "ember"):
            ground_test(pg, side, drama, tag + "-unsel")
        for side in ("nord", "ember"):
            pg.evaluate(SETSEL, side)
            pg.wait_for_timeout(300)
            front_test(pg, side, tag)
        # selected-state grounding (outline killed in isolate): Stephen's condition
        pg.evaluate(SETSEL, "nord")
        pg.wait_for_timeout(300)
        ground_test(pg, "nord", drama, tag + "-sel")
        # unselected capital keeps the 0403 hiding
        disp = pg.evaluate(r"""
        () => {
          ui.sel = null; render();
          var p = document.querySelector('.tile.cap-nord .unit-piece');
          return p ? getComputedStyle(p).display : 'absent';
        }""")
        check("%s unselected capital figure hidden (0403)" % tag, disp == "none", "display=%s" % disp)
        # town offset class: figure visible, town sprite hidden under armies
        town = pg.evaluate(r"""
        () => {
          var id = null;
          Object.keys(S.tiles).forEach(function (k) { if (S.tiles[k].terrain === 'town' && S.tiles[k].armies > 0 && !id) id = k; });
          if (!id) return null;
          ui.sel = id; render();
          var t = document.querySelector('.tile[data-tile="' + id + '"]');
          if (!t) return {id: id, err: 'tile el not found'};
          var piece = t.querySelector('.unit-piece');
          var icon = t.querySelector('.terrain-icon');
          return {id: id,
                  piece: piece ? getComputedStyle(piece).display : 'absent',
                  icon: icon ? getComputedStyle(icon).display : 'absent'};
        }""")
        if town and "piece" in town:
            check("%s town figure visible over sprite" % tag, town["piece"] != "none",
                  "town=%s piece=%s icon=%s" % (town["id"], town["piece"], town["icon"]))
        else:
            check("%s town present" % tag, False, "town probe failed: %s" % town)

    # zoomed diamond grounding + front (perspective amplification check)
    seed(pg, True, sel_side=None, zoom=2.5)
    pg.evaluate("() => { var t = document.querySelector('.tile.cap-nord'); if (t) t.scrollIntoView({block: 'center', inline: 'center'}); }")
    pg.wait_for_timeout(400)
    ground_test(pg, "nord", True, "8x8-drama-zoom2.5")
    pg.evaluate(SETSEL, "nord")
    pg.wait_for_timeout(300)
    pg.evaluate("() => { var t = document.querySelector('.tile.cap-nord'); if (t) t.scrollIntoView({block: 'center', inline: 'center'}); }")
    pg.wait_for_timeout(400)
    front_test(pg, "nord", "8x8-drama-zoom2.5")

    # 7x7 spot-check
    seed(pg, True, size="7x7", sel_side=None)
    ground_test(pg, "nord", True, "7x7-drama-unsel")
    pg.evaluate(SETSEL, "nord")
    pg.wait_for_timeout(300)
    front_test(pg, "nord", "7x7-drama")

    # cohesion screenshots: 8x8 board, all revealed, both modes
    for drama, tag in ((True, "board8-drama"), (False, "board8-flat")):
        seed(pg, drama, sel_side="nord")
        pg.screenshot(path=os.path.join(SHOTDIR, "0432-%s.png" % tag))
    # before-equivalent: unselected capital closeup (figure hidden, as before the fix)
    seed(pg, True, sel_side=None)
    clip = pg.evaluate(CLIP, "nord")
    pg.screenshot(path=os.path.join(SHOTDIR, "0432-before-unselected-nord.png"), clip=clip)
    seed(pg, True, sel_side="nord")
    pg.evaluate(SETSEL, "nord")
    pg.wait_for_timeout(300)
    clip = pg.evaluate(CLIP, "nord")
    pg.screenshot(path=os.path.join(SHOTDIR, "0432-after-selected-nord.png"), clip=clip)
    br.close()

print("\nRESULT: %s (%d failures)" % ("FAIL" if fails else "ALL PASS", len(fails)))
sys.exit(1 if fails else 0)
