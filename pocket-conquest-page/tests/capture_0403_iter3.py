#!/usr/bin/env python3
"""0403 iter-3 capture: the crowded capital at 1x on a phone, both presentations,
plus a capital-vs-town side-by-side strip taken from the same frame.

    /usr/bin/python3 tests/capture_0403_iter3.py <page_url> <out_dir>
"""
import os
import sys

from PIL import Image
from playwright.sync_api import sync_playwright

PAGE = sys.argv[1]
OUT = sys.argv[2]
os.makedirs(OUT, exist_ok=True)

SEED = r"""
() => {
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
  var town = Object.keys(S.tiles).filter(function (x) { return S.tiles[x].terrain === 'town' && x !== cap; }).sort()[0];
  if (town) { S.tiles[town].owner = 'nord'; S.tiles[town].militia = 2; }
  S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
  ui.moveCount = 0; render();
  return { cap: cap, town: town };
}
"""

with sync_playwright() as pw:
    br = pw.chromium.launch()
    for vw, vh, tag in ((360, 640, "phone-360"), (390, 844, "phone-390")):
        pg = br.new_page(viewport={"width": vw, "height": vh}, device_scale_factor=2)
        pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
        pg.wait_for_timeout(600)
        pg.evaluate("""() => { ui.started = true;
           if (typeof showScreen === 'function') { try { showScreen('game'); } catch (e) {} }
           var g = document.getElementById('screen-game'); if (g) g.classList.add('on'); }""")
        seed = pg.evaluate(SEED, {})
        pg.wait_for_function("() => Array.prototype.every.call(document.querySelectorAll('.cap-face'), function (p) { return p.complete && p.naturalWidth > 0; })", timeout=20000)
        for drama, name in ((True, "diamond"), (False, "flat")):
            pg.evaluate("(d) => { setDrama(d); if (typeof zoomTo === 'function') zoomTo(1); render(); }", drama)
            pg.wait_for_timeout(400)
            path = os.path.join(OUT, "crowded-%s-%s-1x.png" % (tag, name))
            pg.query_selector("#board").screenshot(path=path)
            print("shot", path)
            # capital-vs-town strip from the same frame: the two tiles side by side,
            # each with a margin so the capital's overhang is visible.
            boxes = pg.evaluate("""() => {
               function b(sel){var e=document.querySelector(sel); if(!e) return null; var r=e.getBoundingClientRect();
                 return {x:r.x,y:r.y,w:r.width,h:r.height};}
               return {cap:b('.tile.cap-nord')||b('.tile.cap-ember'), town:b('.tile.town')};
            }""")
            if boxes["cap"] and boxes["town"]:
                pad = 26
                tiles = []
                for key in ("cap", "town"):
                    r = boxes[key]
                    tiles.append(pg.screenshot(clip={"x": max(0, r["x"] - pad), "y": max(0, r["y"] - pad * 2),
                                                     "width": r["w"] + pad * 2, "height": r["h"] + pad * 3}))
                ims = [Image.open(__import__("io").BytesIO(t)) for t in tiles]
                h = max(i.height for i in ims)
                strip = Image.new("RGB", (sum(i.width for i in ims) + 12, h), (18, 15, 10))
                x = 0
                for i in ims:
                    strip.paste(i, (x, h - i.height))
                    x += i.width + 12
                p2 = os.path.join(OUT, "hierarchy-%s-%s.png" % (tag, name))
                strip.save(p2)
                print("shot", p2)
        pg.close()
    br.close()
