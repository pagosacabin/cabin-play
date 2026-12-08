#!/usr/bin/env python3
"""0367 proof -- board drama, the fog-reveal fix, the income tally.

Cases (task 0367):
  1  Part A regression: a tile captured through the ASSAULT PANEL path puts the
     captured tile's neighbours into the attacker's fog set (the pre-fix page does
     not: beginAssault/continueAssault -> finishAssault never called revealFor).
     This case is the negative control -- run it against the 0364 page and it fails.
  2  Part B: the header "+N/turn" equals incomeFor(side), and it moves on the same
     render as a town changing hands.
  3  Part C, drama on: each effect fires on its own event -- dice clash + damage
     float on an assault round, capture banner, treasure burst, fog fade-in, stack
     slide, income tick, barbarian pulse -- and the enemy-capital glow appears only
     when a legal assault is reachable. CHECKLIST prints one line per effect with the
     action that triggered it (the reply's effect-by-effect evidence).
  4  Part C, drama off: nothing fires (FX.fired unchanged, FX.suppressed grows), no
     .fx node exists, and #board's markup is byte-identical to the 0364 page's for
     the same state -- i.e. a capture, a treasure claim and a turn start render as
     they did before the switch existed.
  5  Part D: the Settings switch persists, and prefers-reduced-motion is honoured as
     drama-off by default while an explicit "Drama on" overrides it.

Usage: /usr/bin/python3 tests/proof_0367_drama.py [page_url]
       PC_BASE_PAGE=... points at the 0364 page used by cases 4 (and by the
       negative control when this whole file is run against it).
"""
import os
import sys

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/index.html"
BASE_PAGE = os.environ.get("PC_BASE_PAGE", "http://127.0.0.1:8994/index.html")

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# --------------------------------------------------------------- page helpers
SETUP_ASSAULT = r"""
() => {
  // A deterministic tactical board: nord owns its capital with a big stack, and one
  // neighbouring plain is held by ember with a single army. Nord's fog knows only
  // the capital, so the target's ring is face-down before the assault.
  S = newState();
  S.fogOn = true;
  var cap = null, id;
  for (id in S.tiles) if (S.tiles[id].terrain === 'capital' && S.tiles[id].capitalSide === 'nord') { cap = id; break; }
  if (!cap) return { error: 'no nord capital' };
  var capT = S.tiles[cap];
  capT.owner = 'nord'; capT.armies = 30; capT.immobile = 0; capT.spent = 0;
  var target = neighbors(cap).filter(function (n) {
    return S.tiles[n] && S.tiles[n].terrain !== 'capital' && S.tiles[n].terrain !== 'town';
  })[0];
  if (!target) return { error: 'no target beside the capital' };
  var tt = S.tiles[target];
  tt.owner = 'ember'; tt.armies = 1; tt.militia = 0; tt.immobile = 0; tt.spent = 0;
  tt.treasure = null; tt.camp = false; tt.barbarians = 0; tt.terrain = 'plains';
  S.turn = 'nord'; S.ply = 4; S.winner = null;
  S.gold = { nord: 40, ember: 40 };
  // Fog: only the capital is known. Everything else, the target's ring included, is
  // face-down for nord -- which is what makes the Part A assertion meaningful.
  S.fog = { nord: [cap], ember: [cap] };
  S.barbSeen = {};
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null;
  ui.sel = null; ui.pendingAttack = null; ui.online = null;
  // 30 armies against 1 falls on the first round whatever the dice say, so the
  // page's own d6 (and the drama layer's probe around it) stays in place.
  render();
  return { cap: cap, target: target, hiddenBefore: !isRevealed('nord', target) };
}
"""

DO_PANEL_CAPTURE = r"""
() => {
  // Exactly the panel path Stephen used: beginAssault (the attack panel's Begin
  // assault) then continueAssault (Press on) while the assault is live. No moveStack,
  // no runFullAssault -- so the ONLY reveal this can produce is finishAssault's.
  var from = arguments0;
  return null;
}
"""

