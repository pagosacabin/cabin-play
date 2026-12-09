#!/usr/bin/env python3
"""0380 proof -- the selection dock fits everything, reads at full contrast, and its
header tells the truth.

Criteria (task 0380):
  1  every selection state's controls fit the dock with no scrollable overflow
     (.shbody scrollHeight <= clientHeight) at 360x640 and 412x915
  2  the whole page still never scrolls, and the board keeps a usable band
  3  body text >= 4.5:1 on its real background, key numbers full-ink and bold
  4  the dock header says "tap to open" only when closed and "tap to close" when open;
     a closed dock shows no body content
  5  every control is >= 44x44 (stepper, build buttons, chips, header, close)
  6  controls are present per state (no control lost against the 0375 mapping)

Usage: /usr/bin/python3 tests/proof_0380_sheet.py [page_url] [--shots DIR]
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
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0380/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# state builder: one of idle / plains / town / capital / treasure / enemy / captured
SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', o.board || '7x7');
  localStorage.removeItem('pc-save');
  setDrama(false);
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = 8;
  S.fogOn = false; S.fog = { nord: [], ember: [] };
  S.gold = { nord: 40, ember: 20 };
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.capitalSide) return;
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
    t.acquiredPly = -1;
  });
  var ids = Object.keys(S.tiles).sort();
  var spots = ids.filter(function (id) { return !S.tiles[id].capitalSide; });
  if (o.crowded) {
    // 8x8 with five owned towns + the capital: six stronghold chips, the most the
    // board supports (Nova 0380 finding 1 -- the 7x7 states never reached six).
    for (var i = 0; i < 5; i++) {
      var st = S.tiles[spots[i]];
      st.terrain = 'town'; st.owner = 'nord'; st.name = ['Southmere', 'Frosthold', 'Ashby', 'Nordkeep', 'Ravenmoor'][i];
      st.militia = 2; st.armies = 2; st.acquiredPly = -1;
    }
    var cr = ids.filter(function (id) { return S.tiles[id].capitalSide === 'nord'; })[0];
    S.tiles[cr].terrain = 'town'; S.tiles[cr].capitalSide = null; S.tiles[cr].owner = 'nord';
    S.tiles[cr].name = 'Capital'; S.tiles[cr].armies = 4; S.tiles[cr].militia = 2; S.tiles[cr].acquiredPly = -1;
    S.tiles[spots[0]].treasure = { kind: 'armies' };
    ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
    ui.sel = spots[0]; ui.moveCount = 1; ui.assault = null; ui.busy = false;
    showScreen('game'); zoomReset(); render();
    var dk = document.getElementById('sheetSel');
    if (!dk.classList.contains('open')) dk.querySelector('.sh').click();
    return { id: spots[0], state: 'crowded', open: dk.classList.contains('open'),
             chips: document.querySelectorAll('#selPanel .chip').length };
  }
  // two buildable strongholds so strongholdChips() renders a row
  S.tiles[spots[0]].terrain = 'town'; S.tiles[spots[0]].owner = 'nord';
  S.tiles[spots[0]].militia = 2; S.tiles[spots[0]].armies = 2; S.tiles[spots[0]].name = 'A';
  S.tiles[spots[1]].terrain = 'town'; S.tiles[spots[1]].owner = 'nord';
  S.tiles[spots[1]].militia = 1; S.tiles[spots[1]].armies = 0; S.tiles[spots[1]].name = 'B';
  S.tiles[spots[2]].terrain = 'plains'; S.tiles[spots[2]].owner = 'nord'; S.tiles[spots[2]].armies = 3;
  S.tiles[spots[3]].terrain = 'plains'; S.tiles[spots[3]].owner = 'ember'; S.tiles[spots[3]].armies = 3;
  S.tiles[spots[4]].terrain = 'plains'; S.tiles[spots[4]].owner = 'nord'; S.tiles[spots[4]].armies = 2;
  S.tiles[spots[4]].treasure = { kind: 'gold' };
  var cap = ids.filter(function (id) { return S.tiles[id].capitalSide === 'nord'; })[0];
  S.tiles[cap].owner = 'nord'; S.tiles[cap].armies = 4; S.tiles[cap].militia = 1;
  var states = {
    idle: null,
    plains: spots[2],
    town: spots[0],
    capital: cap,
    treasure: spots[4],
    enemy: spots[3],
    captured: spots[5]
  };
  // the just-captured stronghold: owned, acquired this very ply
  S.tiles[spots[5]].terrain = 'capital'; S.tiles[spots[5]].capitalSide = null;
  S.tiles[spots[5]].owner = 'nord'; S.tiles[spots[5]].armies = 1; S.tiles[spots[5]].acquiredPly = S.ply;
  // the worst case: the town also carries a treasure line
  S.tiles[spots[0]].treasure = { kind: 'armies' };
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = states[o.state]; ui.moveCount = 1; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render();
  // drive the dock through its own header affordance: render() auto-opens a buildable
  // stronghold, and one header tap flips the state.
  var dock = document.getElementById('sheetSel');
  function isOpen() { return dock.classList.contains('open'); }
  var wantOpen = !!(o.state && o.state !== 'idle');
  if (wantOpen !== isOpen()) dock.querySelector('.sh').click();
  return { id: states[o.state], state: o.state, open: isOpen() };
}"""

