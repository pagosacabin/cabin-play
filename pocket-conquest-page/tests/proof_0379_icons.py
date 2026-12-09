#!/usr/bin/env python3
"""0379 proof -- isometric terrain icons + the single question mark.

Criteria (task 0379):
  1  hills / town / capital render the approved embedded webp icons, not the flat glyph
  2  visibility follows the glyph: seen -> icon, Cartography-mapped -> icon, fog -> nothing
  3  containment at 1x and 2.5x on 6x5, 7x7 and 8x8: icon inside its tile, no clip
  4  the yield rule: a stack piece or barbarian chip hides the icon; a town militia chip
     coexists with it
  5  fog tiles carry exactly one question mark: no .fogmark overlay in the DOM, aria
     unchanged, legend still keys "?" to unrevealed
  6  fog honesty: a mapped tile shows the terrain icon and no army/militia/barb count

Usage: /usr/bin/python3 tests/proof_0379_icons.py [page_url] [--base base_url] [--shots DIR]
Exit 0 only when every check passes.
"""
import os
import sys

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
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8999/index.html"
BASE = FLAGS.get("base")
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0379/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', o.size || '7x7');
  localStorage.removeItem('pc-save');
  setDrama(!!o.drama);
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
  S.fogOn = true; S.fog = { nord: [], ember: [] };
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.capitalSide) return;
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
  });
  // one of each terrain, all far from the capitals
  var ids = Object.keys(S.tiles).sort();
  var spots = ids.filter(function (id) { return !S.tiles[id].capitalSide; });
  S.tiles[spots[0]].terrain = 'hills';
  S.tiles[spots[1]].terrain = 'town';  S.tiles[spots[1]].owner = 'neutral';
  S.tiles[spots[1]].name = 'Probe';    S.tiles[spots[1]].militia = 2; S.tiles[spots[1]].armies = 2;
  S.tiles[spots[2]].terrain = 'capital'; S.tiles[spots[2]].name = 'Probe Keep';
  S.tiles[spots[2]].capitalSide = null; S.tiles[spots[2]].owner = null;
  S.tiles[spots[2]].armies = 0;
  // the human side sees everything except the fog probe
  S.fog.nord = ids.filter(function (id) { return id !== spots[9]; });
  S.fog.ember = [];
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render();
  return { hills: spots[0], town: spots[1], capital: spots[2], fog: spots[9],
           mapped: spots[10], stackHills: spots[0], spots: spots.slice(0, 12) };
}"""

MEASURE = """(o) => {
  function box(el) { var r = el.getBoundingClientRect();
    return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; }
  var out = { tiles: {}, icons: 0, fogmarks: document.querySelectorAll('.fogmark').length,
              glyphs: document.querySelectorAll('#board .terrain-icon').length, map: {} };
  [].slice.call(document.querySelectorAll('#board .tile')).forEach(function (tile) {
    var id = tile.getAttribute('data-tile');
    var ic = tile.querySelector('.terrain-icon');
    var g = tile.querySelector('.glyph');
    var st = tile.querySelector('.armies');
    out.tiles[id] = {
      cls: tile.className,
      icon: !!ic, iconBox: ic ? box(ic) : null, tileBox: box(tile),
      iconVisible: !!ic && getComputedStyle(ic).display !== 'none' && box(ic).w > 0,
      iconSrc: ic ? ic.getAttribute('src').slice(0, 24) : null,
      glyph: !!g, stack: !!st, barb: !!tile.querySelector('.barb'),
      militia: !!tile.querySelector('.militia'),
      aria: tile.getAttribute('aria-label'),
      text: (tile.textContent || '').replace(/\\s+/g, ' ').trim()
    };
  });
  out.legend = (document.body.textContent.match(/unrevealed[^\\n]{0,40}/) || [''])[0];
  return out;
}"""


def setup(pg, opts=None):
    return pg.evaluate(SETUP, opts or {})


with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    pg = ctx.new_page()
    pg.goto(PAGE, wait_until="load")
    pg.wait_for_function("() => typeof onTileTap === 'function' && typeof TERRAIN_ICON === 'object'")

    # ---- 1/2/5/6 on the 7x7 flat board ---------------------------------------
    ids = setup(pg, {"size": "7x7", "drama": False})
    m = pg.evaluate(MEASURE, {})
    for kind in ("hills", "town", "capital"):
        t = m["tiles"][ids[kind]]
        check("1a %s tile renders the embedded terrain icon" % kind, t["icon"] and not t["glyph"],
              "icon=%s glyph=%s src=%s" % (t["icon"], t["glyph"], t["iconSrc"]))
        check("1b %s icon is the approved webp asset" % kind,
              (t["iconSrc"] or "").startswith("data:image/webp;base64,"), t["iconSrc"])
    fog = m["tiles"][ids["fog"]]
    check("2a fog tile draws no icon", fog["icon"] is False, "icon=%s" % fog["icon"])
    check("5a no .fogmark overlay exists anywhere in the DOM", m["fogmarks"] == 0,
          "n=%d" % m["fogmarks"])
    check("5b fog tile keeps its coordinate and the unrevealed aria label",
          fog["text"].startswith(ids["fog"]) and "unrevealed" in (fog["aria"] or ""),
          "%r / %r" % (fog["text"], fog["aria"]))
    check("5c the legend still keys ? to unrevealed tiles", "unrevealed" in m["legend"], m["legend"][:60])

    # mapped tile: unseen for nord, but on the Cartography map
    st = pg.evaluate("""(id) => {
      S.map = S.map || { nord: [], ember: [] };
      if (S.map.nord.indexOf(id) < 0) S.map.nord.push(id);
      S.fog.nord = S.fog.nord.filter(function (x) { return x !== id; });
      S.tiles[id].terrain = 'town'; S.tiles[id].militia = 2; S.tiles[id].armies = 2;
      render();
      return { seen: isRevealed('nord', id), mapped: isMapped('nord', id) };
    }""", ids["mapped"])
    m = pg.evaluate(MEASURE, {})
    mp = m["tiles"][ids["mapped"]]
    check("2b the probe tile is unseen but Cartography-mapped",
          st["seen"] is False and st["mapped"] is True, str(st))
    check("2c a mapped terrain tile still shows its icon (fixed-feature information)",
          mp["icon"] is True, "icon=%s glyph=%s cls=%s" % (mp["icon"], mp["glyph"], mp["cls"]))
    check("6a a mapped tile carries no army/militia/barbarian count",
          not mp["stack"] and not mp["militia"] and not mp["barb"], mp["text"][:80])

    # ---- 3: containment at 1x and 2.5x on all three shapes --------------------
    for size in ("6x5", "7x7", "8x8"):
        ids = setup(pg, {"size": size, "drama": False})
        m = pg.evaluate(MEASURE, {})
        ok_all = True
        detail = []
        for kind in ("hills", "town", "capital"):
            t = m["tiles"][ids[kind]]
            if not t["icon"]:
                ok_all = False; detail.append(kind + ":missing"); continue
            tb, ib = t["tileBox"], t["iconBox"]
            inside = (ib["l"] >= tb["l"] - 1.5 and ib["r"] <= tb["r"] + 1.5 and
                      ib["b"] <= tb["b"] + 1.5 and ib["t"] >= tb["t"] - tb["h"] * 0.6)
            if not inside:
                ok_all = False
                detail.append("%s out l%.1f r%.1f t%.1f b%.1f tile %.1f..%.1f/%.1f..%.1f" %
                              (kind, ib["l"], ib["r"], ib["t"], ib["b"],
                               tb["l"], tb["r"], tb["t"], tb["b"]))
        check("3a %s at 1x: every terrain icon sits inside its tile" % size, ok_all, "; ".join(detail))
        pg.evaluate("(k) => zoomStep(k)", 2)   # 1x -> 1.5x -> 2x -> 2.5x
        pg.evaluate("() => zoomStep(1)")
        pg.evaluate("() => zoomStep(1)")
        m2 = pg.evaluate(MEASURE, {})
        zoomed = all(m2["tiles"][ids[k]]["icon"] for k in ("hills", "town", "capital"))
        check("3b %s at 2.5x: icons still render" % size, zoomed)
        pg.evaluate("() => zoomReset()")
        if size == "7x7":
            pg.screenshot(path=os.path.join(SHOTS, "0379-board-7x7-390.png"))

    # ---- 4: the yield rule ---------------------------------------------------
    ids = setup(pg, {"size": "7x7", "drama": False})
    st = pg.evaluate("""(o) => {
      // stack on the hills tile
      S.tiles[o.hills].owner = 'nord'; S.tiles[o.hills].armies = 3; S.tiles[o.hills].spent = 0;
      // barbarian chip on the capital tile
      S.tiles[o.capital].camp = true; S.tiles[o.capital].barbarians = 2;
      render();
      var out = {};
      [o.hills, o.town, o.capital].forEach(function (id) {
        var t = document.querySelector('#board [data-tile="' + id + '"]');
        var ic = t.querySelector('.terrain-icon');
        out[id] = { icon: !!ic,
                    iconVisible: !!ic && getComputedStyle(ic).display !== 'none' && ic.getBoundingClientRect().width > 0,
                    stack: !!t.querySelector('.armies'),
                    militia: !!t.querySelector('.militia'),
                    barb: !!t.querySelector('.barb') };
      });
      return out;
    }""", ids)
    check("4a a stack on a hills tile hides the icon (the piece carries it)",
          st[ids["hills"]]["iconVisible"] is False and st[ids["hills"]]["stack"] is True,
          str(st[ids["hills"]]))
    check("4b a town's militia chip coexists with the town icon",
          st[ids["town"]]["iconVisible"] is True and st[ids["town"]]["militia"] is True,
          str(st[ids["town"]]))
    check("4c a barbarian chip hides the terrain icon",
          st[ids["capital"]]["iconVisible"] is False and st[ids["capital"]]["barb"] is True,
          str(st[ids["capital"]]))

    # ---- 4d: the diamond (iso) board paints the icons too --------------------
    ids = setup(pg, {"size": "7x7", "drama": True})
    m = pg.evaluate(MEASURE, {})
    check("4d the diamond board renders the terrain icons",
          all(m["tiles"][ids[k]]["icon"] for k in ("hills", "town", "capital")),
          str({k: m["tiles"][ids[k]]["icon"] for k in ("hills", "town", "capital")}))
    pg.screenshot(path=os.path.join(SHOTS, "0379-board-iso-390.png"))

    # ---- 5d: negative control on the 0375/0378 base page ---------------------
    if BASE:
        bctx = browser.new_context(viewport={"width": 390, "height": 844})
        bp = bctx.new_page()
        bp.goto(BASE, wait_until="load")
        bp.wait_for_function("() => typeof render === 'function'")
        b = bp.evaluate("""() => {
          localStorage.setItem('pc-boardsize', '7x7'); localStorage.removeItem('pc-save');
          S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 1;
          S.fogOn = true; S.fog = { nord: [], ember: [] };
          var ids = Object.keys(S.tiles).sort();
          var spots = ids.filter(function (id) { return !S.tiles[id].capitalSide; });
          S.tiles[spots[0]].terrain = 'hills';
          S.fog.nord = ids.filter(function (id) { return id !== spots[0]; });
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          showScreen('game'); render();
          return { icons: document.querySelectorAll('#board .terrain-icon').length,
                   glyph: document.querySelectorAll('#board .glyph').length,
                   fogmarks: document.querySelectorAll('.fogmark').length };
        }""")
        check("5d negative control: the base page has no terrain icons", b["icons"] == 0, str(b))
        check("5e negative control: the base page still draws the ? overlay", b["fogmarks"] > 0, str(b))
        bctx.close()

    browser.close()

print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
if fails:
    print("FAILURES:")
    for f in fails:
        print("  - " + f)
    sys.exit(1)
