#!/usr/bin/env python3
"""0305: tap-sequence test for the Logistics two-tile move.

Drives the real page in Chromium and taps real board buttons ([data-tile]),
so this exercises the same onTileTap() path a finger does -- not a direct
doMove() call.

Cases map to the task's success criteria:
  1. Logistics: a straight two-tile destination tap executes the move (C1)
  2. Logistics: an L-shaped (turn) two-tile path executes (C1)
  3. Range-1 unchanged: plain move, attack panel, deselect, select own stack (C2)
  4. Two-tile move cannot end on a fight tile, and a fight on the intermediate
     tile blocks the path (C3)
  5. No pincer on a two-tile move: doMove refuses a support, and the tap path
     never opens the attack panel for a range-2 destination (C3)
  6. Fog: a two-tile move is offered only when the whole path is revealed (0401,
     Stephen's rule 2026-12-14): a face-down destination is not offered and the tap
     moves nothing; revealed path control -> the same tap moves (C4)
  7. Without Logistics: no range-2 highlight, and a range-2 tap does not move (C5)
  8. Highlight/tap agreement: every tile renderBoard() marks reachable is a tile
     a tap will move to (the bug was exactly this disagreement) (C1/C5)

Usage: /usr/bin/python3 verify_taps.py <url> [label]
Exit 0 only when every check passes.
"""
import sys
from playwright.sync_api import sync_playwright

TARGET = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8977/index.html"
LABEL = sys.argv[2] if len(sys.argv) > 2 else "page"

fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""), flush=True)
    if not cond:
        fails.append(name)


# Reset the board to a controlled plains field; every case then places only what
# it asserts on. Fog is cleared unless the case sets it.
FIXTURE = """(opts) => {
  S = newState(fixedLayout(V11_SHAPE));
  S.fog = null; S.turn = 'nord'; S.ply = 1; S.winner = null; S.log = [];
  S.techs = { nord: opts.logistics ? ['logistics'] : [], ember: [] };
  S.researchedPly = { nord: 0, ember: 0 };
  Object.keys(S.tiles).forEach(function (id) {
    S.tiles[id] = { id: id, terrain: 'plains', name: '', owner: null, armies: 0, immobile: 0,
                    acquiredPly: 0, capitalSide: null, militia: 0, treasure: null,
                    camp: false, barbarians: 0 };
  });
  (opts.stacks || []).forEach(function (s) {
    var t = S.tiles[s.id];
    t.owner = s.owner; t.armies = s.armies || 0; t.immobile = 0;
    if (s.terrain) t.terrain = s.terrain;
    if (s.militia) { t.militia = s.militia; t.terrain = 'town'; }
    if (s.barbarians) t.barbarians = s.barbarians;
  });
  if (opts.fog) S.fog = { nord: opts.fog, ember: [] };
  ui.mode = 'computer'; ui.sel = null; ui.pendingAttack = null; ui.assault = null;
  ui.locked = false; ui.busy = false; ui.newGameArmed = false; ui.moveCount = 1;
  render();
  return true;
}"""

STATE = """() => ({
  sel: ui.sel, pending: ui.pendingAttack,
  reachable: Array.from(document.querySelectorAll('#board [data-tile].reachable'))
                  .map(e => e.getAttribute('data-tile')).sort(),
  fogged: Array.from(document.querySelectorAll('#board [data-tile].fog'))
                .map(e => e.getAttribute('data-tile')).sort(),
  tiles: Object.fromEntries(Object.keys(S.tiles).map(id => [id, {
    owner: S.tiles[id].owner, armies: S.tiles[id].armies, terrain: S.tiles[id].terrain,
    barbarians: S.tiles[id].barbarians, militia: S.tiles[id].militia }])),
  log: S.log.map(l => l.text || JSON.stringify(l)),
  fogNord: S.fog ? S.fog.nord.slice().sort() : null
})"""


def st(page):
    return page.evaluate(STATE)


def fixture(page, logistics=False, stacks=None, fog=None):
    page.evaluate(FIXTURE, {"logistics": logistics, "stacks": stacks or [], "fog": fog})
    page.wait_for_timeout(120)