MEASURE = """(o) => {
  function box(el) { if (!el) return null; var r = el.getBoundingClientRect();
    return { w: r.width, h: r.height, l: r.left, t: r.top, b: r.bottom, r: r.right }; }
  function col(el) { return el ? getComputedStyle(el).color : null; }
  function gradCol(n) {
    /* 0383: a gradient surface has backgroundColor rgba(0,0,0,0); the colour the
       text actually sits on is the gradient's last stop (both ramps here are
       opaque and same-family), so take it instead of falling through to white. */
    var gi = getComputedStyle(n).backgroundImage || "";
    var m = gi.match(/rgba?\([^)]+\)/g);
    return m ? m[m.length - 1] : null;
  }
  function bgs(el) {
    var out = [], n = el;
    while (n && n !== document.documentElement) {
      var b = getComputedStyle(n).backgroundColor;
      if (b && b !== 'rgba(0, 0, 0, 0)' && b !== 'transparent') out.push(b);
      else { var g = gradCol(n); if (g) out.push(g); }
      n = n.parentElement;
    }
    var page = getComputedStyle(document.body).backgroundColor;
    if (page) out.push(page);
    return out;
  }
  var dock = document.getElementById('sheetSel');
  var body = dock.querySelector('.shbody');
  var panel = document.getElementById('selPanel');
  var de = document.documentElement;
  var frame = document.getElementById('gameBand');
  var els = {};
  function grab(key, sel) { var e = panel.querySelector(sel); if (e) els[key] = { box: box(e), color: col(e), bg: bgs(e),
      text: (e.textContent || '').trim().slice(0, 60), weight: getComputedStyle(e).fontWeight }; }
  grab('where', '.selhead .where');
  grab('tag', '.tag');
  grab('body', 'p');
  grab('num', 'p b');
  grab('aside', '.aside');
  grab('chip', '.chip');
  return {
    open: dock.classList.contains('open'),
    title: document.getElementById('sheetSelTitle').textContent,
    bodyDisplay: getComputedStyle(body).display,
    shScroll: body.scrollHeight, shClient: body.clientHeight,
    dock: box(dock), header: box(dock.querySelector('.sh')), close: box(dock.querySelector('.shx')),
    stepper: [box(document.getElementById('mcMinus')), box(document.getElementById('mcPlus'))],
    build: [box(document.getElementById('buildBtn')), box(document.getElementById('buildMaxBtn'))],
    chips: Array.prototype.map.call(panel.querySelectorAll('.chip'), box),
    frame: box(frame),
    tile: box(document.querySelector('#board .tile')),
    has: {
      stepper: !!document.getElementById('mcMinus'),
      build: !!document.getElementById('buildBtn'),
      buildMax: !!document.getElementById('buildMaxBtn'),
      chips: panel.querySelectorAll('.chip').length,
      treasure: /Treasure/.test(panel.textContent || ''),
      captured: /Just captured/.test(panel.textContent || ''),
      text: (panel.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 160)
    },
    kids: Array.prototype.map.call(body.children, function (c) {
      var r = c.getBoundingClientRect();
      return [c.className || c.tagName, Math.round(r.height)];
    }),
    pageScrollH: de.scrollHeight, innerH: window.innerHeight,
    pageScrollW: de.scrollWidth, innerW: window.innerWidth,
    els: els
  };
}"""


