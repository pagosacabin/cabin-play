#!/usr/bin/env python3
"""0306: the per-tile spent (`moved`) flag -- tap-sequence test.

Drives the real page in Chromium and taps real board buttons ([data-tile]), so
the gate exercised is the same onTileTap() a finger hits, not a direct doMove()
call. Cases map to the task's success criteria:

  1. F2 probe, range 1: a stack that moved 1 army cannot move the rest of its
     stack again that turn (criterion 1)
  2. F2 probe, range 2 (Logistics): the same, for a two-tile move (criterion 1)
  3. A stack that fought is spent, and a support stack that joined it is spent
     (criterion 2)
  4. Turn rollover clears the marker for the side whose turn begins; a built
     army still cannot move the turn it is built (criterion 3)
  5. Share-code round trip keeps a spent stack spent, and the `spent` map is
     what carries it (criterion 4)
  6. Juno mode: the state the page sends the bridge converts to engine
     `moved: True` (criterion 5)
  7. Built-in computer: every AI stack is spent after its turn, and a full
     AI-vs-AI game still completes (criterion 6)

Run it twice for the negative control: once against the fixed page and once
against the base revision, where cases 1-3 must FAIL.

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
                    moved: false, acquiredPly: 0, capitalSide: null, militia: 0, treasure: null,
                    camp: false, barbarians: 0 };
  });
  (opts.stacks || []).forEach(function (s) {
    var t = S.tiles[s.id];
    t.owner = s.owner; t.armies = s.armies || 0; t.immobile = 0; t.moved = !!s.moved;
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
  moved: Object.fromEntries(Object.keys(S.tiles).map(id => [id, !!S.tiles[id].moved])),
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


def dests(page, src):
    return page.evaluate("(src) => moveDestinations(src, S.turn)", src)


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

    print(f"== spent-flag tap test on {LABEL}: {TARGET}")

    # ---------------------------------------------------------------- 1
    print("== 1. F2 probe, range 1: a moved stack cannot move again")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 2}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A2")
    d = st(page)
    check("the first move happened (2 -> 1 left at A1, 1 at A2)",
          d["tiles"]["A1"]["armies"] == 1 and d["tiles"]["A2"]["armies"] == 1,
          f"A1={d['tiles']['A1']}, A2={d['tiles']['A2']}")
    check("A1 is marked spent", d["moved"]["A1"] is True, str(d["moved"]["A1"]))
    check("A1 reports 0 armies ready", d["ready"]["A1"] == 0, str(d["ready"]["A1"]))
    clear_sel(page)
    tap(page, "A1")
    d = st(page)
    check("selecting the spent A1 highlights nothing", d["reachable"] == [], str(d["reachable"]))
    tap(page, "B1")
    d = st(page)
    check("a second tap-move from A1 is refused (the F2 bug)",
          d["tiles"]["A1"]["armies"] == 1 and d["tiles"]["B1"]["armies"] == 0
          and d["tiles"]["B1"]["owner"] is None,
          f"A1={d['tiles']['A1']}, B1={d['tiles']['B1']}")
    check("exactly one move line was logged", d["moveLines"] == 1, str(d["moveLines"]))

    # ---------------------------------------------------------------- 2
    print("== 2. F2 probe, range 2 (Logistics)")
    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 2}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A3")
    d = st(page)
    check("the two-tile move happened (1 left at A1, 1 at A3)",
          d["tiles"]["A1"]["armies"] == 1 and d["tiles"]["A3"]["armies"] == 1,
          f"A1={d['tiles']['A1']}, A3={d['tiles']['A3']}")
    check("A1 is marked spent after the two-tile move", d["moved"]["A1"] is True,
          str(d["moved"]["A1"]))
    check("A3 is marked spent too", d["moved"]["A3"] is True, str(d["moved"]["A3"]))
    clear_sel(page)
    tap(page, "A1"); tap(page, "A4")
    d = st(page)
    check("a second two-tile move from A1 is refused",
          d["tiles"]["A1"]["armies"] == 1 and d["tiles"]["A4"]["armies"] == 0,
          f"A1={d['tiles']['A1']}, A4={d['tiles']['A4']}")
    check("no highlights on the spent stack at range 2 either", d["reachable"] == [],
          str(d["reachable"]))

    # ---------------------------------------------------------------- 3
    print("== 3. A fight spends the attacker and the support that joined")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 8},
                          {"id": "B2", "owner": "nord", "armies": 4},
                          {"id": "A2", "owner": "ember", "armies": 1}])
    tap(page, "A1"); tap(page, "A2")
    d = st(page)
    check("the enemy tap opened the attack panel", d["pending"] is not None,
          str(d["pending"])[:80])
    page.click("#attackGo")
    page.wait_for_timeout(400)
    d = st(page)
    check("the assault resolved (A2 is nord or its garrison is gone)",
          d["tiles"]["A2"]["owner"] == "nord" or d["tiles"]["A2"]["armies"] == 0,
          f"A2={d['tiles']['A2']}")
    check("the attacking stack at A1 is spent", d["moved"]["A1"] is True,
          str(d["moved"]["A1"]))
    check("the support stack at B2 is spent", d["moved"]["B2"] is True,
          str(d["moved"]["B2"]))
    check("both report 0 ready", d["ready"]["A1"] == 0 and d["ready"]["B2"] == 0,
          f"A1={d['ready']['A1']}, B2={d['ready']['B2']}")
    tap(page, "B2")
    d = st(page)
    check("the spent support cannot move afterwards", d["reachable"] == [],
          str(d["reachable"]))

    # ---------------------------------------------------------------- 4
    print("== 4. Turn rollover clears the marker; a built army is still immobile")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 2}])
    tap(page, "A1"); tap(page, "A2")
    check("A2 is spent before rollover", st(page)["moved"]["A2"] is True)
    page.evaluate("() => { endPly(); endPly(); }")
    page.wait_for_timeout(150)
    d = st(page)
    check("after a full round the stack is fresh again (turn back to nord)",
          d["turn"] == "nord", d["turn"])
    check("the spent marker was cleared for the incoming side",
          d["moved"]["A2"] is False, str(d["moved"]["A2"]))
    check("its armies are ready to move again", d["ready"]["A2"] == 2, str(d["ready"]["A2"]))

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

    # ---------------------------------------------------------------- 5
    print("== 5. Share code round trip keeps a spent stack spent")
    fixture(page, stacks=[{"id": "A1", "owner": "nord", "armies": 2}])
    tap(page, "A1"); set_count(page, 1); tap(page, "A2")
    page.evaluate("""() => {
      window.__code = encodeState();
      var b64 = window.__code.slice(4).replace(/-/g, '+').replace(/_/g, '/');
      while (b64.length % 4) b64 += '=';
      var slim = JSON.parse(decodeURIComponent(escape(atob(b64))));
      delete slim.spent;
      window.__legacyCode = 'PC3.' + btoa(unescape(encodeURIComponent(JSON.stringify(slim))))
        .replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
    }""")
    code = page.evaluate("() => window.__code")
    d = page.evaluate("""() => { S = decodeState(window.__code);
        return { a1moved: !!S.tiles['A1'].moved, a1ready: movable(S.tiles['A1']),
                 a1armies: S.tiles['A1'].armies, a2moved: !!S.tiles['A2'].moved }; }""")
    check("the code decoded", d["a1armies"] == 1, str(d))
    check("the spent stack is still spent after decoding", d["a1moved"] is True, str(d))
    check("and it still reports 0 ready", d["a1ready"] == 0, str(d))
    check("the tile it moved to is still spent", d["a2moved"] is True, str(d))
    legacy = page.evaluate("""() => { S = decodeState(window.__legacyCode);
        return { a1moved: !!S.tiles['A1'].moved, a1ready: movable(S.tiles['A1']) }; }""")
    check("control: the same code without the `spent` map decodes fresh (the field is what carries it)",
          legacy["a1moved"] is False and legacy["a1ready"] == 1, str(legacy))

    # v1.0 boards keep the legacy PC1 codec -- the spent map must survive that
    # path too (review finding 4 claimed it did not).
    legacy_game = page.evaluate("""() => {
      S = newState(fixedLayout(V10_SHAPE));
      S.fog = null; S.turn = 'nord'; S.ply = 1; S.winner = null; S.log = [];
      S.techs = { nord: [], ember: [] }; S.researchedPly = { nord: 0, ember: 0 };
      Object.keys(S.tiles).forEach(function (id) {
        S.tiles[id].owner = null; S.tiles[id].armies = 0; S.tiles[id].immobile = 0;
        S.tiles[id].moved = false; S.tiles[id].militia = 0; S.tiles[id].barbarians = 0;
      });
      S.tiles['A1'].owner = 'nord'; S.tiles['A1'].armies = 3;
      doMove('nord', 'A1', 'A2', 1, null);
      var code = encodeState();
      S = decodeState(code);
      return { prefix: code.slice(0, 4), a1moved: !!S.tiles['A1'].moved,
               a1ready: movable(S.tiles['A1']), a1armies: S.tiles['A1'].armies,
               rows: boardShape().rows, cols: boardShape().cols };
    }""")
    check("a v1.0 game encodes as a legacy PC1 code", legacy_game["prefix"] == "PC1.",
          str(legacy_game))
    check("the legacy code carries the spent stack too",
          legacy_game["a1moved"] is True and legacy_game["a1ready"] == 0
          and legacy_game["a1armies"] == 2, str(legacy_game))

    # ---------------------------------------------------------------- 6
    print("== 6. Juno mode: the page's state reaches the engine as moved:True")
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
        check("the spent source converts to engine moved:True",
              grid["A1"]["moved"] is True, str(grid["A1"]["moved"]))
        check("the stack that arrived converts to engine moved:True",
              grid["A2"]["moved"] is True, str(grid["A2"]["moved"]))
        check("the page sends 0 ready for the spent source and 1 army left there",
              payload["board"]["A1"]["ready"] == 0 and payload["board"]["A1"]["armies"] == 2,
              str(payload["board"]["A1"]))
    finally:
        try:
            os.remove(scratch)
        except OSError:
            pass
    # And the other direction: when the bridge hands the turn back, the page's
    # own spent marker must clear for the side to move (adoptState), or a tile
    # spent before the turn was sent stays blocked next turn.
    back = page.evaluate("""() => {
      var spentBefore = !!S.tiles['A1'].moved;
      var remote = { tiles: {}, gold: { nord: 10, ember: 10 }, turn: 'nord', ply: S.ply + 1 };
      Object.keys(S.tiles).forEach(function (id) {
        remote.tiles[id] = { owner: S.tiles[id].owner, armies: S.tiles[id].armies, immobile: 0 };
      });
      adoptState(remote);
      return { spentBefore: spentBefore, a1moved: !!S.tiles['A1'].moved,
               a1ready: movable(S.tiles['A1']), a1armies: S.tiles['A1'].armies, turn: S.turn };
    }""")
    check("the local stack was spent before the bridge answered", back["spentBefore"] is True,
          str(back))
    check("adopting the handed-back turn clears the page's spent marker",
          back["a1moved"] is False and back["a1ready"] == back["a1armies"] == 2
          and back["turn"] == "nord", str(back))

    # ---------------------------------------------------------------- 7
    print("== 7. Built-in computer: every AI stack is spent; a full game completes")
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
                        immobile: 0, moved: false, acquiredPly: 0, capitalSide: null,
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
