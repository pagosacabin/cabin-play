#!/usr/bin/env python3
"""0401 proof -- fog honesty in the selection / inspector / order-preview paths.

Stephen's repro (Dec 10, 2026, 07:07 MST): select your own town to give it orders,
then select a tile under fog -- the tile's contents are revealed.

Cases:
  a  town selected (order mode) -> tap a FOGGED, non-adjacent tile -> no selection,
     no contents in the inspector.  Stephen's exact repro.  Negative control: this
     case FAILS on the pre-fix page (it selects the tile and renders its contents).
  b  army selected -> tap a fogged tile -> the same gate holds.
  c  attack staging against a fogged neighbour -> no assault prompt, and the
     defender's true army count is never rendered.  The tap stays a legal MOVE
     onto the face-down tile (moving onto fog is how a tile gets flipped), which
     case e checks so the fix cannot "close" the leak by forbidding play.
  d  fog-off control: the same tap DOES inspect the tile, so the gate is a fog
     gate and not a blanket ban on selecting tiles.
  e  movement is not weakened: a stack can still move onto an unrevealed
     neighbour, and doing so reveals it.
  f  the inspector is defended in depth: even if ui.sel is forced onto a fogged
     tile (a stale selection, a save resumed mid-order), renderSel prints the
     fogged placeholder, never terrain/owner/garrison.
  g  the war log (folded in by the 2026-12-14 decision): a log line naming a tile
     the human side has not revealed is not rendered at all.  g1 is the flipped
     open-defect case, g2 shows the gate is per tile (a move names both ends),
     g3/g4 are the negative controls (revealed / fog-off -> the same line renders).
  h  the town-growth note names its tile id (review MAJOR 1), so the fog gate
     drops hidden towns; h2 is the revealed control.
  i  the reach highlight (review MAJOR 2 + Stephen's rule 2026-12-14): a two-tile
     Logistics destination is offered to the human only when every tile on its path
     is revealed -- i2/i3 FAIL on the 4cc98ff page (it glowed through a fogged
     intermediate and the tap was refused by doMove); i4 is the revealed-path control.

Usage: /usr/bin/python3 tests/proof_0401_fog_select.py [page_url]
       PC_BASE_PAGE=<pre-fix url> runs cases a-c/e/f against the old page too, so
       the negative control is printed from the same file.
"""
import os
import sys

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8996/index.html"
BASE_PAGE = os.environ.get("PC_BASE_PAGE")

fails = []
runs = []


