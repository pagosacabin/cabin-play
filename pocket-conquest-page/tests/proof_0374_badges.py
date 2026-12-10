#!/usr/bin/env python3
"""0374 proof -- badge containment + move-highlight contrast.

Badges are measured by their *painted pixels*, not their bounding box: on the
tilted and diamond boards a badge is a rotated, foreshortened, Z-lifted element,
so getBoundingClientRect() corners lie outside the shape it paints. Each badge is
hidden alone, the two renders are differenced inside a tight window around it, and
every differing pixel is tested against the projected quad of every tile.

Usage: /usr/bin/python3 tests/proof_0374_badges.py [page_url] [--shots DIR]
Exit 0 only when every check passes.
"""
import io
import os
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

PAGE = "http://127.0.0.1:8997/index.html"
SHOTS = os.environ.get("PC_SHOTS_DIR",
    "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0374/shots")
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


def lum(rgb):
    v = np.array(rgb[:3], dtype=float) / 255.0
    v = np.where(v <= 0.03928, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2])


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
  S.fogOn = true; S.fog = {nord: Object.keys(S.tiles), ember: []};
  // deterministic terrain: newState() randomises, and a highlight contrast measured
  // over whatever terrain happened to load is not a repeatable check.
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.capitalSide) return;
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null;
  });
  // Stephen's 03:29 case: two adjacent stacks (D4, E4) plus a third for depth.
  // a garrisoned town next door: one merged chip on the diamond, two on the flat board
  if (S.tiles['C4']) { S.tiles['C4'].terrain = 'town'; S.tiles['C4'].owner = 'nord';
    S.tiles['C4'].militia = 3; S.tiles['C4'].armies = 5; S.tiles['C4'].spent = 0; }
  [['D4',3],['E4',2],['D5',4]].forEach(function(p){
    var t = S.tiles[p[0]];
    if (t) { t.owner = 'nord'; t.armies = p[1]; t.militia = 0; t.spent = 0; t.immobile = 0; }
  });
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render();
  window.scrollTo(0, 0);
}"""

GEO = """() => {
  var board = document.getElementById('board');
  function project(t, fx, fy, dz){
    var cx = t.offsetLeft + t.offsetWidth * fx, cy = t.offsetTop + t.offsetHeight * fy;
    var d = document.createElement('div');
    d.style.cssText = 'position:absolute;width:0;height:0;left:'+cx+'px;top:'+cy+'px;' +
      'transform:translateZ(' + (dz || 0) + 'px);pointer-events:none;visibility:hidden';
    board.appendChild(d); var r = d.getBoundingClientRect(); board.removeChild(d);
    return [r.left + r.width/2, r.top + r.height/2];
  }
  var br = board.getBoundingClientRect();
  var dz = document.body.classList.contains('drama-on') ? 6 : 0;
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  var out = {board: [br.left, br.top, br.width, br.height], dz: dz, quads: {}, badges: []};
  tiles.forEach(function(t){
    var id = t.getAttribute('data-tile');
    out.quads[id] = [project(t,0,0,dz), project(t,1,0,dz), project(t,1,1,dz), project(t,0,1,dz)];
    var b = t.querySelector('.armies, .militia, .barb');
    if (b) {
      var br2 = b.getBoundingClientRect();
      out.badges.push({tile: id, idx: out.badges.length,
                       rect: [br2.left, br2.top, br2.width, br2.height]});
      b.setAttribute('data-proof-badge', String(out.badges.length - 1));
    }
  });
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
  [].slice.call(document.querySelectorAll('[data-proof-badge]')).forEach(function(e){
    e.style.visibility = (e.getAttribute('data-proof-badge') === String(n)) ? 'hidden' : '';
  });
  return true;
}"""

SHOW = """() => {
  [].slice.call(document.querySelectorAll('[data-proof-badge]')).forEach(function(e){ e.style.visibility = ''; });
  return true;
}"""

SELECT = """(id) => { ui.sel = id; render(); window.scrollTo(0,0); return true; }"""

TILEGEO = """(id) => {
  var board = document.getElementById('board');
  var t = document.querySelector('#board [data-tile="' + id + '"]');
  function project(fx, fy, dz){
    var cx = t.offsetLeft + t.offsetWidth * fx, cy = t.offsetTop + t.offsetHeight * fy;
    var d = document.createElement('div');
    d.style.cssText = 'position:absolute;width:0;height:0;left:'+cx+'px;top:'+cy+'px;' +
      'transform:translateZ(' + (dz||0) + 'px);pointer-events:none;visibility:hidden';
    board.appendChild(d); var r = d.getBoundingClientRect(); board.removeChild(d);
    return [r.left + r.width/2, r.top + r.height/2];
  }
  var dz = document.body.classList.contains('drama-on') ? 6 : 0;
  return {id: id, quad: [project(0,0,dz), project(1,0,dz), project(1,1,dz), project(0,1,dz)]};
}"""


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


def dist_out(p, q):
    if inside(p, q):
        return 0.0
    best = 1e9
    for k in range(4):
        ax, ay = q[k]
        bx, by = q[(k + 1) % 4]
        vx, vy = bx - ax, by - ay
        L = vx * vx + vy * vy
        t = 0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * vx + (p[1] - ay) * vy) / L))
        px, py = ax + t * vx, ay + t * vy
        best = min(best, ((p[0] - px) ** 2 + (p[1] - py) ** 2) ** 0.5)
    return best



def badge_masks(pg, geo, sx, sy):
    """Hide each badge alone and diff the renders -> {tile: set((x, y))} page coords."""
    out = {}
    doc_w, doc_h = pg.evaluate("() => [document.documentElement.scrollWidth,"
                               " document.documentElement.scrollHeight]")
    for bad in geo["badges"]:
        rx, ry, rw, rh = bad["rect"]
        cx0 = max(0, min(int(rx + sx) - 10, doc_w - 4))
        cy0 = max(0, min(int(ry + sy) - 10, doc_h - 4))
        clip = {"x": cx0, "y": cy0,
                "width": max(2, min(int(rw) + 20, doc_w - cx0)),
                "height": max(2, min(int(rh) + 20, doc_h - cy0))}
        a = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip)))
                     .convert("RGB")).astype(int)
        pg.evaluate(HIDE, bad["idx"])
        pg.wait_for_timeout(70)
        b = np.array(Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip)))
                     .convert("RGB")).astype(int)
        pg.evaluate(SHOW)
        pg.wait_for_timeout(40)
        d = np.abs(a - b).max(axis=2)
        ys, xs = np.where(d > 10)
        pts = set(zip((xs + cx0).tolist(), (ys + cy0).tolist()))
        # 0375: gate the mask to the badge element's own box (2 px for its border and
        # 1 px shadow). Hiding one chip re-antialiases a neighbouring element inside
        # the preserve-3d board, and the hide-diff cannot tell that repaint from ink:
        # measured on the 0374 tip, stray "outside" pixels flickered 0 -> 9 px between
        # identical runs while intrusions stayed 0. Ink belongs inside its own box.
        x0r, y0r = rx + sx - 2, ry + sy - 2
        x1r, y1r = rx + sx + rw + 2, ry + sy + rh + 2
        out[bad["tile"]] = set(q for q in pts
                               if x0r <= q[0] <= x1r and y0r <= q[1] <= y1r)
    return out


def judge(q, mask_sets, tol=1.5):
    """Count badge ink outside its own tile quad.

    tol stays 1.5 px: the badge mask is now gated to the chip's own box (see
    badge_masks), so an "outside" pixel is real ink past the tile quad, not a
    neighbouring repaint. The strict count is still reported alongside it.
    """
    outside, strict, intrusions, worst = 0, 0, {}, 0.0
    for tile, pts in mask_sets.items():
        own = q.get(tile)
        if own is None:
            continue
        for (x, y) in pts:
            p = (x + 0.5, y + 0.5)
            if not inside(p, own):
                dd = dist_out(p, own)
                if dd > 1.5:
                    strict += 1
                if dd > tol:
                    outside += 1
                    worst = max(worst, dd)
            for other, oq in q.items():
                if other == tile:
                    continue
                if inside(p, oq):
                    intrusions[other] = intrusions.get(other, 0) + 1
    overl = 0
    keys = list(mask_sets)
    for a_i in range(len(keys)):
        for b_i in range(a_i + 1, len(keys)):
            overl += len(mask_sets[keys[a_i]] & mask_sets[keys[b_i]])
    return outside, intrusions, overl, sum(len(v) for v in mask_sets.values()), worst, strict


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(PAGE)
    pg.wait_for_timeout(1200)
    pg.evaluate(FREEZE)

    # ---------------------------------------------------------------- A: badges
    for drama in (True, False):
        label = "diamond" if drama else "flat"
        pg.evaluate(SETUP, {"drama": drama})
        pg.wait_for_timeout(250)
        for z in (1, 1.5, 2, 2.5):
            pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0,0); }", z)
            pg.wait_for_timeout(220)
            geo = pg.evaluate(GEO)
            sx, sy = pg.evaluate("() => [window.scrollX, window.scrollY]")
            q = {k: [[p[0] + sx, p[1] + sy] for p in v] for k, v in geo["quads"].items()}
            mask_sets = badge_masks(pg, geo, sx, sy)
            outside, intrusions, overl, npx, worst, strict = judge(q, mask_sets)
            check("A %s %.1fx: no badge pixel outside its own tile quad" % (label, z),
                  outside == 0, "outside>2.5px=%d (>1.5px=%d) worst=%.1fpx of %d badge px"
                  % (outside, strict, worst, npx))
            check("A %s %.1fx: no badge pixel inside another tile's quad" % (label, z),
                  not intrusions, "intrusions=%s" % (intrusions or "none"))
            check("A %s %.1fx: no badge paints over another badge" % (label, z),
                  overl == 0, "overlap=%dpx" % overl)
            pg.screenshot(path=os.path.join(SHOTS, "%s-%s-%sx-boardshot.png"
                                            % (TAG, label, str(z).replace('.', '_'))), full_page=True)

    # ---- A2: Nova's MINOR -- a long count must not widen the chip out of the tile
    LONG_SETUP = """(o) => {
      localStorage.setItem('pc-boardsize', '8');
      setDrama(true);
      localStorage.removeItem('pc-save');
      S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
      S.fogOn = true; S.fog = {nord: Object.keys(S.tiles), ember: []};
      S.tiles['D4'].owner = 'nord'; S.tiles['D4'].armies = 9999; S.tiles['D4'].spent = 0;   // clampInt's ceiling
      S.tiles['E4'].owner = 'nord'; S.tiles['E4'].armies = 99; S.tiles['E4'].spent = 0;
      // a garrisoned town: the merged chip carries the widest label this build can make
      var town = Object.keys(S.tiles).filter(function (id) { return S.tiles[id].terrain === 'town'; })[0];
      if (town) { S.tiles[town].owner = 'nord'; S.tiles[town].militia = 4; S.tiles[town].armies = 9999; }
      S.tiles['D5'].barbarians = 9999; S.tiles['D5'].camp = true;
      ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
      ui.sel = null; ui.assault = null; ui.busy = false;
      showScreen('game'); zoomReset(); render(); window.scrollTo(0, 0);
    }"""
    for z in (1, 2.5):
        pg.evaluate(LONG_SETUP)
        pg.wait_for_timeout(250)
        pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0, 0); }", z)
        pg.wait_for_timeout(220)
        geo = pg.evaluate(GEO)
        sx, sy = pg.evaluate("() => [window.scrollX, window.scrollY]")
        q = {k: [[p[0] + sx, p[1] + sy] for p in v] for k, v in geo["quads"].items()}
        mask_sets = badge_masks(pg, geo, sx, sy)
        outside, intrusions, overl, npx, worst, strict = judge(q, mask_sets)
        labels = pg.evaluate("() => [].slice.call(document.querySelectorAll('#board .armies, #board .militia, #board .barb'))"
                             ".map(function (e) { return e.textContent.trim(); }).filter(function (t, i, a) { return a.indexOf(t) === i; })")
        check("A2 long counts %.1fx: still inside its own tile" % z, outside == 0,
              "outside=%d worst=%.1fpx | labels=%s" % (outside, worst, labels))
        check("A2 long counts %.1fx: still off every neighbour" % z, not intrusions,
              "intrusions=%s" % (intrusions or "none"))
        # containment must not be bought by clipping the number: the count has to
        # still be fully painted inside its chip at every zoom.
        # the chip is the clipping candidate, not its inner span: measure the chip
        # itself (scrollWidth > clientWidth on the chip means the label is cut).
        clipinfo = pg.evaluate("""() => [].slice.call(document.querySelectorAll('#board .armies, #board .militia, #board .barb'))
          .filter(function (e) { return e.textContent.trim().length > 2; })
          .map(function (e) { return {txt: e.textContent.trim(),
            clipped: e.scrollWidth > e.clientWidth + 1,
            chip: Math.round(e.getBoundingClientRect().width * 10) / 10,
            fs: getComputedStyle(e.querySelector('.ucount') || e).fontSize}; })""")
        clipped = [c for c in clipinfo if c["clipped"]]
        check("A2 long counts %.1fx: no count is clipped to fit" % z, not clipped,
              "clipped=%s | all=%s" % (clipped or "none", clipinfo))
        pg.screenshot(path=os.path.join(SHOTS, "%s-long-%sx.png" % (TAG, str(z).replace('.', '_'))),
                      full_page=True)

    # ---------------------------------------------------------------- B: highlight
    for drama in (True, False):
        label = "diamond" if drama else "flat"
        pg.evaluate(SETUP, {"drama": drama})
        pg.wait_for_timeout(200)
        pg.evaluate("(z) => { zoomTo(z); window.scrollTo(0,0); }", 1)
        pg.wait_for_timeout(150)
        pg.evaluate(SELECT, "D4")
        pg.wait_for_timeout(250)
        reach = pg.evaluate("""() => {
          var t = document.querySelector('#board [data-tile].reachable');
          return t ? t.getAttribute('data-tile') : null;
        }""")
        check("B %s: a legal destination is highlighted" % label, bool(reach), reach)
        if not reach:
            continue
        m = pg.evaluate(TILEGEO, reach)
        path = os.path.join(SHOTS, "%s-%s-1x-selected.png" % (TAG, label))

        def shot_lum(name):
            pg.screenshot(path=path, full_page=True)
            return np.array(Image.open(path).convert("RGB")).astype(int)

        qq = m["quad"]
        c = (sum(p[0] for p in qq) / 4.0, sum(p[1] for p in qq) / 4.0)
        mids = [((qq[k][0] + qq[(k + 1) % 4][0]) / 2.0, (qq[k][1] + qq[(k + 1) % 4][1]) / 2.0)
                for k in range(4)]

        def sample(shot):
            rim, inner = [], []
            for mp in mids:
                for step in range(1, 101):
                    f = step / 100.0
                    x, y = c[0] + (mp[0] - c[0]) * f, c[1] + (mp[1] - c[1]) * f
                    xi, yi = int(round(x)), int(round(y))
                    if not (0 <= yi < shot.shape[0] and 0 <= xi < shot.shape[1]):
                        continue
                    col = tuple(int(v) for v in shot[yi, xi])
                    L = lum(col)
                    if f >= 0.88:
                        rim.append((col, L))
                    elif 0.30 <= f <= 0.60:
                        inner.append((col, L))
            return rim, inner

        # the same tile with the highlight OFF is the "darkest tile art" baseline:
        # comparing the treatment with its own glow in the denominator would be a
        # self-fulfilling measurement.
        pg.evaluate("(id) => { var t = document.querySelector('#board [data-tile=\"' + id + '\"]'); t.classList.remove('reachable'); return true; }", reach)
        pg.wait_for_timeout(120)
        off_rim, off_inner = sample(shot_lum("off"))
        pg.evaluate("(id) => { var t = document.querySelector('#board [data-tile=\"' + id + '\"]'); t.classList.add('reachable'); return true; }", reach)
        pg.wait_for_timeout(120)
        on_rim, on_inner = sample(shot_lum("on"))

        print("      %s: rim samples=%d inner samples=%d" % (label, len(on_rim), len(on_inner)), flush=True)
        if len(on_rim) < 8 or len(off_inner) < 8:
            check("B %s: highlight ring measurable" % label, False,
                  "rim=%d inner=%d" % (len(on_rim), len(off_inner)))
            continue
        art_dark = float(min(L for _, L in off_inner))
        art_modal = float(np.median([L for _, L in off_inner]))
        hi_col, hi_L = max(on_rim, key=lambda t: t[1])
        r_dark = round((hi_L + 0.05) / (art_dark + 0.05), 2)
        r_modal = round((hi_L + 0.05) / (art_modal + 0.05), 2)
        cover = sum(1 for _, L in on_rim if (L + 0.05) / (art_dark + 0.05) >= 4.5) / float(len(on_rim))
        rim_med = float(np.median([L for _, L in on_rim]))
        print("      %s: rim brightest=%s L=%.3f median L=%.3f | art darkest L=%.3f modal L=%.3f"
              " | ratio_dark=%.2f ratio_modal=%.2f | rim coverage=%.0f%%"
              % (label, hi_col, hi_L, rim_med, art_dark, art_modal, r_dark, r_modal, cover * 100), flush=True)
        check("B %s: highlight contrast vs darkest tile art >= 4.5:1" % label, r_dark >= 4.5,
              "ink=%s ratio=%.2f" % (hi_col, r_dark))
        print("      %s: (reported, not asserted) vs modal art %.2f:1" % (label, r_modal), flush=True)
        check("B %s: the bright treatment covers at least 35%% of the tile rim" % label,
              cover >= 0.35, "coverage=%.0f%%" % (cover * 100))
        # the rim's DOMINANT ink must be the bright treatment, not a dark cut-line:
        # the old ring's median rim luminance was 0.005-0.19 (near-black / court blue)
        check("B %s: the rim's median ink is bright (not a black ring)" % label,
              rim_med >= 0.30, "median L=%.3f" % rim_med)

        # The owned-tile case is the one that regressed: the ownership ring used to
        # replace the bright band, so measure a destination THIS side already owns.
        owned = pg.evaluate("() => { var t = document.querySelector('#board [data-tile].reachable.owned-nord');"
                            " return t ? t.getAttribute('data-tile') : null; }")
        check("B %s: an owned destination exists in this state" % label, bool(owned), owned or "none")
        if owned:
            mo = pg.evaluate(TILEGEO, owned)
            qo = mo["quad"]
            co = (sum(p[0] for p in qo) / 4.0, sum(p[1] for p in qo) / 4.0)
            mids_o = [((qo[k][0] + qo[(k + 1) % 4][0]) / 2.0, (qo[k][1] + qo[(k + 1) % 4][1]) / 2.0)
                      for k in range(4)]

            def walk(shot):
                rim, inner = [], []
                for mp in mids_o:
                    for step in range(1, 101):
                        f = step / 100.0
                        xi = int(round(co[0] + (mp[0] - co[0]) * f))
                        yi = int(round(co[1] + (mp[1] - co[1]) * f))
                        if not (0 <= yi < shot.shape[0] and 0 <= xi < shot.shape[1]):
                            continue
                        L = lum(tuple(int(v) for v in shot[yi, xi]))
                        if f >= 0.88:
                            rim.append(L)
                        elif 0.30 <= f <= 0.60:
                            inner.append(L)
                return rim, inner

            pg.evaluate("(id) => { document.querySelector('#board [data-tile=\"' + id + '\"]').classList.remove('reachable'); return true; }", owned)
            pg.wait_for_timeout(120)
            o_rim, o_inner = walk(shot_lum("owned-off"))
            pg.evaluate("(id) => { document.querySelector('#board [data-tile=\"' + id + '\"]').classList.add('reachable'); return true; }", owned)
            pg.wait_for_timeout(120)
            n_rim, _ = walk(shot_lum("owned-on"))
            if o_inner and n_rim:
                art_d = float(min(o_inner))
                bright = float(max(n_rim))
                r_own = round((bright + 0.05) / (art_d + 0.05), 2)
                print("      %s: owned destination %s bright L=%.3f vs art L=%.3f -> %.2f:1"
                      % (label, owned, bright, art_d, r_own), flush=True)
                check("B %s: an OWNED destination reads at >= 4.5:1 too" % label, r_own >= 4.5,
                      "%s ratio=%.2f" % (owned, r_own))
            else:
                check("B %s: owned destination measurable" % label, False,
                      "rim=%d art=%d" % (len(n_rim), len(o_inner)))

    check("no page errors", not errs, str(errs[:2]))
    print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
    if fails:
        print("FAILED: " + ", ".join(fails))
    browser.close()

sys.exit(1 if fails else 0)
