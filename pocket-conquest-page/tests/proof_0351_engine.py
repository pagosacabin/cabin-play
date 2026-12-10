#!/usr/bin/env python3
"""0351 engine probe -- every claim the new Tier 3 text makes, measured against the
page's OWN functions (not re-implemented here).

Runs headless Chromium against a served copy of the page and calls moveDestinations,
movable, doMove, defenseOf, barbarianTargets, nearestBarbarianTarget, barbarianStep on
purpose-built positions. One PASS/FAIL line per sentence-level claim.

Usage: /usr/bin/python3 proof_0351_engine.py [page_url]
"""
import sys

from playwright.sync_api import sync_playwright

PAGE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8995/index.html"

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SETUP = r"""
() => {
  S = newState(fixedLayout(V11_SHAPE));
  S.fogOn = false; S.fog = null; S.fogSnap = null;
  S.techs.nord = ["logistics"]; S.techs.ember = [];
  S.turn = "nord"; S.ply = 5; S.gold = { nord: 10, ember: 10 }; S.winner = null;
  S.log = [];
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain === "capital") { t.armies = 0; t.spent = 0; t.immobile = 0; return; }
    t.owner = "neutral"; t.armies = 0; t.spent = 0; t.immobile = 0; t.militia = 0;
    t.barbarians = 0;
  });
  return true;
}
"""

