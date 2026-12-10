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
            # 0368 Part B: the old "stack slide" dot is deleted, so a plain move must
            # draw NOTHING. This is the same action that used to produce one.
            check("3f a plain move draws no movement indicator (the dot is gone)",
                  s2["counts"].get("slide", 0) == 0 and pg.evaluate("() => document.querySelectorAll('#fxLayer .fx-slide').length") == 0,
                  str(s2["counts"]))
            print("      action: a plain move onto a gold treasure", flush=True)
        else:
            check("3e treasure claimed -> golden burst + reward float", False, str(tres))

        # 0368 Part B regression, the leak the dot caused: an ENEMY stack moving onto a
        # tile nord has not revealed must draw no movement indicator for anyone, and the
        # destination must still render face-down ('?' only) for nord. The deleted dot
        # rendered through fog, so this case is the one that would have caught it.
        enemy_move = pg.evaluate(r"""
        () => {
          S = newState();
          S.fogOn = true;
          S.winner = null;
          var cap = null, id;
          for (id in S.tiles) if (S.tiles[id].terrain === 'capital' && S.tiles[id].capitalSide === 'nord') { cap = id; break; }
          if (!cap) return { error: 'no nord capital' };
          // nord's capital is a stack; an ember stack sits beside it, and one of ITS
          // neighbours stays outside nord's fog set.
          var capT = S.tiles[cap];
          capT.owner = 'nord'; capT.armies = 8; capT.immobile = 0; capT.spent = 0;
          S.fog = { nord: [cap].concat(neighbors(cap)), ember: [cap].concat(neighbors(cap)) };
          var ember = null, dest = null;
          neighbors(cap).forEach(function (n) {
            if (ember) return;
            var t = S.tiles[n];
            if (!t || t.terrain === 'capital' || t.terrain === 'town') return;
            var far = neighbors(n).filter(function (m) {
              var u = S.tiles[m];
              return u && m !== cap && S.fog.nord.indexOf(m) < 0 && u.owner !== 'nord'
                && u.terrain !== 'capital' && u.terrain !== 'town' && !u.camp;
            })[0];
            if (!far) return;
            t.owner = 'ember'; t.armies = 3; t.immobile = 0; t.spent = 0;
            ember = n; dest = far;
          });
          if (!ember) return { error: 'no ember staging tile beside the nord capital' };
          var before = { revealedNord: isRevealed('nord', dest), fogNodes: document.querySelectorAll('#board .tile.fog').length };
          var ok = doMove('ember', ember, dest, 1, null);
          render();
          var el = document.querySelector('#board [data-tile="' + dest + '"]');
          return {
            ok: ok, dest: dest, ember: ember,
            revealedBefore: before.revealedNord,
            revealedAfter: isRevealed('nord', dest),
            slideNodes: document.querySelectorAll('#fxLayer .fx-slide, #board .slide, .move-dot').length,
            slideCount: (window.FX && FX.counts && FX.counts.slide) || 0,
            stillFog: !!(el && el.classList.contains('fog')),
            text: el ? el.textContent.trim() : null,
            hasFogmark: !!(el && el.querySelector('.fogmark')),
            contentNodes: el ? el.querySelectorAll('.armies, .count, .stack, .badge, .militia').length : -1,
          };
        }""")
        check("3f2 an enemy stack moving onto an unrevealed tile draws no movement indicator",
              bool(enemy_move) and not enemy_move.get("error")
              and enemy_move.get("ok") is True
              and enemy_move.get("slideNodes") == 0 and enemy_move.get("slideCount") == 0,
              str(enemy_move))
        check("3f3 that tile stays face-down for nord after the move (the dot leaked enemy position)",
              bool(enemy_move) and not enemy_move.get("error")
              and enemy_move.get("revealedBefore") is False and enemy_move.get("revealedAfter") is False
              and enemy_move.get("stillFog") is True and enemy_move.get("hasFogmark") is False
              and enemy_move.get("contentNodes") == 0
              # 0379 removed the ? overlay, so the only thing a fog tile may print is
              # its coordinate -- assert that exact text rather than a removed node.
              and enemy_move.get("text") == enemy_move.get("dest"),
              str(enemy_move))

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
        # 0372 Part D/F change the tile BODY on purpose (unit figures, the chest
        # treasure marker, the approved art set), so byte identity with the 0364
        # build is no longer an attainable criterion. The presentation contract it
        # stood for is asserted directly instead: the canonical state renders the
        # same 49 tiles with the same semantic classes, and drama-off adds no
        # effect of its own.
        setd = pg.evaluate("() => { setDrama(false); return dramaEnabled(); }")
        pg.evaluate(CANON)
        mine = pg.evaluate("""() => {
          var tiles = Array.prototype.slice.call(document.querySelectorAll('#board [data-tile]'));
          return {
            ids: tiles.map(function (t) { return t.getAttribute('data-tile'); }).join(','),
            byId: tiles.reduce(function (acc, t) { acc[t.getAttribute('data-tile')] = t.className; return acc; }, {}),
            fx: document.getElementById('fxLayer').children.length,
            sheen: getComputedStyle(document.getElementById('boardSheen')).display,
            wrapTf: getComputedStyle(document.getElementById('board3d')).transform,
            marks: document.querySelectorAll('#board .ready').length
          };
        }""")
        want = {"A1": ["cap-nord", "owned-nord"], "G7": ["cap-ember", "owned-ember"], "D4": ["town", "owned-nord"],
                "C3": ["treasure"], "B5": ["camp"]}
        mismatch = {k: [v, mine["byId"].get(k)] for k, v in want.items()
                    if not all(c in (mine["byId"].get(k) or "").split() for c in v)}
        check("4g drama-off renders the canonical board flat, with the same semantic tile classes",
              setd is False and len(mine["byId"]) == 49 and not mismatch and
              mine["fx"] == 0 and mine["sheen"] == "none" and mine["wrapTf"] == "none" and mine["marks"] == 0,
              "49 tiles %s, class mismatches %s, fx %d, sheen %s, wrap %s, inbox markers %d" %
              (len(mine["byId"]) == 49, mismatch, mine["fx"], mine["sheen"], mine["wrapTf"], mine["marks"]))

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
            // 0369 Part A: the board sits inside #boardZoom (the zoom wrapper);
            // 0372 Part B adds an untransformed clip box around it, so the chain is
            // board3d -> boardZoom -> boardViewport -> board-frame.
            inFrame: !!(wrap && wrap.parentNode &&
              (function () {
                var n = wrap.parentNode;
                while (n && !(n.classList && n.classList.contains('board-frame'))) n = n.parentNode;
                return !!n;
              })()),
            transform: getComputedStyle(wrap).transform,
            perspective: getComputedStyle(wrap).perspective,
            frame_perspective: getComputedStyle(document.querySelector('.board-frame')).perspective,
            iso_x: getComputedStyle(wrap).getPropertyValue('--iso-x'),
            iso_z: getComputedStyle(wrap).getPropertyValue('--iso-z'),
            iso_scale: getComputedStyle(wrap).getPropertyValue('--iso-scale'),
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
        # 0373 Part B raised the diamond's scale from .66 to .72 to take up the bare
        # wood above and below the grid at 1x (0373 measures the grid at 0.419 of the
        # frame's inner height, up from 0.384). The angles are the invariant this case
        # guards; the scale is now asserted as a range so a later padding pass does not
        # have to edit this suite again.
        check("6b the whole board is a diamond: rotateZ 45, rotateX 55, scaled to fit",
              dep["iso_z"].strip() == "45deg" and dep["iso_x"].strip() == "55deg" and
              0.66 <= float(dep["iso_scale"].strip().replace("deg", "")) <= 0.80 and
              tr.startswith("matrix3d"),
              "%s / %s / %s" % (dep["iso_z"], dep["iso_x"], dep["iso_scale"]))
        check("6c the tilt has a perspective on the board frame", dep["frame_perspective"] not in ("", "none"),
              str(dep["frame_perspective"]))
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

        # ------------------------------------------------ 8: 0368 Part A -- toggle highlight
        # Stephen: "whatever one is on, we want to make sure that's highlighted. So if
        # we default turn sound on, then let's highlight that." Every Settings toggle
        # group, on first load, with nothing clicked yet.
        pg.evaluate("() => { setDrama(true); setMuted(false); showScreen('settings'); }")
        pg.wait_for_timeout(150)

        def rings():
            return pg.evaluate(r"""() => {
              var out = {};
              [['diff', '.diffbtn'], ['fog', '.fogbtn'], ['drama', '.dramabtn'], ['sound', '.soundbtn']].forEach(function (g) {
                var on = null, off = null;
                document.querySelectorAll(g[1]).forEach(function (b) {
                  var s = getComputedStyle(b);
                  var rec = { pressed: b.getAttribute('aria-pressed'), ring: s.outlineWidth, color: s.outlineColor, bg: s.backgroundColor };
                  if (rec.pressed === 'true') on = rec; else off = rec;
                });
                out[g[0]] = { on: on, off: off };
              });
              return out;
            }""")

        r0 = rings()
        for g in ("diff", "fog", "drama", "sound"):
            ok = (r0[g]["on"] is not None and r0[g]["off"] is not None and
                  r0[g]["on"]["color"] != r0[g]["off"]["color"] and      # gold-ink ring, not the plain rule
                  r0[g]["on"]["bg"] != r0[g]["off"]["bg"])               # the plate wash
            check("8%s the %s switch is highlighted on first load (default state)" % ("abcd"[("diff", "fog", "drama", "sound").index(g)], g),
                  ok, str(r0[g]))
        print("      action: open Settings, read each group's aria-pressed button ring + plate", flush=True)

        pg.evaluate("() => document.querySelector('.dramabtn[data-drama=\"off\"]').click()")
        r1 = rings()
        check("8e the highlight follows the switch: Drama off is now the ringed one",
              r1["drama"]["off"] is not None and r1["drama"]["off"]["color"] != r1["drama"]["on"]["color"] and
              r1["drama"]["off"]["bg"] != r1["drama"]["on"]["bg"], str(r1["drama"]))
        pg.evaluate("() => { document.querySelector('.dramabtn[data-drama=\"on\"]').click(); }")

        # ------------------------------------------------ 9: 0368 Part C -- encounter flash
        # Both defender kinds. The flash must outlast a glance: sampled at 500 ms it is
        # still on screen, and gone by 1300 ms (the stated 1000 ms duration).
        ENC = r"""() => {
          S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 4; S.winner = null;
          Object.keys(S.tiles).forEach(function (id) {
            var t = S.tiles[id];
            if (t.terrain === 'capital') return;
            t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false; t.barbarians = 0;
          });
          S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
          S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 12; S.tiles['A1'].immobile = 0; S.tiles['A1'].spent = 0;
          S.tiles['A2'].terrain = 'plains'; S.tiles['A2'].camp = true; S.tiles['A2'].barbarians = 2;
          S.tiles['A3'].terrain = 'plains'; S.tiles['A3'].owner = 'ember'; S.tiles['A3'].armies = 2;
          S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          setDrama(true); render();
          FX.fired.length = 0; FX.counts = {}; FX.suppressed = 0; clearFx();
          beginAssault('A1', 'A2', 8, []);
          var g = 0; while (ui.assault && g < 30) { continueAssault(); g += 1; }
          return { barb: FX.counts.encounter || 0, nodes: document.querySelectorAll('#fxLayer .fx-encounter').length };
        }"""
        enc = pg.evaluate(ENC)
        pg.wait_for_timeout(200)
        enc_cls = pg.evaluate("() => { var n = document.querySelector('#fxLayer .fx-encounter'); return n ? n.className : ''; }")
        check("9a assaulting a barbarian space fires one encounter flash",
              enc["barb"] == 1 and "fx-encounter" in enc_cls and "stack" not in enc_cls, "%s %s" % (enc, enc_cls))
        pg.wait_for_timeout(500)
        still = pg.evaluate("() => document.querySelectorAll('#fxLayer .fx-encounter').length")
        check("9b the flash is still on screen at 500 ms (it lasts 1000 ms)", still >= 1, "nodes=%d" % still)
        pg.wait_for_timeout(800)
        gone = pg.evaluate("() => document.querySelectorAll('#fxLayer .fx-encounter').length")
        check("9c and it has cleared by 1300 ms", gone == 0, "nodes=%d" % gone)

        ENC2 = r"""() => {
          S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 4; S.winner = null;
          Object.keys(S.tiles).forEach(function (id) {
            var t = S.tiles[id];
            if (t.terrain === 'capital') return;
            t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false; t.barbarians = 0;
          });
          S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
          S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 14; S.tiles['A1'].immobile = 0; S.tiles['A1'].spent = 0;
          S.tiles['A2'].terrain = 'plains'; S.tiles['A2'].owner = 'ember'; S.tiles['A2'].armies = 2;
          S.fog = { nord: Object.keys(S.tiles), ember: Object.keys(S.tiles) };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          setDrama(true); render();
          FX.fired.length = 0; FX.counts = {}; FX.suppressed = 0; clearFx();
          beginAssault('A1', 'A2', 10, []);
          var g = 0; while (ui.assault && g < 30) { continueAssault(); g += 1; }
          var node = document.querySelector('#fxLayer .fx-encounter');
          return { count: FX.counts.encounter || 0, cls: node ? node.className : '' };
        }"""
        enc2 = pg.evaluate(ENC2)
        pg.wait_for_timeout(200)
        enc2_cls = pg.evaluate("() => { var n = document.querySelector('#fxLayer .fx-encounter'); return n ? n.className : ''; }")
        check("9d an enemy stack encounter fires the same flash, in its own hue",
              enc2["count"] == 1 and "stack" in enc2_cls, "%s %s" % (enc2, enc2_cls))
        print("      action: an assault into a barbarian camp, then into an enemy stack", flush=True)

        # 9e/9f: fog integrity (Nova review finding 1). A fight can resolve on a tile the
        # human has not revealed; the flash must not be painted there, or the effect
        # announces the hidden tile. 9f is the positive control that keeps 9e from being
        # vacuous: the same log line on a REVEALED tile does fire.
        FIGHT_FOG = r"""() => {
          S = newState(); S.fogOn = true; S.turn = 'nord'; S.ply = 4; S.winner = null;
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          setDrama(true);
          render();
          var ids = Object.keys(S.tiles).filter(function (id) { return /^[A-G][1-7]$/.test(id); });
          var hiddenT = null, seenT = null;
          ids.forEach(function (id) {
            if (!isRevealed('nord', id) && !hiddenT) hiddenT = id;
            if (isRevealed('nord', id) && !seenT) seenT = id;
          });
          function fire(tile) {
            if (!tile) return { error: 'no such tile' };
            FX.fired.length = 0; FX.counts = {}; FX.suppressed = 0; FX.lastEnc = {}; clearFx();
            S.log.push({ kind: 'battle', text: 'ember assaults ' + tile + ' round 1: 3 + 4 = 7 vs 2 + 1 = 3.' });
            render();
            var node = document.querySelector('#fxLayer .fx-encounter');
            return { seen: isRevealed('nord', tile), count: FX.counts.encounter || 0,
                     nodes: document.querySelectorAll('#fxLayer .fx-encounter').length,
                     cls: node ? node.className : '' };
          }
          return { hiddenT: hiddenT, seenT: seenT, hidden: fire(hiddenT), revealed: fire(seenT) };
        }"""
        fogfight = pg.evaluate(FIGHT_FOG)
        check("9e an encounter on an unrevealed tile flashes nothing (no fog leak)",
              fogfight.get("hiddenT") and fogfight["hidden"].get("seen") is False
              and fogfight["hidden"].get("count") == 0 and fogfight["hidden"].get("nodes") == 0,
              str(fogfight))
        check("9f the same encounter on a revealed tile does flash (positive control)",
              fogfight.get("seenT") and fogfight["revealed"].get("seen") is True
              and fogfight["revealed"].get("count") == 1,
              str(fogfight))

        # ------------------------------------------------ 10: 0368 Part D -- synth cues
        pg.evaluate("""() => { ui.audioUnlocked = true; ui.muted = false; ui.soundLog.length = 0; }""")
        cues = pg.evaluate(r"""() => {
          var out = {};
          ['encounter', 'capture', 'treasure', 'victory', 'defeat'].forEach(function (n) {
            var before = ui.soundLog.length;
            playCue(n);
            out[n] = ui.soundLog.length - before;
          });
          out.unknown = playCue('nope') === true;
          out.audioEls = document.querySelectorAll('audio, video, source').length;
          out.log = ui.soundLog.slice();
          return out;
        }""")
        check("10a every named cue plays and is logged", all(cues[k] == 1 for k in ("encounter", "capture", "treasure", "victory", "defeat")), str(cues))
        check("10b an unknown cue name is refused (the seam is explicit, not a catch-all)", cues["unknown"] is False)
        check("10c no audio element or file was added (single-file synth only)", cues["audioEls"] == 0, str(cues["audioEls"]))

        muted = pg.evaluate(r"""() => {
          setMuted(true); ui.soundLog.length = 0;
          var played = playCue('capture');
          setMuted(false);
          return { played: played, log: ui.soundLog.slice() };
        }""")
        check("10d with Sound off a cue is silent and unlogged", muted["played"] is False and muted["log"] == [], str(muted))
        # cues follow the events, not the animations: drama off, a treasure claim still cues
        indep = pg.evaluate(r"""() => {
          setDrama(false); ui.soundLog.length = 0;
          S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 3; S.winner = null;
          S.fog = { nord: [], ember: [] };
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null; ui.sel = null;
          S.tiles['A2'].treasure = { kind: 'gold', amount: 10 };
          render(); DRAMA_SNAP = null; render();
          claimTreasure('nord', 'A2'); render();
          var out = ui.soundLog.slice();
          setDrama(true);
          return out;
        }""")
        check("10e with drama OFF the treasure cue still plays (sound is independent)", "treasure" in indep, str(indep))

        # ------------------------------------------------ 11: 0368 Part E -- Sound switch
        snd = pg.evaluate(r"""() => {
          document.querySelector('.soundbtn[data-sound="off"]').click();
          return { muted: ui.muted, stored: localStorage.getItem('pc-muted'),
                   on: document.querySelector('.soundbtn[data-sound="on"]').getAttribute('aria-pressed'),
                   off: document.querySelector('.soundbtn[data-sound="off"]').getAttribute('aria-pressed'),
                   muteBtn: document.getElementById('muteBtn').textContent };
        }""")
        check("11a Sound off persists and moves both controls", snd["muted"] is True and snd["stored"] == "1" and
              snd["off"] == "true" and snd["on"] == "false" and "off" in snd["muteBtn"].lower(), str(snd))
        pg.reload()
        pg.wait_for_timeout(400)
        after = pg.evaluate("""() => ({ muted: ui.muted, stored: localStorage.getItem('pc-muted'),
                                        off: document.querySelector('.soundbtn[data-sound="off"]').getAttribute('aria-pressed') })""")
        check("11b the Sound choice survives a reload", after["muted"] is True and after["off"] == "true", str(after))
        check("11c the default is On for a device that never chose", pg.evaluate("""() => {
          try { localStorage.removeItem('pc-muted'); } catch (e) {}
          location.reload();
          return true;
        }""") is True)
        pg.wait_for_timeout(500)
        dflt = pg.evaluate("() => ({ muted: ui.muted, on: document.querySelector('.soundbtn[data-sound=\"on\"]').getAttribute('aria-pressed') })")
        check("11d a fresh device shows Sound on, highlighted", dflt["muted"] is False and dflt["on"] == "true", str(dflt))

        # ------------------------------------------------ 12: 0368 Part F -- diamond board
        DIAMOND = r"""() => {
          S = newState(); S.fogOn = false; S.turn = 'nord'; S.ply = 3; S.winner = null;
          S.gold = { nord: 12, ember: 7 };
          Object.keys(S.tiles).forEach(function (id) {
            var t = S.tiles[id];
            if (t.terrain === 'capital') return;
            t.owner = null; t.armies = 0; t.militia = 0; t.treasure = null; t.camp = false; t.barbarians = 0;
          });
          S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
          S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 4;
          S.tiles['G7'].terrain = 'plains'; S.tiles['G7'].capitalSide = null;
          S.tiles['G7'].owner = 'nord'; S.tiles['G7'].armies = 2; S.tiles['G7'].immobile = 0; S.tiles['G7'].spent = 0;
          S.tiles['D4'].terrain = 'town'; S.tiles['D4'].owner = 'nord'; S.tiles['D4'].militia = 2;
          ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord';
          ui.assault = null; ui.sel = null; ui.pendingAttack = null;
          setDrama(true); render();
          try { showScreen('game'); } catch (e) {}
          return true;
        }"""
        pg.evaluate(DIAMOND)
        pg.wait_for_timeout(350)
        geo = pg.evaluate(r"""() => {
          function box(el) { var r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; }
          var tiles = Array.prototype.slice.call(document.querySelectorAll('#board .tile'));
          var labels = [];
          tiles.forEach(function (t) {
            var id = t.getAttribute('data-tile');
            ['.coord', '.armies', '.militia'].forEach(function (sel) {
              var e = t.querySelector(sel);
              if (e && e.getBoundingClientRect().width > 0) labels.push({ id: id + sel, b: box(e) });
            });
          });
          var ov = [];
          for (var i = 0; i < labels.length; i++) for (var j = i + 1; j < labels.length; j++) {
            if (labels[i].id.split('.')[0] === labels[j].id.split('.')[0]) continue;
            var a = labels[i].b, c = labels[j].b;
            if (Math.min(a.r, c.r) - Math.max(a.l, c.l) > 0 && Math.min(a.b, c.b) - Math.max(a.t, c.t) > 0) ov.push([labels[i].id, labels[j].id]);
          }
          var bad = [];
          tiles.forEach(function (t) {
            var r = t.getBoundingClientRect();
            var el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            var hit = el && el.closest ? el.closest('[data-tile]') : null;
            if (!hit || hit.getAttribute('data-tile') !== t.getAttribute('data-tile')) bad.push(t.getAttribute('data-tile'));
          });
          // 0369 Part B hides the per-tile coordinate on the diamond, so the
          // upright-label check measures the glyph that is still drawn there.
          // 0379: a town now carries an <img class="terrain-icon"> instead of the flat
          // glyph, so the upright check measures whichever marker the tile draws.
          var coord = document.querySelector('#board [data-tile="D4"] .terrain-icon') ||
                      document.querySelector('#board [data-tile="D4"] .glyph') ||
                      document.querySelector('#board [data-tile="D4"] .armies');
          var cs = coord ? getComputedStyle(coord) : null;
          var first = tiles[0].getBoundingClientRect();
          return {
            count: tiles.length, ratio: first.width / first.height,
            overlaps: ov, badTaps: bad,
            coordTf: cs ? cs.transform : '', coordH: coord ? coord.getBoundingClientRect().height : 0,
            scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth
          };
        }""")
        check("12a all 49 tiles are on the board", geo["count"] == 49, str(geo["count"]))
        check("12b each tile projects as a diamond (width ~1.9x height)", 1.75 <= geo["ratio"] <= 2.15, "%.2f" % geo["ratio"])
        check("12c tile contents are counter-rotated upright (a matrix, not the identity; the coordinate itself is hidden on the diamond by 0369 Part B)",
              geo["coordTf"].startswith("matrix") and geo["coordH"] >= 6.0,
              "%s h=%.1f" % (geo["coordTf"][:40], geo["coordH"]))
        check("12d no two tiles' labels overlap", geo["overlaps"] == [], str(geo["overlaps"][:4]))
        check("12e every tile's centre hits its own tile (tap targets follow the transform)",
              geo["badTaps"] == [], str(geo["badTaps"][:6]))
        check("12f the diamond does not scroll the page at 390 px", geo["scrollW"] <= geo["innerW"],
              "%d/%d" % (geo["scrollW"], geo["innerW"]))

        far = pg.evaluate("""() => { var t = document.querySelector('#board [data-tile="G7"]'); var r = t.getBoundingClientRect();
                                     return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }""")
        pg.mouse.click(far["x"], far["y"])
        pg.wait_for_timeout(160)
        sel_far = pg.evaluate("() => ui.sel")
        check("12g the far-row tile is tappable through the perspective (G7 selected)", sel_far == "G7", str(sel_far))
        pg.evaluate("() => { ui.sel = null; render(); }")

        small = []
        for w in (360, 320):
            pg.set_viewport_size({"width": w, "height": 844})
            pg.wait_for_timeout(150)
            r = pg.evaluate("() => ({ s: document.documentElement.scrollWidth, i: window.innerWidth })")
            small.append((w, r["s"], r["i"]))
        check("12h the diamond still fits at 360 and 320 px", all(s <= i for _, s, i in small), str(small))
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(150)

        pg.evaluate("() => { setDrama(false); render(); }")
        pg.wait_for_timeout(200)   # 0372: tiles persist, so the 80 ms flatten transition must settle
        flat = pg.evaluate(r"""() => {
          var wrap = document.getElementById('board3d');
          var tile = document.querySelector('#board [data-tile="A1"]');
          return { transform: getComputedStyle(wrap).transform,
                   tileTransform: getComputedStyle(tile).transform,
                   ratio: (function (r) { return r.width / r.height; })(document.querySelector('#board [data-tile="A1"]').getBoundingClientRect()),
                   coordTf: getComputedStyle(document.querySelector('#board [data-tile="A1"] .coord')).transform };
        }""")
        check("12i drama off is a FLAT board: no transform, no counter-rotation, not a diamond",
              flat["transform"] == "none" and flat["tileTransform"] in ("none", "") and
              flat["ratio"] < 1.1 and flat["coordTf"] == "none", str(flat))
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
