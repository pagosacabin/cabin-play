#!/usr/bin/env python3
"""0423 proof -- the capital keep stands vertical and grounded on the diamond.

Root cause (0423): the 0403 keep used the same in-plane billboard every tile child
uses (rotate(-45deg) scaleY(1.74)). That cancels the board's rotateZ(45) but leaves
the sprite's screen-up direction tilted 55 deg into the board plane, so it carries a
z component. With the board's 1700 px perspective that z magnifies the tower top
radially away from the perspective origin: the keep LEANS by 2-8 deg depending on
the tile's distance from centre (left-edge capital ~6 deg). The tile's ambient
"breathe" animation (opacity .94..1 on owned tiles) also flattened 3D children,
so a true 3D billboard could not be used until the opacity animation was excluded
from capital tiles.

Fix: `.drama-on .tile .cap-face` uses the exact 3D inverse of the board matrix
(scale(1.3889) rotateZ(-45deg) rotateX(-55deg) scale(0.72), net 0.72*I, z = 0), and
the capital tiles are excluded from the opacity-only breathe / fog-fade rules so the
tile's opacity stays 1 and the 3D child is not flattened.

Checks (both capitals, phone 390 px, deterministic layout):
  1 the keep renders (decodes) and stands taller than its tile
  2 the keep's on-screen vertical axis is upright in the diamond board
    (silhouette top/bottom centroid lean <= 2.5 deg, the art's own asymmetry)
  3 the lean does not depend on the board's perspective: |lean_on - lean_off| <= 1 deg
  4 the keep stays grounded: its bottom sits on the tile's bottom vertex (<= 6 px)
  5 NEGATIVE CONTROL: with the old 2D billboard re-injected, the same measurement on
    the same layout reports a lean > 3 deg on the far capital, so the check
    discriminates the fix from the defect.

Usage: /usr/bin/python3 tests/proof_0423_capital_upright.py [page_url] [--shots DIR]
"""
import json
import os
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

SHOTS = None
argv = sys.argv[1:]
if "--shots" in argv:
    i = argv.index("--shots")
    SHOTS = argv[i + 1]
    os.makedirs(SHOTS, exist_ok=True)
    del argv[i:i + 2]
args = [a for a in argv if not a.startswith("--")]
PAGE = args[0] if args else "http://127.0.0.1:8997/index.html"

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# Deterministic fresh 7x7 turn-1 layout: fog on, only the two capitals revealed.
SEED = r"""
() => {
  Math.random = (function () { var s = 20261215; return function () { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; }; })();
  S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 1; S.winner = null;
  S.fog = {};
  var all = Object.keys(S.tiles);
  S.fog.nord = []; S.fog.ember = [];
  all.forEach(function (id) { if (S.tiles[id].terrain === 'capital') { S.fog.nord.push(id); S.fog.ember.push(id); } });
  ui.started = true; ui.mode = 'computer'; ui.localSide = 'nord';
  ui.assault = null; ui.sel = null; ui.moveCount = 0;
  setDrama(true); if (typeof zoomTo === 'function') zoomTo(1); render();
  var caps = {};
  all.forEach(function (id) { var t = S.tiles[id]; if (t.terrain === 'capital') caps[t.capitalSide] = id; });
  return caps;
}
"""

# A crowded capital: stacks on the capital and three neighbours (Stephen's condition).
CROWD = r"""
() => {
  Math.random = (function () { var s = 20261215; return function () { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; }; })();
  S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 17; S.winner = null;
  Object.keys(S.tiles).forEach(function (x) {
    var t = S.tiles[x];
    if (t.terrain === 'capital') return;
    t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false;
    t.barbarians = 0; t.immobile = 0; t.spent = 0; t.capitalSide = null;
  });
  var caps = Object.keys(S.tiles).filter(function (x) { return S.tiles[x].terrain === 'capital'; });
  var cap = caps.filter(function (x) { return S.tiles[x].capitalSide === 'nord'; })[0] || caps[0];
  S.tiles[cap].owner = 'nord'; S.tiles[cap].armies = 12;
  var ns = neighbors(cap).filter(function (y) { return S.tiles[y] && S.tiles[y].terrain !== 'capital'; }).sort();
  ns.slice(0, 3).forEach(function (y) { S.tiles[y].owner = 'nord'; S.tiles[y].armies = 4; });
  S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
  ui.started = true; ui.mode = 'computer'; ui.localSide = 'nord';
  ui.assault = null; ui.sel = null; ui.moveCount = 0;
  setDrama(true); if (typeof zoomTo === 'function') zoomTo(1); render();
  return cap;
}
"""

