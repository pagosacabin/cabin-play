#!/usr/bin/env python3
"""0374 Part C proof -- board pieces, row depth, clipping, fog honesty, taps.

Pieces are measured by their *painted pixels*: each piece is hidden alone and the
render is differenced, so every claim below is about what the browser actually
painted, not about a bounding box. The masks are then tested against the
projected tile quads (same projection the board uses), the viewport clip box and
the frame.

Usage: /usr/bin/python3 tests/proof_0374_pieces.py [page_url] [--shots DIR]
Exit 0 only when every check passes.
"""
import io
import os
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

PAGE = "http://127.0.0.1:8997/index.html"
SHOTS = os.environ.get("PC_SHOTS_DIR", "/tmp/0374-pieces")
TAG = os.environ.get("PC_TAG", "0374")
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--shots":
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


SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', '8');
  setDrama(!!o.drama);
  localStorage.removeItem('pc-save');
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
  S.fogOn = true;
  var all = Object.keys(S.tiles);
  // F6 holds an ember stack the Nord side has NOT revealed: fog honesty case.
  S.fog = {nord: all.filter(function (id) { return id !== 'F6'; }), ember: []};
  all.forEach(function (id) {
    var t = S.tiles[id];
    if (t.capitalSide) return;
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null;
  });
  // a garrisoned town (merged chip on the diamond, two chips flat)
  S.tiles['C4'].terrain = 'town'; S.tiles['C4'].owner = 'nord';
  S.tiles['C4'].militia = 3; S.tiles['C4'].armies = 5; S.tiles['C4'].spent = 0;
  // stacks of both factions, including two on ADJACENT ROWS (D4/E4 then D5/E5)
  [['D1', 2, 'nord'], ['D4', 3, 'nord'], ['E4', 2, 'ember'],
   ['D5', 4, 'nord'], ['E5', 1, 'ember'], ['F6', 3, 'ember']].forEach(function (p) {
    var t = S.tiles[p[0]];
    if (t) { t.owner = p[2]; t.armies = p[1]; t.militia = 0; t.spent = 0; t.immobile = 0; }
  });
  // 0393: barbarians carry their own piece now. B5 is a seen camp; B3 is a camp
  // the Nord side has NOT revealed, so the piece has to obey fog exactly as the
  // chip does.
  S.tiles['B5'].barbarians = 2; S.tiles['B5'].camp = true;
  S.tiles['B3'].barbarians = 4; S.tiles['B3'].camp = true;
  S.fog = {nord: all.filter(function (id) { return id !== 'F6' && id !== 'B3'; }), ember: []};
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render(); window.scrollTo(0, 0);
}"""

REVEAL = """() => { S.fog.nord.push('F6'); render(); window.scrollTo(0, 0); return true; }"""

GEO = """() => {
  var board = document.getElementById('board');
  function project(t, fx, fy) {
    var cx = t.offsetLeft + t.offsetWidth * fx, cy = t.offsetTop + t.offsetHeight * fy;
    var d = document.createElement('div');
    d.style.cssText = 'position:absolute;width:0;height:0;left:' + cx + 'px;top:' + cy + 'px;' +
      'pointer-events:none;visibility:hidden';
    board.appendChild(d); var r = d.getBoundingClientRect(); board.removeChild(d);
    return [r.left + r.width / 2, r.top + r.height / 2];
  }
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  var out = {quads: {}, pieces: [], barbOnly: [], sizes: []};
  tiles.forEach(function (t) {
    var id = t.getAttribute('data-tile');
    out.quads[id] = [project(t, 0, 0), project(t, 1, 0), project(t, 1, 1), project(t, 0, 1)];
    var p = t.querySelector('.unit-piece');
    if (p) {
      var r = p.getBoundingClientRect(), tr = t.getBoundingClientRect();
      out.pieces.push({tile: id, row: +getComputedStyle(t).getPropertyValue('--row'),
                       idx: out.pieces.length, rect: [r.left, r.top, r.width, r.height],
                       tileRect: [tr.left, tr.top, tr.width, tr.height],
                       cls: p.className, src: p.getAttribute('src'),
                       alt: p.getAttribute('alt'), aria: p.getAttribute('aria-hidden'),
                       pe: getComputedStyle(p).pointerEvents});
      p.setAttribute('data-proof-piece', String(out.pieces.length - 1));
    }
    if (t.querySelector('.barb') && !p) out.barbOnly.push(id);
  });
  var vp = document.getElementById('boardViewport').getBoundingClientRect();
  var fr = document.querySelector('.board-frame').getBoundingClientRect();
  out.viewport = [vp.left, vp.top, vp.right, vp.bottom];
  out.frame = [fr.left, fr.top, fr.right, fr.bottom];
  out.zoom = document.getElementById('zoomResetBtn').textContent;
  return out;
}"""

FREEZE = """() => {
  if (!document.getElementById('proof-freeze')) {
    var s = document.createElement('style');
    s.id = 'proof-freeze';
    s.textContent = '*,*::before,*::after{animation:none!important;transition:none!important;}';
    document.head.appendChild(s);
  }
  return true;
}"""

HIDE = """(n) => {
  [].slice.call(document.querySelectorAll('[data-proof-piece]')).forEach(function (e) {
    e.style.visibility = (e.getAttribute('data-proof-piece') === String(n)) ? 'hidden' : '';
  });
  return true;
}"""

SHOW = """() => {
  [].slice.call(document.querySelectorAll('[data-proof-piece]')).forEach(function (e) {
    e.style.visibility = '';
  });
  return true;
}"""



TILEGEO = """(id) => {
  var board = document.getElementById('board');
  var t = document.querySelector('#board [data-tile="' + id + '"]');
  function project(fx, fy) {
    var cx = t.offsetLeft + t.offsetWidth * fx, cy = t.offsetTop + t.offsetHeight * fy;
    var d = document.createElement('div');
    d.style.cssText = 'position:absolute;width:0;height:0;left:' + cx + 'px;top:' + cy + 'px;pointer-events:none;visibility:hidden';
    board.appendChild(d); var r = d.getBoundingClientRect(); board.removeChild(d);
    return [r.left + r.width / 2, r.top + r.height / 2];
  }
  return {id: id, quad: [project(0, 0), project(1, 0), project(1, 1), project(0, 1)]};
}"""

def mask_sel(pg, rect, selector, sx, sy):
    """Paint mask for one element, addressed by a CSS selector."""
    rx, ry, rw, rh = rect
    x0 = max(0, int(rx + sx) - 14); y0 = max(0, int(ry + sy) - 14)
    doc_w, doc_h = pg.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
    clip = {"x": x0, "y": y0,
            "width": max(4, min(int(rw) + 28, doc_w - x0)),
            "height": max(4, min(int(rh) + 28, doc_h - y0))}
    a = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
    pg.evaluate("(sel) => { var e = document.querySelector(sel); if (e) e.style.visibility = 'hidden'; return true; }", selector)
    pg.wait_for_timeout(80)
    b = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
    pg.evaluate("(sel) => { var e = document.querySelector(sel); if (e) e.style.visibility = ''; return true; }", selector)
    pg.wait_for_timeout(50)
    d = np.abs(a - b).max(axis=2)
    ys, xs = np.where(d > 10)
    return set(zip((xs + x0).tolist(), (ys + y0).tolist()))


def badge_mask(pg, rect, sx, sy):
    """Hide the badge at `rect` alone and diff -> the set of page pixels it paints."""
    rx, ry, rw, rh = rect
    x0 = max(0, int(rx + sx) - 28); y0 = max(0, int(ry + sy) - 28)
    doc_w, doc_h = pg.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
    clip = {"x": x0, "y": y0,
            "width": max(4, min(int(rw) + 56, doc_w - x0)),
            "height": max(4, min(int(rh) + 56, doc_h - y0))}
    a = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
    pg.evaluate("""() => { var b = document.querySelector('#board [data-tile="E5"] .armies');
      if (b) b.style.visibility = 'hidden'; return true; }""")
    pg.wait_for_timeout(80)
    b = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
    pg.evaluate("""() => { var b = document.querySelector('#board [data-tile="E5"] .armies');
      if (b) b.style.visibility = ''; return true; }""")
    pg.wait_for_timeout(50)
    d = np.abs(a - b).max(axis=2)
    ys, xs = np.where(d > 10)
    return set(zip((xs + x0).tolist(), (ys + y0).tolist()))

def lum(rgb):
    v = np.array(rgb[:3], dtype=float) / 255.0
    v = np.where(v <= 0.03928, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2])


def inside(p, q):
    s = None
    for k in range(4):
        a, b = q[k], q[(k + 1) % 4]
        cr = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        if abs(cr) < 1e-9:
            continue
        sg = cr > 0
        if s is None:
            s = sg
        elif s != sg:
            return False
    return True


def mask(pg, pc, sx, sy):
    """Hide one piece, diff the render -> the set of page pixels it paints."""
    rx, ry, rw, rh = pc["rect"]
    # widen the window: a piece can paint outside its own tile (that is the point)
    x0 = max(0, int(rx + sx) - 14); y0 = max(0, int(ry + sy) - 14)
    doc_w, doc_h = pg.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
    clip = {"x": x0, "y": y0,
            "width": max(4, min(int(rw) + 28, doc_w - x0)),
            "height": max(4, min(int(rh) + 28, doc_h - y0))}
    a = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
    pg.evaluate(HIDE, pc["idx"]); pg.wait_for_timeout(70)
    b = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
    pg.evaluate(SHOW); pg.wait_for_timeout(40)
    d = np.abs(a - b).max(axis=2)
    ys, xs = np.where(d > 10)
    return set(zip((xs + x0).tolist(), (ys + y0).tolist())), clip


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(PAGE)
    pg.wait_for_timeout(1200)
    pg.evaluate(FREEZE)
    uris = pg.evaluate("() => PIECE")

    # ------------------------------------------------- C1: one piece per stack
    for drama in (True, False):
        label = "diamond" if drama else "flat"
        pg.evaluate(SETUP, {"drama": drama})
        pg.wait_for_timeout(300)
        for z in (1, 2.5):
            pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", z)
            pg.wait_for_timeout(280)
            geo = pg.evaluate(GEO)
            got = {p["tile"]: p for p in geo["pieces"]}
            check("C1 %s %.1fx: a piece on every visible Nord stack" % (label, z),
                  all(t in got for t in ("D1", "D4", "D5", "C4")),
                  "pieces=%s" % sorted(got))
            check("C1 %s %.1fx: a piece on every visible Ember stack" % (label, z),
                  all(t in got for t in ("E4", "E5")), "pieces=%s" % sorted(got))
            check("C1 %s %.1fx: the right piece art per faction" % (label, z),
                  all(got[t]["src"] == uris["nord"] for t in ("D1", "D4", "D5") if t in got) and
                  all(got[t]["src"] == uris["ember"] for t in ("E4", "E5") if t in got),
                  "nord=%d ember=%d bytes" % (len(uris["nord"]), len(uris["ember"])))
            check("C1 %s %.1fx: one piece per stack, never two" % (label, z),
                  pg.evaluate("() => [].slice.call(document.querySelectorAll('#board .unit-piece')).length") ==
                  pg.evaluate("() => [].slice.call(document.querySelectorAll('#board [data-tile]')).filter(function (t) { return !!t.querySelector('.unit-piece'); }).length") and
                  pg.evaluate("() => [].slice.call(document.querySelectorAll('#board [data-tile]')).every(function (t) { return t.querySelectorAll('.unit-piece').length <= 1; })"),
                  "tiles with a piece=%d" % len(got))
            check("C1 %s %.1fx: the piece is decorative and never takes a tap" % (label, z),
                  all(p["alt"] == "" and p["aria"] == "true" and p["pe"] == "none" for p in geo["pieces"]),
                  "pointer-events=%s" % sorted({p["pe"] for p in geo["pieces"]}))
            # 0393: B5 is a seen barbarian camp -- it must carry the barbarian
            # piece AND its count chip, and the piece must be its own art.
            barb = pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="B5"]');
              var p = t.querySelector('.unit-piece'), c = t.querySelector('.barb');
              return {piece: !!p, cls: p ? p.className : '', src: p ? p.getAttribute('src') : '',
                      chip: c ? c.textContent.trim() : ''}; }""")
            check("C1 %s %.1fx: a barbarian stack carries the barbarian piece" % (label, z),
                  barb["piece"] and barb["src"] == uris.get("barb") and "p-barb" in barb["cls"], str(barb)[:120])
            check("C1 %s %.1fx: the barbarian count chip is still drawn over it" % (label, z),
                  barb["chip"].startswith("b2"), "chip=%r" % barb["chip"])
            check("C1 %s %.1fx: barbarian pieces are counted in the one-piece-per-tile rule" % (label, z),
                  "B5" in got, "pieces=%s" % sorted(got))
            ratio = [(p["rect"][3] / p["tileRect"][3]) for p in geo["pieces"]]
            print("      %s %.1fx: piece/tile height = %.2f..%.2f (%d pieces)"
                  % (label, z, min(ratio), max(ratio), len(ratio)), flush=True)
            check("C1 %s %.1fx: the piece is a real body, not a speck" % (label, z),
                  min(ratio) > 0.6, "min ratio=%.2f" % min(ratio))
            pg.screenshot(path=os.path.join(SHOTS, "%s-%s-%sx-pieces.png"
                                            % (TAG, label, str(z).replace(".", "_"))), full_page=True)

    # ------------------------------------------------- C2: fog honesty
    for drama in (True, False):
        label = "diamond" if drama else "flat"
        pg.evaluate(SETUP, {"drama": drama}); pg.wait_for_timeout(250)
        pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", 1); pg.wait_for_timeout(200)
        hidden = pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="F6"]');
          return {piece: !!t.querySelector('.unit-piece'), badge: !!t.querySelector('.armies'),
                  fog: t.classList.contains('fog'), aria: t.getAttribute('aria-label')}; }""")
        check("C2 %s: a fogged enemy stack shows no piece and no badge" % label,
              (not hidden["piece"]) and (not hidden["badge"]) and hidden["fog"], str(hidden))
        check("C2 %s: the fogged tile leaks no count in its aria-label" % label,
              "3 armies" not in (hidden["aria"] or ""), hidden["aria"])
        pg.evaluate(REVEAL); pg.wait_for_timeout(300)
        shown = pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="F6"]');
          return {piece: !!t.querySelector('.unit-piece'), badge: !!t.querySelector('.armies'),
                  fog: t.classList.contains('fog'), aria: t.getAttribute('aria-label')}; }""")
        check("C2 %s: the same stack, revealed, shows its piece and its badge" % label,
              shown["piece"] and shown["badge"] and (not shown["fog"]), str(shown))
        check("C2 %s: the revealed tile names owner and count in aria" % label,
              "Ember Court, 3 armies" in (shown["aria"] or ""), shown["aria"])

        # 0393: the barbarian piece obeys the same fog rule as the chip.
        def barb_tile():
            return pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="B3"]');
              var p = t.querySelector('.unit-piece'), c = t.querySelector('.barb');
              return {piece: !!p, src: p ? p.getAttribute('src') : '', chip: c ? c.textContent.trim() : '',
                      fog: t.classList.contains('fog'), aria: t.getAttribute('aria-label')}; }""")
        hb = barb_tile()
        check("C2 %s: an unrevealed barbarian camp draws no piece and no chip" % label,
              (not hb["piece"]) and (not hb["chip"]) and hb["fog"], str(hb)[:140])
        check("C2 %s: the unrevealed camp leaks no count in its aria-label" % label,
              "4 barbarians" not in (hb["aria"] or ""), hb["aria"])
        pg.evaluate("() => { S.fog.nord.push('B3'); render(); return true; }")
        pg.wait_for_timeout(250)
        sb = barb_tile()
        check("C2 %s: the same camp, revealed, shows the barbarian piece and its chip" % label,
              sb["piece"] and sb["src"] == uris.get("barb") and sb["chip"].startswith("b4") and (not sb["fog"]),
              str(sb)[:140])

    # ------------------------------------------------- C3: row depth + clipping
    for drama in (True, False):
        label = "diamond" if drama else "flat"
        pg.evaluate(SETUP, {"drama": drama}); pg.wait_for_timeout(250)
        pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", 1); pg.wait_for_timeout(220)
        geo = pg.evaluate(GEO)
        sx, sy = pg.evaluate("() => [window.scrollX, window.scrollY]")
        q = {k: [[p[0] + sx, p[1] + sy] for p in v] for k, v in geo["quads"].items()}
        pieces = {p["tile"]: p for p in geo["pieces"]}

        # --- row depth: the D5 piece (front row) must paint over D4's tile
        m5, _ = mask(pg, pieces["D5"], sx, sy)
        over_back = [p for p in m5 if inside((p[0] + 0.5, p[1] + 0.5), q["D4"])]
        # The crossing is the head and spear silhouette (the art is narrow at the top),
        # so the count is small by construction; what matters is that hiding the piece
        # changes pixels inside the back tile's quad, i.e. the front piece is painted
        # over the row behind it rather than clipped out of it.
        check("C3 %s 1x: a front-row piece paints over the tile behind it" % label,
              len(over_back) >= 5, "%d painted px inside D4's quad" % len(over_back))

        # --- no clipping at 1x: the back-row piece (D1) paints ABOVE its own tile
        m1, _ = mask(pg, pieces["D1"], sx, sy)
        top_edge = min(v[1] for v in q["D1"])
        above = [p for p in m1 if p[1] + 0.5 < top_edge - 1.0]
        check("C3 %s 1x: the back-row piece is not cut by its tile's top edge" % label,
              len(above) > 5, "%d painted px above D1's quad (top edge y=%.1f)" % (len(above), top_edge))
        check("C3 %s 1x: the back-row piece is fully painted, not a stub" % label,
              len(m1) > 200, "%d painted px" % len(m1))

        # --- taps are unchanged: geometric picking still owns the tile (measured at 1x,
        # where every tile is on screen; at 2.5x the outer rows are off the viewport)
        hit = pg.evaluate("""() => {
          var out = [];
          [].slice.call(document.querySelectorAll('#board [data-tile]')).forEach(function (t) {
            var r = t.getBoundingClientRect();
            var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
            // only tiles whose centre is actually on screen can be hit-tested
            if (cx < 4 || cy < 4 || cx > window.innerWidth - 4 || cy > window.innerHeight - 4) return;
            var el = document.elementFromPoint(cx, cy);
            var tile = el && el.closest ? el.closest('[data-tile]') : null;
            out.push({id: t.getAttribute('data-tile'),
                      hit: tile ? tile.getAttribute('data-tile') : null});
          });
          return out;
        }""")
        bad = [h for h in hit if h["hit"] != h["id"]]
        check("C3 %s: every on-screen tile centre still resolves to its own tile" % label,
              (not bad) and len(hit) >= 18, "%d tiles tested, misses=%s" % (len(hit), bad[:4] or "none"))

        # --- zoomed: the board still clips to its frame (0373 behaviour)
        pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", 2.5); pg.wait_for_timeout(300)
        geo2 = pg.evaluate(GEO)
        pieces2 = {p["tile"]: p for p in geo2["pieces"]}
        sx2, sy2 = pg.evaluate("() => [window.scrollX, window.scrollY]")
        vp = [geo2["viewport"][0] + sx2, geo2["viewport"][1] + sy2,
              geo2["viewport"][2] + sx2, geo2["viewport"][3] + sy2]
        worst = 0
        for tid in ("D5", "E5"):
            m, _ = mask(pg, pieces2[tid], sx2, sy2)
            out = [p for p in m if not (vp[0] - 0.5 <= p[0] + 0.5 <= vp[2] + 0.5 and
                                        vp[1] - 0.5 <= p[1] + 0.5 <= vp[3] + 0.5)]
            worst = max(worst, len(out))
        check("C3 %s 2.5x: no piece pixel escapes the viewport clip box" % label,
              worst == 0, "max %d px outside the clip" % worst)


    # ------------------------------------------------- D: treasure chest (Part D)
    SETUP_D = """(o) => {
      localStorage.setItem('pc-boardsize', '8');
      setDrama(!!o.drama);
      localStorage.removeItem('pc-save');
      S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
      var all = Object.keys(S.tiles);
      // D6 holds a treasure the Nord side has NOT revealed; B4 is Cartography-mapped
      S.fogOn = true; S.fog = {nord: all.filter(function (id) { return id !== 'D6' && id !== 'B4'; }), ember: []};
      S.map = {nord: ['B4'], ember: []};
      all.forEach(function (id) {
        var t = S.tiles[id];
        if (t.capitalSide) return;
        t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
        t.militia = 0; t.armies = 0; t.owner = null;
      });
      S.tiles['C5'].treasure = {kind: 'gold'};          // revealed, bare treasure
      S.tiles['E5'].treasure = {kind: 'armies'};        // revealed, stack standing on it
      S.tiles['D6'].treasure = {kind: 'gold'};          // face-down
      S.tiles['B4'].treasure = {kind: 'gold'};          // mapped, not scouted
      S.tiles['E5'].owner = 'nord'; S.tiles['E5'].armies = 3;
      S.tiles['E5'].spent = 0; S.tiles['E5'].immobile = 0;
      S.tiles['D5'].owner = 'nord'; S.tiles['D5'].armies = 2;
      S.tiles['D5'].spent = 0; S.tiles['D5'].immobile = 0;
      ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
      ui.sel = null; ui.assault = null; ui.busy = false;
      showScreen('game'); zoomReset(); render(); window.scrollTo(0, 0);
    }"""

    for drama in (True, False):
        label = "diamond" if drama else "flat"
        pg.evaluate(SETUP_D, {"drama": drama}); pg.wait_for_timeout(300)
        for z in (1, 2.5):
            pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", z); pg.wait_for_timeout(280)
            d = pg.evaluate("""() => {
              function one(id) {
                var t = document.querySelector('#board [data-tile="' + id + '"]');
                if (!t) return null;
                var ch = t.querySelector('.chest-piece');
                return {chest: !!ch, glyph: !!t.querySelector('.glyph'),
                        knight: !!t.querySelector('.unit-piece:not(.chest-piece)'),
                        fog: t.classList.contains('fog'),
                        aria: t.getAttribute('aria-label')};
              }
              return {C5: one('C5'), E5: one('E5'), D6: one('D6'), B4: one('B4')};
            }""")
            check("D1 %s %.1fx: a revealed treasure shows the chest piece" % (label, z),
                  d["C5"]["chest"] and not d["C5"]["glyph"], str(d["C5"]))
            check("D1 %s %.1fx: the chest follows the reveal into a stack's tile" % (label, z),
                  d["E5"]["chest"] and d["E5"]["knight"], str(d["E5"]))
            check("D2 %s %.1fx: a face-down treasure shows no chest" % (label, z),
                  (not d["D6"]["chest"]) and d["D6"]["fog"], str(d["D6"]))
            check("D2 %s %.1fx: the face-down tile leaks no treasure text" % (label, z),
                  "Treasure" not in (d["D6"]["aria"] or ""), d["D6"]["aria"])
            check("D5 %s %.1fx: a Cartography-mapped treasure keeps the flat glyph, no chest" % (label, z),
                  d["B4"]["glyph"] and (not d["B4"]["chest"]), str(d["B4"]))
            pg.screenshot(path=os.path.join(SHOTS, "%s-%s-%sx-chest.png"
                                            % (TAG, label, str(z).replace(".", "_"))), full_page=True)

        # --- D3: the knight stands in front of the chest, and the badge still fits
        pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", 1); pg.wait_for_timeout(250)
        geo = pg.evaluate(GEO)
        sx, sy = pg.evaluate("() => [window.scrollX, window.scrollY]")
        q = {k: [[p[0] + sx, p[1] + sy] for p in v] for k, v in geo["quads"].items()}
        # the KNIGHT, not the chest: the chest is also a .unit-piece and comes first in
        # the tile's DOM, so it must be selected out explicitly.
        kn_rect = pg.evaluate("""() => { var k = document.querySelector('#board [data-tile="E5"] .unit-piece:not(.chest-piece)');
          var r = k.getBoundingClientRect();
          return [r.left + window.scrollX, r.top + window.scrollY, r.width, r.height]; }""")
        chest_rect = pg.evaluate("""() => { var r = document.querySelector('#board [data-tile="E5"] .chest-piece').getBoundingClientRect();
          return [r.left + window.scrollX, r.top + window.scrollY, r.right + window.scrollX, r.bottom + window.scrollY]; }""")
        m = mask_sel(pg, kn_rect, '#board [data-tile="E5"] .unit-piece:not(.chest-piece)', sx, sy)
        over_chest = [p for p in m if chest_rect[0] <= p[0] + 0.5 <= chest_rect[2] and
                      chest_rect[1] <= p[1] + 0.5 <= chest_rect[3]]
        check("D3 %s 1x: the stack's knight paints in front of the chest" % label,
              len(over_chest) >= 5, "%d knight px inside the chest's box" % len(over_chest))
        # badge containment on the stack-on-treasure tile, measured by painted pixels
        bad = pg.evaluate("""() => { var b = document.querySelector('#board [data-tile="E5"] .armies');
          if (!b) return null; var r = b.getBoundingClientRect();
          return [r.left + window.scrollX, r.top + window.scrollY, r.width, r.height]; }""")
        check("D3 %s: the stack on a treasure still shows its badge" % label, bad is not None, str(bad))
        if bad:
            bm = badge_mask(pg, bad, sx, sy)
            outside = [p for p in bm if not inside((p[0] + 0.5, p[1] + 0.5), q["E5"])]
            intr = [p for p in bm if any(inside((p[0] + 0.5, p[1] + 0.5), oq) for k2, oq in q.items() if k2 != "E5")]
            check("D3 %s: stack-on-treasure badge stays inside its own quad" % label,
                  len(outside) == 0 and len(intr) == 0,
                  "outside=%d intrusions=%d of %d px" % (len(outside), len(intr), len(bm)))

        # --- D3b (Nova MINOR): a chest tile keeps a VISIBLE caption on the flat board,
        # and the label's ink must not sit on the chest art.
        if not drama:
            cap = pg.evaluate("""() => { var n = document.querySelector('#board [data-tile="C5"] .tname');
              if (!n) return null; var cs = getComputedStyle(n), r = n.getBoundingClientRect();
              return {disp: cs.display, txt: (n.textContent || '').trim(),
                      rect: [r.left + window.scrollX, r.top + window.scrollY, r.width, r.height]}; }""")
            check("D3b flat: a chest tile still shows a visible caption",
                  bool(cap) and cap["disp"] != "none" and bool(cap["txt"]), str(cap and {k: cap[k] for k in ("disp", "txt")}))
            if cap and cap["disp"] != "none":
                # both masks must share one window, or the intersection is meaningless
                w = cap["rect"]
                x0 = max(0, int(w[0] + sx) - 40); y0 = max(0, int(w[1] + sy) - 60)
                clip = {"x": x0, "y": y0, "width": int(w[2]) + 80, "height": int(w[3]) + 80}
                def m2(sel):
                    a = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
                    pg.evaluate("(s) => { var e = document.querySelector(s); if (e) e.style.visibility = 'hidden'; return true; }", sel)
                    pg.wait_for_timeout(80)
                    b2 = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip))).convert("RGB")).astype(int)
                    pg.evaluate("(s) => { var e = document.querySelector(s); if (e) e.style.visibility = ''; return true; }", sel)
                    pg.wait_for_timeout(50)
                    d2 = np.abs(a - b2).max(axis=2)
                    ys, xs = np.where(d2 > 10)
                    return set(zip((xs + x0).tolist(), (ys + y0).tolist()))
                ch = m2('#board [data-tile="C5"] .chest-piece')
                tx = m2('#board [data-tile="C5"] .tname')

                # 0375: both masks were picking up a 2 px repaint flicker in the
                # NEIGHBOURING tile's coordinate span (measured: (179,462) and
                # (184,462), elementFromPoint -> 'SPAN.coord in D5', 22 px outside the
                # caption's own box) -- hiding an element inside the preserve-3d board
                # re-antialiases a sibling's text, which the hide-diff cannot tell from
                # ink. Gate each mask to the element that was hidden (the chest keeps a
                # 2 px allowance for its 1 px drop shadow): a real caption-over-chest
                # overlap is hundreds of px inside both boxes, a repaint flicker is not.
                def own(mask, rect, pad):
                    x0r, y0r = rect[0] + sx, rect[1] + sy
                    x1r, y1r = x0r + rect[2], y0r + rect[3]
                    return set(p for p in mask
                               if x0r - pad <= p[0] <= x1r + pad and y0r - pad <= p[1] <= y1r + pad)

                chest_rect = pg.evaluate("""() => { var c = document.querySelector('#board [data-tile="C5"] .chest-piece');
                  if (!c) return null; var r = c.getBoundingClientRect();
                  return [r.left, r.top, r.width, r.height]; }""")
                ch = own(ch, chest_rect, 2) if chest_rect else set()
                tx = own(tx, w, 1)
                check("D3b flat: the caption's ink does not sit on the chest art",
                      len(ch & tx) == 0, "%d shared ink px (label %d, chest %d)" % (len(ch & tx), len(tx), len(ch)))

        # --- D4: the reachable ring over a treasure tile still reads
        pg.evaluate("() => { ui.sel = 'D5'; render(); window.scrollTo(0, 0); }"); pg.wait_for_timeout(300)
        reach = pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="C5"]');
          return {reachable: t.classList.contains('reachable'), id: t.getAttribute('data-tile')}; }""")
        check("D4 %s: a treasure tile can be a legal destination" % label, reach["reachable"], str(reach))
        if reach["reachable"]:
            m4 = pg.evaluate(TILEGEO, "C5")
            qq = m4["quad"]
            c = (sum(p[0] for p in qq) / 4.0, sum(p[1] for p in qq) / 4.0)
            mids = [((qq[k][0] + qq[(k + 1) % 4][0]) / 2.0, (qq[k][1] + qq[(k + 1) % 4][1]) / 2.0) for k in range(4)]

            def sample(cls_on):
                pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="C5"]'); return true; }""")
                shot = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True))).convert("RGB")).astype(int)
                rim, inner = [], []
                for mp in mids:
                    for step in range(1, 101):
                        f = step / 100.0
                        x, y = c[0] + (mp[0] - c[0]) * f, c[1] + (mp[1] - c[1]) * f
                        xi, yi = int(round(x)), int(round(y))
                        if not (0 <= yi < shot.shape[0] and 0 <= xi < shot.shape[1]):
                            continue
                        L = lum(tuple(int(v) for v in shot[yi, xi]))
                        if f >= 0.88:
                            rim.append(L)
                        elif 0.30 <= f <= 0.60:
                            inner.append(L)
                return rim, inner

            pg.evaluate("() => { document.querySelector('#board [data-tile=\"C5\"]').classList.remove('reachable'); return true; }")
            pg.wait_for_timeout(120)
            off_rim, off_inner = sample(False)
            pg.evaluate("() => { document.querySelector('#board [data-tile=\"C5\"]').classList.add('reachable'); return true; }")
            pg.wait_for_timeout(120)
            on_rim, _ = sample(True)
            if off_inner and on_rim:
                art = float(min(off_inner))
                bright = float(max(on_rim))
                ratio = round((bright + 0.05) / (art + 0.05), 2)
                print("      %s: treasure-tile ring bright L=%.3f vs art L=%.3f -> %.2f:1"
                      % (label, bright, art, ratio), flush=True)
                check("D4 %s: the reachable ring over a treasure tile reads at >= 4.5:1" % label,
                      ratio >= 4.5, "ratio=%.2f" % ratio)
            else:
                check("D4 %s: treasure-tile ring measurable" % label, False,
                      "rim=%d art=%d" % (len(on_rim), len(off_inner)))
        pg.screenshot(path=os.path.join(SHOTS, "%s-%s-1x-chest-selected.png" % (TAG, label)), full_page=True)
        pg.evaluate("() => { ui.sel = null; render(); }")

    check("no page errors", not errs, str(errs[:2]))
    print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
    if fails:
        print("FAILED: " + ", ".join(fails))
    browser.close()

sys.exit(1 if fails else 0)