# Each case returns a dict of measurements; python asserts on them.
CASES = {
    # T1: a stack of 4 on B2 with Logistics reaches B3 in 1 and B4 in 2.
    "t1": r"""
() => {
  var b2 = S.tiles["B2"]; b2.owner = "nord"; b2.armies = 4;
  var d = moveDestinations("B2", "nord");
  return { b3: d["B3"], b4: d["B4"], keys: Object.keys(d).length };
}""",
    # T2: a defended two-tile destination is not reachable (no attack after two tiles).
    "t2": r"""
() => {
  S.tiles["B2"].owner = "nord"; S.tiles["B2"].armies = 4;
  S.tiles["B4"].owner = "ember"; S.tiles["B4"].armies = 1;
  var d = moveDestinations("B2", "nord");
  return { b4: d["B4"] === undefined ? "absent" : d["B4"], b3: d["B3"],
           attackReturns: doMove("nord", "B2", "B4", 2) };
}""",
    # T3: a hostile middle tile blocks the two-tile march; the one-tile step survives.
    "t3": r"""
() => {
  S.tiles["B2"].owner = "nord";
  S.tiles["B4"].owner = "neutral"; S.tiles["B4"].armies = 0;
  S.tiles["B3"].owner = "ember"; S.tiles["B3"].armies = 2;
  var d = moveDestinations("B2", "nord");
  return { b4: d["B4"] === undefined ? "absent" : d["B4"], b3: d["B3"],
           defenseB3: defenseOf(S.tiles["B3"]) };
}""",
    # T4: the blocker test is "defended AND not owned by the mover": own militia town is a
    # legal stepping stone; a neutral militia town is not.
    "t4": r"""
() => {
  S.tiles["B3"].owner = "nord"; S.tiles["B3"].terrain = "town"; S.tiles["B3"].militia = 2;
  var own = moveDestinations("B2", "nord")["B4"];
  S.tiles["B3"].owner = "neutral";
  var neutral = moveDestinations("B2", "nord")["B4"];
  S.tiles["B3"].terrain = "plains"; S.tiles["B3"].militia = 0;
  return { ownTownB4: own, neutralTownB4: neutral === undefined ? "absent" : neutral };
}""",
    # T5: without Logistics the same stack reaches one tile only.
    "t5": r"""
() => {
  S.techs.nord = [];
  var d = moveDestinations("B2", "nord");
  return { b4: d["B4"] === undefined ? "absent" : d["B4"], b3: d["B3"] };
}""",
    # T6: movable() = armies - spent - immobile; a merge spends the arrivals and does not
    # refresh the armies already on the tile.
    "t6": r"""
() => {
  S.techs.nord = ["logistics"];
  var b2 = S.tiles["B2"];
  b2.armies = 5; b2.spent = 3; b2.immobile = 0;
  var before = movable(b2);
  var b1 = S.tiles["B1"]; b1.owner = "nord"; b1.armies = 2; b1.spent = 0; b1.immobile = 0;
  var moved = doMove("nord", "B1", "B2", 2);
  var after = movable(b2);
  // a fully spent stack that is reinforced gains no movement at all
  var c2 = S.tiles["C2"]; c2.owner = "nord"; c2.armies = 3; c2.spent = 3; c2.immobile = 0;
  var beforeC = movable(c2);
  S.tiles["C1"].owner = "nord"; S.tiles["C1"].armies = 2; S.tiles["C1"].spent = 0;
  var movedC = doMove("nord", "C1", "C2", 2);
  var afterC = movable(c2);
  return { before: before, moved: moved, after: after,
           armies: b2.armies, spent: b2.spent,
           beforeC: beforeC, movedC: movedC, afterC: afterC, armiesC: c2.armies, spentC: c2.spent };
}""",
    # T7: a two-tile march cannot take a support stack (no pincer on a two-tile move).
    "t7": r"""
() => {
  S.tiles["B2"].owner = "nord"; S.tiles["B2"].armies = 4;
  S.tiles["B4"].owner = "neutral"; S.tiles["B4"].armies = 0;
  S.tiles["C4"].owner = "nord"; S.tiles["C4"].armies = 2; S.tiles["C4"].spent = 0;
  var twoWithSupport = doMove("nord", "B2", "B4", 2, "C4");
  var twoAlone = doMove("nord", "B2", "B4", 2);
  return { twoWithSupport: twoWithSupport, twoAlone: twoAlone,
           landed: S.tiles["B4"].owner === "nord" ? S.tiles["B4"].armies : 0 };
}""",
    # T8: barbarian targeting -- capitals out, every town in, any side's occupied tile in,
    # neutral empty tile out.
    "t8": r"""
() => {
  S.tiles["D4"].owner = "nord"; S.tiles["D4"].armies = 2;
  S.tiles["F2"].owner = "ember"; S.tiles["F2"].armies = 1;
  S.tiles["A1"].owner = "nord"; S.tiles["A1"].armies = 0;
  var t = barbarianTargets();
  var caps = ["A1", "A7", "G1", "G7"].filter(function (id) { return t.indexOf(id) >= 0; });
  var towns = Object.keys(S.tiles).filter(function (id) { return S.tiles[id].terrain === "town"; });
  var townsIn = towns.filter(function (id) { return t.indexOf(id) >= 0; });
  return { capitalsAmongTargets: caps, towns: towns.length, townsAmongTargets: townsIn.length,
           occupied: t.indexOf("D4") >= 0, enemyOccupied: t.indexOf("F2") >= 0,
           emptyOwned: t.indexOf("A1") >= 0 };
}""",
    # T9: nearest target, and the lower-name tie break.
    "t9": r"""
() => {
  var tie = nearestBarbarianTarget("A1", ["A2", "B1"]);
  var near = nearestBarbarianTarget("A1", ["A2", "B5", "E1"]);
  return { tie: tie, near: near };
}""",
    # T10: the step reduces distance, the tie goes to the lower name, capitals are never entered.
    "t10": r"""
() => {
  S.tiles["D4"].barbarians = 2;
  var step = barbarianStep("D4", "D7");
  // a diagonal target makes two steps equally near: D4 -> E5 is 1 via E4 and 1 via D5
  var tieStep = barbarianStep("D4", "E5");
  // a barbarian beside a capital must not step onto it
  var capId = null;
  Object.keys(S.tiles).forEach(function (id) { if (!capId && S.tiles[id].terrain === "capital") capId = id; });
  var adj = neighbors(capId)[0];
  S.tiles[adj].barbarians = 2;
  var capStep = barbarianStep(adj, "G7");
  return { step: step, tieStep: tieStep, capId: capId, capStep: capStep,
           capStepIsCapital: capStep === capId,
           stepDist: manhattan(step, "D7"), startDist: manhattan("D4", "D7") };
}""",
}


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 412, "height": 915})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(PAGE)
        page.wait_for_timeout(800)
        for key in ["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8", "t9", "t10"]:
            page.evaluate(SETUP)
            r = page.evaluate(CASES[key])
            print("%s %s" % (key, r), flush=True)
            if key == "t1":
                check("t1 stack of 4 on B2 reaches B3 in 1 tile", r["b3"] == 1, r)
                check("t1 with Logistics it reaches B4 in 2 tiles", r["b4"] == 2, r)
            if key == "t2":
                check("t2 a defended B4 is not a legal destination", r["b4"] == "absent", r)
                check("t2 the one-tile step to B3 stays legal", r["b3"] == 1, r)
                check("t2 doMove onto the defended B4 two tiles away is refused",
                      r["attackReturns"] is False, r)
            if key == "t3":
                check("t3 an enemy stack on B3 blocks the two-tile march",
                      r["b4"] == "absent", r)
                check("t3 the one-tile step onto the enemy B3 remains legal",
                      r["b3"] == 1, r)
                check("t3 B3 reads as defended (defenseOf > 0)", r["defenseB3"] == 2, r)
            if key == "t4":
                check("t4 the mover's own militia town does not block its own path",
                      r["ownTownB4"] == 2, r)
                check("t4 a neutral militia town does block it", r["neutralTownB4"] == "absent", r)
            if key == "t5":
                check("t5 without Logistics B4 is out of reach", r["b4"] == "absent", r)
                check("t5 without Logistics B3 is still one tile away", r["b3"] == 1, r)
            if key == "t6":
                check("t6 5 armies with 3 spent leaves 2 movable", r["before"] == 2, r)
                check("t6 moving 2 fresh armies onto it succeeds", r["moved"] is True, r)
                check("t6 the tile now holds 7 armies", r["armies"] == 7, r)
                check("t6 all 5 spent are still spent (arrivals added to spent)", r["spent"] == 5, r)
                check("t6 the merge did not refresh the spent 3: still 2 movable",
                      r["after"] == 2, r)
                check("t6 a fully spent stack of 3 has 0 movable", r["beforeC"] == 0, r)
                check("t6 reinforcing it spends the arrivals too", r["spentC"] == 5, r)
                check("t6 so the reinforced stack gains no movement", r["afterC"] == 0, r)
            if key == "t7":
                check("t7 a two-tile march refuses a support stack", r["twoWithSupport"] is False, r)
                check("t7 the same two-tile march alone is allowed", r["twoAlone"] is True, r)
                check("t7 the stack landed with 2 armies on B4", r["landed"] == 2, r)
            if key == "t8":
                check("t8 no capital is ever a barbarian target", r["capitalsAmongTargets"] == [], r)
                check("t8 every town is a target", r["towns"] > 0 and r["townsAmongTargets"] == r["towns"], r)
                check("t8 a tile held with armies is a target", r["occupied"] is True, r)
                check("t8 the opponent's held tile is a target too", r["enemyOccupied"] is True, r)
                check("t8 an owned tile with no armies is not a target", r["emptyOwned"] is False, r)
            if key == "t9":
                check("t9 an equal distance goes to the lower tile name", r["tie"] == "A2", r)
                check("t9 the nearest target wins over a nearer-named far one", r["near"] == "A2", r)
            if key == "t10":
                check("t10 the step moves one tile closer to the target",
                      r["stepDist"] < r["startDist"], r)
                check("t10 a tied step goes to the lower tile name", r["tieStep"] == "D5", r)
                check("t10 a barbarian never steps onto a capital", r["capStepIsCapital"] is False, r)
        check("no page errors", errors == [], errors)
        b.close()
    print("\nRESULT:", "ALL PASS" if not fails else "FAILURES: %s" % fails)
    return 0 if not fails else 1


sys.exit(main())
