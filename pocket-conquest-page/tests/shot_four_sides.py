#!/usr/bin/env python3
"""1x-phone proof shot: capital with stacks on all four sides + an adjacent chest."""
import sys
from playwright.sync_api import sync_playwright

PAGE, OUT = sys.argv[1], sys.argv[2]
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
  var ns = neighbors(cap).filter(function (y) { return S.tiles[y] && S.tiles[y].terrain !== 'capital'; });
  // stacks on all four sides
  ns.forEach(function (y) { S.tiles[y].owner = 'nord'; S.tiles[y].armies = 4; });
  // an adjacent chest on a DIAGONAL tile, so all four orthogonal sides keep a stack
  var diag = [];
  ns.forEach(function (n) { neighbors(n).forEach(function (d) {
    if (d !== cap && ns.indexOf(d) < 0 && S.tiles[d] && S.tiles[d].terrain !== 'capital' && diag.indexOf(d) < 0) diag.push(d);
  }); });
  var chest = diag.filter(function (d) { return S.tiles[d].terrain !== 'town'; })[0] || diag[0];
  if (chest) { S.tiles[chest].owner = null; S.tiles[chest].armies = 0; S.tiles[chest].treasure = 'gold'; }
  S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
  ui.moveCount = 0; render();
  return { cap: cap, sides: ns, chest: chest };
}
"""

with sync_playwright() as pw:
    br = pw.chromium.launch()
    for drama, name in ((True, 'diamond'), (False, 'flat')):
        pg = br.new_page(viewport={"width": 360, "height": 640}, device_scale_factor=3)
        pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
        pg.wait_for_timeout(600)
        pg.evaluate("""() => { ui.started=true; if(typeof showScreen==='function'){try{showScreen('game')}catch(e){}} var g=document.getElementById('screen-game'); if(g) g.classList.add('on'); }""")
        seed = pg.evaluate(SEED)
        pg.wait_for_function("() => Array.prototype.every.call(document.querySelectorAll('.cap-face'), function(p){return p.complete && p.naturalWidth>0})", timeout=15000)
        pg.evaluate("(d) => { setDrama(d); if (typeof zoomTo === 'function') zoomTo(1); render(); }", drama)
        pg.wait_for_timeout(450)
        box = pg.evaluate("""() => { var cap = document.querySelector('.tile.cap-nord') || document.querySelector('.tile.cap-ember');
            var r = cap.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height}; }""")
        clip = {"x": max(0, box["x"] - box["w"] * 1.2), "y": max(0, box["y"] - box["h"] * 1.2),
                "width": box["w"] * 3.4, "height": box["h"] * 3.4}
        p = "%s/%s-four-sides.png" % (OUT, name)
        pg.screenshot(path=p, clip=clip)
        print("wrote", p, seed)
        pg.close()
    br.close()
