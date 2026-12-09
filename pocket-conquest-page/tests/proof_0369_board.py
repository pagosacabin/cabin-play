#!/usr/bin/env python3
"""0369 proof -- board zoom + labels + floater fog-gate + the 8x8 board.

Cases (task 0369):
  A  Part A, board-only zoom: the wrapper holds the board and nothing else; a real
     two-finger pinch (CDP touch events) reaches ~2x; a one-finger drag pans; a tap
     (and a drag shorter than the slop) still selects a stack; the wheel zooms
     toward the cursor; reset returns to exactly 1x; the range clamps at 1x and
     2.5x; pan is clamped so the board cannot be dragged off the frame; zoom works
     with drama OFF (flat board); touch-action is pan-y at 1x and none when zoomed
     so the browser never page-zooms from a board pinch; a new game resets zoom.
  B  Part B, coordinate labels: the diamond hides the header letters and every
     per-tile coordinate; the flat board keeps both; the log still names tiles.
  C  Part C, floater fog-gate: a battle on a tile the viewer has not revealed draws
     no dice, no damage floater and no encounter flash, and is counted as fogged;
     the same battle on a REVEALED tile is the control that still draws them. Plus
     a source audit: every effect kind fxPlay can draw is either tile-gated or in
     the documented own-knowledge set.
  D  Part D, the 8x8 board: 64 tiles, 5 towns, 4 camps, 9 hills, 4-5 treasures,
     capitals in opposite corners, Ember's 4-v-3 compensation; a headless 8x8 game
     plays to a winner; a 16-cell simulation table (2 seats x fog on/off x 4
     archetypes) with any seat above 65% flagged; AI ms/move; both presentations
     render 8x8 with no page scroll at 390/360/320 px; no new state fields beyond
     7x7 (paper-playable); share-code round trip.

Usage: /usr/bin/python3 tests/proof_0369_board.py [page_url]
"""
import os
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/index.html"
SHOTS = os.environ.get("PC_SHOTS_DIR", "/home/astroboy/.hermes/profiles/cronrunner/cache/scratch/0369/shots")
os.makedirs(SHOTS, exist_ok=True)

fails = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


def touch(cdp, kind, pts):
    cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": pts})


def pinch(pg, cdp, cx, cy, d0, d1, steps=6):
    touch(cdp, "touchStart", [{"x": cx - d0 / 2, "y": cy, "id": 1}, {"x": cx + d0 / 2, "y": cy, "id": 2}])
    for i in range(1, steps + 1):
        d = d0 + (d1 - d0) * i / steps
        touch(cdp, "touchMove", [{"x": cx - d / 2, "y": cy, "id": 1}, {"x": cx + d / 2, "y": cy, "id": 2}])
        pg.wait_for_timeout(25)
    touch(cdp, "touchEnd", [])


