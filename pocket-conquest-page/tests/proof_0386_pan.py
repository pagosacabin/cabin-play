#!/usr/bin/env python3
"""0386 proof -- pan direction reachability with the 0383 auto-pan offset.

Root cause under test: ZOOM.y was clamped to [H(1-z), 0] while AUTOPAN.dy was
added to it AFTER the clamp, so the effective offset slid by dy. One direction's
range collapsed to nothing (the finger moves, the board does not) while content
was still off-screen in that direction; the other let the plate leave the frame
and left an empty band.

Cases:
  R  reproduction table on the BEFORE page (--base): states where a 260 px drag
     in one direction moves the board 0 px while board content exists off-screen
     in that direction
  1  the same table on the AFTER page: every direction that has room moves
  2  pan reachability: 6x5 / 7x7 / 8x8 x 1x / 1.5x / 2.5x / max x
     {no selection, selection open (dy active), after manual zoom}: from the
     centre, drag to each extreme and require the corresponding board edge to
     reach the frame edge, and a non-zero range in every direction with content
     off-screen
  3  Stephen's scenario: 7x7, 2.5x, the bottom-most tile selected (dy < 0),
     sheet closed -> panning DOWN moves the board down to the lower band
  4  no stale offset: clearing the selection folds dy away (AUTOPAN.dy == 0,
     the board does not move) so 1x cannot keep the trap

Usage: /usr/bin/python3 tests/proof_0386_pan.py <after_url> [--base <before_url>] [--shots DIR]
Exit 0 only when every check passes.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

ARGS, FLAGS = [], {}
_a = sys.argv[1:]
i = 0
while i < len(_a):
    a = _a[i]
    if a.startswith("--"):
        k, _, v = a[2:].partition("=")
        if not _ and i + 1 < len(_a) and not _a[i + 1].startswith("--"):
            i += 1
            v = _a[i]
        FLAGS[k] = v
    else:
        ARGS.append(a)
    i += 1

AFTER = ARGS[0] if ARGS else "http://127.0.0.1:8996/index.html"
BASE = FLAGS.get("base")
SHOTS = FLAGS.get("shots", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0386/shots")
os.makedirs(SHOTS, exist_ok=True)

fails, TOTAL = [], [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def touch(cdp, kind, pts):
    cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": pts})


def drag(pg, cdp, x0, y0, dx, dy, steps=8, pid=7):
    touch(cdp, "touchStart", [{"x": x0, "y": y0, "id": pid}])
    for k in range(1, steps + 1):
        touch(cdp, "touchMove", [{"x": x0 + dx * k / steps, "y": y0 + dy * k / steps, "id": pid}])
        pg.wait_for_timeout(20)
    touch(cdp, "touchEnd", [])


SETUP = """(o) => {
  localStorage.setItem('pc-boardsize', o.board || '7x7');
  localStorage.setItem('pc-drama', 'off');
  localStorage.removeItem('pc-save');
  try { setDrama(false); } catch (e) {}
  S = newState(); S.winner = null; S.turn = 'nord'; S.ply = o.ply || 10;
  S.fogOn = false; S.fog = { nord: [], ember: [] };
  S.gold = { nord: 117, ember: 23 };
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    t.terrain = 'plains'; t.treasure = null; t.camp = false; t.barbarians = 0;
    t.militia = 0; t.armies = 0; t.owner = null; t.spent = 0; t.immobile = 0;
    t.acquiredPly = -1; t.capitalSide = null;
  });
  var ids = Object.keys(S.tiles).sort();
  S.tiles[ids[0]].terrain = 'town'; S.tiles[ids[0]].owner = 'nord';
  S.tiles[ids[0]].name = 'Nordhold'; S.tiles[ids[0]].militia = 2; S.tiles[ids[0]].armies = 5;
  S.tiles[ids[ids.length - 1]].owner = 'ember'; S.tiles[ids[ids.length - 1]].armies = 3;
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
  ui.sel = null; ui.moveCount = 0; ui.assault = null; ui.busy = false;
  ui.pendingAttack = null;
  showScreen('game'); zoomReset(); render();
  var dk = document.getElementById('sheetSel');
  if (dk.classList.contains('open')) dk.querySelector('.sh').click();
  return true;
}"""

MEASURE = """() => { function R(e){ if(!e) return null; var b=e.getBoundingClientRect();
   return {l:+b.left.toFixed(1), t:+b.top.toFixed(1), r:+b.right.toFixed(1), b:+b.bottom.toFixed(1),
           w:+b.width.toFixed(1), h:+b.height.toFixed(1)}; }
  var w = document.getElementById('boardZoom');
  var f = w.closest('.board-frame');
  var hud = document.querySelector('#screen-game .ghud');
  var bar = document.getElementById('gameBar');
  return { z: ZOOM.z, x: ZOOM.x, y: ZOOM.y, dy: AUTOPAN.dy, ty: ZOOM.y + AUTOPAN.dy,
           plate: R(w), frame: R(f), hud: R(hud), bar: R(bar),
           H: w.offsetHeight, W: w.offsetWidth, vh: innerHeight,
           range: { lo: w.offsetHeight - w.offsetHeight * ZOOM.z, hi: 0 },
           sel: ui.sel,
           dockOpen: document.getElementById('sheetSel').classList.contains('open') }; }"""

# A drag must start on the board and clear of the HUD and the bar. Scan down the
# centre column for a point whose element is inside #board.
POINT = """(dir) => {
  var w = document.getElementById('boardZoom'); var r = w.getBoundingClientRect();
  var hud = document.querySelector('#screen-game .ghud').getBoundingClientRect();
  var bar = document.getElementById('gameBar').getBoundingClientRect();
  var mid = Math.round((Math.max(hud.bottom, r.top) + Math.min(bar.top, r.bottom)) / 2);
  var x = Math.round(Math.min(Math.max(r.left + r.width / 2, 30), innerWidth - 30));
  /* Walk out from the middle of the visible band: the centre of the board is the
     point a finger would use, and it is clear of the HUD, the bar and the edges. */
  for (var d = 0; d <= 260; d += 10) {
    var ys = d === 0 ? [mid] : [mid - d, mid + d];
    for (var i = 0; i < ys.length; i++) {
      var y = ys[i];
      if (y < Math.max(hud.bottom + 6, 20) || y > Math.min(bar.top - 6, innerHeight - 6)) continue;
      var el = document.elementFromPoint(x, y);
      if (el && el.closest && el.closest('#board')) return {x: x, y: y};
    }
  }
  return null;
}"""


def state(pg):
    return pg.evaluate(MEASURE)


def pan(pg, cdp, dx, dy, amount=300):
    p = pg.evaluate(POINT, "d")
    if not p:
        return None
    drag(pg, cdp, p["x"], p["y"], dx, dy if dy is not None else 0, steps=8)
    pg.wait_for_timeout(80)
    return state(pg)


def set_state(pg, z, frac, dy, board="7x7"):
    pg.evaluate(SETUP, {"board": board})
    pg.wait_for_timeout(120)
    pg.evaluate("""(a) => { zoomTo(a.z);
      var w = document.getElementById('boardZoom');
      var mn = w.offsetHeight - w.offsetHeight * ZOOM.z;
      ZOOM.y = mn + (0 - mn) * a.f;
      AUTOPAN.dy = a.dy; zoomApply(); zoomClampPan(); zoomApply(); }""", {"z": z, "f": frac, "dy": dy})
    pg.wait_for_timeout(60)


def drag_table(pg, cdp, label):
    rows = []
    for z in (1.5, 2.5):
        for frac in (0.0, 1.0):
            for dy in (-284, 0, 115):
                set_state(pg, z, frac, dy)
                st = state(pg)
                dn = pan(pg, cdp, 0, 300)
                if dn is None:
                    rows.append({"z": z, "start": frac, "dy": dy, "skip": "no board point"})
                    continue
                up = pan(pg, cdp, 0, -300)
                rows.append({
                    "z": z, "start": frac, "dy": dy,
                    "ty0": st["ty"], "down": round(dn["ty"] - st["ty"], 1),
                    "up": round(up["ty"] - dn["ty"], 1),
                    "top0": st["plate"]["t"], "bot0": st["plate"]["b"],
                    "topDn": dn["plate"]["t"], "botDn": dn["plate"]["b"],
                    "frame": [st["frame"]["t"], st["frame"]["b"]],
                    "range_lo": st["range"]["lo"], "range_hi": st["range"]["hi"],
                    "offBelow": st["plate"]["b"] > st["frame"]["b"] + 8,
                    "offAbove": st["plate"]["t"] < st["frame"]["t"] - 8,
                })
    print("%s TABLE" % label)
    for r in rows:
        print("   " + json.dumps(r))
    return rows


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        def open_page(url):
            pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(url)
            pg.wait_for_timeout(900)
            return pg, pg.context.new_cdp_session(pg), errs

        # ---------------------------------------------------------------- R: before
        base_rows = None
        if BASE:
            bpg, bcdp, berrs = open_page(BASE)
            base_rows = drag_table(bpg, bcdp, "BEFORE")
            traps = [r for r in base_rows if not r.get("skip") and
                     ((abs(r["ty0"] + r["down"] - r["range_hi"]) > 1 and r["down"] <= 2) or
                      (abs(r["ty0"] + r["down"] + r["up"] - r["range_lo"]) > 1 and r["up"] >= -2))]
            check("R1 the BEFORE page shows the trap: with an auto-pan offset the pan window "
                  "is shifted, so one direction loses its whole range (a 260 px drag moves "
                  "the board 0 px)", len(traps) > 0,
                  "%d trapped state(s): %s" % (len(traps),
                                                "; ".join("z%.1f start%.1f dy%d down=%s up=%s"
                                                          % (t["z"], t["start"], t["dy"], t["down"], t["up"])
                                                          for t in traps)))
            off = [r for r in base_rows if not r.get("skip") and
                   (abs(r["down"] - min(300, r["range_hi"] - r["ty0"])) > 1 or
                    abs(r["up"] - max(-300, r["range_lo"] - (r["ty0"] + r["down"]))) > 1)]
            check("R2 the BEFORE page fails the finger-following rule of case 1a (negative "
                  "control for the same assertion)", len(off) > 0,
                  "%d of %d states diverge by > 1 px" % (len(off), len(base_rows)))
            check("R3 the BEFORE page has no page errors", not berrs, ",".join(berrs))
            bpg.screenshot(path=os.path.join(SHOTS, "0386-before.png"))
            bpg.close()

        pg, cdp, errs = open_page(AFTER)

        # ---------------------------------------------------------------- 1: after
        rows = drag_table(pg, cdp, "AFTER")
        bad = []
        for r in rows:
            if r.get("skip"):
                continue
            lo, hi = r["range_lo"], r["range_hi"]
            # the board must follow the finger exactly, up to the window end: a 300 px
            # drag moves 300 px unless it runs into the clamp. A swallowed drag (the
            # 0386 defect) shows up here as 0 px against a non-zero expectation.
            exp_down = min(300, hi - r["ty0"])
            exp_up = max(-300, lo - (r["ty0"] + exp_down))
            if abs(r["down"] - exp_down) > 1:
                bad.append("dy%d/z%.1f/%s: down moved %s, expected %s"
                           % (r["dy"], r["z"], r["start"], r["down"], round(exp_down, 1)))
            if abs(r["up"] - exp_up) > 1:
                bad.append("dy%d/z%.1f/%s: up moved %s, expected %s"
                           % (r["dy"], r["z"], r["start"], r["up"], round(exp_up, 1)))
        check("1a the board follows the finger in both directions at every auto-pan offset",
              not bad, "; ".join(bad[:6]) or "%d states" % len(rows))
        # the window itself must be the full 0369 range in effective-offset space
        set_state(pg, 2.5, 0.5, -284)
        a = pan(pg, cdp, 0, 900)
        b = pan(pg, cdp, 0, -900)
        b = pan(pg, cdp, 0, -900)
        m = state(pg)
        check("1b a hard drag reaches both ends of the window with dy active",
              abs(a["ty"] - a["range"]["hi"]) < 1 and abs(b["ty"] - b["range"]["lo"]) < 1,
              "down end ty=%s (hi %s), up end ty=%s (lo %s), dy=%s"
              % (a["ty"], a["range"]["hi"], b["ty"], b["range"]["lo"], m["dy"]))
        check("1c no page errors on the AFTER page", not errs, ",".join(errs))

        # ---------------------------------------------------------------- 2: reachability
        # The task names 360x640, 384x832 and 1280x800; 390x844 is where the bug was
        # reported, so it is measured too. Max zoom is 2.5x (zoomStep tops out there).
        reach_bad, checked, table = [], 0, []
        for vw, vh in ((360, 640), (384, 832), (390, 844), (1280, 800)):
            pg.set_viewport_size({"width": vw, "height": vh})
            pg.wait_for_timeout(400)
            for board in ("6x5", "7x7", "8x8"):
                for z in (1.0, 1.5, 2.5):
                    for mode in ("none", "selection", "manual"):
                        pg.evaluate(SETUP, {"board": board})
                        pg.wait_for_timeout(120)
                        pg.evaluate("""(a) => {
                          zoomReset();
                          if (a.z > 1) zoomTo(a.z);
                          if (a.mode === 'selection') {
                            var ids = Object.keys(S.tiles).sort();
                            var id = ids[ids.length - 1];
                            S.tiles[id].militia = 2; S.tiles[id].armies = 5;
                            ui.sel = id; render();
                          } else if (a.mode === 'manual') {
                            var w = document.getElementById('boardZoom');
                            var mn = w.offsetHeight - w.offsetHeight * ZOOM.z;
                            if (a.z > 1) { ZOOM.x = mn * 0.5; ZOOM.y = mn * 0.5; }
                            zoomClampPan(); zoomApply();
                          }
                        }""", {"z": z, "mode": mode})
                        pg.wait_for_timeout(320)
                        st = state(pg)
                        if st["dockOpen"]:
                            pg.evaluate("() => { var d=document.getElementById('sheetSel'); if(d.classList.contains('open')) d.querySelector('.sh').click(); }")
                            pg.wait_for_timeout(220)
                        st = state(pg)
                        ext = {}
                        for name, dx, dy in (("down", 0, 260), ("up", 0, -260),
                                             ("right", 260, 0), ("left", -260, 0)):
                            pan(pg, cdp, dx, dy, amount=260)
                            pan(pg, cdp, dx, dy, amount=260)
                            pan(pg, cdp, dx, dy, amount=260)
                            ext[name] = state(pg)
                        f = st["frame"]
                        checked += 1
                        taller = st["H"] * st["z"] > f["b"] - f["t"] + 8
                        wider = st["W"] * st["z"] > f["r"] - f["l"] + 8
                        ok = {
                            "down": (ext["down"]["plate"]["b"] >= f["b"] - 12) or not taller,
                            "up": (ext["up"]["plate"]["t"] <= f["t"] + 12) or not taller,
                            "right": (ext["right"]["plate"]["r"] >= f["r"] - 12) or not wider,
                            "left": (ext["left"]["plate"]["l"] <= f["l"] + 12) or not wider,
                        }
                        table.append({"vp": "%dx%d" % (vw, vh), "board": board, "z": z, "mode": mode,
                                      "frame": f, "ok": ok,
                                      "extremes": {k: {"t": ext[k]["plate"]["t"], "b": ext[k]["plate"]["b"],
                                                       "l": ext[k]["plate"]["l"], "r": ext[k]["plate"]["r"],
                                                       "ty": ext[k]["ty"], "dy": ext[k]["dy"]}
                                                   for k in ext}})
                        if not all(ok.values()):
                            reach_bad.append("%dx%d %s z%.1f %s: %s"
                                             % (vw, vh, board, z, mode,
                                                json.dumps({k: v for k, v in ok.items() if not v})))
        with open(os.path.join(SHOTS, "0386-reachability.json"), "w") as fh:
            json.dump(table, fh, indent=1)
        check("2a every extreme reaches the frame edge where content is off-screen",
              not reach_bad, "; ".join(reach_bad[:4]) or "%d viewport/board/zoom/mode states" % checked)

        # ---------------------------------------------------------------- 3: Stephen's case
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(300)
        pg.evaluate(SETUP, {"board": "7x7", "ply": 10})
        pg.wait_for_timeout(150)
        pg.evaluate("() => zoomTo(2.5)")
        pg.wait_for_timeout(100)
        pg.evaluate("""() => { var ids = Object.keys(S.tiles).sort(); var id = ids[ids.length - 1];
          S.tiles[id].militia = 2; S.tiles[id].armies = 5; render(); ui.sel = id; render(); }""")
        pg.wait_for_timeout(500)
        sel = state(pg)
        pg.screenshot(path=os.path.join(SHOTS, "0386-selected-bottom-tile.png"))
        if sel["dockOpen"]:
            pg.evaluate("() => { var d=document.getElementById('sheetSel'); d.querySelector('.sh').click(); }")
            pg.wait_for_timeout(250)
        before = state(pg)
        after = pan(pg, cdp, 0, 400, 8)
        after = pan(pg, cdp, 0, 400, 8)
        pg.screenshot(path=os.path.join(SHOTS, "0386-after-pan-down.png"))
        f = before["frame"]
        check("3a Stephen's state is reproduced: 7x7 at 2.5x, bottom tile selected, dy < 0",
              sel["dy"] < 0 and abs(sel["z"] - 2.5) < 1e-6, "z=%.2f dy=%d" % (sel["z"], sel["dy"]))
        check("3b panning down moves the board (not 0 px)",
              after["ty"] - before["ty"] > 20, "ty %s -> %s (dy %d)"
              % (before["ty"], after["ty"], after["dy"]))
        check("3c panning down reaches the window end and covers the frame bottom",
              abs(after["ty"] - after["range"]["hi"]) < 1 and after["plate"]["b"] >= f["b"] - 12,
              "ty %s (hi %s), plate bottom %s vs frame %s"
              % (after["ty"], after["range"]["hi"], after["plate"]["b"], f["b"]))
        check("3d the board was above the lower band before the drag",
              before["plate"]["b"] < f["b"] - 60, "plate bottom %s vs frame %s"
              % (before["plate"]["b"], f["b"]))

        # ---------------------------------------------------------------- 4: no stale offset
        pg.evaluate(SETUP, {"board": "7x7"})
        pg.wait_for_timeout(150)
        pg.evaluate("""() => { var ids = Object.keys(S.tiles).sort(); var id = ids[ids.length - 1];
          S.tiles[id].militia = 2; S.tiles[id].armies = 5; render(); ui.sel = id; render(); }""")
        pg.wait_for_timeout(450)
        s1 = state(pg)
        pg.evaluate("() => { ui.sel = null; render(); }")
        pg.wait_for_timeout(450)
        s2 = state(pg)
        check("4a clearing the selection folds the auto-pan offset away",
              s1["dy"] != 0 and s2["dy"] == 0, "dy %d -> %d" % (s1["dy"], s2["dy"]))
        check("4b clearing the selection does not move the board",
              abs(s1["plate"]["t"] - s2["plate"]["t"]) < 1.5,
              "plate top %s -> %s" % (s1["plate"]["t"], s2["plate"]["t"]))
        # and the folded offset is inside the gesture window, so a zoom-in can pan it back
        pg.evaluate("() => zoomTo(2.5)")
        pg.wait_for_timeout(150)
        s3 = state(pg)
        check("4c the folded offset is inside the pan window at 2.5x",
              s3["range"]["lo"] - 1 <= s3["ty"] <= s3["range"]["hi"] + 1,
              "ty=%s window=[%s, %s]" % (s3["ty"], s3["range"]["lo"], s3["range"]["hi"]))
        pg.screenshot(path=os.path.join(SHOTS, "0386-final.png"))

        browser.close()


run()
print("\n%d checks, %d FAIL" % (TOTAL[0], len(fails)))
sys.exit(1 if fails else 0)