def check(name, cond, detail=""):
    runs.append(name)
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# --------------------------------------------------------------- page helpers
# A deterministic board: nord holds its capital with a big stack. Three tiles are
# set up beside/beyond it:
#   near   -- adjacent, ember, 7 armies       (attack staging path, case c)
#   far    -- two tiles from the capital      (selection path, cases a/b/d)
#   farTown-- a neutral town with militia+treasure two tiles away (a fat payload
#             to leak: terrain, owner, militia, treasure)
# Nord's fog knows only the capital until a case says otherwise.
SETUP = r"""
() => {
  S = newState();
  S.fogOn = true;
  var cap = null, id;
  for (id in S.tiles) if (S.tiles[id].terrain === 'capital' && S.tiles[id].capitalSide === 'nord') { cap = id; break; }
  if (!cap) return { error: 'no nord capital' };
  var ct = S.tiles[cap];
  ct.owner = 'nord'; ct.armies = 30; ct.immobile = 0; ct.spent = 0;
  var nbrs = neighbors(cap);
  var near = nbrs[0];
  var nt = S.tiles[near];
  nt.owner = 'ember'; nt.armies = 7; nt.militia = 0; nt.immobile = 0; nt.spent = 0;
  nt.treasure = null; nt.camp = false; nt.barbarians = 0; nt.terrain = 'plains';
  // the far tile: any tile that is NOT the capital and NOT adjacent to it
  var far = null, farTown = null;
  for (id in S.tiles) {
    if (id === cap || nbrs.indexOf(id) >= 0) continue;
    if (!far) { far = id; continue; }
    if (!farTown && S.tiles[id].terrain !== 'capital') farTown = id;
  }
  if (!far || !farTown) return { error: 'board too small' };
  var ft = S.tiles[farTown];
  ft.owner = null; ft.terrain = 'town'; ft.armies = 0; ft.militia = 3;
  ft.treasure = { kind: 'relic', bonus: 'defense' }; ft.camp = false; ft.barbarians = 0;
  // an EMPTY hidden neighbour: the legal move destination for case e
  var empty = null;
  for (var i = 0; i < nbrs.length; i++) {
    if (nbrs[i] === near) continue;
    var et = S.tiles[nbrs[i]];
    if (et.terrain === 'capital') continue;
    et.owner = null; et.armies = 0; et.militia = 0; et.terrain = 'plains';
    et.treasure = null; et.camp = false; et.barbarians = 0; et.immobile = 0; et.spent = 0;
    empty = nbrs[i]; break;
  }
  var fa = S.tiles[far];
  fa.owner = 'ember'; fa.armies = 4; fa.militia = 0; fa.terrain = 'hills';
  fa.treasure = null; fa.camp = false; fa.barbarians = 0;
  S.turn = 'nord'; S.ply = 4; S.winner = null;
  S.gold = { nord: 40, ember: 40 };
  S.fog = { nord: [cap], ember: [cap] };
  S.barbSeen = {};
  ui.started = true; ui.mode = 'friend'; ui.localSide = 'nord'; ui.assault = null;
  ui.sel = null; ui.pendingAttack = null; ui.online = null; ui.busy = false; ui.locked = false;
  render();
  // "far" must really be fogged, or every case below is vacuous
  var hiddenFar = !isRevealed('nord', far);
  var hiddenTown = !isRevealed('nord', farTown);
  var hiddenNear = !isRevealed('nord', near);
  return { cap: cap, near: near, far: far, farTown: farTown, empty: empty,
           hiddenFar: hiddenFar, hiddenTown: hiddenTown, hiddenNear: hiddenNear,
           hiddenEmpty: empty ? !isRevealed('nord', empty) : false };
}
"""

# the visible text of the field-orders inspector, and the assault panel
SEL_TEXT = "() => { var p = document.getElementById('selPanel'); return p ? p.textContent : ''; }"
ATT_TEXT = "() => { var p = document.getElementById('attackPanel'); return (p && !p.classList.contains('hidden')) ? p.textContent : ''; }"


def leak_markers(detail):
    """Words that can only come from the hidden tile's true contents."""
    return [w for w in ("Hills", "Town", "Ember", "3", "7") if w in detail]