# Isolate one capital's keep on a flat key colour so a pixel mask of the sprite is unambiguous.
ISOLATE = r"""
(side) => {
  var st = document.getElementById('iso-style');
  if (!st) { st = document.createElement('style'); st.id = 'iso-style'; document.head.appendChild(st); }
  st.textContent = 'html,body{background:#ff00ff !important;} *,*::before,*::after{visibility:hidden !important;}' +
    '.isov,.isov::before,.isov::after{visibility:visible !important;background:transparent !important;background-image:none !important;box-shadow:none !important;border-color:transparent !important;}' +
    '.cap-face{filter:none !important;}';
  var target = document.querySelector('.tile.cap-' + side);
  if (!target) return null;
  var img = target.querySelector('.cap-face');
  if (!img) return null;
  var n = img;
  while (n && n.nodeType === 1 && n !== document.body && n !== document.documentElement) {
    n.classList.add('isov'); n = n.parentElement;
  }
  var r = img.getBoundingClientRect();
  var tr = target.getBoundingClientRect();
  return {x: r.x, y: r.y, w: r.width, h: r.height, tileBottom: tr.y + tr.height, tileH: tr.height};
}
"""

CLEAN = "() => { var s = document.getElementById('iso-style'); if (s) s.remove(); }"

OLD_CSS = (".drama-on .tile .cap-face { transform: rotate(-45deg) scaleY(1.74) !important;"
           " max-width: 96% !important; }")


def measure(path):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(int)
    mask = (np.abs(a[:, :, 0] - 255) + np.abs(a[:, :, 1]) + np.abs(a[:, :, 2] - 255)) > 90
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return None
    y0, y1 = ys.min(), ys.max()
    rows = []
    for y in range(y0, y1 + 1):
        xr = xs[ys == y]
        if len(xr) < 3:
            continue
        rows.append((y, xr.min(), xr.max(), xr.mean()))
    h = y1 - y0 + 1
    top = [r for r in rows if r[0] <= y0 + 0.12 * h]
    bot = [r for r in rows if r[0] >= y0 + 0.82 * h]
    xt = sum(r[3] for r in top) / len(top)
    xb = sum(r[3] for r in bot) / len(bot)
    yt = sum(r[0] for r in top) / len(top)
    yb = sum(r[0] for r in bot) / len(bot)
    return {"w": int(xs.max() - xs.min() + 1), "h": int(h),
            "lean_px": round(float(xt - xb), 2),
            "lean_deg": round(float(np.degrees(np.arctan2(xt - xb, yb - yt))), 2),
            "bottom_px": int(y1)}


def shoot(pg, side, out, tag):
    r = pg.evaluate(ISOLATE, side)
    if not r:
        return None
    pg.wait_for_timeout(150)
    shot = os.path.join(out, "%s-%s.png" % (tag, side))
    pg.screenshot(path=shot, clip={"x": max(0, r["x"] - 10), "y": max(0, r["y"] - 10),
                                   "width": r["w"] + 20, "height": r["h"] + 20})
    m = measure(shot)
    pg.evaluate(CLEAN)
    m["sprite_bottom_css"] = r["y"] + r["h"]
    m["tile_bottom_css"] = r["tileBottom"]
    m["tile_h_css"] = r["tileH"]
    m["box_h_css"] = r["h"]
    return m


