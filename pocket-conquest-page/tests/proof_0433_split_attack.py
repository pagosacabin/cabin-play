#!/usr/bin/env python3
"""0433 proof -- a split-attack spends only the attacking portion.

Stephen's rule (Dec 15, 2026): a 20-stack that split-attacks with 6 sends those
6; the 14 left behind were never involved and keep their move (including further
splits). The engine used to call spendAll() on every participating stack in
finishAssault(), which locked the whole remainder for the turn.

Runs headless Chromium against the served page and calls the page's OWN engine
(doMove / runFullAssault / movable), with d6 stubbed for determinism.

Usage: /usr/bin/python3 tests/proof_0433_split_attack.py [page_url] [--shots DIR]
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
SHOTS = FLAGS.get("shots")

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  [%s]" % detail if detail else ""), flush=True)
    if not cond:
        fails.append(name)


SETUP = r"""
() => {
  S = newState(fixedLayout(V11_SHAPE));
  S.fogOn = false; S.fog = null; S.fogSnap = null;
  S.techs.nord = []; S.techs.ember = [];
  S.turn = "nord"; S.ply = 5; S.gold = { nord: 10, ember: 10 }; S.winner = null;
  S.log = []; S.splitCount = {};
  Object.keys(S.tiles).forEach(function (id) {
    var t = S.tiles[id];
    if (t.terrain === "capital") { t.armies = 0; t.spent = 0; t.immobile = 0; return; }
    t.owner = null; t.armies = 0; t.spent = 0; t.immobile = 0; t.militia = 0;
    t.barbarians = 0; t.treasure = null; t.camp = false;
    t.terrain = "plains"; t.capitalSide = null;
  });
  var from = "B2";
  var tgt = neighbors(from).filter(function (n) { return S.tiles[n].terrain !== "capital"; })[0];
  return { from: from, tgt: tgt };
}
"""

# 1. split-attack 6 of 20, capture; remainder stays fresh
CASE_CAPTURE = r"""
(setup) => {
  d6 = function () { return 6; };  // attacker wins: 6+6 vs 1+6
  var from = setup.from, tgt = setup.tgt;
  S.tiles[from].owner = "nord"; S.tiles[from].armies = 20;
  S.tiles[tgt].owner = "ember"; S.tiles[tgt].armies = 1;
  var ok = runFullAssault("nord", from, tgt, 6);
  var o = S.tiles[from], t = S.tiles[tgt];
  return { ok: ok, owner: t.owner, tArmies: t.armies, tSpent: t.spent,
           armies: o.armies, spent: o.spent, immobile: o.immobile, movable: movable(o) };
}
"""

# 2. chained split: the remainder split-moves 4 to another empty neighbour
CASE_CHAIN = r"""
(setup) => {
  var from = setup.from;
  var next = neighbors(from).filter(function (n) { return n !== setup.tgt && S.tiles[n].terrain !== "capital"; })[0];
  var before = movable(S.tiles[from]);
  var moved = doMove("nord", from, next, 4);
  var o = S.tiles[from], d = S.tiles[next];
  return { before: before, moved: moved, oArmies: o.armies, oSpent: o.spent, oMovable: movable(o),
           dArmies: d.armies, dSpent: d.spent, dMovable: movable(d) };
}
"""

# 3. split-attack held, 1 attacker lost: 5 survivors spent, 14 untouched
CASE_HELD = r"""
(setup) => {
  var rolls = [4, 1];  // attacker 6+4=10 vs defender 10+1=11: held, margin 1 -> 1 loss
  d6 = function () { return rolls.length ? rolls.shift() : 1; };
  var from = setup.from, tgt = setup.tgt;
  S.tiles[from].owner = "nord"; S.tiles[from].armies = 20;
  S.tiles[tgt].owner = "ember"; S.tiles[tgt].armies = 10;
  var ok = runFullAssault("nord", from, tgt, 6);
  var o = S.tiles[from], t = S.tiles[tgt];
  return { ok: ok, owner: t.owner, tArmies: t.armies,
           armies: o.armies, spent: o.spent, immobile: o.immobile, movable: movable(o) };
}
"""

# 4. split-attack held, all 6 attackers die: remainder still 14 and fresh
CASE_WIPED = r"""
(setup) => {
  var rolls = [1, 6];  // attacker 7 vs defender 56 -> wiped
  d6 = function () { return rolls.length ? rolls.shift() : 1; };
  var from = setup.from, tgt = setup.tgt;
  S.tiles[from].owner = "nord"; S.tiles[from].armies = 20;
  S.tiles[tgt].owner = "ember"; S.tiles[tgt].armies = 50;
  var ok = runFullAssault("nord", from, tgt, 6);
  var o = S.tiles[from];
  return { ok: ok, owner: S.tiles[tgt].owner, armies: o.armies, spent: o.spent,
           immobile: o.immobile, movable: movable(o) };
}
"""

# 5. control: split-MOVE (non-attack) already leaves the remainder fresh
CASE_SPLIT_MOVE = r"""
(setup) => {
  d6 = function () { return 3; };
  var from = setup.from;
  var next = neighbors(from).filter(function (n) { return n !== setup.tgt && S.tiles[n].terrain !== "capital"; })[0];
  S.tiles[from].owner = "nord"; S.tiles[from].armies = 20;
  var moved = doMove("nord", from, next, 6);
  var o = S.tiles[from], d = S.tiles[next];
  return { moved: moved, oArmies: o.armies, oSpent: o.spent, oMovable: movable(o),
           dArmies: d.armies, dSpent: d.spent, dMovable: movable(d) };
}
"""

# 6. support stack: both stacks' sent portions spent, the main remainder fresh
CASE_SUPPORT = r"""
(setup) => {
  d6 = function () { return 6; };
  var from = setup.from, tgt = setup.tgt;
  var sup = neighbors(tgt).filter(function (n) { return n !== from && S.tiles[n].terrain !== "capital"; })[0];
  S.tiles[from].owner = "nord"; S.tiles[from].armies = 20;
  S.tiles[sup].owner = "nord"; S.tiles[sup].armies = 8;
  S.tiles[tgt].owner = "ember"; S.tiles[tgt].armies = 1;
  var ok = runFullAssault("nord", from, tgt, 6, [sup]);
  var o = S.tiles[from], s = S.tiles[sup];
  return { ok: ok, owner: S.tiles[tgt].owner, tArmies: S.tiles[tgt].armies,
           oArmies: o.armies, oMovable: movable(o), sArmies: s.armies, sSpent: s.spent, sMovable: movable(s) };
}
"""

# 7. ember parity: the same rule holds for the computer's side (same engine call)
CASE_EMBER = r"""
(setup) => {
  d6 = function () { return 6; };
  var from = setup.from, tgt = setup.tgt;
  S.turn = "ember";
  S.tiles[from].owner = "ember"; S.tiles[from].armies = 20;
  S.tiles[tgt].owner = "nord"; S.tiles[tgt].armies = 1;
  var ok = runFullAssault("ember", from, tgt, 6);
  var o = S.tiles[from];
  return { ok: ok, owner: S.tiles[tgt].owner, armies: o.armies, spent: o.spent, movable: movable(o) };
}
"""


def main():
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        pg = br.new_page(viewport={"width": 390, "height": 844})
        pg.goto(PAGE, wait_until="domcontentloaded", timeout=120000)
        pg.wait_for_timeout(600)

        setup = pg.evaluate(SETUP)

        r1 = pg.evaluate(CASE_CAPTURE, setup)
        check("1 split-attack 6 of 20 captures with 6 and leaves the 14 movable",
              r1["ok"] and r1["owner"] == "nord" and r1["tArmies"] == 6 and r1["tSpent"] == 6 and
              r1["armies"] == 14 and r1["spent"] == 0 and r1["movable"] == 14, str(r1))
        if SHOTS:
            pg.screenshot(path=os.path.join(SHOTS, "0433-after-split-attack.png"))

        r2 = pg.evaluate(CASE_CHAIN, setup)
        check("2 the remainder can split-move 4 in the same turn (chained split)",
              r2["before"] == 14 and r2["moved"] and r2["oArmies"] == 10 and r2["oMovable"] == 10 and
              r2["dArmies"] == 4 and r2["dSpent"] == 4 and r2["dMovable"] == 0, str(r2))

        setup = pg.evaluate(SETUP)
        r3 = pg.evaluate(CASE_HELD, setup)
        check("3 held assault losing 1: only the 5 surviving attackers are spent, 14 stay fresh",
              r3["ok"] and r3["owner"] == "ember" and r3["armies"] == 19 and r3["spent"] == 5 and
              r3["movable"] == 14, str(r3))

        setup = pg.evaluate(SETUP)
        r4 = pg.evaluate(CASE_WIPED, setup)
        check("4 held assault where all 6 die: the untouched 14 remain movable",
              r4["ok"] and r4["owner"] == "ember" and r4["armies"] == 14 and r4["spent"] == 0 and
              r4["movable"] == 14, str(r4))

        setup = pg.evaluate(SETUP)
        r5 = pg.evaluate(CASE_SPLIT_MOVE, setup)
        check("5 control: split-move 6 of 20 already spends only the movers",
              r5["moved"] and r5["oArmies"] == 14 and r5["oSpent"] == 0 and r5["oMovable"] == 14 and
              r5["dArmies"] == 6 and r5["dSpent"] == 6 and r5["dMovable"] == 0, str(r5))

        setup = pg.evaluate(SETUP)
        r6 = pg.evaluate(CASE_SUPPORT, setup)
        check("6 support stack fully spent, main remainder fresh (capture)",
              r6["ok"] and r6["owner"] == "nord" and r6["oArmies"] == 14 and r6["oMovable"] == 14 and
              r6["sArmies"] == 8 and r6["sSpent"] == 8 and r6["sMovable"] == 0, str(r6))

        setup = pg.evaluate(SETUP)
        r7 = pg.evaluate(CASE_EMBER, setup)
        check("7 ember (bot side) gets the identical rule through the same engine",
              r7["ok"] and r7["owner"] == "ember" and r7["armies"] == 14 and r7["spent"] == 0 and
              r7["movable"] == 14, str(r7))

        br.close()

    if fails:
        print("FAILURES: %s" % fails)
        return 1
    print("all 7 checks PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
