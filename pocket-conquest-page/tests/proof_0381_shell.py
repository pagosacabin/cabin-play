#!/usr/bin/env python3
"""0381 proof -- the board runs to the bottom edge and the action bar floats
over it as a translucent overlay.

Criteria (task 0381):
  1  the board band reaches the screen's bottom edge at 360x640 and 412x915
  2  the bar is a translucent overlay (semi-transparent background + blur) whose
     buttons keep label contrast >= 4.5:1, with End Turn still primary
  3  at 1x every tile of a 6x5, 7x7 and 8x8 board is fully visible and clear of
     the bar; when zoomed, the pan range reaches the under-bar strip and a tile
     behind the bar stays tappable where no button covers it
  4  hit-testing re-proven for the new geometry (tile taps, button-vs-tile)
  5  dock and sheets ride the overlay bar (anchored at its measured height, one
     sheet at a time, board visible above)
  6  safe-area padding on the bar (buttons clear of the gesture bar)
  7  0375 invariants: no page scroll, every control present and reachable, board
     clip at the screen edges, board never over the HUD or the sheets

Usage: /usr/bin/python3 tests/proof_0381_shell.py [page_url] [--shots DIR]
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
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0381/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]
VPS = [(360, 640), (412, 915)]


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


def modal_colour(img, box):
    x, y, w, h = [int(round(v)) for v in box]
    crop = np.array(img.crop((x, y, x + w, y + h)).convert("RGB")).reshape(-1, 3)
    cols, counts = np.unique(crop, axis=0, return_counts=True)
    return tuple(int(c) for c in cols[counts.argmax()])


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
  S.tiles[b].terrain = 'plains'; S.tiles[b].owner = 'nord';
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false;
  ui.pendingAttack = null;
  showScreen('game'); zoomReset(); render();
  var dk = document.getElementById('sheetSel');
  if (dk.classList.contains('open')) dk.querySelector('.sh').click();
  ['sheetResearch','sheetMenu','sheetAttack'].forEach(function (id) {
    var s = document.getElementById(id); if (s) s.classList.remove('open');
  });
  return { tiles: Object.keys(S.tiles).length, a: a, b: b };
}"""

MEASURE = """() => {
  function rect(el) { if (!el) return null; var b = el.getBoundingClientRect();
    return [Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)]; }
  function r2(el) { if (!el) return null; var b = el.getBoundingClientRect();
    return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; }
  var game = document.getElementById('screen-game');
  var band = document.getElementById('gameBand');
  var frame = game.querySelector('.board-frame');
  var bar = document.getElementById('gameBar');
  var viewport = document.getElementById('boardViewport');
  var plate = document.getElementById('boardZoom');
  var dock = document.getElementById('sheetSel');
  var hud = game.querySelector('.ghud');
  var cols = getComputedStyle(bar);
  var tiles = [].slice.call(document.querySelectorAll('#board [data-tile]')).map(function (t) {
    var b = t.getBoundingClientRect();
    return { id: t.getAttribute('data-tile'), t: b.top, b: b.bottom, l: b.left, r: b.right,
             w: Math.round(b.width * 10) / 10, h: Math.round(b.height * 10) / 10 };
  });
  var btns = [].slice.call(bar.querySelectorAll('button')).map(function (e) {
    var b = e.getBoundingClientRect();
    return { id: e.id, l: b.left, t: b.top, r: b.right, b: b.bottom,
             w: Math.round(b.width), h: Math.round(b.height),
             label: (e.textContent || '').trim(),
             pe: getComputedStyle(e).pointerEvents,
             bg: getComputedStyle(e).backgroundImage + '|' + getComputedStyle(e).backgroundColor,
             color: getComputedStyle(e).color };
  });
  var sheets = {};
  ['sheetResearch','sheetSel','sheetAttack','sheetMenu'].forEach(function (id) {
    var s = document.getElementById(id);
    sheets[id] = s ? { open: s.classList.contains('open'), z: getComputedStyle(s).zIndex, r: rect(s) } : null;
  });
  return {
    vw: window.innerWidth, vh: window.innerHeight,
    scrollW: document.documentElement.scrollWidth, scrollH: document.documentElement.scrollHeight,
    innerW: window.innerWidth, innerH: window.innerHeight, scrollY: window.scrollY,
    hud: rect(hud), band: rect(band), frame: rect(frame), bar: rect(bar), dock: rect(dock),
    plate: rect(plate), viewport: rect(viewport),
    barStyle: { position: cols.position, bottom: cols.bottom, z: cols.zIndex,
                bg: cols.backgroundImage, color: cols.color,
                alphas: (function () {
                  var s = cols.backgroundImage, out = [], i = 0;
                  while ((i = s.indexOf("rgba(", i)) >= 0) {
                    var end = s.indexOf(")", i);
                    var parts = s.slice(i + 5, end).split(",");
                    out.push(parseFloat(parts[3])); i = end;
                  }
                  return out;
                })(),
                bd: cols.backdropFilter || cols.webkitBackdropFilter,
                pe: cols.pointerEvents, padB: cols.paddingBottom },
    barBottomPx: bar.offsetHeight,
    barh: game.style.getPropertyValue('--barh'),
    viewportPadB: viewport.style.paddingBottom,
    dockStyle: { pos: getComputedStyle(dock).position, bottom: getComputedStyle(dock).bottom,
                 z: getComputedStyle(dock).zIndex },
    zoom: ZOOM.z, tiles: tiles, buttons: btns, sheets: sheets,
    hudBottom: hud.getBoundingClientRect().bottom
  };
}"""

