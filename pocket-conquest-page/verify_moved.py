#!/usr/bin/env python3
"""0312: split-stack movement -- the spent count, tap-sequence test.

Drives the real page in Chromium and taps real board buttons ([data-tile]), so
the gate exercised is the same onTileTap() a finger hits, not a direct doMove()
call. The model under test (0312) is a COUNT of spent armies per tile:

  movable(tile) = armies - immobile (raised this turn) - spent (moved/fought)

Cases map to the task's success criteria:

  1. Split a stack 3 -> move 1, then move the remaining 2 (criterion 1)
  2. Split, then assault with the remainder (criterion 1/3)
  3. Merge two unmoved stacks and move the destination's original count onward;
     the arrivals stay spent (Stephen's merge case, no double move) (criterion 1)
  4. Merge into a partially spent stack: only the fresh count is movable
     (criterion 3)
  5. A stack that spends all its armies is fully spent; endPly clears the count
     and a built army cannot move the turn it is built (criterion 3)
  6. Share codes carry the counts (v4); a v3 marker code loads as a fully spent
     stack; a legacy PC1 code still loads (criterion 4)
  7. Juno mode: the page's spent counts reach the engine's spent counts, and
     adoptState clears them for the side to move (criterion 2)
  8. Built-in computer: no AI stack moves twice in a ply, and a full AI-vs-AI
     game still completes (criterion 6)

Run it twice for the negative control: once against the fixed page and once
against the base revision, where cases 1-4 must FAIL.

Usage: /usr/bin/python3 verify_moved.py <url> [label]
Exit 0 only when every check passes.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

TARGET = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8979/index.html"
LABEL = sys.argv[2] if len(sys.argv) > 2 else "page"

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# A controlled plains field; every case places only what it asserts on.
FIXTURE = """(opts) => {
  S = newState(fixedLayout(V11_SHAPE));
  S.fog = null; S.turn = 'nord'; S.ply = 1; S.winner = null; S.log = [];
  S.techs = { nord: opts.logistics ? ['logistics'] : [], ember: [] };
  S.researchedPly = { nord: 0, ember: 0 };
  if (opts.gold) { S.gold = { nord: opts.gold, ember: opts.gold }; }
  Object.keys(S.tiles).forEach(function (id) {
    S.tiles[id] = { id: id, terrain: 'plains', name: '', owner: null, armies: 0, immobile: 0,
                    spent: 0, acquiredPly: 0, capitalSide: null, militia: 0, treasure: null,
                    camp: false, barbarians: 0 };
  });
  (opts.stacks || []).forEach(function (s) {
    var t = S.tiles[s.id];
    t.owner = s.owner; t.armies = s.armies || 0;
    t.immobile = s.immobile || 0;
    t.spent = s.spent || 0;
    if (s.terrain) t.terrain = s.terrain;
    if (s.capitalSide) { t.terrain = 'capital'; t.capitalSide = s.capitalSide; }
    if (s.militia) { t.militia = s.militia; t.terrain = 'town'; }
    if (s.barbarians) t.barbarians = s.barbarians;
  });
  ui.mode = 'computer'; ui.sel = null; ui.pendingAttack = null; ui.assault = null;
  ui.locked = false; ui.busy = false; ui.newGameArmed = false;
  ui.moveCount = opts.moveCount || 1;
  render();
  return true;
}"""

STATE = """() => ({
  sel: ui.sel, pending: ui.pendingAttack,
  reachable: Array.from(document.querySelectorAll('#board [data-tile].reachable'))
                  .map(e => e.getAttribute('data-tile')).sort(),
  spent: Object.fromEntries(Object.keys(S.tiles).map(id => [id, S.tiles[id].spent || 0])),
  ready: Object.fromEntries(Object.keys(S.tiles).map(id => [id, movable(S.tiles[id])])),
  tiles: Object.fromEntries(Object.keys(S.tiles).map(id => [id, {
    owner: S.tiles[id].owner, armies: S.tiles[id].armies, terrain: S.tiles[id].terrain,
    militia: S.tiles[id].militia, barbarians: S.tiles[id].barbarians }])),
  moveLines: S.log.filter(l => l.kind === 'move').length,
  log: S.log.map(l => l.text || JSON.stringify(l)),
  turn: S.turn, ply: S.ply, winner: S.winner
})"""


def st(page):
    return page.evaluate(STATE)


def fixture(page, logistics=False, stacks=None, gold=None, move_count=1):
    page.evaluate(FIXTURE, {"logistics": logistics, "stacks": stacks or [],
                            "gold": gold, "moveCount": move_count})
    page.wait_for_timeout(120)


def tap(page, tile):
    page.click(f'#board [data-tile="{tile}"]')
    page.wait_for_timeout(120)


def clear_sel(page):
    # After a move the page keeps the stack selected (at the destination, or at
    # the source when it still has armies). A probe that must start from a
    # clean selection clears it, so it cannot pass by accidentally toggling the
    # selection off instead of being refused.
    page.evaluate("() => { ui.sel = null; render(); }")
    page.wait_for_timeout(80)


def set_count(page, n):
    # Selecting a stack sets ui.moveCount to ALL of its ready armies; a case
    # that must leave armies behind sets the number after the selection.
    page.evaluate("(n) => { ui.moveCount = n; render(); }", n)
    page.wait_for_timeout(80)


with sync_playwright() as p:
    browser = p.chromium.launch(args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1100, "height": 1700})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(TARGET)
    page.wait_for_timeout(500)
    # 0308: the title screen's New Game opens the Play setup directly (it used
    # to hop through the Menu screen), so the path is title -> Play -> board.
    page.click("#introPlayBtn"); page.wait_for_timeout(150)
    page.click('.opp-card[data-mode="computer"]'); page.wait_for_timeout(300)

    print(f"== split-stack tap test on {LABEL}: {TARGET}")

    # ---------------------------------------------------------------- 1
    print("== 1. split 3 -> move 1, then move the remaining 2 (Stephen's case)")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 3}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A2")
    d = st(page)
    check("the first move happened (2 left at A1, 1 at A2)",
          d["tiles"]["A1"]["armies"] == 2 and d["tiles"]["A2"]["armies"] == 1,
          f"A1={d['tiles']['A1']}, A2={d['tiles']['A2']}")
    check("A1 keeps 2 fresh armies (spent count is 0, not a tile flag)",
          d["spent"]["A1"] == 0 and d["ready"]["A1"] == 2,
          f"spent={d['spent']['A1']}, ready={d['ready']['A1']}")
    check("A2's arrival is spent", d["spent"]["A2"] == 1 and d["ready"]["A2"] == 0,
          f"spent={d['spent']['A2']}, ready={d['ready']['A2']}")
    clear_sel(page)
    tap(page, "A1")
    d = st(page)
    check("selecting the remainder highlights its neighbours again",
          d["reachable"] == ["A2", "B1"], str(d["reachable"]))
    set_count(page, 2); tap(page, "B1")
    d = st(page)
    check("the remaining 2 moved (A1 empty, B1 holds 2)",
          d["tiles"]["A1"]["armies"] == 0 and d["tiles"]["B1"]["armies"] == 2,
          f"A1={d['tiles']['A1']}, B1={d['tiles']['B1']}")
    check("two move lines were logged", d["moveLines"] == 2, str(d["moveLines"]))
    check("B1's arrival is spent, so it cannot move on", d["ready"]["B1"] == 0,
          str(d["ready"]["B1"]))
    clear_sel(page)
    tap(page, "B1")
    d = st(page)
    check("the spent stack at B1 highlights nothing", d["reachable"] == [], str(d["reachable"]))
    check("A1 is empty after the split completed", d["tiles"]["A1"]["armies"] == 0,
          str(d["tiles"]["A1"]))

    # ---------------------------------------------------------------- 2
    print("== 2. split, then assault with the remainder")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 12},
                          {"id": "B1", "owner": "ember", "armies": 1}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A2")
    d = st(page)
    check("the split move happened (11 left at A1)", d["tiles"]["A1"]["armies"] == 11,
          str(d["tiles"]["A1"]))
    clear_sel(page)
    tap(page, "A1")
    d = st(page)
    check("the remainder can still reach the enemy tile",
          "B1" in d["reachable"], str(d["reachable"]))
    tap(page, "B1")
    d = st(page)
    check("the enemy tap opened the attack panel", d["pending"] is not None,
          str(d["pending"])[:80])
    if d["pending"] is not None:
        page.click("#attackGo")
    page.wait_for_timeout(500)
    d = st(page)
    check("the assault resolved (B1 is nord)", d["tiles"]["B1"]["owner"] == "nord",
          str(d["tiles"]["B1"]))
    check("the stack that took B1 arrives fully spent",
          d["spent"]["B1"] == d["tiles"]["B1"]["armies"] > 0
          and d["ready"]["B1"] == 0,
          f"spent={d['spent']['B1']}, armies={d['tiles']['B1']['armies']}")
    # The assault is the stack's one action: whether survivors stayed at A1 or
    # every army moved in, nothing there is left movable.
    check("nothing is left movable at the assaulting tile",
          d["spent"]["A1"] == d["tiles"]["A1"]["armies"] and d["ready"]["A1"] == 0,
          f"spent={d['spent']['A1']}, armies={d['tiles']['A1']['armies']}")
    clear_sel(page)
    tap(page, "A1")
    d = st(page)
    check("the spent attacker highlights nothing", d["reachable"] == [], str(d["reachable"]))

    # ---------------------------------------------------------------- 3
    print("== 3. merge two unmoved stacks, then move the destination's count onward")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 2},
                          {"id": "A2", "owner": "nord", "armies": 2}])
    tap(page, "A1"); set_count(page, 2); tap(page, "A2")
    d = st(page)
    check("the merge happened (A2 holds 4, A1 empty)",
          d["tiles"]["A2"]["armies"] == 4 and d["tiles"]["A1"]["armies"] == 0,
          f"A1={d['tiles']['A1']}, A2={d['tiles']['A2']}")
    check("only the arrivals are spent: A2 keeps 2 ready (its original count)",
          d["spent"]["A2"] == 2 and d["ready"]["A2"] == 2,
          f"spent={d['spent']['A2']}, ready={d['ready']['A2']}")
    clear_sel(page)
    tap(page, "A2")
    d = st(page)
    check("the merged stack can move (Stephen's merge symptom)", "B2" in d["reachable"],
          str(d["reachable"]))
    set_count(page, 2); tap(page, "A3")
    d = st(page)
    check("it moved exactly its fresh count (2 left at A2, all spent)",
          d["tiles"]["A2"]["armies"] == 2 and d["spent"]["A2"] == 2
          and d["tiles"]["A3"]["armies"] == 2,
          f"A2={d['tiles']['A2']} spent={d['spent']['A2']} A3={d['tiles']['A3']}")
    check("no army is left movable on the merged tile", d["ready"]["A2"] == 0,
          str(d["ready"]["A2"]))
    check("the arrivals at A3 are spent too", d["ready"]["A3"] == 0, str(d["ready"]["A3"]))
    check("no leapfrog: only 2 armies ever moved out of A3",
          d["tiles"]["A3"]["armies"] == 2, str(d["tiles"]["A3"]))

    # ---------------------------------------------------------------- 4
    print("== 4. merge into a partially spent stack: only the fresh count is movable")
    fixture(page, stacks=[{"id": "A3", "owner": "nord", "armies": 2},
                          {"id": "A4", "owner": "nord", "armies": 3, "spent": 1}])
    d = st(page)
    check("the partially spent stack reports 2 ready of 3",
          d["ready"]["A4"] == 2 and d["spent"]["A4"] == 1,
          f"ready={d['ready']['A4']}, spent={d['spent']['A4']}")
    page.evaluate("() => { doMove('nord', 'A3', 'A4', 2, null); render(); }")
    page.wait_for_timeout(120)
    d = st(page)
    check("the merge added the 2 fresh armies (5 on A4, 3 spent)",
          d["tiles"]["A4"]["armies"] == 5 and d["spent"]["A4"] == 3,
          f"A4={d['tiles']['A4']} spent={d['spent']['A4']}")
    check("the merged stack's movable count is the destination's fresh 2",
          d["ready"]["A4"] == 2, str(d["ready"]["A4"]))
    page.evaluate("() => { doMove('nord', 'A4', 'B4', 2, null); render(); }")
    page.wait_for_timeout(120)
    d = st(page)
    check("it moved 2 and is now fully spent (3 left, 3 spent)",
          d["tiles"]["A4"]["armies"] == 3 and d["spent"]["A4"] == 3
          and d["ready"]["A4"] == 0,
          f"A4={d['tiles']['A4']} spent={d['spent']['A4']} ready={d['ready']['A4']}")

    # ---------------------------------------------------------------- 5
    print("== 5. a fully spent stack is spent; rollover clears the count; built armies")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 2}])
    tap(page, "A1"); set_count(page, 2); tap(page, "A2")
    d = st(page)
    check("moving the whole stack leaves the destination fully spent",
          d["spent"]["A2"] == 2 and d["ready"]["A2"] == 0,
          f"spent={d['spent']['A2']}, ready={d['ready']['A2']}")
    page.evaluate("() => { endPly(); endPly(); }")
    page.wait_for_timeout(150)
    d = st(page)
    check("after a full round the stack is fresh again (turn back to nord)",
          d["turn"] == "nord", d["turn"])
    check("the spent count was cleared for the incoming side",
          d["spent"]["A2"] == 0 and d["ready"]["A2"] == 2,
          f"spent={d['spent']['A2']}, ready={d['ready']['A2']}")

    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 2,
                           "capitalSide": "nord"}], gold=10)
    d0 = st(page)
    page.evaluate("() => { doBuild('nord', 'A1', 1); render(); }")
    page.wait_for_timeout(120)
    d = st(page)
    check("the build added one army", d["tiles"]["A1"]["armies"] == d0["tiles"]["A1"]["armies"] + 1,
          f"{d0['tiles']['A1']['armies']} -> {d['tiles']['A1']['armies']}")
    check("the newly built army adds no ready armies",
          d["ready"]["A1"] == d0["ready"]["A1"], f"{d0['ready']['A1']} -> {d['ready']['A1']}")
    page.evaluate("() => { endPly(); endPly(); render(); }")
    page.wait_for_timeout(150)
    d = st(page)
    check("next turn the built army can move", d["ready"]["A1"] == d["tiles"]["A1"]["armies"],
          f"ready={d['ready']['A1']}, armies={d['tiles']['A1']['armies']}")

    # ---------------------------------------------------------------- 6
    print("== 6. share codes carry the counts; v3 marker and PC1 still load")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 3}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A2")
    page.evaluate("""() => {
      window.__code = encodeState();
      var b64 = window.__code.slice(4).replace(/-/g, '+').replace(/_/g, '/');
      while (b64.length % 4) b64 += '=';
      var slim = JSON.parse(decodeURIComponent(escape(atob(b64))));
      // A 0306-era code: version 3 and the old 1-per-tile spent marker.
      slim.v = 3; slim.spent = { A2: 1 };
      window.__legacyMarker = 'PC3.' + btoa(unescape(encodeURIComponent(JSON.stringify(slim))))
        .replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
      // A code with no spent map at all (pre-0306).
      delete slim.spent;
      window.__legacyCode = 'PC3.' + btoa(unescape(encodeURIComponent(JSON.stringify(slim))))
        .replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
    }""")
    code = page.evaluate("() => window.__code")
    d = page.evaluate("""() => { S = decodeState(window.__code);
        return { version: window.__code.slice(0, 4), a1spent: S.tiles['A1'].spent,
                 a1ready: movable(S.tiles['A1']), a1armies: S.tiles['A1'].armies,
                 a2spent: S.tiles['A2'].spent }; }""")
    check("the code decoded (PC3)", d["version"] == "PC3." and d["a1armies"] == 2, str(d))
    check("the split state survives the round trip: A1 fresh, A2 spent",
          d["a1spent"] == 0 and d["a1ready"] == 2 and d["a2spent"] == 1, str(d))
    legacy = page.evaluate("""() => { S = decodeState(window.__legacyMarker);
        return { a2spent: S.tiles['A2'].spent, a2ready: movable(S.tiles['A2']),
                 a2armies: S.tiles['A2'].armies }; }""")
    check("a v3 marker code loads as a fully spent stack",
          legacy["a2spent"] == legacy["a2armies"] == 1 and legacy["a2ready"] == 0, str(legacy))
    fresh = page.evaluate("""() => { S = decodeState(window.__legacyCode);
        return { a2spent: S.tiles['A2'].spent, a2ready: movable(S.tiles['A2']) }; }""")
    check("control: the same code without a spent map decodes fresh",
          fresh["a2spent"] == 0 and fresh["a2ready"] == 1, str(fresh))

    # v1.0 boards keep the legacy PC1 codec -- the counts must survive that
    # path too.
    legacy_game = page.evaluate("""() => {
      S = newState(fixedLayout(V10_SHAPE));
      S.fog = null; S.turn = 'nord'; S.ply = 1; S.winner = null; S.log = [];
      S.techs = { nord: [], ember: [] }; S.researchedPly = { nord: 0, ember: 0 };
      Object.keys(S.tiles).forEach(function (id) {
        S.tiles[id].owner = null; S.tiles[id].armies = 0; S.tiles[id].immobile = 0;
        S.tiles[id].spent = 0; S.tiles[id].militia = 0; S.tiles[id].barbarians = 0;
      });
      S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 3;
      doMove('nord', 'A1', 'A2', 1, null);
      var code = encodeState();
      S = decodeState(code);
      return { prefix: code.slice(0, 4), a1spent: S.tiles['A1'].spent,
               a1ready: movable(S.tiles['A1']), a1armies: S.tiles['A1'].armies,
               a2spent: S.tiles['A2'].spent, rows: boardShape().rows, cols: boardShape().cols };
    }""")
    check("a v1.0 game encodes as a legacy PC1 code", legacy_game["prefix"] == "PC1.",
          str(legacy_game))
    check("the legacy code carries the split counts too (A1 fresh 2, A2 spent 1)",
          legacy_game["a1armies"] == 2 and legacy_game["a1spent"] == 0
          and legacy_game["a1ready"] == 2 and legacy_game["a2spent"] == 1,
          str(legacy_game))

    # ---------------------------------------------------------------- 7
    print("== 7. Juno mode: the page's spent counts reach the engine as counts")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 3,
                           "capitalSide": "nord"},
                          {"id": "G7", "owner": "ember", "armies": 3,
                           "capitalSide": "ember"}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A2")
    payload = page.evaluate("() => statePayload('nord')")
    snapshot = {"payload": payload, "from": "A1", "to": "A2"}
    scratch = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_moved-payload.json")
    with open(scratch, "w") as fh:
        json.dump(snapshot, fh)
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                    "..", "pocket-conquest-bridge")))
    try:
        import game_state
        capitals = game_state.capital_mapping_from_page(payload)
        pos = game_state.engine_position_from_page(payload, "S", capitals)
        grid = pos["grid"]
        check(f"the bridge accepted the page state ({len(grid)} tiles)", len(grid) == 49, str(len(grid)))
        check("the split source converts to engine spent=0 with 2 movable armies",
              grid["A1"]["spent"] == 0 and grid["A1"]["armies"] == 2,
              str(grid["A1"]))
        check("the arrival converts to engine spent=1",
              grid["A2"]["spent"] == 1 and grid["A2"]["armies"] == 1, str(grid["A2"]))
        check("the page sends the counts on the wire",
              payload["board"]["A1"].get("spent") == 0
              and payload["board"]["A2"].get("spent") == 1
              and payload["board"]["A1"]["ready"] == 2,
              f"A1={payload['board']['A1']}, A2={payload['board']['A2']}")
    finally:
        try:
            os.remove(scratch)
        except OSError:
            pass
    # And the other direction: when the bridge hands the turn back, the page's
    # own spent counts must clear for the side to move (adoptState), or a tile
    # spent before the turn was sent stays blocked next turn.
    back = page.evaluate("""() => {
      var spentBefore = S.tiles['A2'].spent;
      var remote = { tiles: {}, gold: { nord: 10, ember: 10 }, turn: 'nord', ply: S.ply + 1 };
      Object.keys(S.tiles).forEach(function (id) {
        remote.tiles[id] = { owner: S.tiles[id].owner, armies: S.tiles[id].armies,
                             immobile: 0, spent: S.tiles[id].spent || 0 };
      });
      adoptState(remote);
      return { spentBefore: spentBefore, a2spent: S.tiles['A2'].spent,
               a2ready: movable(S.tiles['A2']), a2armies: S.tiles['A2'].armies, turn: S.turn };
    }""")
    check("the local stack was spent before the bridge answered", back["spentBefore"] == 1,
          str(back))
    check("adopting the handed-back turn clears the page's spent count",
          back["a2spent"] == 0 and back["a2ready"] == back["a2armies"] == 1
          and back["turn"] == "nord", str(back))

    # ---------------------------------------------------------------- 8
    print("== 8. Built-in computer: no stack moves twice in a ply; a full game completes")
    fixture(page, stacks=[{"id": "A1", "owner": "ember", "armies": 5},
                          {"id": "C4", "owner": "ember", "armies": 3},
                          {"id": "G7", "owner": "nord", "armies": 2,
                           "capitalSide": "nord"}])
    page.evaluate("() => { S.turn = 'ember'; S.log = []; aiTakeTurn(); render(); }")
    page.wait_for_timeout(200)
    d = st(page)
    # "At most once per stack per turn" is the invariant -- an AI stack may
    # legitimately choose to stay put, so "every stack spent" is not it.
    dupes = page.evaluate("""() => {
      var seen = {}, dup = [];
      S.log.filter(l => l.kind === 'move').forEach(function (l) {
        var m = /moves \\d+ from ([A-G]\\d)/.exec(l.text || '');
        if (!m) return;
        if (seen[m[1]]) dup.push(m[1]); else seen[m[1]] = 1;
      });
      return { dup: dup, sources: Object.keys(seen) };
    }""")
    check("no AI stack moved twice in one turn", dupes["dup"] == [], str(dupes))
    check("the AI did move (at least one move line)", d["moveLines"] > 0, str(d["moveLines"]))

    scripted = page.evaluate("""() => {
      S = newState(fixedLayout(V11_SHAPE));
      S.fog = null; S.turn = 'nord'; S.ply = 1; S.winner = null; S.log = [];
      S.techs = { nord: [], ember: [] }; S.researchedPly = { nord: 0, ember: 0 };
      Object.keys(S.tiles).forEach(function (id) {
        S.tiles[id] = { id: id, terrain: 'plains', name: '', owner: null, armies: 0,
                        immobile: 0, spent: 0, acquiredPly: 0, capitalSide: null,
                        militia: 0, treasure: null, camp: false, barbarians: 0 };
      });
      S.tiles['A1'].owner = 'nord'; S.tiles['A1'].terrain = 'capital'; S.tiles['A1'].capitalSide = 'nord';
      S.tiles['A1'].armies = 4;
      S.tiles['G7'].owner = 'ember'; S.tiles['G7'].terrain = 'capital'; S.tiles['G7'].capitalSide = 'ember';
      S.tiles['G7'].armies = 4;
      S.gold = { nord: 20, ember: 20 };
      ui.mode = 'computer'; ui.sel = null;
      function readyOf(side) {
        return Object.keys(S.tiles).filter(function (id) {
          var t = S.tiles[id]; return t.owner === side && movable(t) > 0 && t.armies > 0; });
      }
      var plies = 0, moves = 0;
      for (var i = 0; i < 40 && !S.winner; i++) {
        // Nord: a scripted mover -- the strongest ready stack steps or attacks
        // toward the ember capital, one move per stack by construction.
        var mine = readyOf('nord');
        mine.slice().forEach(function (id) {
          var t = S.tiles[id];
          if (S.winner || movable(t) <= 0) return;
          var ns = neighbors(id), best = null;
          ns.forEach(function (n) {
            var nt = S.tiles[n];
            if (isAttackTarget(nt, 'nord')) { if (!best || defenseOf(nt) < defenseOf(S.tiles[best])) best = n; return; }
            if (!best || manhattan(n, 'G7') < manhattan(best, 'G7')) best = n;
          });
          if (best && doMove('nord', id, best, movable(t), null)) moves++;
        });
        endPly(); plies++;
        aiTakeTurn();
        endPly(); plies++;
      }
      // At most one move per stack per ply, for both sides, over the whole game.
      var seen = {}, dup = [];
      S.log.filter(l => l.kind === 'move').forEach(function (l) {
        var m = /moves \\d+ from ([A-G]\\d)/.exec(l.text || '');
        if (!m) return;
        var k = l.ply + ':' + m[1];
        if (seen[k]) dup.push(k); else seen[k] = 1;
      });
      return { plies: plies, winner: S.winner, moves: moves, dup: dup,
               armiesOnBoard: Object.keys(S.tiles).reduce(function (n, id) { return n + S.tiles[id].armies; }, 0) };
    }""")
    check("the scripted AI-vs-AI game ran to a winner or the ply cap without a JS error",
          scripted.get("plies", 0) >= 40 or bool(scripted.get("winner")), str(scripted))
    check("no stack on either side moved twice in one ply over the whole game",
          scripted.get("dup") == [], str(scripted.get("dup"))[:200])
    check("the scripted mover actually moved stacks", scripted.get("moves", 0) > 0,
          str(scripted.get("moves")))

    check("no JS page errors", errors == [], str(errors)[:300])

    ctx.close()
    browser.close()

print()
print(f"RESULT: {'ALL PASS' if not fails else str(len(fails)) + ' FAIL(S)'}")
for f in fails:
    print("  - " + f)
sys.exit(0 if not fails else 1)