SHEET_MEASURE = """(o) => {
  var btn = document.getElementById(o.btn);
  if (btn) btn.click();
  var sec = document.getElementById(o.id);
  if (!sec) return null;
  var body = sec.querySelector('.shbody');
  var panel = body ? body.querySelector('.panel') : null;
  function box(el) { if (!el) return null; var r = el.getBoundingClientRect();
    return { w: r.width, h: r.height }; }
  function chainOf(n) {
    var chain = [], m = n;
    while (m && m !== document.documentElement) {
      var c = getComputedStyle(m).backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') chain.push(c);
      else {
        var gi = getComputedStyle(m).backgroundImage || "";
        var gm = gi.match(/rgba?\([^)]+\)/g);
        if (gm) chain.push(gm[gm.length - 1]);   /* 0383: a gradient's last stop */
      }
      m = m.parentElement;
    }
    chain.push(getComputedStyle(document.body).backgroundColor);
    return chain;
  }
  var samples = [];
  if (body) {
    Array.prototype.forEach.call(body.querySelectorAll('p, h3, .btn, .chip, .aside, .techbtn'), function (n) {
      if (samples.length >= 6) return;
      var txt = (n.textContent || '').replace(/\\\\s+/g, ' ').trim();
      if (!txt) return;
      var cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden') return;
      var r = n.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      samples.push({ text: txt.slice(0, 40), color: cs.color, weight: cs.fontWeight, bg: chainOf(n) });
    });
  }
  var small = [];
  if (o.controls && body) {
    small = Array.prototype.filter.call(body.querySelectorAll('button, .btn, .chip'), function (b) {
      var r = b.getBoundingClientRect();
      return r.width > 0 && (r.width < 44 || r.height < 44);
    }).map(function (b) {
      var r = b.getBoundingClientRect();
      return (b.id || b.className || b.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height);
    });
  }
  var de = document.documentElement;
  return {
    open: sec.classList.contains('open'),
    hasPanel: !!panel,
    panelBg: panel ? getComputedStyle(panel).backgroundColor : null,
    panelBox: box(panel),
    samples: samples,
    small: small,
    pageScrollW: de.scrollWidth, innerW: window.innerWidth,
    pageScrollH: de.scrollHeight, innerH: window.innerHeight
  };
}"""


def parse_rgba(s):
    s = s.strip()
    if s.startswith("rgb("):
        parts = s[4:-1].split(",")
        return [float(x) for x in parts] + [1.0]
    if s.startswith("rgba("):
        parts = s[5:-1].split(",")
        return [float(x) for x in parts]
    return None


def over(fg, bg):
    a = fg[3]
    return [fg[i] * a + bg[i] * (1 - a) for i in range(3)] + [1.0]


def eff_bg(chain):
    out = [1.0, 1.0, 1.0, 1.0]
    for c in reversed(chain):
        v = parse_rgba(c)
        if v:
            out = over(v, out)
    return out