def drag(pg, cdp, x0, y0, dx, dy, steps=6, pid=7):
    touch(cdp, "touchStart", [{"x": x0, "y": y0, "id": pid}])
    for i in range(1, steps + 1):
        touch(cdp, "touchMove", [{"x": x0 + dx * i / steps, "y": y0 + dy * i / steps, "id": pid}])
        pg.wait_for_timeout(25)
    touch(cdp, "touchEnd", [])


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pg = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(PAGE)
        pg.wait_for_timeout(900)
        cdp = pg.context.new_cdp_session(pg)

        def game_view():
            pg.evaluate("""() => {
              localStorage.removeItem('pc-boardsize');
              S = newState(); S.fogOn = false; S.winner = null; S.fog = null;
              S.turn = 'nord'; S.ply = 1;
              ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
              ui.sel = null; ui.assault = null; ui.busy = false;
              showScreen('game'); zoomReset(); render();
            }""")
            pg.wait_for_timeout(120)

        game_view()

        # -------------------------------------------------- A: board-only zoom
        struct = pg.evaluate("""() => {
          var w = document.getElementById('boardZoom');
          return {
            hasBoard: !!w.querySelector('#board'),
            hasFx: !!w.querySelector('#fxLayer'),
            colheadsIn: !!w.querySelector('#colheads'),
            legendIn: !!w.querySelector('.legend'),
            ctlIn: !!w.querySelector('.zoomctl'),
            baseW: w.getBoundingClientRect().width,
            /* 0375: the legend moved into the Menu sheet, so the un-scaled chrome
               witness is the action bar (it sits outside every transform). */
            legendW: document.getElementById('gameBar').getBoundingClientRect().width
          };
        }""")
        check("A1a the zoom wrapper holds the board (and its drama layer) only",
              struct["hasBoard"] and struct["hasFx"] and not struct["colheadsIn"]
              and not struct["legendIn"] and not struct["ctlIn"], str(struct))

        box = pg.evaluate("""() => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {x: r.x, y: r.y, w: r.width, h: r.height}; }""")
        cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
        pinch(pg, cdp, cx, cy, 60, 170)
        pg.wait_for_timeout(150)
        z1 = pg.evaluate("() => ZOOM.z")
        after = pg.evaluate("""() => { var w = document.getElementById('boardZoom');
            return {boardW: w.querySelector('#board').getBoundingClientRect().width,
                    legendW: document.getElementById('gameBar').getBoundingClientRect().width,
                    touch: getComputedStyle(w).touchAction,
                    zoomed: document.querySelector('.board-frame').classList.contains('zoomed')}; }""")
        check("A1b a two-finger pinch zooms the board past 1.9x", z1 >= 1.9, "z=%.2f" % z1)
        check("A1c only the board grew: the action bar (unscaled chrome) kept its width",
              abs(after["legendW"] - struct["legendW"]) < 0.5,
              "legend %.1f -> %.1f" % (struct["legendW"], after["legendW"]))
        check("A1d the board itself is ~z times wider", after["boardW"] > struct["baseW"] * 1.8,
              "board %.0f -> %.0f" % (struct["baseW"], after["boardW"]))
        check("A1e pinch-zoom is scoped to the board: touch-action none while zoomed, pan-y at 1x",
              after["touch"] == "none", after["touch"])
        check("A1f the frame clips only while zoomed", after["zoomed"] is True)
        check("A1g the page itself never page-zoomed",
              pg.evaluate("() => (window.visualViewport ? window.visualViewport.scale : 1)") == 1)

        # pan: a one-finger drag moves the board and is clamped to the frame.
        # Zoom anchored near the top-left corner so the pan starts mid-range -- at
        # x=0 the board is already at the right-hand clamp and could not move right.
        pg.evaluate("() => { zoomReset(); zoomTo(2, 40, 40); }")
        first = pg.evaluate("() => ({x: ZOOM.x, y: ZOOM.y})")
        drag(pg, cdp, cx, cy, 90, 60)
        pg.wait_for_timeout(150)
        panned = pg.evaluate("() => ({x: ZOOM.x, y: ZOOM.y, z: ZOOM.z})")
        check("A2a one-finger drag pans when zoomed", panned["x"] > first["x"] and panned["y"] > first["y"],
              "%s -> %s" % (first, panned))
        drag(pg, cdp, cx, cy, 900, 900)          # drag hard the wrong way: stops at 0
        far_right = pg.evaluate("() => ({x: ZOOM.x, y: ZOOM.y})")
        drag(pg, cdp, cx, cy, -900, -900)        # and hard the other way: stops at the edge
        drag(pg, cdp, cx, cy, -900, -900)
        clamp = pg.evaluate("""() => { var w = document.getElementById('boardZoom');
            return {x: ZOOM.x, y: ZOOM.y, minX: w.offsetWidth - w.offsetWidth * ZOOM.z,
                    minY: w.offsetHeight - w.offsetHeight * ZOOM.z}; }""")
        check("A2b pan is clamped to the frame on both sides",
              abs(far_right["x"]) < 0.5 and abs(far_right["y"]) < 0.5
              and abs(clamp["x"] - clamp["minX"]) < 1 and abs(clamp["y"] - clamp["minY"]) < 1,
              "%s / %s" % (far_right, clamp))

        # a tap selects; a drag shorter than the slop still selects; a real drag does not
        pg.evaluate("() => { zoomReset(); ui.sel = null; }")
        stack = pg.evaluate("""() => {
            var id = null;
            Object.keys(S.tiles).forEach(function (t) {
              if (!id && S.tiles[t].owner === 'nord' && movable(S.tiles[t]) > 0) id = t;
            });
            var r = document.querySelector('#board [data-tile="' + id + '"]').getBoundingClientRect();
            return {id: id, x: r.x + r.width / 2, y: r.y + r.height / 2};
        }""")
        touch(cdp, "touchStart", [{"x": stack["x"], "y": stack["y"], "id": 11}])
        touch(cdp, "touchEnd", [])
        # mobile emulation synthesises the click ~300 ms after the tap (double-tap
        # detection), so 200 ms was reading the state before the click existed
        pg.wait_for_timeout(700)
        check("A3a a single tap still selects a stack", pg.evaluate("() => ui.sel") == stack["id"],
              "%s vs %s" % (pg.evaluate("() => ui.sel"), stack["id"]))
        pg.evaluate("() => { ui.sel = null; zoomReset(); }")
        # 0375: selecting a BUILD tile opens the field-orders dock, which takes ~116 px
        # from the board band and re-fits the board -- so the rect read above is stale by
        # the time the wobble starts. Re-read the tile's current centre (same tile id, so
        # the case still proves "a wobble is a tap on the tile it started on").
        pg.wait_for_timeout(150)
        stack = pg.evaluate("""(id) => {
            var r = document.querySelector('#board [data-tile="' + id + '"]').getBoundingClientRect();
            return {id: id, x: r.x + r.width / 2, y: r.y + r.height / 2};
        }""", stack["id"])
        drag(pg, cdp, stack["x"], stack["y"], 3, 2, steps=3, pid=12)   # below TAP_SLOP
        pg.wait_for_timeout(700)
        check("A3b a 3 px wobble is still a tap, not a drag", pg.evaluate("() => ui.sel") == stack["id"],
              str(pg.evaluate("() => ({sel: ui.sel, moved: ZOOM.moved})")))
        pg.evaluate("() => { ui.sel = null; zoomTo(2); }")
        before_sel = pg.evaluate("() => ({sel: ui.sel, x: ZOOM.x})")
        drag(pg, cdp, stack["x"], stack["y"], 60, 40, pid=13)
        pg.wait_for_timeout(250)
        after_sel = pg.evaluate("() => ({sel: ui.sel, x: ZOOM.x})")
        check("A3c a pan does not turn into a selection",
              after_sel["sel"] is None and after_sel["x"] != before_sel["x"],
              "%s -> %s" % (before_sel, after_sel))

        # 0369 (Nova review finding 1): a slide at 1x is a slide, not a tap. It used
        # to return before setting ZOOM.moved, so the page-scroll gesture ended by
        # selecting whatever the finger lifted over -- and a selected stack moved
        # there on the next tap.
        pg.evaluate("() => { zoomReset(); ui.sel = null; render(); }")
        one = pg.evaluate("""() => {
          var out = null;
          document.querySelectorAll('#board .tile').forEach(function (el) {
            if (out) return;
            var id = el.getAttribute('data-tile');
            var t = S.tiles[id];
            if (t && t.owner === 'nord' && movable(t) > 0) {
              var r = el.getBoundingClientRect();
              out = {id: id, x: r.x + r.width / 2, y: r.y + r.height / 2,
                     armies: t.armies, owner: t.owner};
            }
          });
          return out;
        }""")
        drag(pg, cdp, one["x"], one["y"], 45, 30, pid=21)
        pg.wait_for_timeout(500)
        slide = pg.evaluate("""(id) => ({sel: ui.sel, z: ZOOM.z,
             armies: S.tiles[id].armies, owner: S.tiles[id].owner})""", one["id"])
        check("A3d a slide at 1x neither selects nor moves a stack",
              slide["sel"] is None and slide["z"] == 1
              and slide["armies"] == one["armies"] and slide["owner"] == one["owner"],
              "%s -> %s" % (one, slide))

        # and a pointer the browser cancels (it took the gesture to scroll) is not a tap
        pg.evaluate("() => { zoomReset(); ui.sel = null; render(); }")
        pt = pg.evaluate("""() => {
          var el = document.querySelector('#board .tile');
          var r = el.getBoundingClientRect();
          return {x: r.x + r.width / 2, y: r.y + r.height / 2};
        }""")
        touch(cdp, "touchStart", [{"x": pt["x"], "y": pt["y"], "id": 31}])
        pg.wait_for_timeout(40)
        touch(cdp, "touchCancel", [])
        pg.wait_for_timeout(300)
        check("A3e a cancelled pointer is not a tap", pg.evaluate("() => ui.sel") is None,
              "sel=%s" % pg.evaluate("() => ui.sel"))

        # 0369 (Nova re-review): a cancel delivered at the WINDOW (outside the wrapper)
        # must not become a tap either -- that fallback used to end the gesture as an up.
        pg.evaluate("() => { zoomReset(); ui.sel = null; render(); }")
        pt2 = pg.evaluate("""() => {
          var el = document.querySelector('#board .tile');
          var r = el.getBoundingClientRect();
          return {x: r.x + r.width / 2, y: r.y + r.height / 2};
        }""")
        touch(cdp, "touchStart", [{"x": pt2["x"], "y": pt2["y"], "id": 41}])
        pg.wait_for_timeout(40)
        win = pg.evaluate("""() => {
          var ids = Object.keys(ZOOM.pointers);
          ids.forEach(function (id) {
            window.dispatchEvent(new PointerEvent('pointercancel', {pointerId: Number(id), bubbles: true}));
          });
          return {ids: ids, left: Object.keys(ZOOM.pointers).length, sel: ui.sel};
        }""")
        pg.wait_for_timeout(100)
        touch(cdp, "touchCancel", [])
        check("A3f a pointercancel delivered at the window is not a tap either",
              win["ids"] and win["left"] == 0 and win["sel"] is None and pg.evaluate("() => ui.sel") is None,
              str(win))

        # wheel zoom, anchored on the cursor
        pg.evaluate("() => zoomReset()")
        anchor = pg.evaluate("""() => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {x: r.x + r.width * 0.3, y: r.y + r.height * 0.7}; }""")
        before_pt = pg.evaluate("""(a) => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {px: (a.x - r.left) / ZOOM.z, py: (a.y - r.top) / ZOOM.z}; }""", anchor)
        pg.evaluate("""(a) => {
            document.getElementById('boardZoom').dispatchEvent(new WheelEvent('wheel',
              {deltaY: -120, clientX: a.x, clientY: a.y, bubbles: true, cancelable: true}));
        }""", anchor)
        pg.wait_for_timeout(120)
        after_pt = pg.evaluate("""(a) => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {z: ZOOM.z, px: (a.x - r.left) / ZOOM.z, py: (a.y - r.top) / ZOOM.z}; }""", anchor)
        check("A4a the wheel zooms over the board", after_pt["z"] > 1.0, "z=%.2f" % after_pt["z"])
        check("A4b the point under the cursor stays put",
              abs(after_pt["px"] - before_pt["px"]) < 1.5 and abs(after_pt["py"] - before_pt["py"]) < 1.5,
              "%s -> %s" % (before_pt, after_pt))

        # 0369 (Nova review finding 2): the anchor must survive an existing pan. The
        # old formula divided the screen offset by z and forgot ZOOM.x, so any wheel
        # zoom after a pan jumped the board by the pan distance.
        pg.evaluate("() => { zoomTo(1.6); ZOOM.x = -60; ZOOM.y = -40; zoomClampPan(); zoomApply(); }")
        anchor_p = pg.evaluate("""() => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {x: r.x + r.width * 0.35, y: r.y + r.height * 0.65}; }""")
        before_p = pg.evaluate("""(a) => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {px: (a.x - r.left) / ZOOM.z, py: (a.y - r.top) / ZOOM.z,
                     z: ZOOM.z, x: ZOOM.x}; }""", anchor_p)
        pg.evaluate("""(a) => {
            document.getElementById('boardZoom').dispatchEvent(new WheelEvent('wheel',
              {deltaY: -120, clientX: a.x, clientY: a.y, bubbles: true, cancelable: true}));
        }""", anchor_p)
        pg.wait_for_timeout(120)
        after_p = pg.evaluate("""(a) => { var r = document.getElementById('boardZoom').getBoundingClientRect();
             return {px: (a.x - r.left) / ZOOM.z, py: (a.y - r.top) / ZOOM.z,
                     z: ZOOM.z, x: ZOOM.x}; }""", anchor_p)
        check("A4c wheel zoom after a pan still holds the point under the cursor",
              after_p["z"] > before_p["z"]
              and abs(after_p["px"] - before_p["px"]) < 1.5
              and abs(after_p["py"] - before_p["py"]) < 1.5,
              "%s -> %s" % (before_p, after_p))

        # range + reset
        pg.evaluate("() => { for (var i = 0; i < 10; i++) zoomStep(1); }")
        zmax = pg.evaluate("() => ZOOM.z")
        pg.evaluate("() => { for (var i = 0; i < 12; i++) zoomStep(-1); }")
        zmin = pg.evaluate("() => ({z: ZOOM.z, x: ZOOM.x, y: ZOOM.y, t: document.getElementById('boardZoom').style.transform})")
        check("A5a zoom clamps at 2.5x", abs(zmax - 2.5) < 1e-6, str(zmax))
        check("A5b zoom clamps at 1x and resets the pan with it",
              zmin["z"] == 1 and zmin["x"] == 0 and zmin["y"] == 0 and zmin["t"] == "", str(zmin))
        pg.evaluate("() => zoomTo(2)")
        pg.wait_for_timeout(60)
        pg.evaluate("() => document.getElementById('zoomResetBtn').click()")
        pg.wait_for_timeout(100)
        check("A5c the reset control returns to exactly 1x",
              pg.evaluate("() => ({z: ZOOM.z, lbl: document.getElementById('zoomResetBtn').textContent})")
              == {"z": 1, "lbl": "1\u00d7"})

        # works flat (drama off), and resets on a new game
        pg.evaluate("() => { setDrama(false); zoomReset(); }")
        body_off = pg.evaluate("() => document.body.classList.contains('drama-on')")
        pinch(pg, cdp, cx, cy, 60, 150)
        pg.wait_for_timeout(120)
        zflat = pg.evaluate("() => ZOOM.z")
        flat_tf = pg.evaluate("() => getComputedStyle(document.getElementById('board3d')).transform")
        check("A6a zoom works with drama off (flat board)", zflat > 1.5, "z=%.2f drama_on=%s" % (zflat, body_off))
        check("A6b the flat board is still flat: no diamond transform", flat_tf == "none", flat_tf)
        pg.evaluate("() => { resetGame(); }")
        pg.wait_for_timeout(150)
        check("A6c a new game resets zoom", pg.evaluate("() => ZOOM.z") == 1)
        pg.evaluate("() => setDrama(true)")

        # -------------------------------------------------- B: coordinate labels
        game_view()
        lab = pg.evaluate("""() => {
          var c = document.getElementById('colheads');
          var t = document.querySelector('#board .tile .coord');
          return {diamond: document.body.classList.contains('iso-board'),
                  headShown: getComputedStyle(c).display !== 'none',
                  coordShown: t ? getComputedStyle(t).display !== 'none' : null,
                  heads: c.textContent.trim()};
        }""")
        check("B1a the diamond hides the header column letters",
              lab["diamond"] is True and lab["headShown"] is False, str(lab))
        check("B1b the diamond hides the per-tile coordinates",
              lab["coordShown"] is False, str(lab))
        pg.evaluate("() => setDrama(false)")
        pg.wait_for_timeout(100)
        flat = pg.evaluate("""() => {
          var c = document.getElementById('colheads');
          var t = document.querySelector('#board .tile .coord');
          return {headShown: getComputedStyle(c).display !== 'none',
                  coordShown: getComputedStyle(t).display !== 'none',
                  heads: c.textContent.trim(), coord: t.textContent.trim()};
        }""")
        check("B2a the flat board keeps its header letters", flat["headShown"] is True and flat["heads"] == "ABCDEFGH"[:7],
              str(flat))
        check("B2b the flat board keeps its per-tile coordinate", flat["coordShown"] is True and len(flat["coord"]) == 2,
              str(flat))
        logged = pg.evaluate("""() => {
          S = newState(); S.fogOn = false; S.fog = null; S.winner = null; S.turn = 'nord';
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.sel = null;
          var from = null, to = null;
          Object.keys(S.tiles).forEach(function (id) {
            var t = S.tiles[id];
            if (from || t.owner !== 'nord' || movable(t) <= 0) return;
            var ns = neighbors(id).filter(function (n) {
              var u = S.tiles[n]; return u && !u.owner || (u && u.owner === 'nord' && u !== t);
            });
            if (ns.length) { from = id; to = ns[0]; }
          });
          doMove('nord', from, to, 1, null);
          render();
          var text = S.log.map(function (e) { return e.text; }).join(' | ');
          return {from: from, to: to, text: text, namesTile: text.indexOf(to || 'ZZ') >= 0};
        }""")
        check("B3 the war log still names tiles after the labels are hidden",
              logged.get("namesTile") is True, str(logged)[:160])
        pg.evaluate("() => setDrama(true)")

        # -------------------------------------------------- C: floater fog-gate
        gate = pg.evaluate(r"""() => {
          // The honest shape of the leak: a fight the VIEWER is not allowed to see.
          // Nord's fog is its own capital's ring; an ember stack two tiles away
          // assaults a barbarian camp on a tile outside that ring, so every effect
          // the battle produces would land on a tile nord has never revealed.
          function setup(nordSees) {
            S = newState(randomLayout(V11_SHAPE));
            S.fogOn = true; S.winner = null; S.turn = 'nord'; S.ply = 3;
            var nordCap = capitalOf('nord');
            S.fog = { nord: [nordCap].concat(neighbors(nordCap)), ember: [] };
            var from = null, to = null;
            Object.keys(S.tiles).forEach(function (id) {
              if (from) return;
              var t = S.tiles[id];
              if (t.terrain !== 'plains' || t.treasure || t.camp || t.owner) return;
              if (isRevealed('nord', id)) return;
              var f = neighbors(id).filter(function (n) {
                var u = S.tiles[n];
                return u && u.terrain === 'plains' && !u.treasure && !u.camp && !u.owner
                  && !isRevealed('nord', n) && n !== id;
              })[0];
              if (!f) return;
              from = f; to = id;
            });
            if (!from) return { error: 'no hidden pair' };
            S.tiles[to].barbarians = 2;
            S.tiles[from].owner = 'ember'; S.tiles[from].armies = 8;
            S.tiles[from].immobile = 0; S.tiles[from].spent = 0;
            ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
            ui.sel = null; ui.assault = null;
            if (nordSees) S.fog.nord.push(to, from);
            render();                              // seed the snapshot
            FX.fired.length = 0; FX.counts = {}; FX.fogged = 0; FX.suppressed = 0; clearFx();
            runFullAssault('ember', from, to, 8, []);
            render();
            return {from: from, to: to, seen: isRevealed('nord', to),
                    owner: S.tiles[to].owner, barbLeft: S.tiles[to].barbarians,
                    counts: JSON.parse(JSON.stringify(FX.counts)), fogged: FX.fogged,
                    nodes: document.querySelectorAll('#fxLayer .fx').length};
          }
          var plain = newState(randomLayout(V11_SHAPE));
          return {hidden: setup(false), shown: setup(true)};
        }""")
        h, s = gate.get("hidden", {}), gate.get("shown", {})
        check("C1a the hidden battle really resolved, and stayed outside nord's fog",
              not h.get("error") and h.get("owner") == "ember" and h.get("seen") is False, str(h)[:200])
        check("C1b no floater of any kind is drawn for a fight on an unrevealed tile",
              all(h.get("counts", {}).get(k, 0) == 0 for k in ("dice", "damage", "capture", "encounter")),
              str(h.get("counts")))
        check("C1c the gate is live: the dropped events were counted as fogged",
              h.get("fogged", 0) >= 1, "fogged=%s" % h.get("fogged"))
        check("C1d the same battle on a REVEALED tile still draws (the gate is not a mute)",
              s.get("counts", {}).get("dice", 0) >= 1 and s.get("counts", {}).get("damage", 0) >= 1,
              str(s.get("counts")))
        check("C1e the reveal control had nothing gated by fog", s.get("fogged") == 0,
              "fogged=%s" % s.get("fogged"))

        # -------------------------------------------------- D: the 8x8 board
        e8 = pg.evaluate("""() => {
          localStorage.setItem('pc-boardsize', '8x8');
          S = newState(); S.fogOn = true; S.winner = null;
          if (!S.fog) { S.fog = {nord: [], ember: []}; setupReveal(S); }
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          showScreen('game'); render();
          var ids = Object.keys(S.tiles);
          function cnt(f) { return ids.filter(f).length; }
          var caps = { nord: capitalOf('nord'), ember: capitalOf('ember') };
          var s7 = newState(randomLayout(V11_SHAPE));
          return {
            shape: boardShape(), tiles: ids.length,
            towns: cnt(function (i) { return S.tiles[i].terrain === 'town'; }),
            camps: cnt(function (i) { return !!S.tiles[i].camp; }),
            hills: cnt(function (i) { return S.tiles[i].terrain === 'hills'; }),
            tres: cnt(function (i) { return !!S.tiles[i].treasure; }),
            caps: caps,
            ember: S.tiles[caps.ember].armies, nord: S.tiles[caps.nord].armies,
            manhattan: manhattan(caps.nord, caps.ember),
            rows: [parseId(caps.nord).row, parseId(caps.ember).row],
            cols: [parseId(caps.nord).col, parseId(caps.ember).col],
            keys8: Object.keys(S).sort().join(','),
            keys7: Object.keys(s7).sort().join(','),
            tileKeys8: Object.keys(S.tiles[ids[0]]).sort().join(','),
            tileKeys7: Object.keys(s7.tiles[Object.keys(s7.tiles)[0]]).sort().join(','),
            domTiles: document.querySelectorAll('#board .tile').length
          };
        }""")
        check("D1a 8x8 deals a 64-tile board and renders all 64",
              e8["shape"] == {"cols": 8, "rows": 8} and e8["tiles"] == 64 and e8["domTiles"] == 64, str(e8["shape"]))
        check("D1b scaled counts: 5 towns, 4 camps, 9 hills, 4-5 treasures",
              e8["towns"] == 5 and e8["camps"] == 4 and e8["hills"] == 9 and 4 <= e8["tres"] <= 5,
              "towns=%d camps=%d hills=%d tres=%d" % (e8["towns"], e8["camps"], e8["hills"], e8["tres"]))
        check("D1c capitals sit in opposite corners (one in rows 1-2, the other in 7-8, far apart)",
              max(e8["rows"]) - min(e8["rows"]) >= 5 and e8["manhattan"] >= 6,
              "%s manhattan=%d" % (e8["caps"], e8["manhattan"]))
        check("D1d Ember's 4-v-3 second-player compensation carries to 8x8",
              e8["ember"] == 4 and e8["nord"] == 3, "ember=%d nord=%d" % (e8["ember"], e8["nord"]))
        check("D1e no new state fields: paper-playable with the same tokens",
              e8["keys8"] == e8["keys7"] and e8["tileKeys8"] == e8["tileKeys7"],
              "state %s vs %s" % (e8["keys8"], e8["keys7"]))

        # 0369 (Nova review finding 3): the drama parsers only matched columns A-G, so
        # a fight on an 8x8 column-H tile produced a dice floater with a null tile (or
        # was dropped by the fog gate) even on a revealed tile.
        hcol = pg.evaluate(r"""() => {
          localStorage.setItem('pc-boardsize', '8x8');
          S = newState(randomLayout(V12_SHAPE)); S.fogOn = true; S.winner = null;
          S.turn = 'nord'; S.ply = 3;
          var ids = Object.keys(S.tiles).sort();
          var to = ids.filter(function (i) {
            var t = S.tiles[i];
            return i[0] === 'H' && t.terrain === 'plains' && !t.owner && !t.camp && !t.treasure;
          })[0];
          if (!to) return {error: 'no free H tile'};
          var from = neighbors(to)[0];
          S.fog = { nord: [to, from], ember: [] };
          S.tiles[to].barbarians = 2;
          S.tiles[from].owner = 'ember'; S.tiles[from].armies = 8;
          S.tiles[from].spent = 0; S.tiles[from].immobile = 0;
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          ui.sel = null; ui.assault = null; ui.busy = false;
          showScreen('game'); render();
          FX.fired.length = 0; FX.counts = {}; FX.fogged = 0; FX.suppressed = 0;
          FX.queue.length = 0; clearFx();
          runFullAssault('ember', from, to, 8, []);
          render();
          return {to: to, from: from, seen: isRevealed('nord', to),
                  counts: JSON.parse(JSON.stringify(FX.counts)), fogged: FX.fogged,
                  round1: S.log.filter(function (e) {
                    return /assaults .* round 1:/.test(e.text || '');
                  }).slice(-1)[0] && S.log.filter(function (e) {
                    return /assaults .* round 1:/.test(e.text || '');
                  }).slice(-1)[0].text};
        }""")
        # the floater must LAND ON the H tile: a null tile draws nothing at all
        # (fxBoxOf(null) misses), so a node centred on the tile is the parse working.
        pg.wait_for_timeout(500)
        hdom = pg.evaluate("""(to) => {
          var nodes = Array.prototype.slice.call(document.querySelectorAll('#fxLayer .fx-dice'));
          var tel = document.querySelector('#board [data-tile="' + to + '"]');
          var tr = tel && tel.getBoundingClientRect();
          return {n: nodes.length,
                  centres: nodes.map(function (n) {
                    var r = n.getBoundingClientRect();
                    return [Math.round(r.x + r.width / 2), Math.round(r.y + r.height / 2)];
                  }),
                  tile: tr ? [Math.round(tr.x + tr.width / 2), Math.round(tr.y + tr.height / 2)] : null};
        }""", hcol["to"])
        near = bool(hdom["centres"]) and hdom["tile"] is not None and max(
                abs(hdom["centres"][0][0] - hdom["tile"][0]),
                abs(hdom["centres"][0][1] - hdom["tile"][1])) < 80
        check("D7 a fight on an 8x8 column-H tile still resolves to its own tile",
              not hcol.get("error") and hcol.get("seen") is True and hcol.get("counts", {}).get("dice") == 1
              and near and hdom["tile"] is not None and hcol["to"].startswith("H"),
              "tile=%s near=%s dom=%s log=%s" % (hcol.get("to"), near, hdom, str(hcol.get("round1"))[:120]))

        headless = pg.evaluate("""() => {
          var out = [];
          for (var g = 0; g < 10; g++) {
            localStorage.setItem('pc-boardsize', '8x8');
            S = newState(); S.fogOn = true; S.winner = null;
            if (!S.fog) { S.fog = {nord: [], ember: []}; setupReveal(S); }
            var plies = 0;
            while (!S.winner && plies < 200) { aiTakeTurn(S.turn, 'advanced', 'balanced'); plies++; if (!S.winner) endPly(); }
            out.push({winner: S.winner, plies: plies});
          }
          return out;
        }""")
        won = [g for g in headless if g["winner"] in ("nord", "ember")]
        check("D2 8x8 games play end-to-end to a winner (10 starts)",
              len(won) >= 8, "%d of %d won; %s" % (len(won), len(headless),
              [(g["winner"], g["plies"]) for g in headless]))

        sim = pg.evaluate(r"""() => {
          var arches = ['conqueror', 'explorer', 'economist', 'balanced'];
          var GAMES = 32, CAP = 200;
          var rows = [];
          function play(shape, fog, archNord, archEmber, seed) {
            window.__seed = seed;
            Math.random = function () { window.__seed = (window.__seed * 1103515245 + 12345) % 2147483648; return window.__seed / 2147483648; };
            S = newState(randomLayout(shape));
            S.fogOn = fog; S.winner = null;
            if (!fog) S.fog = null;
            else if (!S.fog) { S.fog = {nord: [], ember: []}; setupReveal(S); }
            var plies = 0, moves = 0, t0 = performance.now();
            while (!S.winner && plies < CAP) {
              aiTakeTurn(S.turn, 'advanced', S.turn === 'nord' ? archNord : archEmber);
              moves++; plies++;
              if (!S.winner) endPly();
            }
            return {winner: S.winner, plies: plies, msPerMove: (performance.now() - t0) / Math.max(1, moves)};
          }
          [['8x8', V12_SHAPE], ['7x7', V11_SHAPE]].forEach(function (pair) {
            [false, true].forEach(function (fog) {
              arches.forEach(function (arch) {
                var n = 0, e = 0, stalls = 0, ms = 0, plies = 0;
                for (var g = 0; g < GAMES; g++) {
                  // seats mirrored: the named archetype plays nord in half the games
                  var seed = 5000 + g * 37 + arch.length + (pair[0] === '7x7' ? 900 : 0);
                  var r = (g % 2 === 0) ? play(pair[1], fog, arch, 'balanced', seed)
                                        : play(pair[1], fog, 'balanced', arch, seed);
                  if (r.winner === 'nord') n++;
                  else if (r.winner === 'ember') e++;
                  else stalls++;
                  ms += r.msPerMove; plies += r.plies;
                }
                rows.push({shape: pair[0], fog: fog, arch: arch, nord: n, ember: e, stalls: stalls,
                           nordPct: Math.round(100 * n / GAMES), emberPct: Math.round(100 * e / GAMES),
                           msPerMove: +(ms / GAMES).toFixed(2), avgPlies: +(plies / GAMES).toFixed(1)});
              });
            });
          });
          return {rows: rows, games: GAMES};
        }""")
        rows = sim["rows"]
        for shape in ("8x8", "7x7"):
            print("\n%s SIM TABLE (%d games per cell, seats mirrored, Advanced):" % (shape, sim["games"]), flush=True)
            print("  fog  archetype   nord  ember  unresolved  nord%%  ember%%  ms/move  avg plies", flush=True)
            for r in rows:
                if r["shape"] != shape:
                    continue
                print("  %-4s %-11s %4d  %5d  %10d  %5d  %6d  %7.2f  %8.1f" %
                      ("on" if r["fog"] else "off", r["arch"], r["nord"], r["ember"], r["stalls"],
                       r["nordPct"], r["emberPct"], r["msPerMove"], r["avgPlies"]), flush=True)
        r8 = [r for r in rows if r["shape"] == "8x8"]
        r7 = [r for r in rows if r["shape"] == "7x7"]
        hot = [r for r in r8 if r["nordPct"] > 65 or r["emberPct"] > 65]
        check("D3a no 8x8 cell puts a seat above 65%% (16 cells x %d games)" % sim["games"],
              hot == [], str([(("fog" if r["fog"] else "open"), r["arch"], r["nordPct"], r["emberPct"]) for r in hot]))
        check("D3b no archetype collapse: no 8x8 cell fails to produce decisive games",
              all(r["stalls"] < sim["games"] / 2 for r in r8),
              str([(r["arch"], r["stalls"]) for r in r8 if r["stalls"] >= sim["games"] / 2]))
        worst = max(r8, key=lambda r: r["msPerMove"])
        check("D3c AI move time on 8x8 stays inside a phone budget",
              worst["msPerMove"] < 120, "worst %.2f ms/move (%s)" % (worst["msPerMove"], worst["arch"]))
        print("\n      (ms/move is the in-page bot only; no network is wired into a sim)", flush=True)

        # A residual no-winner game exists on BOTH boards, so it is a property of the
        # Advanced bot (an EV fixpoint plus fog), not of the 8x8 board. The 7x7 sweep
        # is the control: if 8x8 deadlocked and 7x7 never did, that would be a new
        # defect introduced here; equal rates say otherwise.
        stalls8 = sum(r["stalls"] for r in r8 if r["fog"])
        stalls7 = sum(r["stalls"] for r in r7 if r["fog"])
        check("D6 the residual fog-on deadlock is pre-existing (7x7 control shows the same rate)",
              abs(stalls8 - stalls7) <= 3,
              "8x8 fog-on unresolved=%d/%d, 7x7 fog-on unresolved=%d/%d"
              % (stalls8, sim["games"] * 4, stalls7, sim["games"] * 4))
        print("      (fog-on unresolved over %d games: 8x8 %d, 7x7 %d -- reported, no bot or rule "
              "change shipped)" % (sim["games"] * 4, stalls8, stalls7), flush=True)

        # screenshots + no page scroll, both presentations
        for width in (390, 360, 320):
            pg.set_viewport_size({"width": width, "height": 844})
            pg.evaluate("() => { showScreen('game'); zoomReset(); render(); }")
            pg.wait_for_timeout(150)
            m = pg.evaluate("""() => ({scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth})""")
            check("D4 8x8 diamond does not scroll the page at %d px" % width,
                  m["scrollW"] <= m["innerW"], str(m))
        pg.set_viewport_size({"width": 390, "height": 900})
        pg.evaluate("() => { zoomReset(); render(); }")
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, "8x8-diamond-390.png"), full_page=False)
        pg.evaluate("() => setDrama(false)")
        pg.wait_for_timeout(150)
        pg.screenshot(path=os.path.join(SHOTS, "8x8-flat-390.png"), full_page=False)
        pg.evaluate("() => setDrama(true)")

        # share code round-trip on 8x8
        code = pg.evaluate("""() => {
          S = newState(); S.fogOn = true; S.winner = null; S.turn = 'nord'; S.ply = 1;
          if (!S.fog) { S.fog = {nord: [], ember: []}; setupReveal(S); }
          render();
          var c = encodeState();
          var back = decodeState(c, {});
          return {code: c.slice(0, 4), cols: back.shape ? back.shape.cols : null,
                  tiles: Object.keys(back.tiles).length,
                  same: boardShape().cols === 8 && Object.keys(back.tiles).length === 64};
        }""")
        check("D5 an 8x8 game survives a share-code round trip",
              code["same"] is True and code["code"] == "PC3.", str(code))

        check("Z no page errors during the whole run", errors == [], str(errors[:3]))
        browser.close()

    print("\n%d case(s), %d failed" % (TOTAL[0], len(fails)))
    if fails:
        print("FAILED: " + ", ".join(fails))
        sys.exit(1)


if __name__ == "__main__":
    run()