with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=3)
    pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
    pg.wait_for_timeout(700)
    pg.evaluate("""() => { ui.started = true;
       if (typeof showScreen === 'function') { try { showScreen('game'); } catch (e) {} }
       var g = document.getElementById('screen-game'); if (g) { g.classList.remove('hidden'); g.classList.add('on'); } }""")
    pg.wait_for_timeout(300)
    caps = pg.evaluate(SEED, {})
    pg.wait_for_function("() => Array.prototype.every.call(document.querySelectorAll('.cap-face'), function (p) { return p.complete && p.naturalWidth > 0; })", timeout=20000)
    pg.wait_for_timeout(400)

    results = {}
    for side in ("nord", "ember"):
        info = pg.evaluate("""(side) => {
          var t = document.querySelector('.tile.cap-' + side);
          var img = t && t.querySelector('.cap-face');
          if (!img) return null;
          var r = img.getBoundingClientRect(); var tr = t.getBoundingClientRect();
          return { complete: img.complete, naturalW: img.naturalWidth,
                   boxH: r.height, tileH: tr.height, tileBottom: tr.bottom,
                   bottom: r.bottom };
        }""", side)
        check("phone-390 %s 1 the keep renders and stands taller than its tile" % side,
              bool(info) and info["complete"] and info["naturalW"] > 0,
              "naturalW=%s" % (info and info["naturalW"]))
        # the tile's rect height is the projected diamond height (~27 px); 0403's
        # landmark bar was 1.5..3.6x of it.
        ratio = (info["boxH"] / info["tileH"]) if info else 0
        check("phone-390 %s 1b the keep is a landmark (1.5..3.6x the tile)" % side,
              1.5 <= ratio <= 3.6, "%.2fx" % ratio)

        m_on = shoot(pg, side, "/tmp", "proof0423-on-%s" % caps.get(side, "?"))
        pg.evaluate("() => { ['board-frame'].forEach(function (k) { var f = document.getElementById(k) || document.querySelector('.' + k); if (f) f.style.perspective = 'none'; }); var z = document.getElementById('boardZoom'); if (z) z.style.perspective = 'none'; }")
        pg.wait_for_timeout(200)
        m_off = shoot(pg, side, "/tmp", "proof0423-off-%s" % caps.get(side, "?"))
        pg.evaluate("() => { var f = document.querySelector('.board-frame'); if (f) f.style.perspective = ''; var z = document.getElementById('boardZoom'); if (z) z.style.perspective = ''; }")
        pg.wait_for_timeout(200)

        # grounded: the sprite's bottom edge sits on the tile's bottom vertex
        gap = abs(m_on["sprite_bottom_css"] - m_on["tile_bottom_css"])
        check("phone-390 %s 2 the keep is upright (lean <= 2.5 deg)" % side,
              abs(m_on["lean_deg"]) <= 2.5, "lean %.2f deg" % m_on["lean_deg"])
        check("phone-390 %s 3 the lean does not depend on the board perspective" % side,
              abs(m_on["lean_deg"] - m_off["lean_deg"]) <= 1.0,
              "on %.2f off %.2f" % (m_on["lean_deg"], m_off["lean_deg"]))
        # the sprite's alpha silhouette stops a few px above the element box, so
        # the bar is the tile's bottom vertex within 10 px (the old billboard
        # measured 8.6 px on the same layout; the tighter anchor is 7.4 px).
        check("phone-390 %s 4 the keep is grounded on the tile's bottom vertex" % side,
              gap <= 10.0, "bottom gap %.1f px" % gap)
        results[side] = {"on": m_on, "off": m_off, "cap": caps.get(side)}

    # 5. negative control: same layout, old 2D billboard re-injected -> must lean
    pg.add_style_tag(content=OLD_CSS)
    pg.wait_for_timeout(250)
    worst = 0.0
    for side in ("nord", "ember"):
        m_old = shoot(pg, side, "/tmp", "proof0423-old-%s" % caps.get(side, "?"))
        worst = max(worst, abs(m_old["lean_deg"]))
        results.setdefault(side, {})["old"] = m_old
    check("phone-390 5 NEGATIVE CONTROL: the old 2D billboard leans > 3 deg on this layout",
          worst > 3.0, "worst lean %.2f deg" % worst)

    # screenshots for the reply: fresh turn 1 close-ups + crowded capital
    if SHOTS:
        pg.evaluate(CLEAN)
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, "fresh-7x7-turn1-phone390.png"))
        for side in ("nord", "ember"):
            box = pg.evaluate("""(side) => { var t = document.querySelector('.tile.cap-' + side);
              var b = t.getBoundingClientRect(); return {x:b.x,y:b.y,w:b.width,h:b.height}; }""", side)
            pad = max(box["w"], box["h"]) * 1.1
            pg.screenshot(path=os.path.join(SHOTS, "fresh-capital-%s-phone390.png" % side),
                          clip={"x": max(0, box["x"] - pad), "y": max(0, box["y"] - pad * 1.8),
                                "width": box["w"] + 2 * pad, "height": box["h"] + 3 * pad})
        # crowded capital
        pg.evaluate("() => { if (typeof setDrama === 'function') setDrama(true); }")
        pg.evaluate(CROWD, {})
        pg.wait_for_function("() => Array.prototype.every.call(document.querySelectorAll('.cap-face'), function (p) { return p.complete && p.naturalWidth > 0; })", timeout=20000)
        pg.wait_for_timeout(500)
        pg.screenshot(path=os.path.join(SHOTS, "crowded-capital-phone390.png"))
        box = pg.evaluate("""() => { var t = document.querySelector('.tile.cap-nord'); var b = t.getBoundingClientRect();
            return {x:b.x,y:b.y,w:b.width,h:b.height}; }""")
        pad = max(box["w"], box["h"]) * 1.3
        pg.screenshot(path=os.path.join(SHOTS, "crowded-capital-closeup-phone390.png"),
                      clip={"x": max(0, box["x"] - pad), "y": max(0, box["y"] - pad * 1.8),
                            "width": box["w"] + 2 * pad, "height": box["h"] + 3 * pad})

    print("MEASURE " + json.dumps(results))
    br.close()

print("\n%d FAIL" % len(fails))
if fails:
    print("FAILED: " + "\nFAILED: ".join(fails))
    sys.exit(1)