def lum(c):
    def f(x):
        x = x / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def ratio(fg, bg):
    a, b = lum(fg), lum(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


VIEWPORTS = [("360x640", 360, 640), ("412x915", 412, 915)]
STATES = ["idle", "plains", "town", "capital", "treasure", "enemy", "captured"]

with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--no-sandbox"])
    for vname, vw, vh in VIEWPORTS:
        ctx = browser.new_context(viewport={"width": vw, "height": vh})
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(PAGE, wait_until="load")
        pg.wait_for_function("() => typeof onTileTap === 'function' && typeof TERRAIN_ICON === 'object'")

        ratios = []
        for st in STATES:
            info = pg.evaluate(SETUP, {"state": st})
            m = pg.evaluate(MEASURE, {})
            tag = "%s %s" % (vname, st)
            # 1. no scrollable overflow
            check("%s: dock body has no scrollable overflow" % tag,
                  m["shScroll"] <= m["shClient"],
                  "scrollHeight=%d clientHeight=%d" % (m["shScroll"], m["shClient"]))
            # 2. the page never scrolls; the board keeps a usable band
            check("%s: page does not scroll" % tag,
                  m["pageScrollH"] <= m["innerH"] and m["pageScrollW"] <= m["innerW"],
                  "%dx%d vs %dx%d" % (m["pageScrollW"], m["pageScrollH"], m["innerW"], m["innerH"]))
            # The declared trade-off at 360x640 (Nova 0380 nit 3): with every control on
            # screen the dock needs ~318 px, so the board FRAME is ~127 px while the dock
            # is open -- that is not a claim that the board is fully usable, only that the
            # frame still exists and a tile is still painted. The collapse check below is
            # what proves the board comes back.
            min_band = 110 if vw == 360 else 200
            check("%s: board frame survives the open dock (declared trade-off)" % tag,
                  m["frame"] and m["frame"]["h"] >= min_band,
                  "frame h=%.0f (declared min %d) tile h=%s dock h=%.0f" % (
                      m["frame"]["h"] if m["frame"] else -1, min_band,
                      "%.0f" % m["tile"]["h"] if m["tile"] else "none", m["dock"]["h"]))
            # 4. header truth
            if st == "idle":
                check("%s: idle header names the dock, not a state" % tag,
                      "Field orders" in m["title"], m["title"])
            else:
                check("%s: open header says tap to close" % tag,
                      "tap to close" in m["title"] and "tap to open" not in m["title"], m["title"])
            # 6. controls present per state
            if st in ("plains", "town", "capital", "treasure", "captured"):
                check("%s: state's controls are present" % tag,
                      (m["has"]["stepper"] or st in ("captured",)) and
                      (m["has"]["build"] if st in ("town", "capital") else True),
                      "stepper=%s build=%s chips=%d" % (m["has"]["stepper"], m["has"]["build"], m["has"]["chips"]))
            if st == "town":
                check("%s: worst case carries stepper, both build buttons, chips and the treasure line" % tag,
                      m["has"]["stepper"] and m["has"]["build"] and m["has"]["buildMax"] and
                      m["has"]["chips"] >= 2 and m["has"]["treasure"],
                      "chips=%d treasure=%s" % (m["has"]["chips"], m["has"]["treasure"]))
            if st == "captured":
                check("%s: the just-captured note is visible" % tag, m["has"]["captured"], m["has"]["text"][:60])
            # 5. touch targets >= 44
            boxes = []
            if m["header"]: boxes.append(("header", m["header"]))
            if m["close"]: boxes.append(("close", m["close"]))
            for b in m["stepper"]:
                if b: boxes.append(("stepper", b))
            for b in m["build"]:
                if b: boxes.append(("build", b))
            for b in m["chips"]:
                if b: boxes.append(("chip", b))
            # a closed dock hides its body: only measure controls that are on screen
            small = ["%s %.0fx%.0f" % (n, b["w"], b["h"]) for n, b in boxes
                     if b["w"] > 0 and (b["w"] < 44 or b["h"] < 44)]
            check("%s: every control is at least 44x44" % tag, not small, "; ".join(small))
            if st == "town":
                pg.screenshot(path=os.path.join(SHOTS, "0380-town-%s.png" % vname))
            if st == "idle":
                pg.screenshot(path=os.path.join(SHOTS, "0380-idle-%s.png" % vname))
            # collect contrast samples from the worst state
            if st == "town":
                for key in ("where", "tag", "body", "num", "aside", "chip"):
                    e = m["els"].get(key)
                    if not e:
                        continue
                    fg = parse_rgba(e["color"])
                    bg = eff_bg(e["bg"])
                    if not fg:
                        continue
                    r = ratio(over(fg, bg) if fg[3] < 1 else fg, bg)
                    ratios.append((key, r, e.get("weight"), e.get("text", "")[:40]))

        # 4b. collapsed dock: header only, no ghost body
        pg.evaluate(SETUP, {"state": "town"})
        pg.evaluate("() => { var d = document.getElementById('sheetSel'); if (d.classList.contains('open')) d.querySelector('.sh').click(); }")
        m = pg.evaluate(MEASURE, {})
        check("%s: closed dock hides the body and says tap to open" % vname,
              m["bodyDisplay"] == "none" and "tap to open" in m["title"] and "tap to close" not in m["title"],
              "display=%s title=%r" % (m["bodyDisplay"], m["title"]))
        check("%s: closed dock is header height only" % vname, m["dock"]["h"] <= 60,
              "h=%.0f" % m["dock"]["h"])
        check("%s: collapsing the dock gives the board its band back" % vname,
              m["frame"] and m["frame"]["h"] >= (300 if vw == 360 else 450),
              "frame h=%.0f" % (m["frame"]["h"] if m["frame"] else -1))

        # 4c. the IDLE dock opened by its own header must also say "tap to close"
        # (Nova 0380 nit 2: the no-selection path never updated the label).
        pg.evaluate(SETUP, {"state": "idle"})
        pg.evaluate("() => { var d = document.getElementById('sheetSel'); if (!d.classList.contains('open')) d.querySelector('.sh').click(); }")
        mi = pg.evaluate(MEASURE, {})
        check("%s: an opened idle dock says tap to close" % vname,
              mi["open"] and "tap to close" in mi["title"] and "tap a stack" not in mi["title"],
              "open=%s title=%r" % (mi["open"], mi["title"]))
        check("%s: an opened idle dock fits its hint and chips without scrolling" % vname,
              mi["shScroll"] <= mi["shClient"],
              "scrollHeight=%d clientHeight=%d" % (mi["shScroll"], mi["shClient"]))

        # 3b. the shared .panel restyle also lands on Menu and Research, so re-prove
        # those two sheets legible (task 0380 criterion 3).
        for sname, sid, btn in (("menu", "sheetMenu", "barMenuBtn"),
                                ("research", "sheetResearch", "barResearchBtn")):
            sm = pg.evaluate(SHEET_MEASURE, {"id": sid, "btn": btn, "controls": sname == "menu"})
            if not sm:
                check("%s: %s sheet exists" % (vname, sname), False, "missing")
                continue
            check("%s: %s sheet opens" % (vname, sname),
                  sm["open"] and bool(sm["samples"]),
                  "open=%s panel=%s samples=%d" % (sm["open"], sm["panelBox"], len(sm["samples"])))
            if sm["hasPanel"]:
                pbg = parse_rgba(sm["panelBg"] or "")
                # 0384: the card is deliberately translucent now (frosted glass over
                # the board). The bar moves from "opaque" to "the declared wash": the
                # worst-case contrast is measured in proof_0384_frosted.py against
                # the BRIGHTEST board tile behind the panel, not against the page.
                check("%s: %s panel is the declared frosted walnut card" % (vname, sname),
                      bool(pbg) and 0.4 <= pbg[3] <= 0.85, str(sm["panelBg"]))
            else:
                # Research renders a .techbar, not a .panel: the shared .panel restyle
                # cannot reach it. Its tech buttons measured 36 px tall before 0380 and
                # are outside this task's control list, so only legibility is asserted.
                check("%s: %s renders no .panel (restyle cannot reach it)" % (vname, sname),
                      sm["panelBox"] is None, "panel=%s" % sm["panelBox"])
            bad, seen = [], []
            for s in sm["samples"]:
                fg = parse_rgba(s["color"])
                if not fg:
                    continue
                bg = eff_bg(s["bg"])
                r = ratio(over(fg, bg) if fg[3] < 1 else fg, bg)
                seen.append("%.2f" % r)
                if r < 4.5:
                    bad.append("%r %.2f" % (s["text"][:24], r))
            check("%s: %s body text is >=4.5:1" % (vname, sname),
                  bool(seen) and not bad, "; ".join(bad) or ("n=%d, %s" % (len(seen), ", ".join(seen))))
            if sm["hasPanel"]:
                check("%s: %s controls are >=44px" % (vname, sname), not sm["small"],
                      "; ".join(sm["small"]))
            check("%s: %s sheet does not make the page scroll" % (vname, sname),
                  sm["pageScrollW"] <= sm["innerW"] and sm["pageScrollH"] <= sm["innerH"],
                  "%dx%d vs %dx%d" % (sm["pageScrollW"], sm["pageScrollH"], sm["innerW"], sm["innerH"]))

        # 7b. crowded 8x8: five towns + the capital -> six chips (Nova 0380 finding 1).
        # The 7x7 states never carry more than three chips, so this is the case that
        # exposed the overflow; it is measured with the same no-scroll rule.
        stc = pg.evaluate(SETUP, {"state": "crowded", "board": "8x8", "crowded": True})
        mc = pg.evaluate(MEASURE, {})
        tagc = "%s crowded-8x8" % vname
        check("%s: six stronghold chips are rendered" % tagc, stc["chips"] == 6,
              "chips=%s" % stc.get("chips"))
        check("%s: dock body has no scrollable overflow" % tagc,
              mc["shScroll"] <= mc["shClient"],
              "scrollHeight=%d clientHeight=%d" % (mc["shScroll"], mc["shClient"]))
        check("%s: page does not scroll" % tagc,
              mc["pageScrollH"] <= mc["innerH"] and mc["pageScrollW"] <= mc["innerW"],
              "%dx%d vs %dx%d" % (mc["pageScrollW"], mc["pageScrollH"], mc["innerW"], mc["innerH"]))
        check("%s: all six chips sit on one row" % tagc,
              len(set(round(b["t"]) for b in mc["chips"] if b)) == 1,
              "rows=%s tops=%s" % (len(set(round(b["t"]) for b in mc["chips"] if b)),
                                   [round(b["t"]) for b in mc["chips"] if b]))
        check("%s: open header says tap to close" % tagc,
              "tap to close" in mc["title"] and "tap to open" not in mc["title"], mc["title"])
        smallc = ["%s %.0fx%.0f" % (n, b["w"], b["h"]) for n, b in
                  ([("header", mc["header"]), ("close", mc["close"])] +
                   [("chip", b) for b in mc["chips"]])
                  if b and b["w"] > 0 and (b["w"] < 44 or b["h"] < 44)]
        check("%s: header, close and every truncated chip keep a 44x44 target" % tagc,
              not smallc, "; ".join(smallc))
        if mc["chips"]:
            chip_el = mc["els"].get("chip")
            if chip_el:
                fg = parse_rgba(chip_el["color"])
                bg = eff_bg(chip_el["bg"])
                rc = ratio(over(fg, bg) if fg[3] < 1 else fg, bg)
                check("%s: chip text is >=4.5:1" % tagc, rc >= 4.5, "%.2f:1" % rc)
        pg.screenshot(path=os.path.join(SHOTS, "0380-crowded-%s.png" % vname))

        # 3. contrast, on the worst state
        for key, r, weight, text in ratios:
            if key == "num":
                check("%s: key number %r is full ink (>=7:1) and bold" % (vname, text),
                      r >= 7.0 and int(weight or "400") >= 700, "%.2f:1 weight=%s" % (r, weight))
            else:
                check("%s: %s text %r is >=4.5:1" % (vname, key, text), r >= 4.5, "%.2f:1" % r)
        print("  contrast table %s: %s" % (vname, ", ".join("%s=%.2f" % (k, r) for k, r, _, _ in ratios)))

        # 1b. the idle dock fits too (already measured), and the shell's own no-scroll rule
        check("%s: no page errors" % vname, not errors, str(errors[:2]))
        ctx.close()
    browser.close()

print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
if fails:
    print("FAILURES:")
    for f in fails:
        print("  - " + f)
sys.exit(1 if fails else 0)