def run(page, label):
    print("\n=== %s ===" % label, flush=True)
    url = PAGE if label == "fixed page" else BASE_PAGE
    page.goto(url)
    page.wait_for_timeout(300)

    def fresh():
        st = page.evaluate(SETUP)
        if st.get("error"):
            check("setup", False, st["error"])
            return None
        return st

    # ---- setup assertions (one board is enough to state the preconditions)
    st = fresh()
    if not st:
        return
    check("setup: far tile is fogged for nord", st["hiddenFar"], st["far"])
    check("setup: far town is fogged for nord", st["hiddenTown"], st["farTown"])
    check("setup: adjacent ember tile is fogged", st["hiddenNear"], st["near"])
    check("setup: empty neighbour is fogged", st["hiddenEmpty"], st.get("empty"))

    # ---- case a: own town selected (order mode), tap a fogged tile far away
    st = fresh(); cap, far = st["cap"], st["far"]
    page.evaluate("(id) => { ui.sel = id; ui.moveCount = 30; render(); }", cap)
    page.evaluate("(id) => onTileTap(id)", far)
    page.wait_for_timeout(120)
    sel_after = page.evaluate("() => ui.sel")
    txt = page.evaluate(SEL_TEXT)
    check("a1 Stephen's repro: a fogged tile is not selected in order mode",
          sel_after != far and sel_after == cap, "sel=%s far=%s" % (sel_after, far))
    check("a2 the inspector renders no hidden contents",
          not any(w in txt for w in ("Hills", "Ember")), txt.strip()[:90])

    # ---- case b: army selected, tap the fogged far town
    st = fresh(); cap, farTown = st["cap"], st["farTown"]
    page.evaluate("(id) => { ui.sel = id; ui.moveCount = 30; render(); }", cap)
    page.evaluate("(id) => onTileTap(id)", farTown)
    page.wait_for_timeout(120)
    sel_after = page.evaluate("() => ui.sel")
    txt = page.evaluate(SEL_TEXT)
    check("b1 army selected: fogged town not selected", sel_after == cap, "sel=%s" % sel_after)
    check("b2 inspector shows no town/militia/treasure", not any(w in txt for w in ("Southmere", "Town", "militia", "relic")),
          txt.strip()[:90])

    # ---- case c: attack staging against a fogged neighbour
    st = fresh(); cap, near = st["cap"], st["near"]
    page.evaluate("(id) => { ui.sel = id; ui.moveCount = 30; render(); }", cap)
    page.evaluate("(id) => onTileTap(id)", near)
    page.wait_for_timeout(120)
    pending = page.evaluate("() => !!ui.pendingAttack")
    att = page.evaluate(ATT_TEXT)
    check("c1 no assault prompt for a fogged neighbour", not pending, "pending=%s" % pending)
    check("c2 the defender's true count is never rendered", att.strip() == "", att.strip()[:90])

    # ---- case e: moving onto a face-down EMPTY neighbour still works and reveals it
    st = fresh(); cap, empty = st["cap"], st["empty"]
    page.evaluate("(id) => { ui.sel = id; ui.moveCount = 5; render(); }", cap)
    page.evaluate("(id) => onTileTap(id)", empty)
    page.wait_for_timeout(150)
    after = page.evaluate("(id) => ({owner: S.tiles[id].owner, revealed: isRevealed('nord', id)})", empty)
    check("e1 a stack can still move onto a fogged tile",
          after["owner"] == "nord" and after["revealed"], str(after))

    # ---- case d: fog off -- the same tap DOES inspect the tile
    st = fresh(); cap, farTown = st["cap"], st["farTown"]
    page.evaluate("() => { S.fogOn = false; S.fog = null; render(); }")
    page.evaluate("(id) => { ui.sel = id; ui.moveCount = 30; render(); }", cap)
    page.evaluate("(id) => onTileTap(id)", farTown)
    page.wait_for_timeout(120)
    sel_off = page.evaluate("() => ui.sel")
    txt_off = page.evaluate(SEL_TEXT)
    check("d1 fog off: the tile IS selected (gate is a fog gate)", sel_off == farTown, "sel=%s" % sel_off)
    check("d2 fog off: contents render normally", "Town" in txt_off, txt_off.strip()[:90])

    # ---- case g: the war log carries the same fog gate (folded into 0401 by the
    # 2026-12-14 decision). g1 is the flipped open-defect case: a hidden tile's fight
    # must NOT be named. g2 is its negative control (the same line DOES render once
    # the tile is revealed) so g1 cannot pass by the log being blank; g3 is the
    # fog-off control.
    st = fresh(); cap, far = st["cap"], st["far"]
    leaked = page.evaluate("""(ids) => {
      S.turn = 'ember';
      var t = S.tiles[ids.far]; t.owner = 'ember'; t.armies = 9; t.immobile = 0; t.spent = 0;
      S.fog = { nord: [ids.cap], ember: [ids.cap, ids.far] };
      aiTakeTurn('ember', 'normal', 'economist');
      render();
      var logEl = document.getElementById('log');
      var log = logEl.textContent;
      var lines = logEl.children.length;
      var revealed = { hidden: !isRevealed('nord', ids.far), names: log.indexOf(ids.far) >= 0, lines: lines };
      // still one hidden tile in the line: the move names BOTH ends, so revealing only
      // the source must keep the whole line hidden
      S.fog.nord.push(ids.far);
      render();
      revealed.namesAfterSourceReveal = document.getElementById('log').textContent.indexOf(ids.far) >= 0;
      // negative control: every tile revealed, fog still on -> the same engine line renders
      S.fog.nord = Object.keys(S.tiles);
      render();
      revealed.namesAllRevealed = document.getElementById('log').textContent.indexOf(ids.far) >= 0;
      // fog off control
      S.fogOn = false; S.fog = null;
      render();
      revealed.namesFogOff = document.getElementById('log').textContent.indexOf(ids.far) >= 0;
      return revealed;
    }""", st)
    check("g1 a hidden tile's fight is NOT named in the war log (folded leak fixed)",
          leaked["hidden"] and not leaked["names"], str(leaked))
    check("g2 the gate is per tile: revealing only the source keeps the line hidden",
          not leaked["namesAfterSourceReveal"], str(leaked))
    check("g3 control: the same line renders once every tile it names is revealed",
          leaked["namesAllRevealed"], str(leaked))
    check("g4 control: with fog off the war log names the tile as before",
          leaked["namesFogOff"], str(leaked))

    # ---- case h: the town-growth note (review MAJOR 1). It is the engine's own war-log
    # line and used to name every town ("Northford 2, ...") with no tile id, so the
    # id-scanning gate could not see it: unrevealed town names and their new militia
    # counts were printed every third turn. Each town now gets its own line carrying
    # its tile id, so the gate drops exactly the hidden ones.
    st = fresh(); cap, farTown = st["cap"], st["farTown"]
    grew = page.evaluate("""(ids) => {
      S.ply = 6;                       // a growth ply (every third turn)
      S.fog = { nord: [ids.cap], ember: [ids.cap] };
      var hidden = !isRevealed('nord', ids.farTown);
      // the leak is a town NAME with no tile id beside it, so give the hidden town a
      // name (a random board may leave one unnamed)
      if (!S.tiles[ids.farTown].name) S.tiles[ids.farTown].name = 'Testford';
      var name = S.tiles[ids.farTown].name;
      growTownsIfDue();
      render();
      var log = document.getElementById('log').textContent;
      var r = { hidden: hidden, name: name,
                leaksId: log.indexOf(ids.farTown) >= 0,
                leaksName: !!name && log.indexOf(name) >= 0,
                lines: document.getElementById('log').children.length };
      S.fog.nord.push(ids.farTown);    // control: reveal it, its note renders
      render();
      r.rendersWhenRevealed = document.getElementById('log').textContent.indexOf(ids.farTown) >= 0;
      return r;
    }""", st)
    check("h1 the town-growth note names no unrevealed town (id or name)",
          grew["hidden"] and not grew["leaksId"] and not grew["leaksName"], str(grew))
    check("h2 control: the growth note renders once the town is revealed",
          grew["rendersWhenRevealed"], str(grew))

    # ---- case i: the reach highlight (review MAJOR 2 + Stephen's rule, 2026-12-14).
    # i1-i3: the highlight is the reach AS THIS SIDE SEES IT -- with Logistics, a
    # revealed destination BEYOND A FOGGED INTERMEDIATE is no longer highlighted
    # (Stephen's rule: you move only as far as you can see; before this the tile
    # glowed and the tap's doMove refused it, a dead tap and an oracle for a hidden
    # defender). i1/i2 FAIL on the 4cc98ff page (it used moveDestinationsView, which
    # ignores a face-down intermediate). i4 is the control: once the intermediate is
    # revealed too, the same tile IS highlighted. i5: a one-tile fogged neighbour is
    # still highlighted (moving onto fog is how a tile is flipped), and i6: the
    # highlight never tracks the true state (no hidden defender removes a highlight).
    st = fresh(); cap = st["cap"]
    rch = page.evaluate("""(ids) => {
      S.techs = { nord: ['logistics'], ember: [] };
      S.fog = { nord: [ids.cap], ember: [ids.cap] };
      var nbrs = neighbors(ids.cap);
      var dst = null, mid = null;
      var hiNow = function () {
        var out = [];
        document.querySelectorAll('#board [data-tile].reachable').forEach(function (e) { out.push(e.getAttribute('data-tile')); });
        return out;
      };
      var humanReachFn = (typeof moveDestinationsHuman === 'function')
        ? moveDestinationsHuman : moveDestinationsView;   // pre-fix page has no Human variant
      nbrs.forEach(function (m) {
        if (dst) return;
        if (isRevealed('nord', m)) return;
        var tm = S.tiles[m];
        if (tm && tm.owner !== 'nord' && defenseOf(tm) > 0) return;   // revealed, the path stays open
        neighbors(m).forEach(function (d) {
          if (dst || d === ids.cap) return;
          if (nbrs.indexOf(d) >= 0) return;            // two tiles only
          var td = S.tiles[d];
          if (!td || td.owner === 'nord') return;
          if (defenseOf(td) > 0) return;               // no defense, so only the path can gate it
          dst = d; mid = m;
        });
      });
      if (!dst) return { error: 'no two-tile destination through a fogged mid on this board' };
      var viewReach = moveDestinationsView(ids.cap, 'nord');
      var humanReach, before, after, beforeHi, afterHi;
      // --- A: mid fogged, dst revealed
      S.fog = { nord: [ids.cap, dst], ember: [ids.cap] };
      ui.sel = ids.cap; ui.moveCount = 5;
      render();
      before = { midHidden: !isRevealed('nord', mid), dstRevealed: isRevealed('nord', dst),
                 viewHasDst: viewReach[dst] === 2, humanHasDst: humanReachFn(ids.cap, 'nord')[dst] === 2,
                 hi: hiNow(), dstClass: (document.querySelector('#board [data-tile="' + dst + '"]') || {}).className };
      // a tap on the un-highlighted tile must not move anything (no phantom order)
      var armiesBefore = S.tiles[ids.cap].armies, plyBefore = S.ply;
      onTileTap(dst);
      after = { armies: S.tiles[ids.cap].armies, moved: S.tiles[ids.cap].armies !== armiesBefore || S.ply !== plyBefore };
      // --- B: control, mid revealed too -> the destination is offered
      ui.sel = ids.cap; ui.moveCount = 5;
      S.fog = { nord: [ids.cap, dst, mid], ember: [ids.cap] };
      render();
      afterHi = hiNow();
      return {
        mid: mid, dst: dst,
        midHidden: before.midHidden, dstRevealed: before.dstRevealed,
        viewHasDst: before.viewHasDst, humanHasDst: before.humanHasDst,
        dstClass: before.dstClass || '',
        midHighlighted: before.hi.indexOf(mid) >= 0,
        movedOnTap: after.moved,
        highlightedWhenPathRevealed: afterHi.indexOf(dst) >= 0,
        humanHasDstWhenRevealed: humanReachFn(ids.cap, 'nord')[dst] === 2
      };
    }""", st)
    check("i1 setup: a revealed Logistics destination sits beyond a fogged intermediate",
          "error" not in rch and rch["midHidden"] and rch["dstRevealed"] and rch["viewHasDst"], str(rch))
    check("i2 the highlight withholds a two-tile destination behind fog (Stephen's rule)",
          "error" not in rch and not rch["humanHasDst"] and "reachable" not in rch["dstClass"], str(rch))
    check("i3 a tap on the withheld destination moves nothing (no phantom order)",
          "error" not in rch and not rch["movedOnTap"], str(rch))
    check("i4 control: once the whole path is revealed the destination IS highlighted",
          "error" not in rch and rch["humanHasDstWhenRevealed"] and rch["highlightedWhenPathRevealed"], str(rch))


    # ---- case f: defence in depth -- a stale selection on a fogged tile renders fog
    st = fresh(); farTown = st["farTown"]
    page.evaluate("() => { S.fog = { nord: [], ember: [] }; ui.sel = null; render(); }")
    page.evaluate("(id) => { ui.sel = id; render(); }", farTown)
    page.wait_for_timeout(80)
    txt2 = page.evaluate(SEL_TEXT)
    check("f1 a stale selection on a fogged tile prints no contents",
          not any(w in txt2 for w in ("Southmere", "Town", "militia", "relic")), txt2.strip()[:90])


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    run(page, "fixed page")
    check("no page errors", not errors, "; ".join(errors)[:160])
    if BASE_PAGE:
        run(page, "pre-fix page")
    browser.close()

print("\n--- tally ---")
print("%d checks, %d failures" % (len(runs), len(fails)))
for f in fails:
    print("FAIL", f)
sys.exit(1 if fails else 0)
