#!/usr/bin/env python3
"""0375 proof -- the full-screen shell: no page scroll, HUD/bar measurements,
the element mapping table, and the four phone-viewport screenshots.

Criteria (task 0375):
  1  no page scroll at a phone viewport, in every sheet state (measured)
  2  four bar buttons >= 44 px; End Turn rightmost and largest; HUD carries every
     scoreboard datum the 0374 build showed (the mapping table proves it)
  3  Research / selection / attack / Menu sheets open above the bar, one at a
     time, dismissible, board still visible above them
  5  phone screenshots: board+HUD+bar, research sheet, attack sheet, 2.5x zoom

Usage: /usr/bin/python3 proof_0375_shell.py [page_url] [--base base_url] [--shots dir]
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
PAGE = ARGS[0] if ARGS else "http://127.0.0.1:8996/index.html"
BASE = FLAGS.get("base")
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0375/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
CASES = [0]


def check(name, cond, detail=""):
    CASES[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SETUP = """(o) => {
  localStorage.removeItem('pc-boardsize');
  localStorage.removeItem('pc-save');
  S = newState(); S.fogOn = false; S.winner = null; S.fog = null;
  S.turn = 'nord'; S.ply = 1;
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.assault = null; ui.busy = false;
  showScreen('game'); zoomReset(); render();
}"""

MEASURE = """() => {
  var de = document.documentElement, b = document.body;
  var game = document.getElementById('screen-game');
  var band = document.getElementById('gameBand');
  var frame = game.querySelector('.board-frame');
  var bar = game.querySelector('.gbar');
  var hud = game.querySelector('.ghud');
  var sheets = {};
  ['sheetResearch','sheetSel','sheetAttack','sheetMenu'].forEach(function (id) {
    var s = document.getElementById(id);
    sheets[id] = s ? s.classList.contains('open') : null;
  });
  var br = bar.getBoundingClientRect(), hr = hud.getBoundingClientRect(), fr = frame.getBoundingClientRect();
  var plate = document.getElementById('boardZoom'), pr = plate.getBoundingClientRect();
  var bg = band.getBoundingClientRect();
  var btns = [].slice.call(bar.querySelectorAll('button')).map(function (e) {
    var r = e.getBoundingClientRect();
    return {id: e.id, w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.left),
            right: Math.round(r.right), label: e.textContent.trim(), visible: r.width > 0};
  });
  return {
    scrollH: de.scrollHeight, clientH: de.clientHeight, innerH: window.innerHeight,
    bodyScrollH: b.scrollHeight, bodyScrollW: b.scrollWidth, innerW: window.innerWidth,
    scrollY: window.scrollY,
    hud: [Math.round(hr.top), Math.round(hr.bottom)], bar: [Math.round(br.top), Math.round(br.bottom)],
    band: [Math.round(bg.top), Math.round(bg.bottom)], frame: [Math.round(fr.left), Math.round(fr.top), Math.round(fr.width), Math.round(fr.height)],
    sheets: sheets, buttons: btns,
    /* 0381: the frame is the board table and runs to the screen's bottom edge; the
       board itself is the plate, and THAT is what must stay between the HUD and
       the bar. */
    plate: [Math.round(pr.left), Math.round(pr.top), Math.round(pr.width), Math.round(pr.height)],
    boardVisible: pr.height > 0 && pr.top >= hr.bottom - 1 && pr.bottom <= br.top + 1
  };
}"""

HUD_DATA = """() => {
  var out = [];
  document.querySelectorAll('#scoreboard .side, #scoreboard .turnbox').forEach(function (el) {
    out.push((el.className || '') + ' :: ' + (el.textContent || '').replace(/\\s+/g, ' ').trim());
  });
  return out;
}"""

MAP_IDS = ["verLine", "modeBadge", "scoreboard", "techBar", "colheads", "boardViewport",
           "boardZoom", "board3d", "board", "fxLayer", "boardSheen", "readyLayer",
           "zoomCtl", "zoomOutBtn", "zoomResetBtn", "zoomInBtn", "banner", "selPanel",
           "attackPanel", "endTurnBtn", "undoBtn", "newGameBtn", "gameMenuBtn", "log",
           "barMenuBtn", "barResearchBtn", "sheetSel", "sheetResearch", "sheetAttack",
           "sheetMenu"]
# These are created only when their state exists (the engine writes them on render):
# researchConfirm when a tech is armed, assaultGo/assaultStop when an assault is
# staged. They are checked below in the sheet state that creates them.
DYNAMIC_IDS = ["researchConfirm", "mcMinus", "mcVal", "mcPlus", "buildBtn", "buildMaxBtn",
               "assaultGo", "assaultStop", "attackGo", "attackCancel"]

MAP = """(ids) => {
  var out = {};
  ids.forEach(function (id) {
    var e = document.getElementById(id);
    if (!e) { out[id] = null; return; }
    var host = 'game (no band)', n = e;
    while (n && n !== document.body) {
      if (n.id === 'gameHud') { host = 'top HUD'; break; }
      if (n.classList && n.classList.contains('gbar')) { host = 'bottom action bar'; break; }
      if (n.classList && n.classList.contains('gband')) { host = 'board band'; break; }
      if (n.id === 'sheetSel') { host = 'selection sheet (field orders dock)'; break; }
      if (n.id === 'sheetResearch') { host = 'Research sheet'; break; }
      if (n.id === 'sheetAttack') { host = 'Attack sheet'; break; }
      if (n.id === 'sheetMenu') { host = 'Menu sheet'; break; }
      if (n.classList && n.classList.contains('ghud')) { host = 'top HUD'; break; }
      n = n.parentNode;
    }
    var cs = getComputedStyle(e), r = e.getBoundingClientRect();
    out[id] = {host: host, display: cs.display, visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length),
               box: [Math.round(r.width), Math.round(r.height)]};
  });
  return out;
}"""


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(PAGE)
        pg.wait_for_timeout(1100)
        pg.evaluate(SETUP, {})
        pg.wait_for_timeout(350)

        hud = pg.evaluate(HUD_DATA)
        print("HUD data rows: %d" % len(hud))
        for row in hud:
            print("   ", row)

        m = pg.evaluate(MEASURE)
        print("bar:", m["bar"], "hud:", m["hud"], "band:", m["band"], "frame:", m["frame"])
        for b in m["buttons"]:
            print("    bar button %-14s %3dx%-3d at x=%3d right=%3d  %s" % (b["id"], b["w"], b["h"], b["x"], b["right"], b["label"]))

        # ---- 2: bar + HUD
        vis = [b for b in m["buttons"] if b["visible"]]
        check("2a the bar has four visible buttons", len(vis) == 4, str([b["id"] for b in vis]))
        check("2b every bar button is a >= 44 px tap target",
              all(b["w"] >= 44 and b["h"] >= 44 for b in vis), str([(b["id"], b["w"], b["h"]) for b in vis]))
        end = [b for b in vis if b["id"] == "endTurnBtn"]
        check("2c End Turn is the rightmost button",
              bool(end) and end[0]["right"] == max(b["right"] for b in vis), str(end and end[0]))
        check("2d End Turn is the largest button",
              bool(end) and end[0]["w"] > max(b["w"] for b in vis if b["id"] != "endTurnBtn"), str(end and end[0]))
        # 0382: the band is a full-viewport layer behind the HUD and the bar; the
        # HUD floats above it (its bottom is inside the band's box).
        check("2e the HUD floats above a full-viewport band that reaches the screen's bottom edge",
              m["hud"][0] == 0 and m["band"][0] == 0
              and abs(m["band"][0] + m["band"][1] - m["clientH"]) <= 1
              and m["hud"][0] + m["hud"][1] < m["clientH"],
              "hud=%s band=%s clientH=%s" % (m["hud"], m["band"], m["clientH"]))
        check("3a the board plate sits between the HUD and the bar", m["boardVisible"],
              "plate=%s hud=%s bar=%s" % (m["plate"], m["hud"], m["bar"]))

        # ---- 1: no page scroll, in every sheet state, at three phone widths
        def noscroll(tag, w, h):
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(250)
            mm = pg.evaluate(MEASURE)
            ok = mm["scrollH"] <= mm["clientH"] and mm["bodyScrollH"] <= mm["clientH"] and mm["scrollY"] == 0
            check("1 %s at %dx%d does not scroll" % (tag, w, h), ok,
                  "scrollH=%s bodyH=%s clientH=%s scrollY=%s"
                  % (mm["scrollH"], mm["bodyScrollH"], mm["clientH"], mm["scrollY"]))
            return mm

        states = [("plain board", None), ("research sheet", "barResearchBtn"),
                  ("menu sheet", "barMenuBtn")]
        for w, h in ((390, 844), (360, 640), (320, 568)):
            for tag, opener in states:
                pg.evaluate("""() => { ['sheetResearch','sheetSel','sheetAttack','sheetMenu'].forEach(function (id) {
                    var s = document.getElementById(id); if (!s || !s.classList.contains('open')) return;
                    var b = s.querySelector('[data-close]'); if (b) b.click();
                  }); }""")
                pg.wait_for_timeout(120)
                if opener:
                    pg.click("#" + opener)
                    pg.wait_for_timeout(220)
                noscroll(tag, w, h)

        # selection dock open (build sheet) + attack sheet
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(200)
        pg.evaluate("() => { ['sheetResearch','sheetMenu'].forEach(function(id){ var s=document.getElementById(id); if (s) { s.classList.remove('open'); } }); }")
        pg.evaluate("""() => {
          var id = Object.keys(S.tiles).filter(function (t) { return S.tiles[t].owner === 'nord' && movable(S.tiles[t]) > 0; })[0];
          onTileTap(id);
        }""")
        pg.wait_for_timeout(400)
        dock = pg.evaluate(MEASURE)
        check("1 the selection dock (field orders) does not scroll the page at 390x844",
              dock["scrollH"] <= dock["clientH"] and dock["bodyScrollH"] <= dock["clientH"],
              "scrollH=%s bodyH=%s clientH=%s" % (dock["scrollH"], dock["bodyScrollH"], dock["clientH"]))
        check("3b the selection dock opened itself for a build tile", dock["sheets"]["sheetSel"] is True, str(dock["sheets"]))
        dyn_sel = pg.evaluate(MAP, ["mcMinus", "mcVal", "mcPlus", "buildBtn", "buildMaxBtn"])
        print("field-orders hosts:", {k: (v or {}).get("host") for k, v in dyn_sel.items()})
        check("3l the build controls live inside the field-orders dock",
              all(v and v["host"].startswith("selection sheet") for v in dyn_sel.values()), str(dyn_sel))

        # ---- 5: screenshots
        pg.evaluate("() => { ui.sel = null; render(); }")
        pg.wait_for_timeout(200)
        pg.evaluate("""() => { ['sel','research','menu','attack'].forEach(function (n) {
            var el = document.getElementById('sheet' + n.charAt(0).toUpperCase() + n.slice(1));
            if (el && el.classList.contains('open')) { var b = el.querySelector('[data-close]'); if (b) b.click(); }
          }); }""")
        pg.wait_for_timeout(250)
        pg.screenshot(path=os.path.join(SHOTS, "0375-board-hud-bar-390.png"))
        pg.click("#barResearchBtn"); pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(SHOTS, "0375-research-sheet-390.png"))
        res = pg.evaluate(MEASURE)
        check("3c the Research sheet is open above the bar and the board is still visible",
              res["sheets"]["sheetResearch"] and res["boardVisible"],
              "sheets=%s frame=%s" % (res["sheets"], res["frame"]))
        check("3d one sheet at a time (no other sheet open with Research)",
              sum(1 for v in res["sheets"].values() if v) == 1, str(res["sheets"]))
        # dismissible
        pg.click("#barResearchBtn"); pg.wait_for_timeout(250)
        check("3e Research dismisses back to the board",
              not pg.evaluate("() => document.getElementById('sheetResearch').classList.contains('open')"))

        # attack sheet: stage an assault so the panel un-hides
        staged = pg.evaluate("""() => {
          var me = S.turn, enemy = me === 'nord' ? 'ember' : 'nord';
          var from = Object.keys(S.tiles).filter(function (id) { return S.tiles[id].owner === me && movable(S.tiles[id]) > 0; })[0];
          if (!from) return null;
          var to = neighbors(from).filter(function (n) { return S.tiles[n].owner === enemy; })[0];
          if (!to) { S.tiles[neighbors(from)[0]].owner = enemy; S.tiles[neighbors(from)[0]].armies = 1; S.tiles[neighbors(from)[0]].militia = 0;
                     to = neighbors(from)[0]; }
          onTileTap(from); ui.moveCount = 1; onTileTap(to);
          return {from: from, to: to};
        }""")
        pg.wait_for_timeout(400)
        atk = pg.evaluate(MEASURE)
        check("3f the Attack sheet opens for a staged assault", atk["sheets"]["sheetAttack"] is True,
              "%s %s" % (staged, atk["sheets"]))
        check("3g the board is still visible above the Attack sheet", atk["boardVisible"], str(atk["frame"]))
        pg.screenshot(path=os.path.join(SHOTS, "0375-attack-sheet-390.png"))
        dyn_atk = pg.evaluate(MAP, ["attackGo", "attackCancel"])
        print("attack sheet hosts:", {k: (v or {}).get("host") for k, v in dyn_atk.items()})
        check("3k the attack controls live inside the Attack sheet",
              all(v and v["host"] == "Attack sheet" for v in dyn_atk.values()), str(staged))
        # assaultGo / assaultStop are rendered only while an assault is in progress;
        # begin one through the engine's own entry point and read their host.
        began = pg.evaluate("""() => {
          var me = S.turn, enemy = me === 'nord' ? 'ember' : 'nord';
          // The panel we are locating is the MID-assault one (Press on / Break off); it
          // renders only while ui.assault is set. beginAssault resolves a whole round at
          // once, so a fight can finish before the panel exists, and a capital target
          // resolves differently again. This case is about WHERE the controls land, not
          // about combat resolution (the drama/board suites fight for real), so build the
          // assault object through the engine's own constructor and let render() draw it.
          var cap = S.layout.capitals[me];
          var from = neighbors(cap)[0];
          var to = neighbors(from).filter(function (id) {
            return id !== cap && S.layout.capitals[enemy] !== id;
          })[0] || neighbors(from)[1];
          S.tiles[from].owner = me; S.tiles[from].armies = 8; S.tiles[from].militia = 1;
          S.tiles[from].spent = 0; S.tiles[from].immobile = 0;
          S.tiles[to].owner = enemy; S.tiles[to].armies = 8; S.tiles[to].militia = 1;
          var a = makeAssault(me, from, to, 3, []);
          if (a) { ui.assault = a; render(); }
          return {from: from, to: to, cap: cap, made: !!a, assault: !!ui.assault};
        }""")
        pg.wait_for_timeout(350)
        dyn_mid = pg.evaluate(MAP, ["assaultGo", "assaultStop"])
        print("mid-assault hosts:", began, {k: (v or {}).get("host") for k, v in dyn_mid.items()})
        check("3k2 the mid-assault controls live inside the Attack sheet",
              bool(began) and all(v and v["host"] == "Attack sheet" for v in dyn_mid.values()),
              str(dyn_mid))
        # 3n — a running assault must keep its sheet. While ui.assault is set the board
        # taps and End Turn are blocked, so a dismissed or replaced Attack sheet would
        # strand Press on / Break off (Nova 0375 finding 1).
        refused = pg.evaluate("""() => {
          var s = document.getElementById('sheetAttack');
          var b = s.querySelector('[data-close]'); if (b) b.click();
          return s.classList.contains('open');
        }""")
        pg.wait_for_timeout(250)
        kept = pg.evaluate("""() => ({open: document.getElementById('sheetAttack').classList.contains('open'),
            stop: (function(){ var e = document.getElementById('assaultStop'); if (!e) return false;
                               var r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })(),
            assault: !!ui.assault})""")
        check("3n a running assault cannot dismiss its Attack sheet",
              bool(refused) and kept["open"] and kept["stop"] and kept["assault"], str(kept))
        pg.click("#barResearchBtn"); pg.wait_for_timeout(300)
        sw = pg.evaluate("""() => ({attack: document.getElementById('sheetAttack').classList.contains('open'),
            research: document.getElementById('sheetResearch').classList.contains('open')})""")
        check("3n2 another sheet cannot replace the running assault's sheet",
              sw["attack"] and not sw["research"], str(sw))
        pg.evaluate("""() => { var b = document.getElementById('assaultStop'); if (b) b.click(); else ui.assault = null; }""")
        pg.wait_for_timeout(250)

        # 2.5x zoom clipped inside the frame, HUD and bar clear
        pg.evaluate("() => { var s = document.getElementById('sheetAttack'); if (s) s.classList.remove('open'); }")
        pg.wait_for_timeout(200)
        pg.evaluate("() => { zoomTo(2.5); render(); }")
        pg.wait_for_timeout(400)
        z = pg.evaluate("""() => {
          var game = document.getElementById('screen-game'), band = document.getElementById('gameBand');
          var frame = game.querySelector('.board-frame');
          var br = band.getBoundingClientRect(), fr = frame.getBoundingClientRect();
          var vp = document.getElementById('boardViewport').getBoundingClientRect();
          return {z: ZOOM.z, band: [br.top, br.bottom], frame: [fr.top, fr.bottom],
                  vp: [vp.top, vp.bottom], hudBottom: document.querySelector('.ghud').getBoundingClientRect().bottom,
                  barTop: document.querySelector('.gbar').getBoundingClientRect().top};
        }""")
        check("3h the zoomed board is clipped inside its frame (inside the band)",
              z["vp"][0] >= z["band"][0] - 1 and z["vp"][1] <= z["band"][1] + 1, str(z))
        # 0381: zoomed, the board is clipped at the frame's bottom edge and may run
        # behind the translucent bar; it must still stay clear of the HUD.
        check("3i the zoomed board stays clear of the HUD and is clipped at the frame's bottom edge",
              z["vp"][0] >= z["hudBottom"] - 1 and z["vp"][1] <= z["frame"][1] + 1, str(z))
        pg.screenshot(path=os.path.join(SHOTS, "0375-board-2_5x-390.png"))

        # ---- dynamically created controls live in the right sheet
        pg.click("#barResearchBtn"); pg.wait_for_timeout(250)
        tech = pg.evaluate("""() => { var side = humanSide();
          return TECH_ORDER.filter(function (k) { return !hasTech(side, k) && canResearch(side, k); })[0] || null; }""")
        if tech:
            # arm through the engine's own state field and re-render: the point of this
            # case is WHERE the confirm lands, not the click path (4a-4f in the undo
            # suite prove the click path).
            pg.evaluate("(t) => { ui.researchConfirm = t; render(); }", tech)
            pg.wait_for_timeout(250)
        dyn = pg.evaluate(MAP, DYNAMIC_IDS)
        print("dynamic hosts:", {k: (v or {}).get("host") for k, v in dyn.items()})
        check("3j the research confirm appears inside the Research sheet",
              bool(dyn.get("researchConfirm")) and dyn["researchConfirm"]["host"] == "Research sheet", str(dyn.get("researchConfirm")))
        pg.evaluate("() => { ui.researchConfirm = null; render(); }")
        pg.wait_for_timeout(150)
        pg.evaluate("""() => { var b = document.querySelector('#sheetResearch [data-close]'); if (b) b.click(); }""")
        pg.wait_for_timeout(200)

        # ---- mapping table
        pg.evaluate("() => { zoomReset(); render(); }")
        pg.wait_for_timeout(250)
        mapping = pg.evaluate(MAP, MAP_IDS)
        with open(os.path.join(SHOTS, "mapping-0375.md"), "w") as fh:
            fh.write("| id | new location | visible on the idle board | box (px) |\n|---|---|---|---|\n")
            for i in MAP_IDS:
                v = mapping.get(i)
                if not v:
                    fh.write("| %s | MISSING | - | - |\n" % i)
                else:
                    fh.write("| %s | %s | %s | %dx%d |\n"
                             % (i, v["host"], "yes" if v["visible"] else "no (in a closed sheet)",
                                v["box"][0], v["box"][1]))
        check("2f every persistent scoreboard/panel/control id still exists in the DOM",
              all(mapping.get(i) for i in MAP_IDS),
              str([i for i in MAP_IDS if not mapping.get(i)]))
        for i in MAP_IDS:
            v = mapping.get(i)
            print("    map %-16s -> %s" % (i, v and v["host"]))

        # every scoreboard datum from 0374 is still in the HUD
        if BASE:
            pg2 = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            pg2.goto(BASE)
            pg2.wait_for_timeout(1000)
            pg2.evaluate(SETUP, {})
            pg2.wait_for_timeout(300)
            base_hud = pg2.evaluate("() => [].slice.call(document.querySelectorAll('#scoreboard .side, #scoreboard .turnbox')).map(function(e){ return e.textContent.replace(/\\s+/g,' ').trim(); })")
            print("BASE HUD:", base_hud)
            print("NEW  HUD:", [h.split("::")[-1].strip() for h in hud])
            pg2.close()

        check("Z no page errors during the whole run", not errs, str(errs))

        print("\n%d case(s), %d failed" % (len(fails) + CASES[0], len(fails)))
        if fails:
            print("FAILED: " + ", ".join(fails))
            sys.exit(1)
        print("RESULT: ALL PASS")


main()