def tap(page, tile):
    page.click(f'#board [data-tile="{tile}"]')
    page.wait_for_timeout(120)


def dests(page, src):
    return page.evaluate(
        "(src) => moveDestinations(src, S.turn)", src)


with sync_playwright() as p:
    browser = p.chromium.launch(args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1100, "height": 1700})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(TARGET)
    page.wait_for_timeout(500)
    # Reach the game screen through the UI so the board is visible and clickable.
    # 0308: the title screen's New Game opens the Play setup directly (it used
    # to hop through the Menu screen), so the path is title -> Play -> board.
    page.click("#introPlayBtn"); page.wait_for_timeout(150)
    page.click('.opp-card[data-mode="computer"]'); page.wait_for_timeout(300)

    print(f"== tap-sequence test on {LABEL}: {TARGET}")

    # ---------------------------------------------------------------- 1 & 2
    print("== 1. Logistics: straight two-tile destination tap")
    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3}])
    tap(page, "A1")
    d = st(page)
    check("A1 selected by tap", d["sel"] == "A1", str(d["sel"]))
    check("A3 highlighted as reachable at range 2", "A3" in d["reachable"], str(d["reachable"]))
    tap(page, "A3")
    d = st(page)
    check("tap on A3 executes the two-tile move",
          d["tiles"]["A3"]["owner"] == "nord" and d["tiles"]["A3"]["armies"] == 3
          and d["tiles"]["A1"]["armies"] == 0,
          f"A3={d['tiles']['A3']}, A1={d['tiles']['A1']}")
    check("the tap did not merely deselect (bug signature)",
          d["sel"] is not None, str(d["sel"]))
    check("a move line was logged", any(" to A3" in t for t in d["log"]), str(d["log"])[-1:] or "")

    print("== 2. Logistics: L-shaped (turn) two-tile path")
    fixture(page, logistics=True, stacks=[{"id": "C1", "owner": "nord", "armies": 2}])
    tap(page, "C1")
    d = st(page)
    check("D2 highlighted (turn path C1-D1-D2)", "D2" in d["reachable"], str(d["reachable"]))
    check("D2 is a range-2 destination in the model", dests(page, "C1").get("D2") == 2,
          str(dests(page, "C1")))
    tap(page, "D2")
    d = st(page)
    check("tap on D2 executes the L-shaped move",
          d["tiles"]["D2"]["owner"] == "nord" and d["tiles"]["D2"]["armies"] == 2
          and d["tiles"]["C1"]["armies"] == 0,
          f"D2={d['tiles']['D2']}, C1={d['tiles']['C1']}")

    # ---------------------------------------------------------------- 3
    print("== 3. Range-1 behaviour unchanged")
    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3}])
    tap(page, "A1"); tap(page, "A2")
    d = st(page)
    check("range-1 plain move still works",
          d["tiles"]["A2"]["owner"] == "nord" and d["tiles"]["A2"]["armies"] == 3,
          str(d["tiles"]["A2"]))

    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "A2", "owner": "ember", "armies": 2},
                                          {"id": "B2", "owner": "nord", "armies": 2}])
    tap(page, "A1")
    d = st(page)
    check("an adjacent enemy is a range-1 tap target (attack, not a move)",
          "A2" in d["reachable"], str(d["reachable"]))
    tap(page, "A2")
    d = st(page)
    check("range-1 tap on an enemy opens the attack panel", d["pending"] is not None,
          str(d["pending"])[:80])
    check("attack sources from A1 to A2",
          bool(d["pending"]) and d["pending"].get("from") == "A1" and d["pending"].get("to") == "A2",
          str(d["pending"])[:120])
    check("pincer support offered at range 1", bool(d["pending"]) and "B2" in (d["pending"].get("supports") or []),
          str(d["pending"].get("supports") if d["pending"] else None))
    check("no move happened on the attack tap", d["tiles"]["A2"]["owner"] == "ember",
          str(d["tiles"]["A2"]))

    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "B1", "owner": "nord", "armies": 2}])
    tap(page, "B1")
    check("tap on an own stack selects it", st(page)["sel"] == "B1", str(st(page)["sel"]))
    tap(page, "B1")
    check("tap on the selected tile deselects", st(page)["sel"] is None, str(st(page)["sel"]))

    # ---------------------------------------------------------------- 4
    print("== 4. Two-tile move vs a fight tile")
    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "A3", "owner": "ember", "armies": 2}])
    tap(page, "A1")
    d = st(page)
    check("a fight tile at range 2 is not a destination", "A3" not in d["reachable"], str(d["reachable"]))
    tap(page, "A3")
    d = st(page)
    check("tap on that tile does not move the stack",
          d["tiles"]["A1"]["armies"] == 3 and d["tiles"]["A3"]["owner"] == "ember",
          f"A1={d['tiles']['A1']}, A3={d['tiles']['A3']}")
    check("no two-tile attack panel was opened",
          d["pending"] is None or d["pending"].get("to") != "A3", str(d["pending"])[:80])

    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "A2", "owner": "ember", "armies": 2}])
    tap(page, "A1")
    d = st(page)
    check("a fight on the intermediate tile blocks the path past it",
          "A3" not in d["reachable"], str(d["reachable"]))

    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "A3", "barbarians": 2, "owner": None}])
    tap(page, "A1")
    check("a barbarian stack at range 2 is not a destination",
          "A3" not in st(page)["reachable"], str(st(page)["reachable"]))

    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "A3", "militia": 2, "owner": "neutral"}])
    tap(page, "A1")
    check("a militia town at range 2 is not a destination",
          "A3" not in st(page)["reachable"], str(st(page)["reachable"]))

    # ---------------------------------------------------------------- 5
    print("== 5. No pincer support on a two-tile move")
    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 3},
                                          {"id": "B3", "owner": "nord", "armies": 2}])
    refused = page.evaluate(
        "() => doMove('nord', 'A1', 'A3', 1, 'B3')")
    check("doMove refuses a support on a range-2 move", refused is False, str(refused))
    d = st(page)
    check("the refused two-tile pincer left the board untouched",
          d["tiles"]["A1"]["armies"] == 3 and d["tiles"]["A3"]["armies"] == 0,
          f"A1={d['tiles']['A1']}, A3={d['tiles']['A3']}")
    tap(page, "A1"); tap(page, "A3")
    d = st(page)
    check("a plain tap-move to that tile still works (no support attached)",
          d["tiles"]["A3"]["owner"] == "nord" and d["tiles"]["A3"]["armies"] == 3,
          str(d["tiles"]["A3"]))
    check("no attack panel for a range-2 destination", d["pending"] is None, str(d["pending"])[:60])

    # ---------------------------------------------------------------- 6
    print("== 6. Fog: a two-tile move is offered only when the whole path is revealed")
    # 0401 (Stephen's rule, 2026-12-14): the human is offered a two-tile Logistics
    # destination only when the source, the intermediate and the destination are all
    # revealed -- a face-down tile is never a range-2 destination (range 1 onto a
    # face-down neighbour is unchanged: case 8 and 0401's case e cover that). Tapping
    # the withheld tile moves nothing. Once the path is revealed the same tap moves.
    fixture(page, logistics=True, fog=["A1", "A2"],
            stacks=[{"id": "A1", "owner": "nord", "armies": 2},
                    {"id": "A3", "owner": "ember", "armies": 0, "terrain": "plains"}])
    d = st(page)
    check("A3 starts face-down (test is not vacuous)", "A3" in d["fogged"], str(d["fogged"]))
    tap(page, "A1")
    d = st(page)
    check("a stack can be selected on a revealed tile", d["sel"] == "A1", str(d["sel"]))
    human = page.evaluate("() => moveDestinationsHuman('A1', 'nord')")
    check("the face-down tile is NOT offered at range 2 (the whole path must be revealed)",
          human.get("A3") is None, str(human))
    check("the face-down tile still is a range-2 destination in the true-state model",
          dests(page, "A1").get("A3") == 2, str(dests(page, "A1")))
    check("face-down tiles carry no .reachable class (pre-existing render path)",
          "A3" not in d["reachable"] and "A3" in d["fogged"], str(d["reachable"]))
    tap(page, "A3")
    d = st(page)
    check("tapping the withheld tile moves nothing and keeps the selection",
          d["tiles"]["A3"]["owner"] == "ember" and d["tiles"]["A3"]["armies"] == 0
          and "A3" in d["fogged"] and d["sel"] == "A1",
          "A3=%s sel=%s" % (d["tiles"]["A3"], d["sel"]))
    # control: reveal the whole path -> the same tap executes the two-tile move
    fixture(page, logistics=True, fog=["A1", "A2", "A3"],
            stacks=[{"id": "A1", "owner": "nord", "armies": 2},
                    {"id": "A3", "owner": "ember", "armies": 0, "terrain": "plains"}])
    tap(page, "A1"); tap(page, "A3")
    d = st(page)
    check("control: with the whole path revealed the two-tile tap moves",
          d["tiles"]["A3"]["owner"] == "nord" and d["tiles"]["A3"]["armies"] == 2,
          str(d["tiles"]["A3"]))

    # ---------------------------------------------------------------- 7
    print("== 7. Without Logistics nothing changes")
    fixture(page, logistics=False, stacks=[{"id": "A1", "owner": "nord", "armies": 3}])
    tap(page, "A1")
    d = st(page)
    check("no range-2 highlight without Logistics", "A3" not in d["reachable"], str(d["reachable"]))
    check("only the orthogonal neighbours are reachable",
          d["reachable"] == ["A2", "B1"], str(d["reachable"]))
    tap(page, "A3")
    d = st(page)
    check("a range-2 tap without Logistics does not move",
          d["tiles"]["A1"]["armies"] == 3 and d["tiles"]["A3"]["owner"] is None,
          f"A1={d['tiles']['A1']}, A3={d['tiles']['A3']}")

    # ---------------------------------------------------------------- 8
    print("== 8. Every highlighted tile is a tile a tap will move to")
    # Sweep every tile of a logistics board: for each, select the stack, then
    # compare renderBoard()'s reachable set with moveDestinations() and tap each
    # destination once to prove it executes.
    mismatch = []
    misses = []
    for src in ["A1", "C4", "G7", "D2"]:
        fixture(page, logistics=True, stacks=[{"id": src, "owner": "nord", "armies": 2}])
        tap(page, src)
        d = st(page)
        model = sorted(dests(page, src).keys())
        if d["reachable"] != model:
            mismatch.append({"src": src, "rendered": d["reachable"], "model": model})
        for dst in model:
            fixture(page, logistics=True, stacks=[{"id": src, "owner": "nord", "armies": 2}])
            tap(page, src)
            tap(page, dst)
            t = st(page)["tiles"][dst]
            if not (t["owner"] == "nord" and t["armies"] == 2):
                misses.append({"src": src, "dst": dst, "tile": t})
    check("rendered highlights equal moveDestinations() on every sampled source",
          mismatch == [], str(mismatch)[:300])
    check("every highlighted destination accepts the tap", misses == [], str(misses)[:300])

    check("no JS page errors", errors == [], str(errors)[:300])

    # ---------------------------------------------------------------- 9
    print("== 9. Own militia town: the page reinforces (engine divergence, see the engine proof)")
    fixture(page, logistics=True, stacks=[{"id": "A1", "owner": "nord", "armies": 2},
                                          {"id": "A3", "owner": "nord", "militia": 2}])
    tap(page, "A1")
    d = st(page)
    check("own militia town is a range-2 destination on the page", "A3" in d["reachable"], str(d["reachable"]))
    tap(page, "A3")
    d = st(page)
    check("the page reinforces rather than assaulting its own militia",
          d["tiles"]["A3"]["owner"] == "nord" and d["tiles"]["A3"]["armies"] == 2
          and d["tiles"]["A3"]["militia"] == 2 and d["tiles"]["A1"]["armies"] == 0,
          f"A3={d['tiles']['A3']}, A1={d['tiles']['A1']['armies']}")
    check("no attack panel against an own town", d["pending"] is None, str(d["pending"])[:60])

    ctx.close()
    browser.close()

print()
print(f"RESULT: {'ALL PASS' if not fails else str(len(fails)) + ' FAIL(S)'}")
for f in fails:
    print("  - " + f)
sys.exit(0 if not fails else 1)