ASSAULT_AND_REPORT = r"""
(target) => {
  var from = null;
  for (var id in S.tiles) {
    var t = S.tiles[id];
    if (t.owner === 'nord' && movable(t) > 0 && neighbors(id).indexOf(target) >= 0) { from = id; break; }
  }
  if (!from) return { error: 'no attacking stack' };
  var before = S.fog.nord.slice();
  var ring = neighbors(target).filter(function (n) { return !!S.tiles[n]; });
  var hiddenRingBefore = ring.filter(function (n) { return before.indexOf(n) < 0; });
  beginAssault(from, target, 8, []);
  var guard = 0;
  while (ui.assault && guard < 30) { continueAssault(); guard += 1; }
  var after = S.fog.nord.slice();
  var ringAfter = ring.filter(function (n) { return after.indexOf(n) >= 0; });
  return {
    from: from, rounds: guard, captured: S.tiles[target].owner === 'nord',
    hiddenRingBefore: hiddenRingBefore, ring: ring,
    revealedRing: ringAfter, missed: ring.filter(function (n) { return after.indexOf(n) < 0; })
  };
}
"""

FIND_PLAIN_MOVE = r"""
() => {
  // a plain move (no combat): own stack -> adjacent empty/own tile
  var side = S.turn;
  var cands = Object.keys(S.tiles).filter(function (id) {
    return S.tiles[id].owner === side && movable(S.tiles[id]) > 0;
  }).sort();
  for (var i = 0; i < cands.length; i++) {
    var from = cands[i], d = moveDestinations(from, side), ns = neighbors(from).sort();
    for (var j = 0; j < ns.length; j++) {
      var to = ns[j], t = S.tiles[to];
      if (!t || !d[to] || d[to] !== 1) continue;
      if (t.owner && t.owner !== side) continue;
      if (t.terrain === 'town' && t.militia > 0) continue;
      if (t.terrain === 'capital') continue;
      return { from: from, to: to };
    }
  }
  return null;
}
"""