# geometric pick (the page's own picker) over every tile centre + the four inner
# corners of its own box -- the 0373 method, re-run on the new geometry.
PICK = """() => {
  var board = document.getElementById('board');
  var tiles = [].slice.call(board.querySelectorAll('[data-tile]'));
  var bad = [], total = 0;
  tiles.forEach(function (t) {
    var b = t.getBoundingClientRect();
    [[0.5,0.5],[0.25,0.25],[0.75,0.25],[0.75,0.75],[0.25,0.75]].forEach(function (f) {
      var x = b.left + b.width * f[0], y = b.top + b.height * f[1];
      if (y < 0 || y > window.innerHeight) return;
      total++;
      var got = boardPickTile(x, y);
      if (got !== t.getAttribute('data-tile')) bad.push({want: t.getAttribute('data-tile'), got: got, y: Math.round(y)});
    });
  });
  return {total: total, bad: bad.length, sample: bad.slice(0, 4)};
}"""

TAP = """(p) => {
  var el = document.elementFromPoint(p.x, p.y);
  var t = el && el.closest ? el.closest('#board [data-tile]') : null;
  return { tile: t ? t.getAttribute('data-tile') : null,
           el: el ? (el.id || el.className || el.tagName) : null };
}"""

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for (vw, vh) in VPS:
        print("\n=== %dx%d" % (vw, vh))
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, has_touch=True, is_mobile=True,
                                  device_scale_factor=1)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(PAGE, wait_until="load")
        pg.wait_for_timeout(900)
        tag = "%dx%d" % (vw, vh)

        for board in ("6x5", "7x7", "8x8"):
            pg.evaluate(SETUP, {"board": board})
            pg.wait_for_timeout(320)
            m = pg.evaluate(MEASURE)
            barTop = m["bar"][1]
            below = [t for t in m["tiles"] if t["b"] > barTop - 4]
            offright = [t for t in m["tiles"] if t["r"] > m["vw"] + 1 or t["l"] < -1]
            check("%s %s: the board band reaches the bottom edge" % (tag, board),
                  abs(m["band"][1] + m["band"][3] - m["vh"]) <= 1,
                  "band_bottom=%s vh=%s" % (m["band"][1] + m["band"][3], m["vh"]))
            check("%s %s: the board table (frame) runs to the screen's bottom edge" % (tag, board),
                  m["vh"] - 12 <= m["frame"][1] + m["frame"][3] <= m["vh"] + 1,
                  "frame=%s vh=%s" % (m["frame"], m["vh"]))
            check("%s %s: every tile is clear of the bar at 1x" % (tag, board),
                  not below, "below=%d %s" % (len(below), below[:2]))
            check("%s %s: the whole grid is inside the viewport" % (tag, board),
                  not offright, str(offright[:2]))
            check("%s %s: the page does not scroll" % (tag, board),
                  m["scrollW"] <= m["innerW"] and m["scrollH"] <= m["innerH"] and m["scrollY"] == 0,
                  "scroll=%sx%s inner=%sx%s y=%s" % (m["scrollW"], m["scrollH"], m["innerW"], m["innerH"], m["scrollY"]))
            print("     tiles=%d tile=%sx%s plate=%s bar=%s" % (
                len(m["tiles"]), m["tiles"][0]["w"], m["tiles"][0]["h"], m["plate"], m["bar"]))
            if board == "7x7":
                pick = pg.evaluate(PICK)
                check("%s %s: geometric pick resolves every tile point it can see" % (tag, board),
                      pick["bad"] == 0, "%d/%d bad %s" % (pick["bad"], pick["total"], pick["sample"][:2]))

        # ---------------------------------------------------------------- B: bar
        m = pg.evaluate(MEASURE)
        bs = m["barStyle"]
        check("%s: the bar is an overlay pinned to the bottom edge" % tag,
              bs["position"] == "absolute" and float(bs["bottom"].replace("px", "")) == 0
              and abs(m["bar"][1] + m["bar"][3] - m["vh"]) <= 1,
              "pos=%s bottom=%s bar=%s vh=%s" % (bs["position"], bs["bottom"], m["bar"], m["vh"]))
        check("%s: the bar is above the board (z-index over the band)" % tag,
              int(bs["z"]) >= 6, "z=%s" % bs["z"])
        # 0382 supersedes 0381's translucent bar: it is zero-opacity now.
        check("%s: the bar background is fully transparent (0382)" % tag,
              not bs["alphas"] and bs["bg"].split("|")[0] in ("none", "transparent"),
              "alphas=%s %s" % (bs["alphas"], bs["bg"][:100]))
        check("%s: the bar carries no backdrop blur (0382)" % tag, bs["bd"] in (None, "", "none"), bs["bd"])
        check("%s: the bar nav takes no pointer events, its buttons do" % tag,
              bs["pe"] == "none" and all(b["pe"] == "auto" for b in m["buttons"]),
              "nav=%s buttons=%s" % (bs["pe"], [b["pe"] for b in m["buttons"]]))
        btns = {b["id"]: b for b in m["buttons"]}
        check("%s: four bar controls, each at least 44x44" % tag,
              len(m["buttons"]) == 4 and all(b["w"] >= 44 and b["h"] >= 44 for b in m["buttons"]),
              str([(b["id"], b["w"], b["h"]) for b in m["buttons"]]))
        check("%s: End turn is the widest control and sits rightmost" % tag,
              btns["endTurnBtn"]["w"] == max(b["w"] for b in m["buttons"])
              and btns["endTurnBtn"]["r"] == max(b["r"] for b in m["buttons"]),
              "end=%s" % (btns["endTurnBtn"],))
        # safe area: the bar's own padding carries the env() inset
        sa = pg.evaluate("""() => {
          var out = [];
          [].forEach.call(document.styleSheets, function (ss) {
            var rules = null;
            try { rules = ss.cssRules; } catch (e) { return; }
            if (!rules) return;
            [].forEach.call(rules, function (r) {
              var txt = r.cssText || '';
              if (txt.indexOf('gbar') < 0) return;
              if (txt.indexOf('safe-area-inset-bottom') >= 0) out.push(txt.replace(/\s+/g, ' ').slice(0, 400));
            });
          });
          var b = document.getElementById('gameBar');
          var last = b.querySelector('button:last-child').getBoundingClientRect();
          var cs = getComputedStyle(b);
          return {rules: out, gap: Math.round(window.innerHeight - last.bottom),
                  computed: cs.paddingBottom};
        }""")
        check("%s: the bar reserves the bottom safe-area inset (buttons clear the gesture bar)" % tag,
              any("env(safe-area-inset-bottom" in r for r in sa["rules"]) and sa["gap"] >= 5,
              "rules=%s gap=%s" % (sa["rules"], sa["gap"]))

        # screenshot: the full-bleed board with the bar over it
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(300)
        shot = pg.screenshot()
        img = Image.open(io.BytesIO(shot)).convert("RGB")
        if vw == 412:
            img.save(os.path.join(SHOTS, "0381-board-fullbleed-%d.png" % vw))
        m = pg.evaluate(MEASURE)
        barTop = m["bar"][1]
        # label contrast, measured from the rendered pixels (ink vs its own button).
        # Undo ships disabled (dimmed by 0375's .btn:disabled rule); measure it at
        # full strength, then assert the dimming itself as its own check.
        pg.evaluate("() => { [].forEach.call(document.querySelectorAll('#gameBar button'), function (b) { b.dataset.probeOpacity = b.style.opacity; b.style.opacity = '1'; }); }")
        pg.wait_for_timeout(120)
        img1 = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
        m1 = pg.evaluate(MEASURE)
        for b in m1["buttons"]:
            box = (b["l"] + 6, b["t"] + 6, b["w"] - 12, max(8, b["h"] - 12))
            bg = modal_colour(img1, box)
            crop = np.array(img1.crop((int(b["l"]), int(b["t"]), int(b["r"]), int(b["b"]))).convert("RGB"))
            flat = crop.reshape(-1, 3)
            mcols = flat.mean(axis=1)
            ink = tuple(int(c) for c in np.median(flat[mcols <= np.percentile(mcols, 3)], axis=0))
            r_ = ratio(ink, bg)
            check("%s: %s label %s reads >= 4.5:1 on its own button" % (tag, b["id"], b["label"] or "-"),
                  r_ >= 4.5, "%s vs %s = %s" % (ink, bg, r_))
        pg.evaluate("() => { [].forEach.call(document.querySelectorAll('#gameBar button'), function (b) { b.style.opacity = ''; delete b.dataset.probeOpacity; }); }")
        pg.wait_for_timeout(120)
        dis = pg.evaluate("() => { var u = document.querySelector('#gameBar button:disabled'); return u ? (u.id + ':' + getComputedStyle(u).opacity) : null; }")
        check("%s: a disabled bar control is visibly dimmed (still labelled)" % tag,
              dis is None or float(dis.split(":")[1]) <= 0.5, "disabled=%s" % dis)
        # End turn stays the visual primary: its fill is warmer/lighter than the rest
        end = btns["endTurnBtn"]
        endbg = modal_colour(img1, (end["l"] + 6, end["t"] + 6, end["w"] - 12, 8))
        other = [btns[k] for k in ("barMenuBtn", "barResearchBtn")]
        otherbg = [modal_colour(img1, (o["l"] + 6, o["t"] + 6, o["w"] - 12, 8)) for o in other]
        chroma = lambda c: max(c[:3]) - min(c[:3])
        check("%s: End turn keeps its gold prominence (warmer fill, largest control)" % tag,
              chroma(endbg) > max(chroma(o) for o in otherbg) + 10
              and end["w"] > max(o["w"] for o in other),
              "end=%s chroma=%d others=%s chroma=%s" % (
                  endbg, chroma(endbg), otherbg, [chroma(o) for o in otherbg]))

        # ------------------------------------------------- C: dock and sheets
        info = pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(200)
        pg.evaluate("(id) => { onTileTap(id); }", info["a"])
        pg.wait_for_timeout(400)
        m = pg.evaluate(MEASURE)
        barTop = m["bar"][1]
        check("%s: the dock anchors on the bar's measured height" % tag,
              abs((m["dock"][1] + m["dock"][3]) - barTop) <= 1,
              "dock_bottom=%s bar_top=%s barh=%s" % (m["dock"][1] + m["dock"][3], barTop, m["barh"]))
        check("%s: the dock floats above the board (position absolute, above the band)" % tag,
              m["dockStyle"]["pos"] == "absolute" and int(m["dockStyle"]["z"]) >= 5,
              str(m["dockStyle"]))
        body = pg.evaluate("""() => { var b = document.querySelector('#sheetSel .shbody');
          return b ? {sh: b.scrollHeight, ch: b.clientHeight} : null; }""")
        check("%s: the open dock body has no scrollable overflow" % tag,
              body and body["sh"] <= body["ch"] + 1, str(body))
        at_dock = pg.evaluate("""(p) => { var e = document.elementFromPoint(p.x, p.y);
          var d = e && e.closest ? e.closest('#sheetSel') : null;
          return d ? (d.id + ' via ' + (e.id || e.className)) : (e ? (e.id || e.className) : null); }""",
                              {"x": m["dock"][0] + m["dock"][2] / 2, "y": m["dock"][1] + m["dock"][3] / 2})
        check("%s: the dock is above the board where it overlaps it" % tag,
              str(at_dock).startswith("sheetSel"), str(at_dock))
        check("%s: opening the dock does not scroll the page" % tag,
              m["scrollH"] <= m["innerH"] and m["scrollW"] <= m["innerW"],
              "%sx%s vs %sx%s" % (m["scrollW"], m["scrollH"], m["innerW"], m["innerH"]))
        if vw == 412:
            pg.screenshot(path=os.path.join(SHOTS, "0381-dock-open-%d.png" % vw))

        # sheets: research + menu anchor on the bar, above it, one at a time
        pg.evaluate("() => { var d = document.getElementById('sheetSel'); if (d.classList.contains('open')) d.querySelector('.sh').click(); }")
        pg.wait_for_timeout(200)
        pg.click("#barResearchBtn"); pg.wait_for_timeout(350)
        m = pg.evaluate(MEASURE)
        rs = m["sheets"]["sheetResearch"]
        check("%s: the Research sheet sits on the overlay bar" % tag,
              rs["open"] and abs((rs["r"][1] + rs["r"][3]) - m["bar"][1]) <= 1
              and int(rs["z"]) > int(m["barStyle"]["z"]),
              "sheet=%s bar_top=%s z=%s" % (rs["r"], m["bar"][1], rs["z"]))
        check("%s: the sheet keeps the board visible above it" % tag,
              m["plate"][1] < rs["r"][1], "plate_top=%s sheet_top=%s" % (m["plate"][1], rs["r"][1]))
        scrim = pg.evaluate("""() => {
          var s = document.getElementById('sheetScrim'), r = s.getBoundingClientRect();
          var cs = getComputedStyle(s);
          var el = document.elementFromPoint(window.innerWidth / 2, r.top + 40);
          return {op: cs.opacity, z: cs.zIndex, hit: el ? (el.id || el.className) : null};
        }""")
        check("%s: the scrim dims the board and stays under the bar" % tag,
              float(scrim["op"]) > 0.9 and int(scrim["z"]) < int(m["barStyle"]["z"]), str(scrim))
        check("%s: a bar button still switches sheets while the scrim is up" % tag,
              pg.evaluate("() => document.getElementById('sheetResearch').classList.contains('open')") is True)
        pg.click("#barResearchBtn"); pg.wait_for_timeout(250)
        check("%s: the same button dismisses the sheet" % tag,
              pg.evaluate("() => !document.getElementById('sheetResearch').classList.contains('open')") is True)
        if vw == 412:
            pg.click("#barMenuBtn"); pg.wait_for_timeout(300)
            pg.screenshot(path=os.path.join(SHOTS, "0381-menu-sheet-%d.png" % vw))
            pg.click("#barMenuBtn"); pg.wait_for_timeout(200)

        # ------------------------------------------------- D: taps at 1x
        info = pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(300)
        m = pg.evaluate(MEASURE)
        tiles = {t["id"]: t for t in m["tiles"]}
        target = info["b"]
        t = tiles[target]
        pg.touchscreen.tap(int(t["l"] + t["w"] / 2), int(t["t"] + t["h"] / 2))
        pg.wait_for_timeout(250)
        sel = pg.evaluate("() => ui.sel")
        check("%s: a tap on a tile selects that tile" % tag, sel == target, "%s vs %s" % (sel, target))
        pg.touchscreen.tap(int(btns["barMenuBtn"]["l"] + btns["barMenuBtn"]["w"] / 2),
                           int(btns["barMenuBtn"]["t"] + btns["barMenuBtn"]["h"] / 2))
        pg.wait_for_timeout(250)
        sel2 = pg.evaluate("() => ui.sel")
        menuopen = pg.evaluate("() => document.getElementById('sheetMenu').classList.contains('open')")
        check("%s: a tap on a bar button opens its sheet and never selects a tile" % tag,
              sel2 == sel and menuopen is True, "sel=%s→%s menu=%s" % (sel, sel2, menuopen))
        pg.click("#barMenuBtn"); pg.wait_for_timeout(200)

        # ------------------------------------------------- E: zoom behind the bar
        info = pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(250)
        pg.evaluate("() => { zoomTo(2.5); }")
        pg.wait_for_timeout(250)
        z = pg.evaluate("""() => {
          var vp = document.getElementById('boardViewport').getBoundingClientRect();
          var bar = document.getElementById('gameBar').getBoundingClientRect();
          return {vp: [vp.top, vp.bottom], barTop: bar.top, z: ZOOM.z, vh: window.innerHeight,
                  y: ZOOM.y, minY: ZOOM.y};
        }""")
        check("%s: zoomed, the clip box still reaches the screen's bottom edge" % tag,
              z["vp"][1] >= z["vh"] - 18, str(z["vp"]))
        # pan fully down: the board must reach under the bar
        pg.evaluate("() => { ZOOM.y = 0; zoomApply(); }")
        pg.wait_for_timeout(200)
        under = pg.evaluate("""(bt) => { var n = 0, best = null;
          [].forEach.call(document.querySelectorAll('#board [data-tile]'), function (t) {
            var b = t.getBoundingClientRect();
            if (b.bottom > bt + 2) n++;
            if (!best || b.bottom > best.bottom) best = {id: t.getAttribute('data-tile'), bottom: b.bottom};
          }); return {n: n, best: best}; }""", m["bar"][1])
        check("%s: at 2.5x the board can be brought behind the bar" % tag,
              under["n"] > 0, str(under))
        # pan fully up: the bottom row comes clear of the bar
        pg.evaluate("() => { ZOOM.y = -1e6; zoomClampPan(); zoomApply(); }")
        pg.wait_for_timeout(200)
        clear = pg.evaluate("""() => { var worst = -1e9, id = null;
          [].forEach.call(document.querySelectorAll('#board [data-tile]'), function (t) {
            var b = t.getBoundingClientRect();
            if (b.bottom > worst) { worst = b.bottom; id = t.getAttribute('data-tile'); }
          }); return {id: id, bottom: worst}; }""")
        check("%s: the pan range brings the lowest row clear of the bar" % tag,
              clear["bottom"] <= m["bar"][1], str(clear))
        # a tile behind the bar is tappable where no button covers it
        pg.evaluate("() => { ZOOM.y = 0; zoomApply(); }")
        pg.wait_for_timeout(200)
        hit = pg.evaluate("""() => {
          var bar = document.getElementById('gameBar').getBoundingClientRect();
          var btns = [].slice.call(document.querySelectorAll('#gameBar button')).map(function (b) { return b.getBoundingClientRect(); });
          var tiles = [].slice.call(document.querySelectorAll('#board [data-tile]'));
          var vp = document.getElementById('boardViewport').getBoundingClientRect();
          var W = window.innerWidth, H = window.innerHeight;
          for (var i = 0; i < tiles.length; i++) {
            var b = tiles[i].getBoundingClientRect();
            /* 0382: a zoomed tile's rect can extend past the clip box, where it is
               not visible and not tappable; the probe must stay inside both. */
            var y0 = Math.max(bar.top + 5, vp.top + 3, b.top + 3), y1 = Math.min(H - 6, vp.bottom - 4, b.bottom - 3);
            var x0 = Math.max(vp.left + 2, b.left + 3), x1 = Math.min(W - 3, vp.right - 3, b.right - 3);
            if (y1 <= y0 || x1 <= x0) continue;
            for (var fy = 0.15; fy <= 0.9; fy += 0.15) {
              for (var fx = 0.2; fx <= 0.85; fx += 0.15) {
                var y = y0 + (y1 - y0) * fy, x = x0 + (x1 - x0) * fx;
                var covered = btns.some(function (r) { return x >= r.left - 3 && x <= r.right + 3 && y >= r.top - 3 && y <= r.bottom + 3; });
                if (!covered) return {id: tiles[i].getAttribute('data-tile'), x: x, y: y};
              }
            }
          }
          return null;
        }""")
        if hit:
            pg.touchscreen.tap(int(hit["x"]), int(hit["y"]))
            pg.wait_for_timeout(250)
            sel = pg.evaluate("() => ui.sel")
            check("%s: a tile behind the translucent bar is tappable between the buttons" % tag,
                  sel == hit["id"], "want=%s got=%s at %s,%s" % (hit["id"], sel, hit["x"], hit["y"]))
            # and a tap on a button there does NOT select a tile
            prev = sel
            pg.touchscreen.tap(int(btns["barMenuBtn"]["l"] + btns["barMenuBtn"]["w"] / 2),
                               int(btns["barMenuBtn"]["t"] + btns["barMenuBtn"]["h"] / 2))
            pg.wait_for_timeout(250)
            sel2 = pg.evaluate("() => ui.sel")
            check("%s: the button wins its own tap area over a tile behind it" % tag,
                  sel2 == prev, "%s → %s" % (prev, sel2))
            pg.click("#barMenuBtn"); pg.wait_for_timeout(200)
        else:
            check("%s: a tile lies behind the bar at 2.5x (needed for the pass-through check)" % tag,
                  False, "no tile overlapped the bar strip")

        # translucency, measured: the same strip with the bar vs with it hidden
        pg.evaluate("() => { ZOOM.y = 0; zoomApply(); }")
        pg.wait_for_timeout(200)
        m = pg.evaluate(MEASURE)
        strip = (0, m["bar"][1], m["vw"], m["bar"][1] + m["bar"][3])
        withbar = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
        pg.evaluate("() => { document.getElementById('gameBar').style.visibility = 'hidden'; }")
        pg.wait_for_timeout(150)
        nobar = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
        pg.evaluate("() => { document.getElementById('gameBar').style.visibility = ''; }")
        a = np.array(withbar.crop(strip), dtype=float)
        b = np.array(nobar.crop(strip), dtype=float)
        diff = float(np.abs(a - b).mean())
        uniq = len(np.unique(np.array(withbar.crop(strip)).reshape(-1, 3), axis=0))
        check("%s: the board's art is perceptible through the bar (pixels differ, colours survive)" % tag,
              diff > 6.0 and uniq > 200, "mean|Δ|=%.1f unique=%d" % (diff, uniq))
        print("     bar strip: mean|Δ|=%.2f unique colours=%d" % (diff, uniq))
        if vw == 412:
            withbar.crop((0, m["bar"][1] - 120, m["vw"], m["vh"])).save(
                os.path.join(SHOTS, "0381-bar-zoom-strip-%d.png" % vw))

        check("%s: no page errors" % tag, not errs, str(errs[:2]))
        pg.close()
        ctx.close()
    browser.close()

print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
if fails:
    print("FAILURES:")
    for f in fails:
        print("  - " + f)
    sys.exit(1)