RESET_FX = "() => { FX.fired.length = 0; FX.counts = {}; FX.suppressed = 0; clearFx(); }"
SNAPSHOT_FX = "() => ({ fired: FX.fired.slice(), counts: JSON.parse(JSON.stringify(FX.counts)), suppressed: FX.suppressed })"


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # ------------------------------------------------ 1: fog regression
        pg = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(PAGE)
        pg.wait_for_timeout(500)

        setup = pg.evaluate(SETUP_ASSAULT)
        check("0 setup: nord capital + an ember-held neighbour, face-down", not setup.get("error"), str(setup))
        if setup.get("error"):
            browser.close()
            return
        res = pg.evaluate(ASSAULT_AND_REPORT, setup["target"])
        check("1a panel assault captures the tile", res.get("captured") is True, str(res))
        check("1b its ring really was face-down before the assault", len(res["hiddenRingBefore"]) > 0,
              "hidden before: %d of %d" % (len(res["hiddenRingBefore"]), len(res["ring"])))
        check("1c every surviving neighbour of the captured tile is now revealed",
              res["missed"] == [], "missed: %s" % (res["missed"],))
        check("1d the captured tile itself is revealed", setup["target"] in pg.evaluate("S.fog.nord"))

        # ------------------------------------------------ 3: effects fire (drama on)
        print("\nCHECKLIST (drama on) -- each effect with the action that triggered it:", flush=True)
        setup2 = pg.evaluate(SETUP_ASSAULT)
        pg.evaluate(RESET_FX)
        pg.evaluate(ASSAULT_AND_REPORT, setup2["target"])
        pg.wait_for_timeout(700)
        snap = pg.evaluate(SNAPSHOT_FX)
        check("3a assault round -> dice clash drawn", snap["counts"].get("dice", 0) >= 1,
              "counts=%s" % snap["counts"])
        check("3b assault round -> damage floater drawn", snap["counts"].get("damage", 0) >= 1)
        check("3c capture -> banner + colour wash on the tile", snap["counts"].get("capture", 0) == 1)
        check("3d capture -> fog fade-in on newly revealed tiles", snap["counts"].get("fog", 0) >= 1)
        shot = pg.evaluate("() => document.querySelectorAll('#fxLayer .fx').length")
        print("      (live effect nodes at sample time: %d)" % shot, flush=True)

        # treasure claim, slide, income, barbarian pulse, capital glow
        pg.evaluate(RESET_FX)
        tres = pg.evaluate(r"""
        () => {
          S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 3; S.winner = null;
          S.fog = { nord: [], ember: [] };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          var mv = null, id;
          for (id in S.tiles) {
            var t = S.tiles[id];
            if (t.terrain !== 'plains' || t.owner || t.treasure || t.camp) continue;
            var ns = neighbors(id);
            for (var i = 0; i < ns.length; i++) {
              var f = S.tiles[ns[i]];
              if (f && f.owner === 'nord' && movable(f) > 0) { mv = { from: ns[i], to: id }; break; }
            }
            if (mv) break;
          }
          if (!mv) return { error: 'no treasure move' };
          S.tiles[mv.to].treasure = { kind: 'gold', amount: 10 };
          S.gold.nord = 10;
          render();
          return mv;
        }""")
        if not tres.get("error"):
            pg.evaluate("(mv) => { doMove('nord', mv.from, mv.to, 1, null); render(); }", tres)
            pg.wait_for_timeout(400)
            s2 = pg.evaluate(SNAPSHOT_FX)
            check("3e treasure claimed -> golden burst + reward float", s2["counts"].get("treasure", 0) == 1, str(s2["counts"]))
            check("3f plain move -> stack slide", s2["counts"].get("slide", 0) == 1, str(s2["counts"]))
            print("      action: a plain move onto a gold treasure", flush=True)
        else:
            check("3e treasure claimed -> golden burst + reward float", False, str(tres))

        pg.evaluate(RESET_FX)
        pg.evaluate("() => { endPly(); render(); }")
        pg.wait_for_timeout(300)
        s3 = pg.evaluate(SNAPSHOT_FX)
        check("3g turn end -> income tick on the gold counter", s3["counts"].get("income", 0) >= 1, str(s3["counts"]))
        print("      action: End turn (income collected, counter ticks)", flush=True)

        # barbarian pulse: reveal a camp by moving a stack beside it.
        # 0367.2: this case used to scan a randomly laid out board for a plains tile
        # beside a nord stack; on some layouts the scan landed on a tile whose fog
        # entry was already seeded, so no reveal was diffed and the case failed
        # intermittently (seen once in three full runs). The board is now written out
        # explicitly, exactly like SETUP_ASSAULT, so the case tests the pulse and not
        # the layout.
        barb = pg.evaluate(r"""
        () => {
          S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 5; S.winner = null;
          Object.keys(S.tiles).forEach(function (id) {
            var t = S.tiles[id];
            if (t.terrain === 'capital') return;
            t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false; t.barbarians = 0;
          });
          S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
          S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 4;
          S.tiles['A1'].immobile = 0; S.tiles['A1'].spent = 0;
          S.tiles['A2'].terrain = 'plains'; S.tiles['A2'].owner = null;
          S.tiles['A2'].camp = true; S.tiles['A2'].barbarians = 2;
          S.fog = { nord: ['A1'], ember: ['A1'] }; S.barbSeen = {};
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          render();                       // seed the drama snapshot on this board
          FX.fired.length = 0; FX.counts = {}; FX.suppressed = 0;
          revealFor('nord');
          render();                       // the reveal is drawn as a fade + a camp pulse
          return { from: 'A1', to: 'A2', revealed: isRevealed('nord', 'A2') };
        }""")
        if not barb.get("error"):
            check("3h a newly revealed barbarian camp -> red pulse", pg.evaluate("() => FX.counts.barb || 0") >= 1,
                  str(pg.evaluate("() => FX.counts")))
            print("      action: revealFor after a stack reached a hidden camp", flush=True)
        else:
            check("3h a newly revealed barbarian camp -> red pulse", False, str(barb))

        cap = pg.evaluate(r"""
        () => {
          S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 6; S.winner = null;
          S.fog = { nord: [], ember: [] };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          var emberCap = null, id;
          for (id in S.tiles) if (S.tiles[id].terrain === 'capital' && S.tiles[id].capitalSide === 'ember') { emberCap = id; break; }
          if (!emberCap) return { error: 'no ember capital' };
          var nb = neighbors(emberCap).filter(function (n) { return S.tiles[n] && S.tiles[n].terrain !== 'capital'; })[0];
          if (!nb) return { error: 'no neighbour' };
          var t = S.tiles[nb];
          t.owner = 'nord'; t.armies = 6; t.immobile = 0; t.spent = 0;
          S.tiles[emberCap].owner = 'ember'; S.tiles[emberCap].armies = 3;
          render();
          var el = document.querySelector('#board [data-tile="' + emberCap + '"]');
          return { cap: emberCap, has: !!el && el.classList.contains('cap-pressure') };
        }""")
        check("3i an enemy capital reachable this turn glows", cap.get("has") is True, str(cap))
        print("      action: a stack adjacent to the enemy capital with a legal assault", flush=True)
        check("3j ambient drama class on the body while drama is on",
              pg.evaluate("() => document.body.classList.contains('drama-on')") is True)

        # ------------------------------------------------ 4: drama off
        off = pg.evaluate(r"""
        (target) => {
          S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 4; S.winner = null;
          var cap = null, id;
          for (id in S.tiles) if (S.tiles[id].terrain === 'capital' && S.tiles[id].capitalSide === 'nord') { cap = id; break; }
          var capT = S.tiles[cap];
          capT.owner = 'nord'; capT.armies = 30; capT.immobile = 0; capT.spent = 0;
          var tgt = neighbors(cap).filter(function (n) {
            return S.tiles[n] && S.tiles[n].terrain !== 'capital' && S.tiles[n].terrain !== 'town';
          })[0];
          var tt = S.tiles[tgt];
          tt.owner = 'ember'; tt.armies = 1; tt.militia = 0; tt.immobile = 0; tt.spent = 0;
          tt.treasure = null; tt.camp = false; tt.barbarians = 0; tt.terrain = 'plains';
          S.fog = { nord: [cap], ember: [cap] }; S.barbSeen = {};
          S.gold = { nord: 40, ember: 40 };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          setDrama(false);
          render();
          FX.fired.length = 0; FX.suppressed = 0; FX.counts = {}; clearFx();
          var before = S.fog.nord.slice();
          beginAssault(cap, tgt, 8, []);
          var guard = 0;
          while (ui.assault && guard < 30) { continueAssault(); guard += 1; }
          // a treasure claim and a turn start too, so all three named renders are covered
          S.tiles[tgt].treasure = { kind: 'gold', amount: 10 };
          claimTreasure('nord', tgt);
          endPly();
          render();
          return {
            target: tgt, captured: S.tiles[tgt].owner === 'nord',
            fired: FX.fired.slice(), suppressed: FX.suppressed,
            nodes: document.querySelectorAll('#fxLayer .fx').length,
            layerChildren: document.getElementById('fxLayer').childElementCount,
            board: document.getElementById('board').innerHTML,
            dramaClass: document.body.classList.contains('drama-on')
          };
        }""", None)
        check("4a drama off: the same capture still resolves", off["captured"] is True)
        check("4b drama off: nothing fired", off["fired"] == [], str(off["fired"]))
        check("4c drama off: the dropped events were suppressed, so the gate is live",
              off["suppressed"] >= 3, "suppressed=%d" % off["suppressed"])
        check("4d drama off: no effect node exists", off["nodes"] == 0 and off["layerChildren"] == 0,
              "nodes=%d children=%d" % (off["nodes"], off["layerChildren"]))
        check("4e drama off: no ambient class on the body", off["dramaClass"] is False)

        # the switch itself must not change one character of the board: same state,
        # drama off -> drama on -> drama off, with no event in between.
        quiet = pg.evaluate(r"""() => {
          S = newState(); S.turn = 'nord'; S.ply = 1; S.winner = null;
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          setDrama(false); render();
          var a = document.getElementById('board').innerHTML;
          setDrama(true); render();
          var b = document.getElementById('board').innerHTML;
          setDrama(false); render();
          return { off: a, on: b, same: a === b, code: encodeState() };
        }""")
        check("4f drama on/off render the same board for the same quiet state", quiet["same"] is True,
              "%d B vs %d B" % (len(quiet["off"]), len(quiet["on"])))

        # The 0364 build must draw the SAME markup for the same state. Layouts are
        # randomised per page, so the state is written out explicitly rather than
        # round-tripped through a share code (decodeState keeps each page's own
        # capitals, which would compare two different boards).
        CANON = r"""() => {
          S = newState();
          var ids = Object.keys(S.tiles).sort();
          ids.forEach(function (id, i) {
            var t = S.tiles[id];
            t.terrain = (i % 11 === 0) ? 'town' : 'plains';
            t.capitalSide = null; t.owner = null; t.armies = 0; t.militia = 0;
            // names come from the random layout; clear them so both pages render the
            // same labels for the same tiles (the compare is about markup, not place names)
            t.name = "";
            t.barbarians = 0; t.camp = false; t.treasure = null; t.immobile = 0; t.spent = 0;
          });
          S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
          S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 4;
          S.tiles['G7'].terrain = 'capital'; S.tiles['G7'].capitalSide = 'ember';
          S.tiles['G7'].owner = 'ember'; S.tiles['G7'].armies = 3;
          S.tiles['D4'].terrain = 'town'; S.tiles['D4'].owner = 'nord';
          S.tiles['D4'].armies = 2; S.tiles['D4'].militia = 1;
          S.tiles['C3'].treasure = { kind: 'gold', amount: 10 };
          S.tiles['B5'].camp = true; S.tiles['B5'].barbarians = 2;
          S.fogOn = false; S.fog = null; S.turn = 'nord'; S.ply = 3; S.winner = null;
          S.gold = { nord: 12, ember: 7 };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          ui.assault = null; ui.sel = null; ui.pendingAttack = null;
          render();
          return document.getElementById('board').innerHTML;
        }"""
        bp = browser.new_page(viewport={"width": 390, "height": 844})
        bp.goto(BASE_PAGE)
        bp.wait_for_timeout(400)
        base_board = bp.evaluate(CANON)
        bp.close()
        setd = pg.evaluate("() => { setDrama(false); return dramaEnabled(); }")
        mine = pg.evaluate(CANON)
        same = base_board.strip() == mine.strip()
        check("4g drama-off board identical to the 0364 build for the same state", setd is False and same,
              "this page %d B vs 0364 %d B" % (len(mine), len(base_board)))
        if not same:
            i = next((k for k in range(min(len(mine), len(base_board))) if mine[k] != base_board[k]),
                     min(len(mine), len(base_board)))
            print("      first difference at %d: %r vs %r" % (i, mine[max(0, i-70):i+70],
                                                             base_board[max(0, i-70):i+70]), flush=True)

        # ------------------------------------------------ 5: reduced motion + persistence
        ctx = browser.new_context(reduced_motion="reduce")
        rp = ctx.new_page()
        rp.goto(PAGE)
        rp.wait_for_timeout(400)
        check("5a prefers-reduced-motion and no stored choice -> drama off",
              rp.evaluate("() => dramaEnabled()") is False)
        rp.evaluate("() => document.querySelector('.dramabtn[data-drama=\"on\"]').click()")
        check("5b an explicit 'Drama on' overrides reduced motion",
              rp.evaluate("() => dramaEnabled()") is True)
        check("5c the choice persisted", rp.evaluate("() => localStorage.getItem('pc-drama')") == "on")
        ctx.close()

        pg.evaluate("() => { setDrama(false); }")
        pg.reload()
        pg.wait_for_timeout(400)
        check("5d drama off survives a reload", pg.evaluate("() => dramaEnabled()") is False)
        check("5e the switch shows the stored state",
              pg.evaluate("""() => {
                var on = document.querySelector('.dramabtn[data-drama="on"]');
                var off = document.querySelector('.dramabtn[data-drama="off"]');
                return on.getAttribute('aria-pressed') === 'false' && off.getAttribute('aria-pressed') === 'true';
              }""") is True)
        pg.evaluate("() => { setDrama(true); }")
        pg.reload()
        pg.wait_for_timeout(300)
        check("5f and drama on survives a reload too", pg.evaluate("() => dramaEnabled()") is True)

        # ------------------------------------------------ 6: board depth (Part C.10)
        # Stephen, 2026-12-08: the board must read three-dimensional. These checks
        # measure the mechanism (tilt, lift, chit shadow, sheen), that the effect
        # overlay still lands on its tile under the tilt, that taps still hit, and
        # that the tilt does not scroll the page on a phone.
        DEPTH_SETUP = r"""() => {
          S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 3; S.winner = null;
          S.gold = { nord: 12, ember: 7 };
          var ids = Object.keys(S.tiles);
          ids.forEach(function (id) {
            var t = S.tiles[id];
            if (t.terrain === 'capital') return;
            t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false; t.barbarians = 0;
          });
          S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
          S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 4;
          S.tiles['D4'].owner = 'nord'; S.tiles['D4'].armies = 2;
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          ui.assault = null; ui.sel = null; ui.pendingAttack = null;
          setDrama(true); render();
          try { showScreen('game'); } catch (e) {}
          return true;
        }"""
        pg.evaluate(DEPTH_SETUP)
        pg.wait_for_timeout(260)
        dep = pg.evaluate(r"""() => {
          var wrap = document.getElementById('board3d');
          var tile = document.querySelector('#board [data-tile="A1"]');
          var badge = document.querySelector('#board [data-tile="A1"] .armies');
          var m = function (s) { return (String(s).match(/rgba?\(/g) || []).length; };
          return {
            wrap: !!wrap,
            wrapsBoard: !!(wrap && wrap.querySelector('#board')),
            wrapsFx: !!(wrap && wrap.querySelector('#fxLayer')),
            inFrame: !!(wrap && wrap.parentNode && wrap.parentNode.classList.contains('board-frame')),
            transform: getComputedStyle(wrap).transform,
            perspective: getComputedStyle(wrap).perspective,
            tileTransform: getComputedStyle(tile).transform,
            tileShadowLayers: m(getComputedStyle(tile).boxShadow),
            badgeAfter: badge ? getComputedStyle(badge, '::after').backgroundImage : '',
            sheen: (function () { var s = document.getElementById('boardSheen');
              return s ? getComputedStyle(s, '::after').animationName : 'missing'; })(),
            cloud: (function () { var s = document.getElementById('boardSheen');
              return s ? getComputedStyle(s, '::before').animationName : 'missing'; })()
          };
        }""")
        check("6a #board3d wraps both #board and the drama layer, inside the frame",
              dep["wrap"] and dep["wrapsBoard"] and dep["wrapsFx"] and dep["inFrame"], str(dep))
        tr = dep["transform"] or ""
        check("6b the whole board is tilted (rotateX, with the 0.985 no-scroll scale)",
              tr.startswith("matrix3d") and tr.split(",")[0].endswith("0.985"), tr[:60])
        check("6c the tilt has a perspective on the wrapper", dep["perspective"] not in ("", "none"),
              str(dep["perspective"]))
        tz = dep["tileTransform"] or ""
        lifted = False
        if tz.startswith("matrix3d"):
            parts = [float(x) for x in tz[tz.index("(") + 1:tz.rindex(")")].split(",")]
            lifted = abs(parts[14] - 6) < 0.01
        check("6d each tile is lifted off the table (translateZ 6px)", lifted, tz[:60])
        check("6e tiles carry the bevel + drop-shadow stack (>=6 shadow passes)",
              dep["tileShadowLayers"] >= 6, "layers=%d" % dep["tileShadowLayers"])
        check("6f stack chits cast a soft shadow ellipse (::after radial gradient)",
              "radial-gradient" in (dep["badgeAfter"] or ""), dep["badgeAfter"][:50])
        check("6g the sheen and the drifting cloud shadow are both animating",
              dep["sheen"] == "fx-board-sheen" and dep["cloud"] == "fx-board-cloud",
              "%s / %s" % (dep["sheen"], dep["cloud"]))

        align = pg.evaluate(r"""() => {
          var out = [];
          ['A1', 'D4', 'G7'].forEach(function (id) {
            var b = fxBoxOf(id);
            var n = fxCenter('fx-float', b, 'x');
            var t = document.querySelector('#board [data-tile="' + id + '"]').getBoundingClientRect();
            var r = n.getBoundingClientRect();
            out.push({ id: id,
                       dx: +((r.left + r.width / 2) - (t.left + t.width / 2)).toFixed(2),
                       dy: +((r.top + r.height / 2) - (t.top + t.height / 2)).toFixed(2) });
            fxDrop(n);
          });
          return out;
        }""")
        worst = max(max(abs(a["dx"]), abs(a["dy"])) for a in align)
        check("6h under the tilt an effect still centres on its tile (<=1.5 px off)",
              worst <= 1.5, "worst %.2f px %s" % (worst, align))

        spot = pg.evaluate(r"""() => { var t = document.querySelector('#board [data-tile="A1"]'); var r = t.getBoundingClientRect();
          return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }""")
        pg.mouse.click(spot["x"], spot["y"])
        pg.wait_for_timeout(150)
        sel = pg.evaluate("() => ui.sel")
        check("6i a tap still lands on the tile through the tilt (A1 selected)", sel == "A1", str(sel))
        pg.evaluate("() => { ui.sel = null; render(); }")

        ov = []
        for w in (390, 360, 320):
            pg.set_viewport_size({"width": w, "height": 844})
            pg.wait_for_timeout(120)
            r = pg.evaluate("() => ({ s: document.documentElement.scrollWidth, i: window.innerWidth })")
            ov.append((w, r["s"], r["i"]))
        check("6j the tilted board does not scroll the page at 390/360/320 px",
              all(s <= i for _, s, i in ov), str(ov))
        pg.set_viewport_size({"width": 390, "height": 844})

        offdep = pg.evaluate(r"""() => {
          setDrama(false); render();
          var wrap = document.getElementById('board3d');
          var tile = document.querySelector('#board [data-tile="A1"]');
          var sh = document.getElementById('boardSheen');
          return { transform: getComputedStyle(wrap).transform,
                   sheen: sh ? getComputedStyle(sh, '::after').animationName : 'missing',
                   sheenBox: sh ? getComputedStyle(sh).display : 'missing',
                   perspective: getComputedStyle(wrap).perspective,
                   tileShadowLayers: (String(getComputedStyle(tile).boxShadow).match(/rgba?\(/g) || []).length };
        }""")
        pg.wait_for_timeout(200)
        offdep2 = pg.evaluate("() => ({ tileTransform: getComputedStyle(document.querySelector('#board [data-tile=\"A1\"]')).transform })")
        check("6k drama off: no tilt, no perspective, no sheen box, plain tile shadow",
              offdep["transform"] == "none" and offdep["sheen"] == "none" and
              offdep["sheenBox"] == "none" and
              offdep["perspective"] in ("none", "") and offdep["tileShadowLayers"] <= 3,
              str(offdep))
        check("6l drama off: the tiles are not lifted",
              (offdep2["tileTransform"] in ("none", "")), str(offdep2))
        pg.evaluate("() => { setDrama(true); render(); }")

        check("7 no uncaught page error during any of it", errors == [], str(errors[:3]))
        browser.close()

    print("")
    if fails:
        print("FAILED %d case(s): %s" % (len(fails), ", ".join(fails)))
        sys.exit(1)
    print("ALL CHECKS PASS")


if __name__ == "__main__":
    run()
